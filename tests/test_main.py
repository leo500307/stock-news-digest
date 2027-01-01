import json
import re

import yaml

import main
import render

TG = {"id": "tg", "type": "telegram", "name": "股癌 Telegram", "category": "people", "filter_ads": True, "track_citations": True}


def _tg_item(title, text, links=(), summary=""):
    return {"source_id": "tg", "source": "股癌 Telegram", "category": "people", "title": title,
            "url": "https://t.me/Chan/1", "published": "2026-12-17T00:00:00+00:00", "summary": summary,
            "links": list(links), "_text": text}


def test_postprocess_drops_ads_and_removes_full_text():
    items = [_tg_item("EP723", "EP723 | 本集由某品牌贊助"), _tg_item("Broadcom 財報重點", "Broadcom 財報重點 -ft.")]
    out = main.postprocess(TG, items)
    assert [it["title"] for it in out] == ["Broadcom 財報重點"]
    assert out[0]["cited"] == ["金融時報 FT"]
    assert "_text" not in out[0] and "links" not in out[0]


def test_postprocess_renames_link_only_title():
    link = "https://x.com/SomeAnalyst/status/1"
    out = main.postprocess(TG, [_tg_item(link, link, [link])])
    assert out[0]["title"] == "分享連結（X：@SomeAnalyst）"


def test_postprocess_hides_summary_when_disabled_or_repeated():
    rss = {"id": "r", "type": "rss", "name": "r", "category": "media", "summary": False}
    item = {"title": "某節目 EP1", "summary": "本集由某品牌贊助……"}
    assert main.postprocess(rss, [dict(item)])[0]["summary"] == ""
    fed = {"id": "f", "type": "rss", "name": "f", "category": "official"}
    item = {"title": "Federal Reserve Board issues enforcement actions",
            "summary": "Federal Reserve Board issues enforcement actions with former employee"}
    assert main.postprocess(fed, [item])[0]["summary"] == ""


def test_save_store_round_trip(tmp_path):
    store = {"updated_at": "2026-12-17T00:00:00+00:00", "status": {"a": {"ok": True}},
             "items": [{"id": "1", "title": "中文標題"}, {"id": "2", "title": "第二則"}]}
    path = tmp_path / "items.json"
    main.save_store(path, store)
    assert json.loads(path.read_text(encoding="utf-8")) == store
    assert len(path.read_text(encoding="utf-8").splitlines()) == 4  # 開頭一行＋每則一行＋結尾一行


def test_photo_of_an_ad_is_dropped_with_the_ad():
    ad = _tg_item("EP800", "EP800 | 本集由某品牌贊助")
    photo = {**_tg_item("（圖片貼文，點開看）", ""), "_photo_only": True, "published": "2026-12-17T00:00:30+00:00"}
    assert main.postprocess(TG, [ad, photo]) == []


def test_include_and_exclude_rules():
    src = {"id": "x", "type": "rss", "include": "利率|匯率", "exclude": "更正"}
    items = [{"title": t, "summary": ""} for t in ("央行維持利率不變", "更正利率公告", "存款不足退票概況")]
    assert [it["title"] for it in main.postprocess(src, items)] == ["央行維持利率不變"]


def test_source_list_is_valid():
    """改 sources.yaml 時最容易出錯的地方：代號重複、分頁或類型打錯、規則寫壞。"""
    config = yaml.safe_load(main.CONFIG_PATH.read_text(encoding="utf-8"))
    sources = config["sources"]
    assert len({s["id"] for s in sources}) == len(sources)
    assert {s["category"] for s in sources} <= {c["id"] for c in config["categories"]}
    assert {s["type"] for s in sources} <= main.FETCHERS.keys()
    for s in sources:
        re.compile(s.get("include", "")), re.compile(s.get("exclude", ""))
    assert {r["status"] for r in config["references"]} <= render.REFERENCE_STATUS.keys()
