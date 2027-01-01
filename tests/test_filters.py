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


def test_refreshed_range_removes_vanished_items_only():
    old = filters.merge_items([], [_item("b", "很早以前的一則貼文", 50), _item("b", "後來被刪掉的貼文", 5)], SOURCES, NOW)
    since = (NOW - timedelta(hours=10)).isoformat()
    merged = filters.merge_items(old, [_item("b", "還在的貼文標題", 4)], SOURCES, NOW, refreshed={"b": since})
    assert [it["title"] for it in merged] == ["還在的貼文標題", "很早以前的一則貼文"]


def test_undated_item_keeps_first_seen_time():
    url = "https://example.com/undated"
    old = filters.merge_items([], [{**_item("b", "沒有時間的新聞", 9, url), "undated": True}], SOURCES, NOW)
    again = filters.merge_items(old, [{**_item("b", "沒有時間的新聞", 0, url), "undated": True}], SOURCES, NOW)
    assert again[0]["published"] == old[0]["published"]


# ── 圖片併入文字 ───────────────────────────────────────────
def _post(minute, second=0, photo=False):
    return {"title": f"{minute}:{second}", "published": f"2026-12-17T00:{minute:02d}:{second:02d}+00:00", "_photo_only": photo}


def test_photos_join_nearest_text_post_and_lone_photos_join_each_other():
    posts = [_post(1), _post(1, 5, photo=True), _post(20, photo=True), _post(20, 10, photo=True), _post(40)]
    out = filters.attach_photos(posts)
    assert [(p["title"], p.get("photos", 0)) for p in out] == [("1:0", 1), ("20:0", 2), ("40:0", 0)]


# ── 同一則新聞合併顯示 ──────────────────────────────────────
def _clusters(*items, low=frozenset()):
    return [(c["title"], len(c["others"]), c["outlets"]) for c in filters.cluster_items(list(items), low)]


def test_same_story_from_two_outlets_is_merged():
    a = {**_item("b", "SpaceX傳攜手博通自研AI晶片 擬交台積電代工", 1), "source": "Yahoo 股市"}
    b = {**_item("a", "《路透》：SpaceX攜手博通自研AI晶片！擬交台積電代工", 2), "source": "鉅亨網 台股"}
    assert _clusters(a, b) == [(a["title"], 1, 2)]


def test_same_outlet_counts_once_and_direct_source_leads():
    a = {**_item("g", "台股重挫八百點失守月線 電子權值股賣壓湧現", 1), "outlet": "Yahoo股市"}
    b = {**_item("b", "台股重挫八百點失守月線 電子權值股賣壓", 2), "source": "Yahoo 股市"}
    assert _clusters(a, b, low={"g"}) == [(b["title"], 1, 1)]


def test_template_headlines_with_different_facts_stay_separate():
    a = _item("b", "產業：DRAM盤中報價普遍下跌，其中DDR5 16Gb均價為53.3美元", 1)
    b = _item("b", "產業：DRAM盤中報價普遍下跌，其中DDR5 16Gb均價為52.5美元", 20)
    c = _item("b", "光耀:公告本公司受邀參加證券公司舉辦之線上法人說明會", 1)
    d = _item("b", "泰霖:公告本公司受邀參加證券公司舉辦之線上法人說明會", 2)
    assert len(_clusters(a, b)) == 2
    assert len(_clusters(c, d)) == 2


def test_similar_headlines_days_apart_stay_separate():
    assert len(_clusters(_item("b", "台股開盤上漲 電子股領軍反攻", 1), _item("b", "台股開盤上漲 電子股領軍反攻", 60, "https://x/2"))) == 2


def test_changed_rules_also_apply_to_stored_items():
    old = filters.merge_items([], [_item("b", "公司稽核主管異動", 5), _item("b", "公司取得重大訂單", 6)], SOURCES, NOW)
    stricter = [{**s, "exclude": "稽核主管"} if s["id"] == "b" else s for s in SOURCES]
    assert [it["title"] for it in filters.merge_items(old, [], stricter, NOW)] == ["公司取得重大訂單"]
