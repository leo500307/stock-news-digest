"""大盤快照：加權指數、成交金額、三大法人買賣超、融資餘額（證交所公開資料）。"""
from __future__ import annotations

import sys

from fetchers import http_get, roc_to_datetime

INDEX_URL = "https://openapi.twse.com.tw/v1/exchangeReport/FMTQIK"
INSTITUTIONS_URL = "https://www.twse.com.tw/rwd/zh/fund/BFI82U?response=json"
MARGIN_URL = "https://www.twse.com.tw/rwd/zh/marginTrading/MI_MARGN?response=json&selectType=MS"
YI = 100_000_000  # 1 億


def _num(text: str) -> float:
    return float(str(text).replace(",", ""))


def _iso(yyyymmdd: str) -> str:
    return f"{yyyymmdd[:4]}-{yyyymmdd[4:6]}-{yyyymmdd[6:]}"


def parse_index(rows: list[dict]) -> dict:
    row = rows[-1]
    close, change = _num(row["TAIEX"]), _num(row["Change"])
    return {"date": roc_to_datetime(row["Date"]).date().isoformat(), "close": close, "change": change,
            "pct": round(change / (close - change) * 100, 2), "turnover": round(_num(row["TradeValue"]) / YI)}


def parse_institutions(data: dict) -> dict:
    net = {row[0]: _num(row[3]) for row in data["data"]}
    def total(prefix: str) -> float:
        return round(sum(v for k, v in net.items() if k.startswith(prefix)) / YI, 1)
    return {"date": _iso(data["date"]), "foreign": total("外資"), "trust": total("投信"),
            "dealer": total("自營商"), "total": total("合計")}


def parse_margin(data: dict) -> dict:
    row = next(r for t in data["tables"] for r in t.get("data", []) if r[0].startswith("融資金額"))
    before, today = _num(row[4]), _num(row[5])  # 單位是仟元
    return {"date": _iso(data["date"]), "balance": round(today * 1000 / YI), "change": round((today - before) * 1000 / YI, 1)}


def fetch_market(previous: dict | None = None) -> dict:
    """三項各自獨立：某一項抓不到就沿用上次的數字（每項都帶自己的日期，不會混淆）。"""
    result = dict(previous or {})
    for key, url, parse in (("index", INDEX_URL, parse_index), ("institutions", INSTITUTIONS_URL, parse_institutions),
                            ("margin", MARGIN_URL, parse_margin)):
        try:
            result[key] = parse(http_get(url).json())
        except Exception as exc:  # noqa: BLE001 - 大盤數字抓不到不影響新聞
            print(f"  FAIL 大盤數據 {key}：{type(exc).__name__}: {exc}"[:200], file=sys.stderr)
    return result
