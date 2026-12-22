from datetime import datetime, timedelta, timezone

import filters

NOW = datetime(2026, 12, 17, 0, 0, tzinfo=timezone.utc)


# ── 業配過濾 ──────────────────────────────────────────────
def test_is_ad_episode_post():
    assert filters.is_ad("EP723 | 本集重點\n更多內容請收聽")


def test_is_ad_sponsor_keywords():
    assert filters.is_ad("輸入折扣碼 ABC 再折 100")
    assert filters.is_ad("此篇文章由某品牌贊助")


def test_is_ad_normal_news():
    assert not filters.is_ad("Broadcom Q4 AI 營收 yoy 245%，高於 guide")
    assert not filters.is_ad("")


# ── 引用來源 ──────────────────────────────────────────────
def test_link_and_mention_of_same_source_counted_once():
    assert filters.extract_citations("某公司打算賣廠籌錢 -ft.", ["https://www.ft.com/content/abc"]) == ["金融時報 FT"]


def test_x_handle_and_shorteners():
    links = ["https://x.com/SomeAnalyst/status/1", "https://reurl.cc/abc", "https://t.co/xyz", "https://lihi1.cc/q"]
    assert filters.extract_citations("", links) == ["X：@SomeAnalyst"]


def test_mentions_without_link():
    assert set(filters.extract_citations("CRWD @UBS 會議重點；據彭博報導", [])) == {"瑞銀 UBS", "彭博 Bloomberg"}


def test_mention_next_to_chinese_characters():
    assert filters.extract_citations("瑞銀UBS最新看法", []) == ["瑞銀 UBS"]


def test_abbreviations_inside_words_not_matched():
    assert filters.extract_citations("Microsoft software, the information is clear", []) == []


def test_unknown_domain_uses_base_domain():
    assert filters.extract_citations("", ["https://news.example.co.jp/a"]) == ["example.co.jp"]
    assert filters.extract_citations("", ["https://nvidianews.nvidia.com/news/x"]) == ["NVIDIA 官方"]


def test_tally_counts_each_label_once_per_post_and_lists_x_accounts():
    items = [
        {"source_id": "tg", "published": "2026-12-10T00:00:00+00:00", "cited": ["金融時報 FT", "X：@a", "X：@b"]},
        {"source_id": "tg", "published": "2026-12-12T00:00:00+00:00", "cited": ["金融時報 FT", "X：@a"]},
        {"source_id": "other", "published": "2026-12-12T00:00:00+00:00", "cited": ["彭博 Bloomberg"]},
    ]
    tally = filters.tally_citations(items, "tg")
    assert tally["posts"] == 2
    assert tally["since"] == "2026-12-10T00:00:00+00:00"
    assert dict(tally["labels"]) == {"金融時報 FT": 2, "X（推特）": 2}
    assert dict(tally["x_accounts"]) == {"a": 2, "b": 1}


# ── 合併、保留、去重 ───────────────────────────────────────
SOURCES = [{"id": "a", "keep": 2, "keep_days": 14}, {"id": "b"}, {"id": "g"}]


def _item(source_id, title, hours_ago, url=None):
    published = (NOW - timedelta(hours=hours_ago)).isoformat()
    return {"source_id": source_id, "source": source_id, "category": "media", "title": title,
            "url": url or f"https://example.com/{source_id}/{hours_ago}", "published": published, "summary": ""}


def test_merge_keeps_first_seen_for_existing_item():
    first = filters.merge_items([], [_item("b", "同一則新聞標題夠長", 1)], SOURCES, NOW - timedelta(hours=12))
    again = filters.merge_items(first, [_item("b", "同一則新聞標題夠長", 1)], SOURCES, NOW)
    assert len(again) == 1
    assert again[0]["first_seen"] == first[0]["first_seen"]


def test_edited_title_updates_same_item():
    first = filters.merge_items([], [_item("b", "原本的標題文字", 1, url="https://t.me/Chan/1")], SOURCES, NOW)
    again = filters.merge_items(first, [_item("b", "修改後的標題文字", 1, url="https://t.me/Chan/1")], SOURCES, NOW)
    assert [it["title"] for it in again] == ["修改後的標題文字"]


def test_items_sharing_url_use_key():
    a = {**_item("b", "公司甲 重大訊息", 1, url="https://mops/x"), "key": "1101|a"}
    b = {**_item("b", "公司乙 重大訊息", 1, url="https://mops/x"), "key": "2330|b"}
    assert len(filters.merge_items([], [a, b], SOURCES, NOW)) == 2


def test_merge_drops_old_items_and_caps_per_source():
    new = [_item("a", f"來源 a 的第 {h} 則新聞", h) for h in (1, 2, 3)] + [_item("a", "很久以前的新聞標題", 24 * 20)]
    merged = filters.merge_items([], new, SOURCES, NOW)
    assert [it["title"] for it in merged] == ["來源 a 的第 1 則新聞", "來源 a 的第 2 則新聞"]


def test_merge_drops_items_of_removed_sources():
    assert filters.merge_items([], [_item("gone", "已移除來源的新聞標題", 1)], SOURCES, NOW) == []


def test_cross_source_duplicate_prefers_high_priority_source():
    new = [_item("g", "台積電法說會釋出樂觀展望", 1), _item("b", "台積電法說會 釋出樂觀展望！", 2)]
    merged = filters.merge_items([], new, SOURCES, NOW, low_priority={"g"})
    assert [it["source_id"] for it in merged] == ["b"]


def test_short_titles_are_not_deduped():
    new = [_item("a", "（圖片貼文）", 1), _item("b", "（圖片貼文）", 2)]
    assert len(filters.merge_items([], new, SOURCES, NOW)) == 2
