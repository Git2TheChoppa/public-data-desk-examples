"""Prediction market cross-venue odds & arb analytics for prediction-odds-arb-intel.

All upstream sources are public and unauthenticated:
- Polymarket Gamma API: https://gamma-api.polymarket.com/markets?active=true&closed=false&order=volume24hr
- Kalshi public API:    https://api.elections.kalshi.com/trade-api/v2/events?status=open&with_nested_markets=true
  (Kalshi's /markets listing is dominated by multivariate combo markets and omits some large series such as the
   2028 presidential nomination markets, so open events with nested markets are used instead.)
"""

from __future__ import annotations

import asyncio
import json
import math
import re
import time
import unicodedata
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

import httpx

DATA_TTL = 60.0
UA = {"User-Agent": "prediction-odds-arb-intel/1.0 (+x402)", "Accept": "application/json"}

PM_MARKETS = "https://gamma-api.polymarket.com/markets"
KALSHI_EVENTS = "https://api.elections.kalshi.com/trade-api/v2/events"

PM_PAGES = 12          # 12 x 100 = top 1200 active Polymarket markets by 24h volume
K_MIN_VOL24 = 50.0     # Kalshi market kept if 24h volume >= 50 contracts ...
K_MIN_OI = 2000.0      # ... or open interest >= 2000 contracts
PM_MATCH_TOP = 900     # Polymarket candidates considered for cross-venue matching
K_MATCH_TOP = 3500     # Kalshi candidates considered for cross-venue matching

_cache: dict[str, tuple[float, Any]] = {}
_locks: dict[str, asyncio.Lock] = {}


async def cached(key: str, loader: Callable[[], Awaitable[Any]], ttl: float) -> tuple[Any, bool]:
    now = time.monotonic()
    hit = _cache.get(key)
    if hit and now - hit[0] < ttl:
        return hit[1], True
    lock = _locks.setdefault(key, asyncio.Lock())
    async with lock:
        hit = _cache.get(key)
        if hit and time.monotonic() - hit[0] < ttl:
            return hit[1], True
        val = await loader()
        _cache[key] = (time.monotonic(), val)
        return val, False


def _f(x: Any) -> float | None:
    try:
        if x is None or x == "" or isinstance(x, bool):
            return None
        v = float(x)
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def _rnd(x: float | None, n: int = 4) -> float | None:
    return None if x is None else round(x, n)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _usd(x: float | None) -> str:
    if x is None:
        return "n/a"
    a = abs(x)
    if a >= 1e9:
        return f"${x / 1e9:.2f}B"
    if a >= 1e6:
        return f"${x / 1e6:.2f}M"
    if a >= 1e3:
        return f"${x / 1e3:.1f}k"
    return f"${x:.0f}"


def _pct(p: float | None) -> str:
    return "n/a" if p is None else f"{p * 100:.1f}%"


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=httpx.Timeout(25.0, connect=8.0), headers=UA, follow_redirects=True)


async def _get(c: httpx.AsyncClient, url: str, params: dict[str, Any] | None = None, retries: int = 3) -> httpx.Response:
    last: Exception | None = None
    for i in range(retries + 1):
        try:
            r = await c.get(url, params=params)
            if r.status_code == 429 or r.status_code >= 500:
                last = RuntimeError(f"HTTP {r.status_code} from {url}")
                await asyncio.sleep(min(6.0, 0.8 * (2 ** i)))
                continue
            r.raise_for_status()
            return r
        except (httpx.TransportError, httpx.HTTPStatusError) as exc:
            last = exc
            if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code < 500:
                break
            await asyncio.sleep(min(6.0, 0.8 * (2 ** i)))
    raise RuntimeError(str(last) if last else f"request failed: {url}")


# ------------------------------------------------------------------ categories

_CAT_RULES: list[tuple[str, str]] = [
    ("crypto", r"\b(bitcoin|btc|ethereum|eth|solana|xrp|crypto|token|airdrop|dogecoin|stablecoin|hyperliquid|fdv)\b"),
    ("weather", r"\b(temperature|rain|snow|weather|hurricane|tornado)\b"),
    ("macro", r"\b(fed|fomc|interest rates?|cpi|inflation|gdp|jobs report|unemployment|payrolls|recession|treasury|gas prices?|rate cut|rate hike|ecb|tariffs?|nasdaq|s&p)\b"),
    ("elections", r"\b(election|nominee|nomination|presidential|primary|senate|governor|mayor|parliament|midterms?|prime minister)\b"),
    ("geopolitics", r"\b(ceasefire|invade|invasion|ukraine|russia|israel|iran|gaza|china|taiwan|venezuela|cuba|nato|military|hormuz|maduro|putin|regime)\b"),
    ("politics", r"\b(trump|president|congress|supreme court|scotus|cabinet|impeach|shutdown|speaker|executive order|pardon|white house)\b"),
    ("tech_ai", r"\b(ai|openai|anthropic|gpt|gemini|claude|agi|grok|llm|nvidia|tesla|spacex|apple|google)\b"),
    ("entertainment", r"\b(movie|film|oscars?|grammys?|album|netflix|rotten tomatoes|box office|gta|james bond|song|billboard|tweets?)\b"),
    ("sports", r"\b(vs\.?|nba|nfl|nhl|mlb|ufc|premier league|champions league|super bowl|world cup|playoffs?|wins by|o/u|spread|ncaa|boxing|dota|cs2|valorant)\b"),
]
_CAT_RE = [(c, re.compile(p, re.I)) for c, p in _CAT_RULES]

_KALSHI_CAT = {
    "Sports": "sports", "Politics": "politics", "Elections": "elections", "Economics": "macro", "Financials": "macro",
    "Crypto": "crypto", "Science and Technology": "tech_ai", "AI": "tech_ai", "Companies": "tech_ai",
    "Entertainment": "entertainment", "Climate and Weather": "weather", "Commodities": "macro", "World": "geopolitics",
    "Mentions": "entertainment", "Social": "entertainment",
}


def infer_category(text: str, sports_hint: bool = False) -> str:
    if sports_hint:
        return "sports"
    for cat, rx in _CAT_RE:
        if rx.search(text):
            return cat
    return "other"


# ------------------------------------------------------------------ text normalisation

_STOP = set("""
a an the of to in on at by for from with will be is are was were been and or who what which whom whose does do did
if then than that this it its as there their any
""".split())

_SYN = {
    "democrat": "dem", "democrats": "dem", "democratic": "dem",
    "republican": "gop", "republicans": "gop",
    "fomc": "fed", "reserve": "", "federal": "fed",
    "btc": "bitcoin", "eth": "ethereum",
    "presidency": "president", "presidential": "president",
    "nomination": "nominee", "nominated": "nominee",
    "hike": "increase", "hikes": "increase", "raise": "increase", "raises": "increase",
    "cut": "decrease", "cuts": "decrease", "lower": "decrease",
    "maintains": "nochange", "maintain": "nochange", "unchanged": "nochange",
    "states": "", "united": "us", "usa": "us", "u.s": "us",
}

# US team nickname -> city name used by Kalshi.
_TEAM_ALIAS = {
    "hawks": "atlanta", "celtics": "boston", "nets": "brooklyn", "hornets": "charlotte", "bulls": "chicago",
    "cavaliers": "cleveland", "cavs": "cleveland", "mavericks": "dallas", "mavs": "dallas", "nuggets": "denver",
    "pistons": "detroit", "warriors": "golden state", "rockets": "houston", "pacers": "indiana",
    "clippers": "los angeles c", "lakers": "los angeles l", "grizzlies": "memphis", "heat": "miami",
    "bucks": "milwaukee", "timberwolves": "minnesota", "pelicans": "new orleans", "knicks": "new york",
    "thunder": "oklahoma city", "magic": "orlando", "76ers": "philadelphia", "sixers": "philadelphia",
    "suns": "phoenix", "trail blazers": "portland", "blazers": "portland", "spurs": "san antonio",
    "raptors": "toronto", "jazz": "utah", "wizards": "washington",
    "cardinals": "arizona", "falcons": "atlanta", "ravens": "baltimore", "bills": "buffalo", "panthers": "carolina",
    "bengals": "cincinnati", "browns": "cleveland", "cowboys": "dallas", "broncos": "denver", "lions": "detroit",
    "packers": "green bay", "texans": "houston", "colts": "indianapolis", "jaguars": "jacksonville",
    "chiefs": "kansas city", "raiders": "las vegas", "chargers": "los angeles c", "rams": "los angeles r",
    "dolphins": "miami", "vikings": "minnesota", "patriots": "new england", "saints": "new orleans",
    "giants": "new york g", "eagles": "philadelphia", "steelers": "pittsburgh",
    "49ers": "san francisco", "seahawks": "seattle", "buccaneers": "tampa bay", "titans": "tennessee",
    "commanders": "washington",
    "bruins": "boston", "sabres": "buffalo", "flames": "calgary", "hurricanes": "carolina", "blackhawks": "chicago",
    "avalanche": "colorado", "blue jackets": "columbus", "red wings": "detroit",
    "oilers": "edmonton", "canadiens": "montreal", "predators": "nashville", "devils": "new jersey",
    "islanders": "new york i", "senators": "ottawa", "flyers": "philadelphia",
    "penguins": "pittsburgh", "sharks": "san jose", "kraken": "seattle", "blues": "st. louis",
    "lightning": "tampa bay", "maple leafs": "toronto", "leafs": "toronto", "canucks": "vancouver",
    "golden knights": "vegas", "capitals": "washington", "ducks": "anaheim",
    "yankees": "new york y", "dodgers": "los angeles d", "red sox": "boston", "cubs": "chicago c",
    "white sox": "chicago w", "astros": "houston", "braves": "atlanta", "mets": "new york m",
}
_ALIAS_RE = [(re.compile(r"(?<![a-z0-9])" + re.escape(k) + r"(?![a-z0-9])"), v)
             for k, v in sorted(_TEAM_ALIAS.items(), key=lambda kv: -len(kv[0]))]


def _strip_accents(s: str) -> str:
    return "".join(ch for ch in unicodedata.normalize("NFKD", s) if not unicodedata.combining(ch))


def norm_text(text: str, sports: bool = False) -> str:
    t = _strip_accents((text or "").lower()).replace("**", " ").replace("\u2019", "'").replace("'", "")
    if sports:
        for rx, v in _ALIAS_RE:
            t = rx.sub(v, t)
    return t


_NUM_RE = re.compile(r"\d+(?:\.\d+)?")


def numbers(text: str) -> set[float]:
    out: set[float] = set()
    for m in _NUM_RE.findall(text.replace(",", "")):
        try:
            out.add(round(float(m), 3))
        except ValueError:
            pass
    return out


def tokenize(text: str) -> set[str]:
    t = re.sub(r"(\d),(\d)", r"\1\2", text)
    t = re.sub(r"(\d)\s*(bps|bp)\b", r"\1 bp", t)
    t = t.replace(">", " gt ").replace("more than ", " gt ").replace("+", " ")
    t = re.sub(r"[^a-z0-9.%]+", " ", t)
    toks: set[str] = set()
    for w in t.split():
        w = w.strip(".")
        if not w:
            continue
        w = _SYN.get(w, w)
        if not w or w in _STOP:
            continue
        if len(w) > 4 and w.endswith("s") and not w.endswith("ss") and not w[0].isdigit():
            w = w[:-1]
        toks.add(w)
    return toks


# ------------------------------------------------------------------ normalized market records

def _jl(x: Any) -> list[Any]:
    if isinstance(x, list):
        return x
    if isinstance(x, str):
        try:
            v = json.loads(x)
            return v if isinstance(v, list) else []
        except ValueError:
            return []
    return []


def _pm_record(m: dict[str, Any]) -> dict[str, Any] | None:
    if not m.get("active") or m.get("closed"):
        return None
    outcomes = [str(o) for o in _jl(m.get("outcomes"))]
    prices = [_f(p) for p in _jl(m.get("outcomePrices"))]
    if len(outcomes) < 2 or len(prices) < 2 or prices[0] is None:
        return None
    ev = (m.get("events") or [{}])[0] or {}
    q = m.get("question") or ""
    ev_title = ev.get("title") or ""
    bid, ask = _f(m.get("bestBid")), _f(m.get("bestAsk"))
    mid = None
    if bid is not None and ask is not None and ask >= bid and (ask - bid) <= 0.2:
        mid = (bid + ask) / 2
    prob = mid if mid is not None else prices[0]
    sports = bool(m.get("sportsMarketType"))
    text = " | ".join(x for x in (ev_title, q, m.get("groupItemTitle") or "") if x)
    slug = ev.get("slug") or m.get("slug")
    return {
        "venue": "polymarket",
        "id": str(m.get("id")),
        "title": q,
        "event_title": ev_title,
        "outcome_label": outcomes[0],
        "prob": _rnd(prob),
        "bid": _rnd(bid),
        "ask": _rnd(ask),
        "spread": _rnd(ask - bid) if bid is not None and ask is not None and ask >= bid else _rnd(_f(m.get("spread"))),
        "change_24h": _rnd(_f(m.get("oneDayPriceChange"))),
        "volume_24h": _rnd(_f(m.get("volume24hr")) or 0.0, 2),
        "volume_total": _rnd(_f(m.get("volumeNum")) or 0.0, 2),
        "liquidity": _rnd(_f(m.get("liquidityNum")), 2),
        "open_interest": None,
        "end": m.get("endDate"),
        "category": infer_category(text, sports_hint=sports),
        "sports_type": m.get("sportsMarketType"),
        "url": f"https://polymarket.com/event/{slug}" if slug else None,
        "_text": text,
        "_label": (outcomes[0] if sports and outcomes[0].lower() not in ("yes", "no", "over", "under")
                    else (m.get("groupItemTitle") or (outcomes[0] if outcomes[0].lower() != "yes" else ""))),
    }


def _k_prob(bid: float | None, ask: float | None, last: float | None) -> float | None:
    if bid is not None and ask is not None and ask > 0 and ask >= bid and (ask - bid) <= 0.2 and not (bid == 0 and ask >= 0.99):
        return (bid + ask) / 2
    if last:
        return last
    if bid is not None and ask is not None and ask > 0:
        return (bid + ask) / 2
    return None


def _k_record(m: dict[str, Any], ev: dict[str, Any]) -> dict[str, Any] | None:
    bid, ask = _f(m.get("yes_bid_dollars")), _f(m.get("yes_ask_dollars"))
    last, prev = _f(m.get("last_price_dollars")), _f(m.get("previous_price_dollars"))
    prob = _k_prob(bid, ask, last)
    if prob is None:
        return None
    title = (m.get("title") or "").replace("**", "")
    ev_title = ev.get("title") or ""
    sub = m.get("yes_sub_title") or ""
    cat_raw = ev.get("category")
    text = " | ".join(x for x in (ev_title, title, sub if sub and sub not in title else "") if x)
    cat = _KALSHI_CAT.get(cat_raw) or infer_category(text)
    series = ev.get("series_ticker") or (m.get("event_ticker") or "").split("-")[0]
    ch = (last - prev) if (last and prev) else None
    return {
        "venue": "kalshi",
        "id": m.get("ticker"),
        "title": title,
        "event_title": ev_title,
        "outcome_label": sub or "Yes",
        "prob": _rnd(prob),
        "bid": _rnd(bid),
        "ask": _rnd(ask),
        "spread": _rnd(ask - bid) if bid is not None and ask is not None and ask >= bid else None,
        "change_24h": _rnd(ch),
        "volume_24h": _rnd(_f(m.get("volume_24h_fp")) or 0.0, 2),
        "volume_total": _rnd(_f(m.get("volume_fp")) or 0.0, 2),
        "liquidity": None,
        "open_interest": _rnd(_f(m.get("open_interest_fp")), 2),
        "end": m.get("close_time"),
        "category": cat,
        "kalshi_category": cat_raw,
        "url": f"https://kalshi.com/markets/{series.lower()}" if series else None,
        "_text": text,
        "_label": sub,
    }


def _public(rec: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in rec.items() if not k.startswith("_")}


def _prepare(rec: dict[str, Any]) -> None:
    sports = rec["category"] == "sports"
    t = norm_text(rec["_text"], sports)
    rec["_toks"] = tokenize(t)
    rec["_nums"] = numbers(t)
    rec["_ltoks"] = tokenize(norm_text(rec.get("_label") or "", sports))
    rec["_md"] = _month_days(t)
    rec["_mon"] = _months(t)


# ------------------------------------------------------------------ loaders

async def _load_polymarket() -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    async with _client() as c:
        for page in range(PM_PAGES):
            # "_": Gamma sits behind a CDN that caches list pages up to 300 s; a per-minute buster keeps prices fresh.
            params = {"active": "true", "closed": "false", "limit": 100, "offset": page * 100,
                      "order": "volume24hr", "ascending": "false", "_": int(time.time() // 60)}
            r = await _get(c, PM_MARKETS, params)
            d = r.json()
            if not isinstance(d, list):
                break
            for m in d:
                mid = str(m.get("id"))
                if mid in seen:
                    continue
                seen.add(mid)
                rec = _pm_record(m)
                if rec:
                    out.append(rec)
            if len(d) < 100:
                break
    if not out:
        raise RuntimeError("Polymarket Gamma returned no active markets")
    for r_ in out:
        _prepare(r_)
    return out


_DEC = json.JSONDecoder()


def _iter_events(txt: str):
    """Yield objects of the top-level "events" array one at a time (keeps peak memory low on large pages)."""
    i = txt.find('"events"')
    if i < 0:
        return
    i = txt.find("[", i) + 1
    n = len(txt)
    while True:
        while i < n and txt[i] in " \r\n\t,":
            i += 1
        if i >= n or txt[i] == "]":
            return
        obj, j = _DEC.raw_decode(txt, i)
        yield obj
        i = j


def _page_cursor(txt: str) -> str | None:
    i = txt.rfind('"cursor"')
    if i < 0:
        return None
    j = txt.find(":", i) + 1
    while j < len(txt) and txt[j] in " \r\n\t":
        j += 1
    if j >= len(txt) or txt[j] != '"':
        return None
    v, _ = _DEC.raw_decode(txt, j)
    return v or None


async def _load_kalshi() -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    cursor = ""
    async with _client() as c:
        for _ in range(200):
            params: dict[str, Any] = {"status": "open", "limit": 200, "with_nested_markets": "true"}
            if cursor:
                params["cursor"] = cursor
            r = await _get(c, KALSHI_EVENTS, params, retries=4)
            txt = r.text
            del r
            for e in _iter_events(txt):
                ev = {"event_ticker": e.get("event_ticker"), "series_ticker": e.get("series_ticker"),
                      "title": e.get("title"), "category": e.get("category")}
                for m in e.get("markets") or []:
                    if m.get("status") != "active" or m.get("mve_collection_ticker"):
                        continue
                    v = _f(m.get("volume_24h_fp")) or 0.0
                    oi = _f(m.get("open_interest_fp")) or 0.0
                    if v < K_MIN_VOL24 and oi < K_MIN_OI:
                        continue
                    m.setdefault("event_ticker", e.get("event_ticker"))
                    rec = _k_record(m, ev)
                    if rec:
                        out.append(rec)
            cursor = _page_cursor(txt) or ""
            del txt
            if not cursor:
                break
    if not out:
        raise RuntimeError("Kalshi returned no active markets")
    for r_ in out:
        _prepare(r_)
    return out


async def _venue(key: str, loader: Callable[[], Awaitable[Any]]) -> tuple[list[dict[str, Any]] | None, str | None, bool]:
    try:
        v, hit = await cached(key, loader, DATA_TTL)
        return v, None, hit
    except Exception as exc:  # noqa: BLE001
        stale = _cache.get(key)
        if stale:
            return stale[1], f"{key}: {exc} (serving stale cache)", True
        return None, f"{key}: {exc}", False


async def load_both() -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str], dict[str, bool]]:
    (pm, e1, h1), (ks, e2, h2) = await asyncio.gather(_venue("polymarket", _load_polymarket), _venue("kalshi", _load_kalshi))
    errs = [e for e in (e1, e2) if e]
    if pm is None and ks is None:
        raise RuntimeError("; ".join(errs) or "both upstreams failed")
    return pm or [], ks or [], errs, {"polymarket": h1, "kalshi": h2}


# ------------------------------------------------------------------ matching

_COMPAT = {
    "politics": {"politics", "elections", "geopolitics"},
    "elections": {"elections", "politics"},
    "geopolitics": {"geopolitics", "politics"},
    "macro": {"macro"},
    "crypto": {"crypto"},
    "sports": {"sports"},
    "tech_ai": {"tech_ai", "other"},
    "entertainment": {"entertainment", "other"},
    "weather": {"weather"},
    "other": {"other", "tech_ai", "entertainment", "politics"},
}


def _idf(recs: list[dict[str, Any]]) -> dict[str, float]:
    df: dict[str, int] = defaultdict(int)
    for r in recs:
        for t in r["_toks"]:
            df[t] += 1
    n = max(1, len(recs))
    return {t: math.log(1 + n / c) for t, c in df.items()}


_OPPOSITES = [
    ({"increase"}, {"decrease"}),
    ({"above", "over", "higher", "reach"}, {"below", "under", "lower", "dip", "fall"}),
    ({"highest", "maximum", "high"}, {"lowest", "minimum", "low"}),
    ({"win", "wins"}, {"lose", "loses"}),
]


def _years(nums: set[float]) -> set[float]:
    return {x for x in nums if 2020 <= x <= 2100 and float(x).is_integer()}



_MONTHS = {m: i + 1 for i, m in enumerate(
    "jan feb mar apr may jun jul aug sep oct nov dec".split())}
_MD_RE = re.compile(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(\d{1,2})(?:st|nd|rd|th)?\b(?!\s*[,]?\s*\d{3})|"
                    r"\b\d{4}-(\d{2})-(\d{2})\b")


_MON_RE = re.compile(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)(?:uary|ruary|ch|il|e|y|ust|tember|ober|ember)?\b")


def _months(text: str) -> set[int]:
    return {_MONTHS[m.group(1)] for m in _MON_RE.finditer(text.lower())}


def _negated(rec: dict[str, Any]) -> bool:
    t = " " + (rec["title"] + " " + (rec.get("_label") or "")).lower() + " "
    return " no " in t or " not " in t or "n't " in t


def _month_days(text: str) -> set[tuple[int, int]]:
    out: set[tuple[int, int]] = set()
    for m in _MD_RE.finditer(text.lower()):
        if m.group(1):
            d = int(m.group(2))
            if 1 <= d <= 31:
                out.add((_MONTHS[m.group(1)], d))
        else:
            out.add((int(m.group(3)), int(m.group(4))))
    return out


# Mutually exclusive question "shapes": a market of one shape never matches a market of another.
_SHAPES = [
    {"spread"},
    {"o", "u", "total", "totals", "over"},
    {"both"},
    {"leader", "odds"},
    {"run"},
    {"senate", "house", "governor", "primary"},
    {"rookie", "mvp", "award"},
]


def _shape_conflict(a: set[str], b: set[str]) -> bool:
    for i, g in enumerate(_SHAPES):
        ai, bi = bool(a & g), bool(b & g)
        if ai != bi:
            # totals: Polymarket writes "O/U" (tokens o,u); require both o and u
            if i == 1:
                ai = ({"o", "u"} <= a) or bool(a & {"total", "totals", "over"})
                bi = ({"o", "u"} <= b) or bool(b & {"total", "totals", "over"})
                if ai == bi:
                    continue
            return True
        if i == 1 and ai and bi and (("quarter" in a or "4q" in a or "1h" in a or "half" in a)
                                     != ("quarter" in b or "4q" in b or "1h" in b or "half" in b)):
            return True
    if ("spread" in a) and ("spread" in b):
        return False
    # moneyline vs anything shaped
    return False


def _score(p: dict[str, Any], k: dict[str, Any], idf: dict[str, float]) -> float:
    a, b = p["_toks"], k["_toks"]
    if not a or not b:
        return 0.0
    inter = a & b
    if len(inter) < 2:
        return 0.0
    yp, yk = _years(p["_nums"]), _years(k["_nums"])
    if yp and yk and not (yp & yk):
        return 0.0
    np_ = {x for x in p["_nums"] if x not in yp and x > 1}
    nk = {x for x in k["_nums"] if x not in yk and x > 1}
    if np_ and nk and not (np_ & nk):
        return 0.0
    wi = sum(idf.get(t, 1.0) for t in inter)
    wu = sum(idf.get(t, 1.0) for t in a | b)
    s = wi / wu if wu else 0.0
    lp, lk = p["_ltoks"], k["_ltoks"]
    if lp and lk:
        if lp & lk:
            s += 0.15
        else:
            return 0.0  # different outcome/team labels (e.g. opposite sides of a game or spread)
    # "more than 25bp" / ">25bp" must not match a plain "25bp" outcome
    if ("gt" in a) != ("gt" in b):
        return 0.0
    # opposite directions (Fed hike vs cut, price up vs down, above vs below)
    for g1, g2 in _OPPOSITES:
        if (a & g1 and b & g2 and not (a & g2) and not (b & g1)) or (a & g2 and b & g1 and not (a & g1) and not (b & g2)):
            return 0.0
    # same candidate, different contest (party nomination vs presidential election winner)
    pn, kn = "nominee" in a, "nominee" in b
    if pn != kn and ("president" in a or "president" in b):
        return 0.0
    # explicit calendar dates must overlap when both titles carry one (Dec 23 vs Dec 25, ...)
    dp, dk = p.get("_md") or set(), k.get("_md") or set()
    if dp and dk and not (dp & dk):
        return 0.0
    # month names (Fed March vs July meeting) must overlap when both titles name a month
    mp, mk = p.get("_mon") or set(), k.get("_mon") or set()
    if mp and mk and not (mp & mk):
        return 0.0
    # negation flips the outcome ("no release by Dec 31" vs "release before Dec 31")
    if _negated(p) != _negated(k):
        return 0.0
    # outcome labels naming different entities that share one word ("LeBron James" vs "James Talarico")
    if lp and lk and (lp & lk) and not any(t[0].isdigit() for t in lp | lk) and not (lp <= lk or lk <= lp):
        return 0.0
    # touch/extreme ("reach X", "dip to X" at any time) vs point-in-time snapshot ("price on Dec 25 at 5pm")
    tp = bool(a & {"reach", "dip"}) or "↑" in p["_text"] or "↓" in p["_text"]
    tk = bool(b & {"reach", "dip"}) or "↑" in k["_text"] or "↓" in k["_text"]
    sp = bool(a & {"5pm", "end"}) or " at " in p["_text"].lower()
    sk = bool(b & {"5pm", "end"}) or " at " in k["_text"].lower()
    if (tp and sk and not tk) or (tk and sp and not tp):
        return 0.0
    # "hit X before Y" race markets are a different question
    if ("before" in a and "first" in (p.get("_label") or "").lower()) != ("before" in b and "first" in (k.get("_label") or "").lower()):
        return 0.0
    # college vs professional league championships
    if ("college" in a or "ncaa" in a) != ("college" in b or "ncaa" in b):
        return 0.0
    if _shape_conflict(a, b):
        return 0.0
    # numeric buckets/thresholds: when both sides carry 2+ non-year numbers they must agree exactly
    if len(np_) >= 2 and len(nk) >= 2 and np_ != nk:
        return 0.0
    # weather: the city must match (drop generic weather words, compare the rest)
    if p["category"] == "weather" and k["category"] == "weather":
        generic = {"highest", "lowest", "maximum", "minimum", "temperature", "between", "f", "dec", "december",
                   "jan", "january", "nov", "november", "on", "will", "be"}
        wp = {t for t in a if not t[0].isdigit() and t not in generic}
        wk = {t for t in b if not t[0].isdigit() and t not in generic}
        if wp and wk and not (wp <= wk or wk <= wp):
            return 0.0
    # sports: both teams of a matchup must line up, not just one shared city
    if p["category"] == "sports" and k["category"] == "sports" and "vs" in a and "vs" in b:
        if len(inter - {"vs", "wins", "win"}) < 2:
            return 0.0
    if p["category"] == k["category"]:
        s += 0.05
    return s


def _build_matches(pm: list[dict[str, Any]], ks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    pc = sorted(pm, key=lambda r: -(r["volume_24h"] or 0))[:PM_MATCH_TOP]
    kc = sorted(ks, key=lambda r: -(r["volume_24h"] or 0))[:K_MATCH_TOP]
    idf = _idf(pc + kc)
    index: dict[str, list[int]] = defaultdict(list)
    for j, k in enumerate(kc):
        for t in k["_toks"]:
            if idf.get(t, 0) >= 2.5:
                index[t].append(j)
    used_k: set[int] = set()
    used_p: set[int] = set()
    cands: list[tuple[float, int, int]] = []
    for i, p in enumerate(pc):
        compat = _COMPAT.get(p["category"], {p["category"], "other"})
        pool: set[int] = set()
        for t in p["_toks"]:
            if idf.get(t, 0) >= 2.5:
                pool.update(index.get(t, ()))
        best: list[tuple[float, int]] = []
        for j in pool:
            k = kc[j]
            if k["category"] not in compat:
                continue
            s = _score(p, k, idf)
            if s >= 0.42:
                best.append((s, j))
        best.sort(reverse=True)
        for s, j in best[:2]:
            cands.append((s, i, j))
    cands.sort(reverse=True)
    out: list[dict[str, Any]] = []
    for s, i, j in cands:
        if i in used_p or j in used_k:
            continue
        used_p.add(i)
        used_k.add(j)
        out.append({"score": round(s, 3), "pm": pc[i], "k": kc[j]})
    return out


async def _matches(pm: list[dict[str, Any]], ks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    key = f"match:{id(pm)}:{id(ks)}"
    if len(_cache) > 40:
        for kk in [kk for kk in _cache if kk.startswith("match:") and kk != key]:
            _cache.pop(kk, None)
    res, _ = await cached(key, lambda: asyncio.to_thread(_build_matches, pm, ks), 60.0)
    return res


def _pair_view(m: dict[str, Any]) -> dict[str, Any]:
    p, k = m["pm"], m["k"]
    pp, kp = p["prob"], k["prob"]
    diff = (pp - kp) if pp is not None and kp is not None else None
    edge = None
    direction = None
    if None not in (p["ask"], p["bid"], k["ask"], k["bid"]):
        e1 = k["bid"] - p["ask"]   # buy YES on Polymarket at ask, buy NO on Kalshi (sell YES at bid)
        e2 = p["bid"] - k["ask"]   # buy YES on Kalshi at ask, buy NO on Polymarket
        if e1 >= e2:
            edge, direction = e1, "buy YES on Polymarket, buy NO on Kalshi"
        else:
            edge, direction = e2, "buy YES on Kalshi, buy NO on Polymarket"
    return {
        "match_score": m["score"],
        "category": p["category"] if p["category"] == k["category"] else f"{p['category']}/{k['category']}",
        "polymarket": _public(p),
        "kalshi": _public(k),
        "polymarket_prob": pp,
        "kalshi_prob": kp,
        "spread_pp": _rnd(diff * 100, 2) if diff is not None else None,
        "spread_bps": round(abs(diff) * 10000) if diff is not None else None,
        "gross_arb_edge": _rnd(edge) if edge is not None else None,
        "gross_arb_edge_bps": round(edge * 10000) if edge is not None else None,
        "arb_direction": direction if edge is not None and edge > 0 else None,
        "volume_24h_combined": _rnd((p["volume_24h"] or 0) + (k["volume_24h"] or 0), 2),
    }


# ------------------------------------------------------------------ routes

def _clamp(x: Any, lo: int, hi: int, d: int) -> int:
    try:
        v = int(x) if x is not None else d
    except (TypeError, ValueError):
        v = d
    return max(lo, min(hi, v))


async def cross_venue_arb(min_spread_bps: float | None = None, limit: int | None = None) -> dict[str, Any]:
    lim = _clamp(limit, 1, 100, 20)
    msb = max(0.0, float(min_spread_bps or 0))
    pm, ks, errs, hits = await load_both()
    matches = await _matches(pm, ks) if pm and ks else []
    pairs = [_pair_view(m) for m in matches]
    pairs = [x for x in pairs if (x["spread_bps"] or 0) >= msb]
    pairs.sort(key=lambda x: (-(x["gross_arb_edge"] if x["gross_arb_edge"] is not None else -1), -(x["spread_bps"] or 0)))
    matched_p = {m["pm"]["id"] for m in matches}
    matched_k = {m["k"]["id"] for m in matches}
    un_p = [_public(r) for r in sorted(pm, key=lambda r: -(r["volume_24h"] or 0)) if r["id"] not in matched_p][:8]
    un_k = [_public(r) for r in sorted(ks, key=lambda r: -(r["volume_24h"] or 0)) if r["id"] not in matched_k][:8]
    pos = [x for x in pairs if (x["gross_arb_edge"] or 0) > 0]
    srt = sorted(x["spread_bps"] for x in pairs if x["spread_bps"] is not None)
    top = max(pairs, key=lambda x: x["spread_bps"] or 0) if pairs else None
    summary = (
        f"{len(matches)} cross-venue market matches between Polymarket and Kalshi; {len(pairs)} with |spread| >= {msb:.0f} bps; "
        f"{len(pos)} show a positive gross executable edge before fees."
        + (f" Largest spread: \"{top['polymarket']['title']}\" Polymarket {_pct(top['polymarket_prob'])} vs Kalshi "
           f"{_pct(top['kalshi_prob'])} ({top['spread_bps']} bps)." if top else "")
    )
    if not (pm and ks):
        summary = "Cross-venue matching unavailable: " + "; ".join(errs)
    return {
        "as_of": _now_iso(),
        "sources": {"polymarket": PM_MARKETS, "kalshi": KALSHI_EVENTS + "?status=open&with_nested_markets=true"},
        "filters": {"min_spread_bps": msb, "limit": lim},
        "coverage": {"polymarket_markets": len(pm), "kalshi_markets": len(ks), "matches": len(matches)},
        "stats": {
            "pairs_returned": min(lim, len(pairs)),
            "pairs_meeting_min_spread": len(pairs),
            "positive_gross_edge_pairs": len(pos),
            "median_spread_bps": srt[len(srt) // 2] if srt else None,
        },
        "pairs": pairs[:lim],
        "top_unmatched_high_volume": {"polymarket": un_p, "kalshi": un_k},
        "notes": [
            "Probabilities are implied probabilities of the listed outcome (mid of bid/ask when the book is tight, else last/outcome price).",
            "gross_arb_edge = executable price gap using asks/bids, before venue fees, slippage and resolution-rule differences; verify both markets resolve identically.",
            "Matching is heuristic (IDF-weighted token similarity with year, numeric-threshold, outcome-label and category checks).",
            "Kalshi volume is in contracts; Polymarket volume is in USD.",
        ],
        "cached": hits,
        "upstream_errors": errs,
        "summary": summary,
    }


def _mover_view(r: dict[str, Any]) -> dict[str, Any]:
    d = _public(r)
    p = r["prob"]
    tags = []
    if p is not None and p >= 0.8:
        tags.append("high_conviction_yes")
    if p is not None and p <= 0.2:
        tags.append("high_conviction_no")
    if r["change_24h"] is not None and abs(r["change_24h"]) >= 0.05:
        tags.append("big_24h_move")
    if r["spread"] is not None and r["spread"] <= 0.02:
        tags.append("tight_spread")
    d["signals"] = tags
    return d


async def high_conviction_movers(venue: str | None = None, limit: int | None = None) -> dict[str, Any]:
    v = (venue or "all").strip().lower()
    if v not in ("all", "polymarket", "kalshi"):
        raise LookupError("venue must be one of: all, polymarket, kalshi")
    lim = _clamp(limit, 1, 100, 25)
    pm, ks, errs, hits = await load_both()
    pool = (pm if v in ("all", "polymarket") else []) + (ks if v in ("all", "kalshi") else [])
    if not pool:
        raise RuntimeError("; ".join(errs) or "no markets available")

    def top(key: Callable[[dict[str, Any]], float], pred: Callable[[dict[str, Any]], bool], n: int) -> list[dict[str, Any]]:
        xs = [r for r in pool if pred(r)]
        xs.sort(key=key, reverse=True)
        return [_mover_view(r) for r in xs[:n]]

    by_vol = top(lambda r: r["volume_24h"] or 0, lambda r: True, lim)
    conv = top(lambda r: (r["volume_24h"] or 0) * abs((r["prob"] or 0.5) - 0.5),
               lambda r: r["prob"] is not None and (r["prob"] >= 0.8 or r["prob"] <= 0.2) and (r["volume_24h"] or 0) > 0, lim)
    movers = top(lambda r: abs(r["change_24h"] or 0), lambda r: r["change_24h"] is not None and (r["volume_24h"] or 0) >= 1000, lim)
    tight = top(lambda r: r["volume_24h"] or 0,
                lambda r: r["spread"] is not None and r["spread"] <= 0.01 and r["prob"] is not None and 0.05 < r["prob"] < 0.95, lim)
    cats: dict[str, dict[str, float]] = defaultdict(lambda: {"markets": 0, "volume_24h": 0.0})
    for r in pool:
        c = cats[r["category"]]
        c["markets"] += 1
        c["volume_24h"] += r["volume_24h"] or 0
    cat_rows = sorted(({"category": k, "markets": int(v_["markets"]), "volume_24h": round(v_["volume_24h"], 2)}
                       for k, v_ in cats.items()), key=lambda x: -x["volume_24h"])
    lead = by_vol[0] if by_vol else None
    mv = movers[0] if movers else None
    summary = (
        f"{len(pool)} live markets scanned ({v}); {len(conv)} high-conviction (>80% or <20%) markets ranked. "
        + (f"Top 24h volume: [{lead['venue']}] \"{lead['title']}\" at {_pct(lead['prob'])} ({_usd(lead['volume_24h'])} 24h). " if lead else "")
        + (f"Biggest 24h mover: [{mv['venue']}] \"{mv['title']}\" {mv['change_24h'] * 100:+.1f}pp to {_pct(mv['prob'])}." if mv else "")
    )
    return {
        "as_of": _now_iso(),
        "filters": {"venue": v, "limit": lim},
        "coverage": {"polymarket_markets": len(pm), "kalshi_markets": len(ks), "scanned": len(pool)},
        "by_category": cat_rows,
        "top_by_volume_24h": by_vol,
        "high_conviction": conv,
        "biggest_24h_movers": movers,
        "tightest_spread_liquid": tight,
        "notes": [
            "Kalshi 24h change = last price minus previous price; Polymarket 24h change = oneDayPriceChange.",
            "Kalshi volume is in contracts; Polymarket volume is in USD.",
        ],
        "cached": hits,
        "upstream_errors": errs,
        "summary": summary,
    }


_TOPICS = {
    "macro": ["macro"], "fed": ["macro"], "economy": ["macro"], "rates": ["macro"],
    "politics": ["politics", "elections", "geopolitics"], "elections": ["elections"], "election": ["elections"],
    "geopolitics": ["geopolitics"], "crypto": ["crypto"], "bitcoin": ["crypto"], "sports": ["sports"],
    "tech": ["tech_ai"], "ai": ["tech_ai"], "entertainment": ["entertainment"], "weather": ["weather"],
}


async def event_consensus_brief(topic: str | None = None, query: str | None = None) -> dict[str, Any]:
    pm, ks, errs, hits = await load_both()
    q = (query or "").strip()
    t = (topic or "").strip().lower()
    cats: list[str] | None = _TOPICS.get(t, [t]) if t else None
    qtoks = tokenize(norm_text(q)) if q else set()

    def keep(r: dict[str, Any]) -> bool:
        if cats and r["category"] not in cats:
            return False
        if qtoks and not (qtoks & r["_toks"]):
            return False
        return True

    pmf = [r for r in pm if keep(r)]
    kf = [r for r in ks if keep(r)]
    matches = await _matches(pm, ks) if pm and ks else []
    pairs = [_pair_view(m) for m in matches if keep(m["pm"]) or keep(m["k"])]
    pairs.sort(key=lambda x: -(x["volume_24h_combined"] or 0))

    def venue_stats(rs: list[dict[str, Any]], venue: str) -> dict[str, Any]:
        d: dict[str, Any] = {"markets": len(rs), "volume_24h": round(sum(r["volume_24h"] or 0 for r in rs), 2)}
        if venue == "polymarket":
            d["liquidity"] = round(sum(r["liquidity"] or 0 for r in rs), 2)
        else:
            d["open_interest"] = round(sum(r["open_interest"] or 0 for r in rs), 2)
        return d

    by_cat: dict[str, dict[str, Any]] = {}
    for r in pmf + kf:
        c = by_cat.setdefault(r["category"], {"polymarket_markets": 0, "kalshi_markets": 0,
                                              "polymarket_volume_24h": 0.0, "kalshi_volume_24h": 0.0})
        c[f"{r['venue']}_markets"] += 1
        c[f"{r['venue']}_volume_24h"] += r["volume_24h"] or 0
    for c in by_cat.values():
        c["polymarket_volume_24h"] = round(c["polymarket_volume_24h"], 2)
        c["kalshi_volume_24h"] = round(c["kalshi_volume_24h"], 2)

    consensus = []
    for x in pairs[:15]:
        pp, kp = x["polymarket_prob"], x["kalshi_prob"]
        wp, wk = (x["polymarket"]["volume_24h"] or 0) + 1, (x["kalshi"]["volume_24h"] or 0) + 1
        cons = (pp * wp + kp * wk) / (wp + wk) if pp is not None and kp is not None else None
        consensus.append({
            "polymarket_title": x["polymarket"]["title"],
            "kalshi_title": x["kalshi"]["title"],
            "category": x["category"],
            "polymarket_prob": pp,
            "kalshi_prob": kp,
            "consensus_prob": _rnd(cons),
            "disagreement_pp": abs(x["spread_pp"]) if x["spread_pp"] is not None else None,
            "volume_24h_combined": x["volume_24h_combined"],
            "polymarket_url": x["polymarket"]["url"],
            "kalshi_url": x["kalshi"]["url"],
        })
    alerts = [
        {"polymarket_title": c["polymarket_title"], "kalshi_title": c["kalshi_title"],
         "polymarket_prob": c["polymarket_prob"], "kalshi_prob": c["kalshi_prob"], "disagreement_pp": c["disagreement_pp"]}
        for c in sorted(consensus, key=lambda c: -(c["disagreement_pp"] or 0)) if (c["disagreement_pp"] or 0) >= 5
    ]
    top_pm = [_public(r) for r in sorted(pmf, key=lambda r: -(r["volume_24h"] or 0))[:6]]
    top_k = [_public(r) for r in sorted(kf, key=lambda r: -(r["volume_24h"] or 0))[:6]]
    scope = q or t or "market-wide (macro, politics, crypto, sports and more)"
    ps, kst = venue_stats(pmf, "polymarket"), venue_stats(kf, "kalshi")
    lines = [
        f"Prediction-market consensus brief for {scope}: {ps['markets']} Polymarket and {kst['markets']} Kalshi live markets in scope.",
        f"24h volume: Polymarket {_usd(ps['volume_24h'])}, Kalshi {kst['volume_24h']:,.0f} contracts.",
        f"{len(pairs)} cross-venue matched markets in scope; {len(alerts)} venue disagreement alert(s) (>= 5pp).",
    ]
    for c in consensus[:3]:
        lines.append(f"\"{c['polymarket_title']}\": consensus {_pct(c['consensus_prob'])} "
                     f"(Polymarket {_pct(c['polymarket_prob'])}, Kalshi {_pct(c['kalshi_prob'])}).")
    if top_pm:
        lines.append(f"Top Polymarket by 24h volume: \"{top_pm[0]['title']}\" at {_pct(top_pm[0]['prob'])}.")
    if top_k:
        lines.append(f"Top Kalshi by 24h volume: \"{top_k[0]['title']}\" ({top_k[0]['outcome_label']}) at {_pct(top_k[0]['prob'])}.")
    return {
        "as_of": _now_iso(),
        "scope": {"topic": t or None, "query": q or None, "label": scope},
        "venue_totals": {"polymarket": ps, "kalshi": kst},
        "by_category": dict(sorted(by_cat.items(), key=lambda kv: -(kv[1]["polymarket_volume_24h"] + kv[1]["kalshi_volume_24h"]))),
        "cross_venue_consensus": consensus,
        "venue_disagreement_alerts": alerts,
        "top_polymarket": top_pm,
        "top_kalshi": top_k,
        "agent_brief": " ".join(lines),
        "notes": ["Consensus is a 24h-volume-weighted average of the two venues' implied probabilities.",
                  "Kalshi volume is in contracts; Polymarket volume is in USD. Informational only; not financial advice."],
        "cached": hits,
        "upstream_errors": errs,
    }
