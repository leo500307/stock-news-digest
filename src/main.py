"""股市消息整合：抓 sources.yaml 的所有來源 → 合併去重 → 存 data/items.json → 產生 site/index.html。

用法：
    python src/main.py                 抓全部來源並產生網頁
    python src/main.py --only fed_press cnyes_tw_stock   只抓指定來源（其他來源沿用舊資料）
    python src/main.py --offline       不抓資料，只用 data/items.json 重新產生網頁
全部來源都失敗時以代碼 1 結束（讓 GitHub Actions 標成失敗）；部分失敗只顯示警告，網頁底部會列出狀態。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

import fetchers
import filters
import market
import render

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "sources.yaml"
DATA_PATH = ROOT / "data" / "items.json"
SITE_PATH = ROOT / "site" / "index.html"
NEW_WITHIN = timedelta(hours=12)  # 一天更新好幾次，12 小時內收錄的都標「新」

FETCHERS = {
    "rss": fetchers.fetch_rss,
    "google_news": fetchers.fetch_google_news,
    "cnyes": fetchers.fetch_cnyes,
    "telegram": fetchers.fetch_telegram,
    "twse_news": fetchers.fetch_twse_news,
    "twse_major_news": fetchers.fetch_twse_major_news,
}


def load_store(path: Path) -> dict:
    if not path.exists():
        return {"updated_at": None, "status": {}, "items": []}
    return json.loads(path.read_text(encoding="utf-8"))


def save_store(path: Path, store: dict) -> None:
    """一則消息一行，git diff 才看得懂、repo 也長得比較慢。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    head = json.dumps({k: v for k, v in store.items() if k != "items"}, ensure_ascii=False, sort_keys=True)
    lines = ",\n".join(json.dumps(it, ensure_ascii=False, sort_keys=True) for it in store["items"])
    path.write_text(f'{head[:-1]}, "items": [\n{lines}\n]}}\n', encoding="utf-8")


def postprocess(source: dict, items: list[dict]) -> list[dict]:
    """依 sources.yaml 的設定整理一個來源；Telegram 全文只拿來判斷業配與引用來源，不存進公開 repo。"""
    if source["type"] == "telegram":
        items = filters.attach_photos(items)
    out = []
    for it in items:
        text = it.pop("_text", None)
        links = it.pop("links", [])
        it.pop("_photo_only", None)
        if not filters.is_wanted(source, it["title"]):
            continue
        if source.get("summary") is False or filters.repeats_title(it["title"], it["summary"]):
            it["summary"] = ""
        if text is not None:
            if source.get("filter_ads") and filters.is_ad(text):
                continue
            if source.get("track_citations"):
                it["cited"] = filters.extract_citations(text, links)
            if fetchers.URL_ONLY.match(it["title"]) and links:
                it["title"] = f"分享連結（{filters.label_for_url(links[0]) or '外部網站'}）"
        out.append(it)
    return out


def fetch_source(src: dict) -> tuple[list[dict], dict, str | None]:
    """抓一個來源，回傳（消息、狀態、這次完整重抓的起點時間）。失敗不影響其他來源。"""
    start = time.monotonic()
    try:
        raw = FETCHERS[src["type"]](src)
        since = min((it["published"] for it in raw), default=None) if src["type"] == "telegram" else None
        items = postprocess(src, raw)
        # Telegram 少掉的主要是併入文字的圖片，不算略過
        skipped = 0 if src["type"] == "telegram" else len(raw) - len(items)
        return items, {"ok": True, "count": len(items), "skipped": skipped, "error": "",
                       "seconds": round(time.monotonic() - start, 1)}, since
    except Exception as exc:  # noqa: BLE001
        return [], {"ok": False, "count": 0, "skipped": 0, "error": f"{type(exc).__name__}: {exc}"[:200],
                    "seconds": round(time.monotonic() - start, 1)}, None


def collect(sources: list[dict]) -> tuple[list[dict], dict, dict]:
    """平行抓取所有來源（同一家網站在抓取器裡另有間隔限制），依清單順序印出結果。"""
    new_items, status, refreshed = [], {}, {}
    with ThreadPoolExecutor(max_workers=6) as pool:
        for src, (items, st, since) in zip(sources, pool.map(fetch_source, sources)):
            seconds = st.pop("seconds")
            status[src["id"]] = st
            new_items += items
            if since:
                refreshed[src["id"]] = since
            if st["ok"]:
                skipped = f"，略過 {st['skipped']} 則" if st["skipped"] else ""
                print(f"  OK   {src['name']}：{st['count']} 則{skipped}（{seconds}s）")
            else:
                print(f"  FAIL {src['name']}：{st['error']}", file=sys.stderr)
                if os.environ.get("GITHUB_ACTIONS"):  # 在 Actions 執行摘要顯示黃色警告
                    print(f"::warning title=來源抓取失敗::{src['name']}：{st['error']}")
    return new_items, status, refreshed


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="股市消息整合")
    parser.add_argument("--only", nargs="+", metavar="SOURCE_ID", help="只抓這些來源")
    parser.add_argument("--offline", action="store_true", help="不抓資料，只重新產生網頁")
    args = parser.parse_args(argv)

    config = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8"))
    sources = [s for s in config["sources"] if s.get("enabled", True)]
    unknown = {s["type"] for s in sources} - FETCHERS.keys()
    if unknown:
        print(f"sources.yaml 有不支援的 type：{unknown}", file=sys.stderr)
        return 1

    store = load_store(DATA_PATH)
    now = datetime.now(timezone.utc).replace(microsecond=0)
    exit_code = 0
    low_priority = {s["id"] for s in sources if s["type"] == "google_news" or s.get("low_priority")}

    if args.offline:
        updated_at = datetime.fromisoformat(store["updated_at"]) if store["updated_at"] else now
    else:
        picked = [s for s in sources if not args.only or s["id"] in args.only]
        print(f"開始抓取（{len(picked)} 個來源）")
        new_items, status, refreshed = collect(picked)
        for sid, st in status.items():
            prev = store["status"].get(sid, {})
            st["last_ok"] = now.isoformat() if st["ok"] else prev.get("last_ok")
            store["status"][sid] = st
        store["items"] = filters.merge_items(store["items"], new_items, sources, now, low_priority, refreshed)
        if not args.only:
            store["market"] = market.fetch_market(store.get("market"))
        store["updated_at"] = now.isoformat()
        save_store(DATA_PATH, store)
        updated_at = now
        ok = sum(1 for st in status.values() if st["ok"])
        print(f"完成：{ok}/{len(status)} 個來源成功，資料檔共 {len(store['items'])} 則")
        if ok == 0:
            exit_code = 1

    status_rows = []
    for s in sources:
        st = store["status"].get(s["id"], {})
        last_ok = st.get("last_ok")
        status_rows.append({
            "name": s["name"], "ok": st.get("ok", False), "count": st.get("count", 0),
            "skipped": st.get("skipped", 0),
            "error": st.get("error", "尚未抓取"),
            "last_ok": render.fmt_full(render.to_tw(last_ok)) if last_ok else None,
        })
    citations = []
    for s in sources:
        if s.get("track_citations"):
            tally = filters.tally_citations(store["items"], s["id"])
            citations.append({"name": s["name"], "category": s["category"], **tally})

    render.render(store["items"], config, status_rows, citations, updated_at, updated_at - NEW_WITHIN, SITE_PATH,
                  market=store.get("market"), low_priority=low_priority)
    print(f"網頁已產生：{SITE_PATH.relative_to(ROOT)}")
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
