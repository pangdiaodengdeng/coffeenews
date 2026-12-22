#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
咖啡情报日报 · 每日数据更新脚本（Python 3.9+，仅标准库，无需 API Key）

用法：
    python3 update.py              # 抓取公开数据并写回 data.json
    python3 update.py --dry-run    # 只打印抓取结果，不写文件
    python3 update.py --no-network # 只重新整理本地 data.json 的时间戳

抓取的数据源（全部公开、免注册）：
    · 期货    Stooq 日线 CSV（kc.f / rc.f）→ 失败则试 Yahoo Finance Chart API（KC=F / RC=F）
    · 新闻    Google News RSS（coffee industry / coffee prices / coffee research）
    · 论文    Crossref Works API（近 90 天 journal-article，标题含 coffee）
    · 热度    Wikimedia Pageviews API（近 7 日英文维基词条浏览量，作为搜索热度代理）

原则：单个数据源失败不影响其他数据 —— 保留上一期 data.json 的内容并在 stderr 打印 WARN。
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import re
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA_PATH = ROOT / "data.json"
ARCHIVE_DIR = ROOT / "archive"
CST = timezone(timedelta(hours=8))
UA = "Mozilla/5.0 (compatible; CoffeeDailyBrief/1.0; personal dashboard)"
TIMEOUT = 25


# --------------------------------------------------------------------------- #
# HTTP helpers
# --------------------------------------------------------------------------- #
def http_get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        return resp.read()


def http_json(url: str):
    return json.loads(http_get(url).decode("utf-8", "replace"))


def warn(msg: str) -> None:
    print("[WARN] " + msg, file=sys.stderr)


# --------------------------------------------------------------------------- #
# 1) 咖啡期货：Stooq -> Yahoo Finance 兜底
# --------------------------------------------------------------------------- #
def _stooq_quote(symbol: str):
    """Stooq 日线 CSV：Date,Open,High,Low,Close,Volume"""
    url = "https://stooq.com/q/d/l/?s=%s&i=d" % urllib.parse.quote(symbol)
    text = http_get(url).decode("utf-8", "replace")
    rows = list(csv.DictReader(io.StringIO(text)))
    if len(rows) < 2 or "Close" not in rows[-1]:
        raise ValueError("stooq 返回为空: " + symbol)
    last, prev = rows[-1], rows[-2]
    close = float(last["Close"])
    prev_close = float(prev["Close"])
    if prev_close == 0:
        raise ValueError("stooq prev_close=0")
    try:
        lastdate = datetime.strptime(last.get("Date", ""), "%Y-%m-%d")

        def _pct(days: int):
            target = (lastdate - timedelta(days=days)).strftime("%Y-%m-%d")
            cand = [r for r in rows if r.get("Date") and r["Date"] <= target and r.get("Close")]
            if not cand:
                return None
            c0 = float(cand[-1]["Close"])
            return (close - c0) / c0 * 100.0 if c0 else None

        tail = rows[-252:]
        lows = [float(r["Close"]) for r in tail if r.get("Close")]
        out = {
            "price": close,
            "change_abs": close - prev_close,
            "change_pct": (close - prev_close) / prev_close * 100.0,
            "date": last.get("Date", ""),
            "month_pct": _pct(30),
            "year_pct": _pct(365),
            "low52": min(lows) if lows else None,
            "high52": max(lows) if lows else None,
        }
        return out
    except Exception:  # noqa: BLE001
        return {
            "price": close,
            "change_abs": close - prev_close,
            "change_pct": (close - prev_close) / prev_close * 100.0,
            "date": last.get("Date", ""),
        }


def _yahoo_quote(symbol: str):
    url = (
        "https://query1.finance.yahoo.com/v8/finance/chart/"
        + urllib.parse.quote(symbol)
        + "?range=1mo&interval=1d"
    )
    j = http_json(url)
    result = j["chart"]["result"][0]
    meta = result["meta"]
    price = meta.get("regularMarketPrice")
    prev = meta.get("chartPreviousClose") or meta.get("previousClose")
    if price is None or prev is None:
        raise ValueError("yahoo 无价格: " + symbol)
    price, prev = float(price), float(prev)
    return {
        "price": price,
        "change_abs": price - prev,
        "change_pct": (price - prev) / prev * 100.0 if prev else 0.0,
        "date": datetime.now(CST).strftime("%Y-%m-%d"),
    }


def fetch_quote(stooq_symbols, yahoo_symbols):
    for sym in stooq_symbols:
        try:
            return _stooq_quote(sym) | {"via": "stooq:" + sym}
        except Exception as e:  # noqa: BLE001
            warn("stooq %s 失败: %s" % (sym, e))
    for sym in yahoo_symbols:
        try:
            return _yahoo_quote(sym) | {"via": "yahoo:" + sym}
        except Exception as e:  # noqa: BLE001
            warn("yahoo %s 失败: %s" % (sym, e))
    return None


def update_futures(data: dict) -> bool:
    targets = [
        ("arabica", ["kc.f"], ["KC=F"]),
        ("robusta", ["rc.f"], ["RC=F"]),
    ]
    changed = False
    for qid, stooq_syms, yahoo_syms in targets:
        q = next((x for x in data["futures"]["quotes"] if x.get("id") == qid), None)
        if q is None:
            continue
        got = fetch_quote(stooq_syms, yahoo_syms)
        if not got:
            warn("期货 %s 全部数据源失败，保留上一期数值" % qid)
            continue
        if qid == "arabica":
            q["price"] = round(got["price"], 2)
        else:
            q["price"] = round(got["price"], 0)
        q["change_abs"] = ("+" if got["change_abs"] >= 0 else "") + "%.2f" % got["change_abs"]
        q["change"] = "%+.2f%%" % got["change_pct"]
        q["dir"] = "up" if got["change_pct"] >= 0 else "down"
        q["prev_close"] = round(got["price"] - got["change_abs"], 2)
        if got.get("month_pct") is not None:
            q["month"] = "%+.1f%%" % got["month_pct"]
        if got.get("year_pct") is not None:
            q["year"] = "%+.1f%%" % got["year_pct"]
        if got.get("low52") and got.get("high52"):
            q["range52"] = [round(got["low52"], 2), round(got["high52"], 2)]
        q["note"] = ("前收 %.2f · 历史最高 440.85（2025-02）" % q["prev_close"]) if qid == "arabica" else ("前收 %.0f" % q["prev_close"])
        changed = True
        print("  [futures] %s = %s (%s, %s)" % (qid, q["price"], q["change"], got["via"]))
    if changed:
        data["futures"]["as_of"] = datetime.now(CST).strftime("%Y-%m-%d")
    return changed


# --------------------------------------------------------------------------- #
# 2) 新闻：Google News RSS
# --------------------------------------------------------------------------- #
def _parse_rfc822(s: str) -> str:
    """'Mon, 15 Dec 2026 06:20:00 GMT' -> '2026-12-15'"""
    try:
        dt = datetime.strptime(s, "%a, %d %b %Y %H:%M:%S %Z")
        return dt.strftime("%Y-%m-%d")
    except Exception:  # noqa: BLE001
        m = re.search(r"(\d{1,2}) (\w{3}) (\d{4})", s or "")
        if m:
            try:
                return datetime.strptime(" ".join(m.groups()), "%d %b %Y").strftime("%Y-%m-%d")
            except Exception:  # noqa: BLE001
                pass
    return datetime.now(CST).strftime("%Y-%m-%d")


def _guess_category(text: str) -> str:
    t = (text or "").lower()
    if any(k in t for k in ("price", "prices", "futures", "tariff", "harvest", "production", "export", "import", "inventory", "stocks", "production")):
        return "市场"
    if any(k in t for k in ("study", "research", "scientists", "science", "health", "caffeine", "genetic", "study finds")):
        return "研究"
    if any(k in t for k in ("starbucks", "nestle", "company", "startup", "funding", "acquisition", "acquires", "raises")):
        return "企业"
    return "行业"


def fetch_google_news(queries, limit_per_query=8):
    items = []
    seen = set()
    for q in queries:
        url = (
            "https://news.google.com/rss/search?q="
            + urllib.parse.quote_plus(q)
            + "&hl=en-US&gl=US&ceid=US:en"
        )
        try:
            root = ET.fromstring(http_get(url))
        except Exception as e:  # noqa: BLE001
            warn("Google News RSS 失败 (%s): %s" % (q, e))
            continue
        for it in root.findall(".//item")[:limit_per_query]:
            title = (it.findtext("title") or "").strip()
            link = (it.findtext("link") or "").strip()
            if not title or link in seen:
                continue
            seen.add(link)
            source_node = it.find("source")
            source = source_node.text if source_node is not None and source_node.text else "Google News"
            # Google News 标题一般为 "Headline - Source"
            if " - " in title:
                title = title.rsplit(" - ", 1)[0]
            date = _parse_rfc822(it.findtext("pubDate") or "")
            items.append(
                {
                    "date": date,
                    "source": source.strip(),
                    "category": _guess_category(title),
                    "title": title,
                    "summary": "",
                    "link": link,
                }
            )
    # 按日期倒序
    items.sort(key=lambda x: x["date"], reverse=True)
    return items[:24]


def update_news(data: dict) -> bool:
    items = fetch_google_news(
        ["coffee industry when:7d", "coffee prices when:7d", "coffee research when:14d"]
    )
    if not items:
        warn("新闻抓取为空，保留上一期新闻")
        return False
    data["news"] = items
    print("  [news] %d 条" % len(items))
    return True


# --------------------------------------------------------------------------- #
# 3) 论文：Crossref
# --------------------------------------------------------------------------- #
def _strip_jats(s: str) -> str:
    return re.sub(r"<[^>]+>", " ", s or "").replace("\n", " ").strip()


def fetch_crossref(days=90, rows=20):
    cutoff = (datetime.now(CST) - timedelta(days=days)).strftime("%Y-%m-%d")
    url = (
        "https://api.crossref.org/works?query.bibliographic=coffee"
        "&filter=from-pub-date:%s,type:journal-article"
        "&sort=published&order=desc&rows=%d" % (cutoff, rows)
    )
    j = http_json(url)
    out = []
    for it in j.get("message", {}).get("items", []):
        title = (it.get("title") or [""])[0].strip()
        if "coffee" not in title.lower():
            continue
        parts = it.get("issued", {}).get("date-parts", [[None]])[0]
        date = "-".join(str(p).zfill(2) for p in parts if p) if parts and parts[0] else ""
        journal = (it.get("container-title") or [""])[0]
        out.append(
            {
                "field": "科研 · 论文",
                "date": date,
                "journal": journal,
                "title": title,
                "title_en": title,
                "summary": _strip_jats(it.get("abstract", ""))[:260],
                "link": "https://doi.org/" + it.get("DOI", ""),
            }
        )
    return out[:12]


def update_papers(data: dict) -> bool:
    try:
        papers = fetch_crossref()
    except Exception as e:  # noqa: BLE001
        warn("Crossref 失败: %s" % e)
        return False
    if not papers:
        warn("论文抓取为空，保留上一期论文")
        return False
    # 保留编辑整理的中文摘要太少时，简单标注来源
    data["papers"] = papers
    print("  [papers] %d 篇" % len(papers))
    return True


# --------------------------------------------------------------------------- #
# 4) 搜索热度：Wikimedia Pageviews（搜索热度的公开代理指标）
# --------------------------------------------------------------------------- #
WIKI_ARTICLES = {
    "Geisha": "Geisha_coffee",
    "Yirgacheffe": "Coffee_production_in_Ethiopia",
    "Blue Mountain": "Jamaican_Blue_Mountain_Coffee",
    "Kopi Luwak": "Kopi_luwak",
    "Caturra": "Caturra",
    "Typica": "Typica",
    "Kona": "Kona_coffee",
}


def fetch_wiki_views(article: str, days: int = 7):
    end = datetime.now(CST).date() - timedelta(days=1)
    start = end - timedelta(days=days - 1)
    url = (
        "https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article/"
        "en.wikipedia/all-access/user/%s/daily/%s/%s"
        % (urllib.parse.quote(article), start.strftime("%Y%m%d"), end.strftime("%Y%m%d"))
    )
    j = http_json(url)
    views = [int(x["views"]) for x in j.get("items", [])]
    return views


def update_search_heat(data: dict) -> bool:
    """用近 7 日维基百科浏览量重算 score（最高=100）和周环比。

    只更新能抓到的词条；抓不到就保留原值。"""
    got = {}
    for item in data["search_heat"]["items"]:
        article = WIKI_ARTICLES.get(item.get("en", ""))
        if not article:
            continue
        try:
            views = fetch_wiki_views(article)
            if sum(views) > 0:
                got[item["rank"]] = views
        except Exception as e:  # noqa: BLE001
            warn("pageviews %s 失败: %s" % (article, e))
    if not got:
        warn("Wikimedia Pageviews 全部失败，保留上一期搜索热度")
        return False
    top = max(sum(v) for v in got.values())
    for item in data["search_heat"]["items"]:
        v = got.get(item["rank"])
        if not v:
            continue
        total = sum(v)
        item["score"] = int(round(total / top * 100))
        if len(v) >= 7 and (v[0] or 1) > 0:
            item["wow"] = int(round((v[-1] - v[0]) / v[0] * 100))
        item["trend"] = v
    data["search_heat"]["as_of"] = datetime.now(CST).strftime("%Y-%m-%d")
    print("  [search_heat] 更新 %d 个词条" % len(got))
    return True


# --------------------------------------------------------------------------- #
# main
# --------------------------------------------------------------------------- #
def refresh_overview(data: dict) -> None:
    """用最新抓到的数据重算首页四张速览卡片（否则卡片会一直停在首期数字）。"""
    ov = data.get("overview") or []
    qs = {x.get("id"): x for x in (data.get("futures") or {}).get("quotes", [])}
    a, r = qs.get("arabica"), qs.get("robusta")
    day = str(data.get("snapshot_date") or "")[5:]
    if len(ov) > 0 and a:
        ov[0]["value"] = "%.2f" % float(a.get("price") or 0)
        ov[0]["delta"] = a.get("change") or ""
        ov[0]["dir"] = a.get("dir") or "flat"
        ov[0]["note"] = "%s · 前收 %s" % (day, a.get("prev_close", "—"))
    if len(ov) > 1 and r:
        ov[1]["value"] = "{:,.0f}".format(float(r.get("price") or 0))
        ov[1]["delta"] = r.get("change") or ""
        ov[1]["dir"] = r.get("dir") or "flat"
        ov[1]["note"] = "%s · 前收 %s" % (day, r.get("prev_close", "—"))
    items = (data.get("search_heat") or {}).get("items") or []
    if len(ov) > 2 and items:
        top = items[0]
        ov[2]["value"] = top.get("name", "")
        ov[2]["unit"] = "%s · 指数 %s" % (top.get("en", ""), top.get("score", ""))
        w = top.get("wow", 0) or 0
        ov[2]["delta"] = "%+d%%" % w
        ov[2]["dir"] = "up" if w > 0 else ("down" if w < 0 else "flat")
        ov[2]["note"] = "周环比"
    if len(ov) > 3:
        ov[3]["value"] = "%d 个" % len(data.get("varieties") or [])
        ov[3]["unit"] = "品种动态 · %d 篇论文 · %d 条新闻" % (
            len(data.get("papers") or []), len(data.get("news") or []))
    if a and r:
        data["lead"] = "%s 自动更新：阿拉比卡 %s 美分/磅（%s）· 罗布斯塔 %s 美元/吨（%s）；搜索热度第一 %s；%d 篇论文 · %d 条新闻。" % (
            data.get("snapshot_date", ""), ov[0].get("value", ""), a.get("change", ""),
            ov[1].get("value", ""), r.get("change", ""),
            (items[0].get("name") if items else "-"), len(data.get("papers") or []), len(data.get("news") or []))


EDITION_START = date(2026, 12, 15)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--no-network", action="store_true")
    args = ap.parse_args()

    data = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    now = datetime.now(CST)
    print("咖啡情报日报 · 更新开始 %s" % now.strftime("%Y-%m-%d %H:%M:%S %z"))

    results = {}
    if not args.no_network:
        for name, fn in (("futures", update_futures), ("news", update_news),
                         ("papers", update_papers), ("search_heat", update_search_heat)):
            try:
                results[name] = bool(fn(data))
            except Exception as e:  # noqa: BLE001
                results[name] = False
                warn("%s 异常: %s" % (name, e))

    ok_count = sum(1 for v in results.values() if v)
    if not args.no_network and ok_count == 0:
        warn("所有数据源都失败：本次不改 snapshot_date / generated_at，保持原样，等下一次重试。")
        warn("（先确认 runner 能出网；也可以 Actions → Run workflow 再试一次）")
        return 1

    # 只有真的抓到新数据，才推进日期 / 期号
    data["snapshot_date"] = now.strftime("%Y-%m-%d")
    try:
        data["edition"] = "第 %d 期" % ((now.date() - EDITION_START).days + 1)
    except Exception:  # noqa: BLE001
        pass
    try:
        refresh_overview(data)
    except Exception as e:  # noqa: BLE001
        warn("refresh_overview 异常: %s" % e)
    data["generated_at"] = now.isoformat(timespec="seconds")
    data["next_update"] = (now + timedelta(days=1)).replace(hour=8, minute=0, second=0, microsecond=0).isoformat(timespec="seconds")
    data["last_run"] = {
        "at": now.isoformat(timespec="seconds"),
        "futures": bool(results.get("futures")),
        "news": bool(results.get("news")),
        "papers": bool(results.get("papers")),
        "search_heat": bool(results.get("search_heat")),
    }
    print("本轮结果: " + ", ".join("%s=%s" % (k, "ok" if v else "FAIL") for k, v in results.items()))

    text = json.dumps(data, ensure_ascii=False, indent=2)
    if args.dry_run:
        print("--- DRY RUN ---")
        print(text[:2000])
        return 0

    DATA_PATH.write_text(text + "\n", encoding="utf-8")
    ARCHIVE_DIR.mkdir(exist_ok=True)
    (ARCHIVE_DIR / (now.strftime("%Y-%m-%d") + ".json")).write_text(text + "\n", encoding="utf-8")
    print("已写入 %s（%d bytes）" % (DATA_PATH, len(text.encode("utf-8"))))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
