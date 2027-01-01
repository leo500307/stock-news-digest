"""把整理好的消息套進 templates/index.html.j2，產生靜態網頁。"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

import filters

TW = timezone(timedelta(hours=8))
WEEKDAYS = "一二三四五六日"
TEMPLATE_DIR = Path(__file__).resolve().parent.parent / "templates"
MAX_CARDS = 200          # 每個分頁最多放幾則，手機才開得快
MAX_OTHERS = 8           # 同一則新聞最多列幾個其他報導
HOT_COUNT = 8            # 總覽：最多家媒體報導的新聞
PEOPLE_COUNT = 6         # 總覽：兩位最新動態
HOT_WINDOWS = (24, 72)   # 先看 24 小時內；不夠多（例如連假）再放寬到 72 小時
REFERENCE_STATUS = {"full": "已收錄", "headline": "收標題", "relay": "收媒體轉述", "none": "未收錄"}


def to_tw(iso: str) -> datetime:
    return datetime.fromisoformat(iso).astimezone(TW)


def fmt_day(dt) -> str:
    return f"{dt.month}/{dt.day}（{WEEKDAYS[dt.weekday()]}）"


def fmt_full(dt: datetime) -> str:
    return f"{dt.year}/{dt.month:02d}/{dt.day:02d}（{WEEKDAYS[dt.weekday()]}）{dt:%H:%M}"


def build_card(it: dict, used_by: dict, new_since: datetime | None) -> dict:
    """一則消息在網頁上要用到的欄位。"""
    dt = to_tw(it["published"])
    first_seen = it.get("first_seen")
    return {
        "day": fmt_day(dt), "time": f"{dt:%H:%M}", "undated": it.get("undated", False),
        "title": it["title"], "url": it["url"], "summary": it["summary"], "source": it["source"],
        "outlet": it.get("outlet", ""), "cited": it.get("cited", []), "photos": it.get("photos", 0),
        "used_by": used_by.get(it["source_id"], []), "outlets": it.get("outlets", 1),
        "others": [{"name": o.get("outlet") or o["source"], "title": o["title"], "url": o["url"]}
                   for o in it.get("others", [])[:MAX_OTHERS]],
        # 收錄時間夠新，而且不是舊文（剛加入的來源，第一次會抓到好幾天前的內容）
        "is_new": bool(new_since and first_seen and datetime.fromisoformat(first_seen) >= new_since
                       and dt >= new_since - timedelta(hours=12)),
    }


def newest_first(items: list[dict]) -> list[dict]:
    return sorted(items, key=lambda x: x["published"], reverse=True)


def build_tabs(items: list[dict], config: dict, new_since: datetime | None, low_priority: set[str]) -> list[dict]:
    """依分頁、日期分組，同一則新聞只占一格；每個分頁附上它有哪些來源（給篩選按鈕用）。"""
    used_by = {s["id"]: s.get("used_by", []) for s in config["sources"]}
    tabs = []
    for cat in config["categories"]:
        stories = filters.cluster_items([it for it in items if it["category"] == cat["id"]], low_priority)
        cards = [build_card(it, used_by, new_since) for it in newest_first(stories)]
        groups: list[dict] = []
        for card in cards[:MAX_CARDS]:
            if not groups or groups[-1]["label"] != card["day"]:
                groups.append({"label": card["day"], "cards": []})
            groups[-1]["cards"].append(card)
        present = {card["source"] for card in cards[:MAX_CARDS]}
        sources = [s["name"] for s in config["sources"] if s["category"] == cat["id"] and s["name"] in present]
        tabs.append({"id": cat["id"], "name": cat["name"], "count": min(len(cards), MAX_CARDS),
                     "hidden_count": max(len(cards) - MAX_CARDS, 0), "groups": groups, "sources": sources})
    return tabs


def build_overview(items: list[dict], config: dict, now: datetime, new_since: datetime | None,
                   low_priority: set[str]) -> dict:
    """總覽：最多家媒體同時報導的新聞，以及兩位財經人的最新動態。"""
    used_by = {s["id"]: s.get("used_by", []) for s in config["sources"]}
    news = [it for it in items if it["category"] in ("media", "research", "global")]
    hot, hours = [], HOT_WINDOWS[0]
    for hours in HOT_WINDOWS:
        since = (now - timedelta(hours=hours)).isoformat()
        stories = filters.cluster_items([it for it in news if it["published"] >= since], low_priority)
        hot = sorted((s for s in newest_first(stories) if s["outlets"] >= 2), key=lambda s: s["outlets"], reverse=True)
        if len(hot) >= HOT_COUNT:
            break
    people = newest_first([it for it in items if it["category"] == "people"])
    return {"hours": hours, "hot": [build_card(it, used_by, new_since) for it in hot[:HOT_COUNT]],
            "people": [build_card(it, used_by, new_since) for it in people[:PEOPLE_COUNT]]}


def market_date(market: dict | None) -> str:
    return max((part["date"] for part in (market or {}).values()), default="")


def build_tiles(market: dict | None) -> list[dict]:
    """大盤數字；delta 決定漲跌符號與顏色（台股慣例紅漲綠跌）。日期寫在標題，落後的那幾格才另外標日期。"""
    market, tiles = market or {}, []
    latest = market_date(market)

    def add(label: str, value: str, date: str, delta: float | None = None, delta_text: str = "") -> None:
        day = "" if date == latest else fmt_day(datetime.fromisoformat(date))
        direction = "" if not delta else "up" if delta > 0 else "down"
        tiles.append({"label": label, "value": value, "day": day, "direction": direction, "delta": delta_text})

    if ix := market.get("index"):
        add("加權指數", f"{ix['close']:,.0f}", ix["date"], ix["change"], f"{abs(ix['change']):,.0f} 點（{abs(ix['pct'])}%）")
        add("成交金額", f"{ix['turnover']:,} 億", ix["date"])
    if inst := market.get("institutions"):
        for key, label in (("foreign", "外資"), ("trust", "投信"), ("dealer", "自營商")):
            net = inst[key]
            add(label, f"{abs(net):,.1f} 億", inst["date"], net, "買超" if net > 0 else "賣超" if net < 0 else "持平")
    if mg := market.get("margin"):
        add("融資餘額", f"{mg['balance']:,} 億", mg["date"], mg["change"], f"{abs(mg['change']):,.1f} 億")
    return tiles


def render(items: list[dict], config: dict, status_rows: list[dict], citations: list[dict],
           updated_at: datetime, new_since: datetime | None, out_path: Path,
           market: dict | None = None, low_priority: set[str] = frozenset()) -> None:
    env = Environment(loader=FileSystemLoader(TEMPLATE_DIR), autoescape=select_autoescape(["html", "j2"]),
                      trim_blocks=True, lstrip_blocks=True)
    for c in citations:
        c["since_label"] = fmt_day(to_tw(c["since"])) if c["since"] else "—"
        c["max"] = max((n for _, n in c["labels"]), default=1)
    html = env.get_template("index.html.j2").render(
        tabs=build_tabs(items, config, new_since, low_priority),
        overview=build_overview(items, config, updated_at, new_since, low_priority),
        tiles=build_tiles(market),
        market_day=fmt_day(datetime.fromisoformat(market_date(market))) if market else "",
        citations=citations,
        references=[{**r, "label": REFERENCE_STATUS[r["status"]]} for r in config.get("references", [])],
        status=status_rows,
        ok_count=sum(1 for s in status_rows if s["ok"]),
        updated=fmt_full(updated_at.astimezone(TW)),
        updated_iso=updated_at.isoformat(),
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(html, encoding="utf-8")
