"""去重、保留期限、股癌業配過濾、引用來源統計。"""
from __future__ import annotations

import hashlib
import re
from collections import Counter
from datetime import datetime, timedelta
from urllib.parse import urlparse

DEFAULT_KEEP = 150
DEFAULT_KEEP_DAYS = 14

# ── 業配與集數通知 ─────────────────────────────────────────
AD_RE = re.compile(r"\A\s*EP\s?\d+|贊助|業配|折扣碼|優惠碼|專屬價|專屬優惠|linktr\.ee/gooaye", re.IGNORECASE)


def is_ad(text: str | None) -> bool:
    return bool(AD_RE.search(text or ""))


# ── 引用來源 ──────────────────────────────────────────────
# 不算來源的網址：短網址、Telegram 自己、導購連結
IGNORED_DOMAINS = {
    "t.co", "bit.ly", "reurl.cc", "lihi.cc", "lihi1.cc", "lihi2.cc", "pse.is", "tinyurl.com",
    "goo.gl", "linktr.ee", "add.one", "t.me", "telegram.me",
}
TWO_LEVEL_SUFFIXES = {"com.tw", "org.tw", "gov.tw", "edu.tw", "net.tw", "co.jp", "co.uk", "com.cn", "com.hk", "co.kr"}
DOMAIN_LABELS = {
    "ft.com": "金融時報 FT",
    "bloomberg.com": "彭博 Bloomberg",
    "reuters.com": "路透 Reuters",
    "wsj.com": "華爾街日報 WSJ",
    "nikkei.com": "日經 Nikkei",
    "cnbc.com": "CNBC",
    "theinformation.com": "The Information",
    "semianalysis.com": "SemiAnalysis",
    "trendforce.com": "TrendForce",
    "trendforce.com.tw": "TrendForce",
    "digitimes.com": "DIGITIMES",
    "digitimes.com.tw": "DIGITIMES",
    "economist.com": "經濟學人",
    "nytimes.com": "紐約時報",
    "barrons.com": "霸榮 Barron's",
    "businessinsider.com": "Business Insider",
    "seekingalpha.com": "Seeking Alpha",
    "stratechery.com": "Stratechery",
    "substack.com": "Substack 電子報",
    "youtube.com": "YouTube",
    "youtu.be": "YouTube",
    "reddit.com": "Reddit",
    "udn.com": "聯合新聞網／經濟日報",
    "ltn.com.tw": "自由時報",
    "cnyes.com": "鉅亨網",
    "ctee.com.tw": "工商時報",
    "cna.com.tw": "中央社",
    "nvidia.com": "NVIDIA 官方",
    "amazon.com": "Amazon／AWS 官方",
    "whitehouse.gov": "白宮",
    "federalreserve.gov": "Fed",
    "sec.gov": "美國 SEC",
}


def _w(word: str) -> str:
    """英文縮寫前後不能緊貼英文字母（中文旁邊可以），避免 soft 裡的 ft 被算進去。"""
    return rf"(?<![A-Za-z]){word}(?![A-Za-z])"


# 文字裡提到、但沒附連結的來源；標籤要跟 DOMAIN_LABELS 一致，一則貼文同一來源只算一次
MENTION_PATTERNS = {
    "彭博 Bloomberg": rf"彭博|{_w('bloomberg')}|{_w('bbg')}",
    "路透 Reuters": rf"路透|{_w('reuters')}",
    "金融時報 FT": rf"金融時報|financial times|{_w('ft')}",
    "華爾街日報 WSJ": rf"華爾街日報|{_w('wsj')}",
    "日經 Nikkei": rf"日經|{_w('nikkei')}",
    "CNBC": _w("cnbc"),
    "The Information": r"(?-i:The Information)",
    "SemiAnalysis": r"semi ?analysis",
    "TrendForce": r"trendforce|集邦",
    "DIGITIMES": r"digitimes",
    "高盛": rf"高盛|{_w('goldman')}",
    "摩根士丹利": r"摩根士丹利|大摩|morgan stanley",
    "摩根大通": rf"摩根大通|小摩|jp ?morgan|{_w('jpm')}",
    "美銀": r"美銀|bofa|bank of america",
    "花旗": rf"花旗|{_w('citi')}",
    "瑞銀 UBS": rf"瑞銀|{_w('ubs')}",
    "野村": rf"野村|{_w('nomura')}",
    "法說會／財報電話會議": r"法說|earnings call|conference call",
}
MENTION_RES = {label: re.compile(p, re.IGNORECASE) for label, p in MENTION_PATTERNS.items()}


def _base_domain(host: str) -> str:
    parts = host.split(".")
    if len(parts) >= 3 and ".".join(parts[-2:]) in TWO_LEVEL_SUFFIXES:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def label_for_url(url: str) -> str | None:
    parsed = urlparse(url)
    host = parsed.netloc.lower().split(":")[0]
    host = re.sub(r"^(www|m)\.", "", host)
    if not host:
        return None
    base = _base_domain(host)
    if host in IGNORED_DOMAINS or base in IGNORED_DOMAINS:
        return None
    if base in ("x.com", "twitter.com"):
        handle = parsed.path.strip("/").split("/")[0]
        return f"X：@{handle}" if handle and handle not in ("i", "search", "home", "hashtag") else "X（推特）"
    for key in sorted(DOMAIN_LABELS, key=len, reverse=True):
        if host == key or host.endswith("." + key):
            return DOMAIN_LABELS[key]
    return base


def extract_citations(text: str | None, links: list[str]) -> list[str]:
    """從貼文的連結與文字找出引用來源，回傳不重複的標籤（依出現順序）。"""
    labels = [label_for_url(u) for u in links]
    labels += [label for label, rx in MENTION_RES.items() if rx.search(text or "")]
    return list(dict.fromkeys(x for x in labels if x))


def tally_citations(items: list[dict], source_id: str) -> dict:
    """統計某來源所有貼文的引用來源；X 帳號另外列出。"""
    posts = [it for it in items if it["source_id"] == source_id]
    labels, handles = Counter(), Counter()
    for it in posts:
        seen = set()
        for label in it.get("cited", []):
            if label.startswith("X：@"):
                handles[label[3:]] += 1
                label = "X（推特）"
            if label not in seen:
                seen.add(label)
                labels[label] += 1
    return {
        "posts": len(posts),
        "since": min((it["published"] for it in posts), default=None),
        "labels": labels.most_common(15),
        "x_accounts": handles.most_common(10),
    }


# ── 去重與保留 ─────────────────────────────────────────────
def item_id(item: dict) -> str:
    """同一來源用網址辨識同一則（標題被修改也不會重複）；網址共用的來源由抓取器給 key。"""
    key = item.get("key") or item.get("url") or item["title"]
    return hashlib.sha1(f"{item['source_id']}|{key}".encode("utf-8")).hexdigest()[:16]


def normalize_title(title: str) -> str:
    return re.sub(r"[\W_]+", "", title.lower())


def repeats_title(title: str, summary: str) -> bool:
    """摘要只是把標題再寫一次（例如 Fed 新聞稿）就不用顯示。"""
    t = normalize_title(title)
    return bool(t) and normalize_title(summary).startswith(t[:30])


def dedupe_titles(items: list[dict], low_priority: set[str]) -> list[dict]:
    """不同來源的同一則新聞只留一則，優先留非低優先來源（例如 Google 新聞轉述）。太短的標題不比對。"""
    owner: dict[str, str] = {}
    keep_ids = set()
    for it in sorted(items, key=lambda x: x["source_id"] in low_priority):
        key = normalize_title(it["title"])
        if len(key) >= 10:
            if owner.setdefault(key, it["source_id"]) != it["source_id"]:
                continue
        keep_ids.add(it["id"])
    return [it for it in items if it["id"] in keep_ids]


def merge_items(old: list[dict], new: list[dict], sources: list[dict], now: datetime,
                low_priority: set[str] = frozenset()) -> list[dict]:
    """合併舊資料與新抓到的資料：同一則保留第一次看到的時間，再套用各來源的保留天數與數量上限。"""
    now_iso = now.isoformat(timespec="seconds")
    by_id = {it["id"]: it for it in old}
    for it in new:
        it = {**it, "id": item_id(it)}
        prev = by_id.get(it["id"])
        it["first_seen"] = prev.get("first_seen", now_iso) if prev else now_iso
        by_id[it["id"]] = it

    conf = {s["id"]: s for s in sources}
    per_source: Counter = Counter()
    kept = []
    for it in sorted(by_id.values(), key=lambda x: datetime.fromisoformat(x["published"]), reverse=True):
        src = conf.get(it["source_id"])
        if src is None:  # 來源已從清單移除
            continue
        if datetime.fromisoformat(it["published"]) < now - timedelta(days=src.get("keep_days", DEFAULT_KEEP_DAYS)):
            continue
        if per_source[src["id"]] >= src.get("keep", DEFAULT_KEEP):
            continue
        per_source[src["id"]] += 1
        kept.append(it)
    return dedupe_titles(kept, set(low_priority))
