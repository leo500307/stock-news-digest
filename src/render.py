"""把整理好的消息套進 templates/index.html.j2，產生靜態網頁。"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

TW = timezone(timedelta(hours=8))
WEEKDAYS = "一二三四五六日"
TEMPLATE_DIR = Path(__file__).resolve().parent.parent / "templates"


def to_tw(iso: str) -> datetime:
    return datetime.fromisoformat(iso).astimezone(TW)


def fmt_day(dt: datetime) -> str:
    return f"{dt.month}/{dt.day}（{WEEKDAYS[dt.weekday()]}）"


def fmt_full(dt: datetime) -> str:
    return f"{dt.year}/{dt.month:02d}/{dt.day:02d}（{WEEKDAYS[dt.weekday()]}）{dt:%H:%M}"


def build_tabs(items: list[dict], config: dict, new_since: datetime | None) -> list[dict]:
    """依分頁、日期分組；每個分頁附上它有哪些來源（給篩選按鈕用）。"""
    tabs = []
    for cat in config["categories"]:
        cat_items = sorted((it for it in items if it["category"] == cat["id"]),
                           key=lambda x: datetime.fromisoformat(x["published"]), reverse=True)
        groups: dict = {}
        for it in cat_items:
            dt = to_tw(it["published"])
            group = groups.setdefault(dt.date(), {"label": fmt_day(dt), "items": []})
            first_seen = it.get("first_seen")
            group["items"].append({
                **it,
                "time": f"{dt:%H:%M}",
                "is_new": bool(new_since and first_seen and datetime.fromisoformat(first_seen) >= new_since),
            })
        present = {it["source"] for it in cat_items}
        sources = [s["name"] for s in config["sources"] if s["category"] == cat["id"] and s["name"] in present]
        tabs.append({"id": cat["id"], "name": cat["name"], "count": len(cat_items),
                     "groups": list(groups.values()), "sources": sources})
    return tabs


def render(items: list[dict], config: dict, status_rows: list[dict], citations: list[dict],
           updated_at: datetime, new_since: datetime | None, out_path: Path) -> None:
    env = Environment(loader=FileSystemLoader(TEMPLATE_DIR), autoescape=select_autoescape(["html", "j2"]))
    for c in citations:
        c["since_label"] = fmt_day(to_tw(c["since"])) if c["since"] else "—"
        c["max"] = max((n for _, n in c["labels"]), default=1)
    html = env.get_template("index.html.j2").render(
        tabs=build_tabs(items, config, new_since),
        citations=citations,
        profiles=config.get("profiles", []),
        status=status_rows,
        ok_count=sum(1 for s in status_rows if s["ok"]),
        updated=fmt_full(updated_at.astimezone(TW)),
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(html, encoding="utf-8")
