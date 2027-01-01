"""各類來源的抓取器：每個函式接收 sources.yaml 的一筆設定，回傳統一格式的消息清單。"""
from __future__ import annotations

import html
import re
import threading
import time
import warnings
from datetime import datetime, timedelta, timezone
from urllib.parse import quote_plus

import feedparser
import requests
from bs4 import BeautifulSoup, MarkupResemblesLocatorWarning

warnings.filterwarnings("ignore", category=MarkupResemblesLocatorWarning)

USER_AGENT = "Mozilla/5.0 (compatible; stock-news-digest/0.1)"
TIMEOUT = 20
TW = timezone(timedelta(hours=8))
# 公開資訊觀測站「即時重大訊息」頁；證交所開放資料的重大訊息沒有單則網址
MOPS_MAJOR_NEWS_URL = "https://mops.twse.com.tw/mops/#/web/t05sr01_1"
URL_ONLY = re.compile(r"^https?://\S+$")
# Google 新聞標題尾巴常黏著網站分類（「…| 產經」「…｜產業熱話」），會讓同一則新聞看起來像兩則
TITLE_SECTION_SUFFIX = re.compile(r"\s*[|｜]\s*[^|｜（(]{1,10}$")
_google_lock = threading.Lock()  # 各來源平行抓取，但 Google 新聞一次只查一個，避免被限流

_session = requests.Session()
_session.headers.update({"User-Agent": USER_AGENT, "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.8"})


RETRY_STATUS = {429, 500, 502, 503, 504}
RETRY_WAITS = (5, 15)  # 被限流、逾時或對方暫時故障時，等幾秒再試，最多重試兩次


def http_get(url: str) -> requests.Response:
    for wait in (*RETRY_WAITS, None):
        try:
            resp = _session.get(url, timeout=TIMEOUT)
        except (requests.ConnectionError, requests.Timeout):
            if wait is None:
                raise
            time.sleep(wait)
            continue
        if resp.status_code not in RETRY_STATUS or wait is None:
            break
        retry_after = resp.headers.get("Retry-After", "")
        time.sleep(min(int(retry_after), 30) if retry_after.isdigit() else wait)
    resp.raise_for_status()
    return resp


def clean_text(raw: str | None, limit: int = 160) -> str:
    """去掉 HTML 標籤與多餘空白，超過 limit 字就截斷。"""
    if not raw:
        return ""
    text = BeautifulSoup(raw, "html.parser").get_text(" ", strip=True)
    text = re.sub(r"\s+", " ", html.unescape(text)).strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def make_item(source: dict, title: str, url: str, published: datetime, summary: str = "", **extra) -> dict:
    return {
        "source_id": source["id"],
        "source": source["name"],
        "category": source["category"],
        "title": title,
        "url": url if url.startswith(("http://", "https://")) else "",  # 擋掉 javascript: 之類的網址
        "published": published.astimezone(timezone.utc).isoformat(timespec="seconds"),
        "summary": summary,
        **extra,
    }


def roc_to_datetime(roc_date: str, hhmmss: str = "000000") -> datetime:
    """民國日期（1151216）＋時間（101930）→ 台灣時區的 datetime。"""
    roc_date = str(roc_date).strip()
    year = int(roc_date[:-4]) + 1911
    month, day = int(roc_date[-4:-2]), int(roc_date[-2:])
    t = str(hhmmss).strip().zfill(6)
    return datetime(year, month, day, int(t[:2]), int(t[2:4]), int(t[4:6]), tzinfo=TW)


def _entry_time(entry) -> datetime | None:
    ts = entry.get("published_parsed") or entry.get("updated_parsed")
    published = datetime(*ts[:6], tzinfo=timezone.utc) if ts else None
    # 標在未來的時間多半是對方沒寫時區，當成沒有時間處理，免得一直排在最上面
    return published if published and published <= datetime.now(timezone.utc) + timedelta(minutes=15) else None


def _parse_feed(url: str):
    feed = feedparser.parse(http_get(url).content)
    if feed.bozo and not feed.entries:
        raise ValueError(f"RSS 解析失敗：{feed.bozo_exception}")
    return feed


def fetch_rss(source: dict) -> list[dict]:
    items = []
    for entry in _parse_feed(source["url"]).entries[: source.get("limit", 30)]:
        title = clean_text(entry.get("title"), 200)
        if not title:
            continue
        published = _entry_time(entry)
        # 有些 RSS（例如日經亞洲）不附發布時間：先記收錄時間，合併時再沿用第一次看到的時間
        extra = {} if published else {"undated": True}
        items.append(make_item(source, title, entry.get("link", ""), published or datetime.now(timezone.utc),
                               clean_text(entry.get("summary")), **extra))
    return items


def google_news_url(query: str) -> str:
    return f"https://news.google.com/rss/search?q={quote_plus(query)}&hl=zh-TW&gl=TW&ceid=TW:zh-Hant"


def clean_google_title(title: str, media: str) -> str:
    """去掉標題尾端的媒體名稱與網站分類。"""
    if media and title.endswith(f" - {media}"):
        title = title[: -len(media) - 3].rstrip()
    while (shorter := TITLE_SECTION_SUFFIX.sub("", title)) != title and len(shorter) >= 10:
        title = shorter
    return title


def fetch_google_news(source: dict) -> list[dict]:
    """Google 新聞搜尋：收錄媒體轉述的外資報告、研調消息。"""
    with _google_lock:
        time.sleep(3)  # 連續查詢太快會被 Google 限流（429）
        entries = _parse_feed(google_news_url(source["query"])).entries
    items = []
    for entry in entries[: source.get("limit", 30)]:
        media = (entry.get("source") or {}).get("title", "")
        title = clean_google_title(clean_text(entry.get("title"), 200), media)
        published = _entry_time(entry)
        if title and published:
            items.append(make_item(source, title, entry.get("link", ""), published, outlet=media))
    return items


def fetch_cnyes(source: dict) -> list[dict]:
    """鉅亨網新聞列表（網站自用的公開 JSON，非官方 API，格式可能變動）。"""
    url = (f"https://api.cnyes.com/media/api/v1/newslist/category/{source['cnyes_category']}"
           f"?limit={source.get('limit', 30)}")
    rows = http_get(url).json()["items"]["data"]
    return [
        make_item(source, clean_text(r["title"], 200), f"https://news.cnyes.com/news/id/{r['newsId']}",
                  datetime.fromtimestamp(r["publishAt"], tz=timezone.utc), clean_text(r.get("summary")))
        for r in rows
    ]


def fetch_twse_news(source: dict) -> list[dict]:
    """證交所最新公告（開放資料，只有日期沒有時間）。"""
    since = (datetime.now(TW) - timedelta(days=source.get("days", 3))).replace(hour=0, minute=0, second=0, microsecond=0)
    items = []
    for r in http_get(source["url"]).json():
        published = roc_to_datetime(r["Date"])
        if published >= since:
            items.append(make_item(source, clean_text(r["Title"], 200), r["Url"], published))
    items.sort(key=lambda x: x["published"], reverse=True)
    return items[: source.get("limit", 30)]


def fetch_twse_major_news(source: dict) -> list[dict]:
    """上市、上櫃公司每日重大訊息（證交所與櫃買中心開放資料，兩邊只有公司欄位名稱不同）。"""
    items = []
    for raw in http_get(source["url"]).json():
        r = {k.strip(): str(v or "").strip() for k, v in raw.items()}  # 原始欄位名「主旨 」尾端有空白
        r.setdefault("公司代號", r.get("SecuritiesCompanyCode", ""))
        r.setdefault("公司名稱", r.get("CompanyName", ""))
        title = f"{r['公司名稱']}（{r['公司代號']}）{r['主旨']}"
        key = f"{r['公司代號']}|{r['發言日期']}|{r['發言時間']}|{r['主旨']}"  # 每則共用同一個網址，另給辨識碼
        items.append(make_item(source, clean_text(title, 200), source.get("link", MOPS_MAJOR_NEWS_URL),
                               roc_to_datetime(r["發言日期"], r["發言時間"]), clean_text(r.get("說明")), key=key))
    items.sort(key=lambda x: x["published"], reverse=True)
    return items[: source.get("limit", 200)]


def fetch_telegram(source: dict) -> list[dict]:
    """讀 Telegram 公開頻道的網頁預覽（t.me/s/頻道），往回翻 pages 頁。"""
    channel = source["channel"]
    url = f"https://t.me/s/{channel}"
    items: list[dict] = []
    for page in range(source.get("pages", 1)):
        soup = BeautifulSoup(http_get(url).text, "html.parser")
        messages = soup.select("div.tgme_widget_message[data-post]")
        if not messages:
            if page == 0:
                raise ValueError("找不到任何貼文，Telegram 頁面結構可能改了")
            break
        items += [it for it in (parse_telegram_message(source, m) for m in messages) if it]
        oldest = min(int(m["data-post"].rsplit("/", 1)[1]) for m in messages)
        url = f"https://t.me/s/{channel}?before={oldest}"
        time.sleep(1)  # 對方伺服器友善一點
    return items


def parse_telegram_message(source: dict, msg) -> dict | None:
    """把一則 Telegram 貼文轉成消息。_text 是全文，只給過濾與統計用，存檔前會移除。"""
    text_el = msg.select_one(".tgme_widget_message_text")
    text, links = "", []
    if text_el:
        for br in text_el.find_all("br"):
            br.replace_with("\n")
        text = text_el.get_text()
        links = [a["href"] for a in text_el.select("a[href]")]

    preview = msg.select_one("a.tgme_widget_message_link_preview[href]")
    preview_title = ""
    if preview:
        links.append(preview["href"])
        el = preview.select_one(".link_preview_title")
        preview_title = el.get_text(" ", strip=True) if el else ""
    links = list(dict.fromkeys(u for u in links if u.startswith("http") and not u.startswith("https://t.me/")))

    photo_only = False
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if lines and not URL_ONLY.match(lines[0]):
        title, rest = lines[0], lines[1:]
    elif preview_title:
        title, rest = preview_title, [ln for ln in lines if not URL_ONLY.match(ln)]
    elif lines:
        title, rest = lines[0], lines[1:]
    elif msg.select_one(".tgme_widget_message_photo_wrap, .tgme_widget_message_video_player"):
        title, rest, photo_only = "（圖片貼文，點開看）", [], True
    else:
        return None

    time_el = msg.select_one(".tgme_widget_message_date time[datetime]")
    published = datetime.fromisoformat(time_el["datetime"]) if time_el else datetime.now(timezone.utc)
    return make_item(source, clean_text(title, 100), f"https://t.me/{msg['data-post']}", published,
                     clean_text(" ".join(rest), 200), links=links, _text=text, _photo_only=photo_only)
