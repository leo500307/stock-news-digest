from datetime import datetime, timedelta, timezone

import market
import render

NOW = datetime(2026, 12, 31, 12, 0, tzinfo=timezone.utc)
CONFIG = {
    "categories": [{"id": "people", "name": "兩位財經人"}, {"id": "media", "name": "新聞平台"}],
    "sources": [{"id": "tg", "name": "股癌 Telegram", "category": "people"},
                {"id": "m", "name": "甲報", "category": "media", "used_by": ["游庭皓"]}],
}


def _item(source_id, title, hours_ago=1, **extra):
    src = next(s for s in CONFIG["sources"] if s["id"] == source_id)
    return {"id": title, "source_id": source_id, "source": src["name"], "category": src["category"], "title": title,
            "url": "https://example.com", "summary": "", "published": (NOW - timedelta(hours=hours_ago)).isoformat(), **extra}


def test_market_numbers():
    ix = market.parse_index([{"Date": "1151231", "TradeValue": "550059660600", "TAIEX": "38835.27", "Change": "-240.64"}])
    assert ix == {"date": "2026-12-31", "close": 38835.27, "change": -240.64, "pct": -0.62, "turnover": 5501}
    inst = market.parse_institutions({"date": "20261231", "data": [
        ["自營商(自行買賣)", "", "", "1,200,000,000"], ["自營商(避險)", "", "", "700,000,000"], ["投信", "", "", "-390,000,000"],
        ["外資及陸資(不含外資自營商)", "", "", "-21,470,000,000"], ["外資自營商", "", "", "0"], ["合計", "", "", "-19,960,000,000"]]})
    assert (inst["foreign"], inst["trust"], inst["dealer"]) == (-214.7, -3.9, 19.0)
    mg = market.parse_margin({"date": "20261231", "tables": [{"data": [["融資金額(仟元)", "", "", "", "420,268,850", "421,880,970"]]}]})
    assert (mg["balance"], mg["change"]) == (4219, 16.1)


def test_market_keeps_previous_numbers_when_fetch_fails(monkeypatch):
    def fail(url):
        raise OSError("down")
    monkeypatch.setattr(market, "http_get", fail)
    assert market.fetch_market({"index": {"close": 1}}) == {"index": {"close": 1}}


def test_tiles_show_direction():
    tiles = render.build_tiles({"index": {"date": "2026-12-31", "close": 38835.27, "change": -240.64, "pct": -0.62, "turnover": 5501},
                                "institutions": {"date": "2026-12-31", "foreign": -214.7, "trust": 3.9, "dealer": 0, "total": 0}})
    by_label = {t["label"]: t for t in tiles}
    assert (by_label["加權指數"]["direction"], by_label["加權指數"]["delta"]) == ("down", "241 點（0.62%）")
    assert (by_label["外資"]["delta"], by_label["投信"]["direction"], by_label["自營商"]["direction"]) == ("賣超", "up", "")
    assert render.build_tiles(None) == []


def test_overview_ranks_by_number_of_outlets():
    items = [_item("m", "只有一家報導的獨家消息內容"), _item("m", "台積電宣布擴大美國投資計畫", 2),
             _item("m", "台積電宣布擴大美國投資計畫！", 3, outlet="乙報"), _item("tg", "股癌的貼文")]
    overview = render.build_overview(items, CONFIG, NOW, None, set())
    assert [(c["title"], c["outlets"]) for c in overview["hot"]] == [("台積電宣布擴大美國投資計畫", 2)]
    assert [c["title"] for c in overview["people"]] == ["股癌的貼文"]


def test_page_escapes_titles_and_marks_who_uses_the_source(tmp_path):
    out = tmp_path / "index.html"
    render.render([_item("m", "<script>alert(1)</script>")], CONFIG, [], [], NOW, None, out)
    html = out.read_text(encoding="utf-8")
    assert "<script>alert(1)" not in html and "&lt;script&gt;alert(1)" in html
    assert "游庭皓常引用" in html


def test_only_outdated_tiles_show_their_own_date():
    tiles = render.build_tiles({"index": {"date": "2026-12-31", "close": 100, "change": 0, "pct": 0, "turnover": 1},
                                "margin": {"date": "2026-12-30", "balance": 4219, "change": 1.0}})
    assert {t["label"]: t["day"] for t in tiles} == {"加權指數": "", "成交金額": "", "融資餘額": "12/30（三）"}


def test_new_badge_needs_recent_capture_and_recent_publish():
    since = NOW - timedelta(hours=12)
    def is_new(seen_hours_ago, published_hours_ago):
        item = _item("m", "標題", published_hours_ago, first_seen=(NOW - timedelta(hours=seen_hours_ago)).isoformat())
        return render.build_card(item, {}, since)["is_new"]
    assert is_new(0, 1) and is_new(11, 20)
    assert not is_new(13, 14)   # 收錄超過 12 小時
    assert not is_new(0, 72)    # 新來源帶進來的舊文
