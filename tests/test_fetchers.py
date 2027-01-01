import pytest
import requests
from bs4 import BeautifulSoup

import fetchers

SOURCE = {"id": "tg", "name": "測試頻道", "category": "people"}


class _Resp:
    def __init__(self, code):
        self.status_code, self.headers = code, {}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))


def test_http_get_retries_when_rate_limited(monkeypatch):
    responses = iter([_Resp(429), _Resp(200)])
    monkeypatch.setattr(fetchers._session, "get", lambda url, timeout: next(responses))
    monkeypatch.setattr(fetchers.time, "sleep", lambda s: None)
    assert fetchers.http_get("https://example.com").status_code == 200


def test_http_get_gives_up_after_retries(monkeypatch):
    calls = []
    monkeypatch.setattr(fetchers._session, "get", lambda url, timeout: calls.append(1) or _Resp(429))
    monkeypatch.setattr(fetchers.time, "sleep", lambda s: None)
    with pytest.raises(requests.HTTPError):
        fetchers.http_get("https://example.com")
    assert len(calls) == 3


def _msg(inner: str):
    html = (
        f'<div class="tgme_widget_message" data-post="Chan/42">{inner}'
        '<div class="tgme_widget_message_footer"><a class="tgme_widget_message_date" href="#">'
        '<time datetime="2026-12-17T01:02:03+00:00">09:02</time></a></div></div>'
    )
    return BeautifulSoup(html, "html.parser").div


def test_roc_to_datetime():
    assert fetchers.roc_to_datetime("1151216", "101930").isoformat() == "2026-12-16T10:19:30+08:00"
    assert fetchers.roc_to_datetime("1150105").isoformat() == "2026-01-05T00:00:00+08:00"


def test_clean_text_strips_html_and_truncates():
    assert fetchers.clean_text("<p>Hello&nbsp; <b>world</b></p>") == "Hello world"
    assert fetchers.clean_text("一二三四五六", limit=4) == "一二三…"


def test_telegram_text_post():
    msg = _msg('<div class="tgme_widget_message_text">第一行標題<br>第二行 <a href="https://www.ft.com/x">連結</a>'
               '<a href="?q=%23tag">#tag</a></div>')
    it = fetchers.parse_telegram_message(SOURCE, msg)
    assert it["title"] == "第一行標題"
    assert it["url"] == "https://t.me/Chan/42"
    assert it["published"] == "2026-12-17T01:02:03+00:00"
    assert it["links"] == ["https://www.ft.com/x"]
    assert "第二行" in it["summary"]
    assert "第二行" in it["_text"]


def test_telegram_link_only_post_uses_preview_title():
    msg = _msg('<div class="tgme_widget_message_text"><a href="https://youtu.be/abc">https://youtu.be/abc</a></div>'
               '<a class="tgme_widget_message_link_preview" href="https://youtu.be/abc">'
               '<div class="link_preview_title">預覽標題</div></a>')
    it = fetchers.parse_telegram_message(SOURCE, msg)
    assert it["title"] == "預覽標題"
    assert it["links"] == ["https://youtu.be/abc"]


def test_telegram_photo_only_post():
    it = fetchers.parse_telegram_message(SOURCE, _msg('<a class="tgme_widget_message_photo_wrap" href="#"></a>'))
    assert it["title"].startswith("（圖片")


def test_telegram_empty_post_is_skipped():
    assert fetchers.parse_telegram_message(SOURCE, _msg("")) is None


def test_http_get_retries_after_timeout(monkeypatch):
    outcomes = iter([requests.ReadTimeout("slow"), _Resp(200)])

    def fake_get(url, timeout):
        result = next(outcomes)
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(fetchers._session, "get", fake_get)
    monkeypatch.setattr(fetchers.time, "sleep", lambda s: None)
    assert fetchers.http_get("https://example.com").status_code == 200


def test_google_title_cleanup():
    clean = fetchers.clean_google_title
    assert clean("主要電視品牌面板採購季減7%| 產經 - 中央社", "中央社") == "主要電視品牌面板採購季減7%"
    assert clean("短標題| 產經 - 中央社", "中央社") == "短標題| 產經"  # 去掉後太短就不動


def test_only_web_links_are_kept():
    now = fetchers.datetime.now(fetchers.timezone.utc)
    assert fetchers.make_item(SOURCE, "t", "javascript:alert(1)", now)["url"] == ""
    assert fetchers.make_item(SOURCE, "t", "https://example.com", now)["url"] == "https://example.com"


def test_future_or_missing_time_is_treated_as_unknown():
    assert fetchers._entry_time({"published_parsed": (2099, 1, 1, 0, 0, 0)}) is None
    assert fetchers._entry_time({}) is None
    assert fetchers._entry_time({"published_parsed": (2026, 1, 1, 0, 0, 0)}).year == 2026
