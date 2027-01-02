#!/usr/bin/env python3
"""7/24 Piyasa X Botu: Yerli/yabancı finans kaynaklarını + KAP'ı tarar,
Gemini API ile x-piyasa-yorumcusu kurallarına göre süzer ve Telegram'a onaylı taslak atar.
"""

from __future__ import annotations

import calendar
import hashlib
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import feedparser
import requests
from bs4 import BeautifulSoup

from prompt import SYSTEM_PROMPT

STATE_PATH = Path(__file__).parent / "state" / "seen.json"
TR_TZ = timezone(timedelta(hours=3))
MAX_SEEN = 600
MAX_AI_CALLS = 5
MAX_ALERTS_PER_RUN = 2
MIN_IMPORTANCE_SCORE = 7
MAX_NEWS_AGE_HOURS = 36

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7",
}

RSS_FEEDS: list[tuple[str, str]] = [
    ("Bloomberg HT", "https://www.bloomberght.com/rss"),
    ("CNBC-e", "https://www.cnbce.com/rss"),
    ("Ekonomim", "https://www.ekonomim.com/rss"),
    ("Dünya", "https://www.dunya.com/rss"),
    ("Investing TR Ekonomi", "https://tr.investing.com/rss/news_14.rss"),
    ("Investing TR Borsa", "https://tr.investing.com/rss/news_25.rss"),
    ("Investing TR Emtia", "https://tr.investing.com/rss/news_11.rss"),
    ("Investing TR Döviz", "https://tr.investing.com/rss/news_1.rss"),
    (
        "Tüm Aracı Kurum Bültenleri & Hedef Fiyatlar",
        'https://news.google.com/rss/search?q=("hedef+fiyat"+OR+"model+portföy"+OR+"araştırma+bülteni"+OR+"endeks+üstü"+OR+"günlük+bülten")+BIST+when:1d&hl=tr&gl=TR&ceid=TR:tr',
    ),
    (
        "KAP / Şirket & Riskli İşlem / SPK Tedbir",
        'https://news.google.com/rss/search?q=(KAP+OR+"geri+alım"+OR+"pay+satışı"+OR+VBTS+OR+"brüt+takas"+OR+"SPK+bülteni"+OR+"idari+para+cezası")+borsa+when:1d&hl=tr&gl=TR&ceid=TR:tr',
    ),
    (
        "VİOP / BIST 30 Vadeli",
        'https://news.google.com/rss/search?q=("VİOP"+OR+"BIST+30+vadeli"+OR+"akşam+seansı"+OR+"devre+kesici")+borsa+when:1d&hl=tr&gl=TR&ceid=TR:tr',
    ),
    (
        "Yerli Ekonomist & Uzman Yorumları",
        'https://news.google.com/rss/search?q=(ekonomist+OR+başekonomist+OR+stratejist+OR+analist)+(borsa+OR+altın+OR+dolar+OR+enflasyon+OR+faiz+OR+TCMB)+when:1d&hl=tr&gl=TR&ceid=TR:tr',
    ),
    (
        "ForInvest / Matriks / Finnet / Resmî Kurumlar",
        'https://news.google.com/rss/search?q=(site:foreks.com+OR+site:matriksdata.com+OR+site:finnet2000.com+OR+"Resmi+Gazete"+OR+TCMB+OR+BDDK+OR+TÜİK)+(faiz+OR+vergi+OR+borsa+OR+enflasyon+OR+rezerv)+when:1d&hl=tr&gl=TR&ceid=TR:tr',
    ),
    (
        "CNBC Markets",
        "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=10000664",
    ),
    ("Investing Global Markets", "https://www.investing.com/rss/news_25.rss"),
    ("Investing Global Economy", "https://www.investing.com/rss/news_14.rss"),
    ("Investing Global Emtia", "https://www.investing.com/rss/news_11.rss"),
    ("Investing Global Döviz", "https://www.investing.com/rss/news_1.rss"),
    ("Investing Global Kripto", "https://www.investing.com/rss/news_301.rss"),
    (
        "Küresel Bankalar, Ekonomistler & Emtia Uzmanları",
        'https://news.google.com/rss/search?q=(Reuters+OR+Bloomberg+OR+"Financial+Times"+OR+WSJ+OR+"The+Economist"+OR+"Goldman+Sachs"+OR+JPMorgan+OR+"Morgan+Stanley"+OR+BofA+OR+Citi+OR+UBS+OR+Barclays+OR+HSBC+OR+ING+OR+economist+OR+strategist)+(Fed+OR+gold+OR+silver+OR+oil+OR+copper+OR+dollar+OR+"S%26P+500"+OR+Nasdaq+OR+Bitcoin)+when:1d&hl=en-US&gl=US&ceid=US:en',
    ),
]

PRIORITY_KEYWORDS = [
    "kap",
    "geri alım",
    "geri alim",
    "hedef fiyat",
    "model portföy",
    "aracı kurum",
    "bilanço",
    "sözleşme",
    "ihale",
    "temettü",
    "bedelsiz",
    "bedelli",
    "yapılandırma",
    "ortak",
    "pay satışı",
    "vbts",
    "brüt takas",
    "tcmb",
    "merkez bankası",
    "enflasyon",
    "tüfe",
    "spk",
    "bddk",
    "resmi gazete",
    "resmî gazete",
    "vergi",
    "ötv",
    "rezerv",
    "yabancı",
    "ekonomist",
    "başekonomist",
    "stratejist",
    "viop",
    "vıop",
    "akşam seansı",
    "devre kesici",
    "bist 100",
    "bist 30",
    "bist",
    "dolar/tl",
    "euro/tl",
    "döviz",
    "dxy",
    "fed",
    "faiz",
    "pce",
    "tahvil",
    "altın",
    "gümüş",
    "bakır",
    "platin",
    "petrol",
    "brent",
    "bitcoin",
    "gold",
    "silver",
    "copper",
    "oil",
    "dollar",
    "treasury",
    "inflation",
    "goldman",
    "jpmorgan",
    "morgan stanley",
    "barclays",
    "ubs",
    "bofa",
    "citi",
    "hsbc",
    "deutsche",
    "el-erian",
    "economist",
    "strategist",
    "nvidia",
    "micron",
    "apple",
    "tesla",
]

NOISE_KEYWORDS = [
    "komite",
    "webinar",
    "yönetim kurulu üye",
    "sorumluluk beyanı",
    "adres değişikliği",
    "burç",
    "magazin",
    "futbol",
    "süper lig",
    "hava durumu",
    "canlı altın fiyatları",
    "bugün altın fiyatları",
    "canlı ve anlık",
    "dolar ne kadar oldu",
    "euro kaç tl",
    "gram altın ne kadar",
    "tavan serisi",
    "tavan tavan",
    "uçacak hisseler",
    "zengin edecek hisse",
    "patlayacak hisse",
    "borsa tüyosu",
    "yakın izleme pazarı",
    "aktüel",
    "bütçe dostu",
    "a101",
    "bim iki farklı",
    "katalog",
    "indirimli ürünler",
    "siren sesleri",
    "sığınaklara",
    "etik kurul",
    "sağlık araştırmaları",
    "hedef alınan üst düzey",
    "hedef alınan iranlı",
    "suikast girişimi iddiası",
    "öldürüldü iddiası",
]

TR_WEEKDAYS = ("Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar")
TR_FIXED_HOLIDAYS = {(1, 1), (4, 23), (5, 1), (5, 19), (7, 15), (8, 30), (10, 29)}

TOPIC_STOPWORDS = {
    "ve", "veya", "ile", "icin", "için", "daha", "son", "dakika", "yeni", "ilk", "bu", "bir",
    "de", "da", "mi", "mu", "ne", "nasil", "nasıl", "gore", "göre", "sonra", "once", "önce",
    "kadar", "olan", "oldu", "olacak", "etti", "edildi", "yapti", "yaptı", "acikladi", "açıkladı",
    "duyurdu", "geldi", "gecti", "geçti", "karsi", "karşı", "yonelik", "yönelik", "ardindan", "ardından",
    "the", "and", "for", "with", "from", "that", "this", "after", "into", "over", "says", "said",
}

DISTINCT_MARKET_TRIGGERS = (
    "tanker", "petrol", "brent", "hürmüz", "hurmuz", "100 dolar", "hava sahası", "hava sahasi",
    "bist", "viop", "vıop", "faiz", "enflasyon", "tüfe", "tufe", "tcmb", "fed", "altın", "altin",
    "dolar", "kap", "bilanço", "bilanco", "hedef fiyat", "geri alım", "geri alim", "temettü", "vbts",
)

TOPIC_COOLDOWN_SECONDS = 3 * 3600


def compute_max_news_age_hours(now_tr: datetime) -> int:
    """Computes freshness window anchored to the latest trading day (son işlem günü)."""
    cursor = now_tr.date()
    is_trading_day_open = (
        cursor.weekday() < 5
        and (cursor.month, cursor.day) not in TR_FIXED_HOLIDAYS
        and (now_tr.hour * 60 + now_tr.minute) >= 10 * 60
    )
    if is_trading_day_open:
        return MAX_NEWS_AGE_HOURS

    check_day = cursor - timedelta(days=1)
    for _ in range(10):
        if check_day.weekday() < 5 and (check_day.month, check_day.day) not in TR_FIXED_HOLIDAYS:
            break
        check_day -= timedelta(days=1)

    start_of_last_session = datetime(check_day.year, check_day.month, check_day.day, 0, 0, tzinfo=TR_TZ)
    hours_since_last_session = int((now_tr - start_of_last_session).total_seconds() // 3600) + 12
    return max(MAX_NEWS_AGE_HOURS, min(hours_since_last_session, 168))


def build_market_status_context(now_tr: datetime) -> str:
    """Returns exact Turkish weekday and live market open/closed context to prevent closed-market hallucinations."""
    day_name = TR_WEEKDAYS[now_tr.weekday()]
    date_part = f"{now_tr.strftime('%Y-%m-%d')} {day_name} {now_tr.strftime('%H:%M')} TR"
    is_weekend = now_tr.weekday() >= 5
    is_holiday = (now_tr.month, now_tr.day) in TR_FIXED_HOLIDAYS
    hm = now_tr.hour * 60 + now_tr.minute

    if is_weekend or is_holiday:
        kind = "HAFTA SONU" if is_weekend else "RESMÎ TATİL"
        return (
            f"{date_part} | Piyasa Durumu: {kind} — BIST, VİOP, ABD/Avrupa/Asya borsaları, "
            f"Brent petrol ve ons altın şu an KAPALI (sadece kripto 7/24 açık). "
            f"Kapalı piyasayı 'bu sabah hareketleniyor / ilk tepki görülüyor / seans açılıyor' gibi yazmak KESİNLİKLE YASAK; "
            f"Pazartesi açılışına veya son işlem günü kapanışına açık atıf yap."
        )
    if 10 * 60 <= hm < 18 * 60 + 10:
        return f"{date_part} | Piyasa Durumu: BIST ve VİOP gündüz seansı AÇIK."
    if 9 * 60 + 30 <= hm < 10 * 60:
        return f"{date_part} | Piyasa Durumu: VİOP sabah seansı AÇIK, BIST 100 saat 10:00 açılışını bekliyor."
    if 19 * 60 <= hm < 23 * 60:
        return f"{date_part} | Piyasa Durumu: BIST spot KAPALI, VİOP akşam seansı ve ABD piyasaları AÇIK."
    return f"{date_part} | Piyasa Durumu: BIST ve VİOP şu an KAPALI."


def load_state() -> tuple[list[str], int, dict[str, Any]]:
    if not STATE_PATH.exists():
        return [], 0, {}
    try:
        data = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        market = data.get("market") if isinstance(data.get("market"), dict) else {}
        return list(data.get("seen", [])), int(data.get("last_update_id", 0) or 0), market
    except Exception:
        return [], 0, {}


def save_state(seen: list[str], last_update_id: int, market: dict[str, Any]) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    trimmed = seen[-MAX_SEEN:]
    STATE_PATH.write_text(
        json.dumps(
            {
                "seen": trimmed,
                "last_update_id": last_update_id,
                "market": market,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )


def canonical_url(url: str) -> str:
    cleaned = (url or "").strip()
    if not cleaned:
        return ""
    parsed = urlparse(cleaned)
    if "news.google.com" in parsed.netloc:
        return cleaned
    return f"{parsed.scheme}://{parsed.netloc}{parsed.path}".rstrip("/").lower()


def item_hash(title: str, url: str) -> str:
    norm_title = re.sub(r"\s+", " ", title.strip().lower())
    raw = f"{norm_title}|{canonical_url(url)}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def url_hash(url: str) -> str:
    cu = canonical_url(url)
    if not cu or "news.google.com" in cu:
        return ""
    return "u:" + hashlib.sha256(cu.encode("utf-8")).hexdigest()[:14]


def tokenize_topic(text: str) -> set[str]:
    lower = (text or "").lower()
    lower = lower.translate(str.maketrans("çğıöşü", "cgiosu"))
    words = re.findall(r"[a-z0-9]{3,}", lower)
    return {w[:6] for w in words if w not in TOPIC_STOPWORDS}


def is_topic_duplicate(title: str, recent_sent: list[dict[str, Any]], now_ts: int) -> bool:
    """Suppresses repeated headlines on the same breaking story across outlets within 3 hours."""
    cand_tokens = tokenize_topic(title)
    if len(cand_tokens) < 2:
        return False
    title_low = (title or "").lower()
    cand_triggers = {t for t in DISTINCT_MARKET_TRIGGERS if t in title_low}

    for rec in recent_sent:
        ts = int(rec.get("ts") or 0)
        if now_ts - ts > TOPIC_COOLDOWN_SECONDS:
            continue
        prev_tokens = set(rec.get("tokens") or [])
        if not prev_tokens:
            continue
        overlap = cand_tokens & prev_tokens
        union = cand_tokens | prev_tokens
        jaccard = len(overlap) / len(union) if union else 0.0
        if len(overlap) >= 2 and (jaccard >= 0.25 or len(overlap) >= 3):
            prev_low = str(rec.get("title") or "").lower()
            prev_triggers = {t for t in DISTINCT_MARKET_TRIGGERS if t in prev_low}
            new_market_angle = cand_triggers - prev_triggers
            if not new_market_angle:
                return True
    return False


def clean_html(text: str) -> str:
    if not text:
        return ""
    soup = BeautifulSoup(text, "html.parser")
    return re.sub(r"\s+", " ", soup.get_text(" ", strip=True)).strip()


def fetch_article_details(url: str) -> dict[str, str]:
    """Fetches title, meta description, and main article text from any local or foreign URL."""
    parsed_url = urlparse(url)
    domain = (parsed_url.netloc or "").removeprefix("www.")
    empty = {"domain": domain or "Web", "title": "", "summary": "", "body": "", "error": ""}
    if not url or "news.google.com" in parsed_url.netloc:
        return empty
    try:
        resp = requests.get(url, headers=HEADERS, timeout=12, allow_redirects=True)
        if resp.status_code != 200:
            empty["error"] = f"HTTP {resp.status_code}"
            return empty
        if "text/html" not in resp.headers.get("content-type", ""):
            empty["error"] = "HTML değil"
            return empty

        soup = BeautifulSoup(resp.content, "html.parser")

        og_title = soup.find("meta", property="og:title")
        title = ""
        if og_title and og_title.get("content"):
            title = str(og_title["content"]).strip()
        elif soup.title and soup.title.string:
            title = soup.title.string.strip()

        og_desc = soup.find("meta", property="og:description") or soup.find("meta", attrs={"name": "description"})
        summary = str(og_desc["content"]).strip() if og_desc and og_desc.get("content") else ""

        for tag in soup(["script", "style", "nav", "footer", "header", "aside", "noscript", "form"]):
            tag.decompose()

        article_root = soup.find("article") or soup
        paragraphs = [
            re.sub(r"\s+", " ", p.get_text(" ", strip=True))
            for p in article_root.find_all("p")
        ]
        good = [p for p in paragraphs if len(p) > 35]
        if len(good) < 2 and article_root is not soup:
            paragraphs = [
                re.sub(r"\s+", " ", p.get_text(" ", strip=True))
                for p in soup.find_all("p")
            ]
            good = [p for p in paragraphs if len(p) > 35]

        body = "\n".join(good)[:4500]
        return {
            "domain": domain or "Web",
            "title": re.sub(r"\s+", " ", title),
            "summary": re.sub(r"\s+", " ", summary),
            "body": body,
            "error": "",
        }
    except Exception as exc:
        empty["error"] = str(exc)[:120]
        return empty


def fetch_article_text(url: str) -> str:
    return fetch_article_details(url).get("body", "")


def fetch_kap_direct() -> list[dict[str, str]]:
    """Attempts to read recent BIST disclosures directly from KAP's public JSON endpoint."""
    items: list[dict[str, str]] = []
    try:
        resp = requests.get(
            "https://www.kap.org.tr/tr/api/disclosures",
            headers={**HEADERS, "Accept": "application/json"},
            timeout=5,
        )
        if resp.status_code != 200:
            return []
        data = resp.json()
        if not isinstance(data, list):
            return []
        for entry in data[:15]:
            basic = entry.get("basic", {}) if isinstance(entry, dict) else {}
            stock_codes = basic.get("stockCodes") or ""
            company = basic.get("companyName") or ""
            title = basic.get("title") or ""
            summary = basic.get("summary") or ""
            disc_index = basic.get("disclosureIndex")
            pub_date = basic.get("publishDate") or ""
            if not title or not disc_index:
                continue
            full_title = f"KAP ({stock_codes or company}): {title}".strip()
            link = f"https://www.kap.org.tr/tr/Bildirim/{disc_index}"
            items.append(
                {
                    "source": "KAP Resmi",
                    "title": full_title,
                    "link": link,
                    "published": str(pub_date),
                    "summary": f"Şirket: {company} ({stock_codes})\nBaşlık: {title}\nÖzet: {summary}",
                }
            )
    except Exception as exc:
        print(f"[KAP direct skip] {exc}")
    return items


def is_entry_fresh(entry: Any, max_age_hours: int) -> bool:
    """Drops recycled/stale articles older than max_age_hours."""
    parsed_time = getattr(entry, "published_parsed", None) or getattr(entry, "updated_parsed", None)
    if not parsed_time:
        return True
    try:
        pub_ts = calendar.timegm(parsed_time)
        age_hours = (time.time() - pub_ts) / 3600.0
        return age_hours <= max_age_hours
    except Exception:
        return True


def fetch_all_items(skip_age_check: bool = False) -> list[dict[str, str]]:
    collected: list[dict[str, str]] = []
    collected.extend(fetch_kap_direct())

    now_tr = datetime.now(TR_TZ)
    max_age = compute_max_news_age_hours(now_tr)
    stale_dropped = 0

    for source_name, feed_url in RSS_FEEDS:
        try:
            resp = requests.get(feed_url, headers=HEADERS, timeout=12)
            if resp.status_code != 200:
                print(f"[RSS skip {resp.status_code}] {source_name}")
                continue
            parsed = feedparser.parse(resp.content)
            for entry in parsed.entries[:10]:
                if (not skip_age_check) and (not is_entry_fresh(entry, max_age)):
                    stale_dropped += 1
                    continue
                title = clean_html(getattr(entry, "title", "") or "")
                link = (getattr(entry, "link", "") or "").strip()
                summary = clean_html(getattr(entry, "summary", "") or getattr(entry, "description", "") or "")
                published = getattr(entry, "published", "") or getattr(entry, "updated", "") or ""
                if not title or not link:
                    continue
                collected.append(
                    {
                        "source": source_name,
                        "title": title,
                        "link": link,
                        "published": published,
                        "summary": summary,
                    }
                )
        except Exception as exc:
            print(f"[RSS error] {source_name}: {exc}")

    if stale_dropped:
        print(f"Bayat olduğu için elenen eski haber sayısı (son işlem günü penceresi {max_age} saat üstü): {stale_dropped}")
    return collected


DIRECT_BODY_SOURCES = {
    "Bloomberg HT",
    "CNBC-e",
    "Ekonomim",
    "Dünya",
    "Investing TR Ekonomi",
    "Investing TR Borsa",
    "Investing TR Emtia",
    "Investing TR Döviz",
    "Investing Global Markets",
    "Investing Global Economy",
    "Investing Global Emtia",
    "Investing Global Döviz",
    "Investing Global Kripto",
    "CNBC Markets",
}

PREFERRED_GEMINI_MODELS = [
    "gemini-3.6-flash",
    "gemini-3.5-flash",
    "gemini-3.8-flash",
    "gemini-3.7-flash",
    "gemini-flash-latest",
    "gemini-3.6-pro",
    "gemini-3.5-pro",
    "gemini-pro-latest",
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
]

EXCLUDED_MODEL_TOKENS = (
    "image",
    "audio",
    "tts",
    "embedding",
    "vision",
    "live",
    "native",
    "computer",
    "robotics",
    "aqa",
    "gemini-2.",
    "gemini-1.",
)

URL_REGEX = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)
STANDALONE_TAGS_LINE = re.compile(r"^(?:[$#][A-Za-z0-9_ÇĞİÖŞÜçğıöşü]+(?:\s+|$))+$")
MAX_INBOX_PER_RUN = 5


def clean_draft_text(text: str, ensure_disclaimer: bool = True) -> str:
    """Fixes accidental (%TICKER) typos, strips accidental markdown/em-dashes/stray bottom tags, and ensures disclaimer."""
    cleaned = (text or "").strip()
    if not cleaned:
        return ""
    cleaned = cleaned.replace("—", " - ")
    # Fix model typo like (%NVDA) -> ($NVDA) without touching percentages like (%28)
    cleaned = re.sub(r"\(%([A-Z]{1,6})\)", r"($\1)", cleaned)
    # Strip accidental Markdown bold/headers if a fallback model emits them
    cleaned = re.sub(r"\*\*(.+?)\*\*", r"\1", cleaned)
    cleaned = re.sub(r"(?m)^#{1,4}\s+", "", cleaned)
    lines = cleaned.splitlines()
    while lines:
        last = lines[-1].strip()
        if not last:
            lines.pop()
            continue
        if STANDALONE_TAGS_LINE.match(last):
            lines.pop()
            continue
        break
    final_text = "\n".join(lines).strip()
    if ensure_disclaimer and final_text and "yatırım tavsiyesi değildir" not in final_text.lower():
        final_text = f"{final_text}\n\nYatırım tavsiyesi değildir."
    return final_text


def local_priority_score(item: dict[str, str]) -> int:
    # Only match keywords against article title & summary, never the RSS feed label
    text = f"{item['title']} {item['summary']}".lower()
    if any(bad in text for bad in NOISE_KEYWORDS):
        return -10
    score = 0
    if item["source"] == "KAP Resmi":
        score += 6
    elif item["source"] in DIRECT_BODY_SOURCES:
        score += 5
    elif "news.google.com" in item["link"] and len(item["summary"]) < 140:
        score -= 2
    if item["source"] in ("Bloomberg HT", "CNBC-e", "Investing TR Borsa", "Investing TR Ekonomi"):
        score += 2
    if any(
        k in text
        for k in ("viop", "vıop", "akşam seansı", "devre kesici", "bist 100 güne", "bist 100 günü")
    ):
        score += 4
    for kw in PRIORITY_KEYWORDS:
        if kw in text:
            score += 2
    return score


def discover_gemini_models(api_key: str) -> list[str]:
    """Queries Gemini ListModels once to pick currently active text models (Full Flash -> Pro -> Lite)."""
    url = "https://generativelanguage.googleapis.com/v1beta/models"
    try:
        resp = requests.get(
            url,
            headers={"x-goog-api-key": api_key},
            params={"pageSize": 100},
            timeout=15,
        )
        if resp.status_code != 200:
            print(f"[Gemini ListModels HTTP {resp.status_code}] {resp.text[:250]}")
            return PREFERRED_GEMINI_MODELS[:]

        available: set[str] = set()
        for m in resp.json().get("models", []):
            methods = m.get("supportedGenerationMethods") or []
            if "generateContent" not in methods:
                continue
            name = (m.get("name") or "").removeprefix("models/")
            if name:
                available.add(name)

        ordered = [m for m in PREFERRED_GEMINI_MODELS if m in available]
        extras = sorted(
            (
                m
                for m in available
                if m not in ordered
                and "gemini" in m.lower()
                and ("flash" in m.lower() or "pro" in m.lower())
                and not any(tok in m.lower() for tok in EXCLUDED_MODEL_TOKENS)
            ),
            reverse=True,
        )
        ordered.extend(extras)

        selected = ordered[:10] if ordered else PREFERRED_GEMINI_MODELS[:]
        print(f"Aktif Gemini model adayları: {selected}")
        return selected
    except Exception as exc:
        print(f"[Gemini ListModels error] {exc}")
        return PREFERRED_GEMINI_MODELS[:]


def call_gemini(
    item: dict[str, str],
    body_text: str,
    api_key: str,
    models: list[str],
    manual_request: bool = False,
) -> dict[str, Any] | None:
    now_tr = datetime.now(TR_TZ)
    market_ctx = build_market_status_context(now_tr)
    now_tr_str = now_tr.strftime("%Y-%m-%d %H:%M TR")
    content_block = item["summary"]
    if body_text:
        content_block = f"{item['summary']}\n\nTam Metin Özeti:\n{body_text}"

    extra_note = ""
    if manual_request:
        extra_note = (
            "\n\nKULLANICI ÖZEL İSTEĞİ: Kullanıcı bu linki veya metni özellikle X Premium gönderisine "
            "çevirmeni istedi. ASLA kuru bir haber ajansı özeti gibi yazma; sakin, doğal konuşma Türkçesiyle anlat. "
            "Kapalı piyasa / hafta sonu kuralına, teyit kuralına, spek hisse kilidine ve yasaklı klişelere sıkı uy. "
            "Yabancı terimleri günlük Türkçeyle aç, varsa basit oran/cep hesabını yap, karşı risk/eksik tarafı ekle, "
            "en alta tek başına $NVDA/#BIST100 koyma ve sona 'Yatırım tavsiyesi değildir.' ekle. "
            "Yalnızca tazelik ve önem puanı filtresi kullanıcı isteği için esnetilir; spek hisse ve teyit kuralı asla esnetilmez."
        )

    user_message = (
        f"Bugünün Tarihi ve Piyasa Durumu: {market_ctx}\n"
        f"<kaynak_veri>\n"
        f"Kaynak Adı: {item['source']}\n"
        f"Kaynak Linki: {item['link']}\n"
        f"Tarih/Saat: {item['published'] or now_tr_str}\n"
        f"Başlık: {item['title']}\n"
        f"İçerik:\n{content_block}\n"
        f"</kaynak_veri>{extra_note}"
    )

    payload = {
        "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
        "contents": [{"role": "user", "parts": [{"text": user_message}]}],
        "generationConfig": {
            "temperature": 0.65,
            "responseMimeType": "application/json",
        },
    }

    req_headers = {
        "x-goog-api-key": api_key,
        "Content-Type": "application/json",
    }

    for model in list(models):
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        try:
            resp = requests.post(url, headers=req_headers, json=payload, timeout=28)
            if resp.status_code == 429:
                print(f"[Gemini 429 rate limit on {model}] {resp.text[:200]}")
                time.sleep(5)
                continue
            if resp.status_code != 200:
                print(f"[Gemini HTTP {resp.status_code} on {model}] {resp.text[:250]}")
                continue

            data = resp.json()
            candidates = data.get("candidates") or []
            if not candidates:
                print(f"[Gemini empty candidates on {model}] {str(data.get('promptFeedback', ''))[:200]}")
                continue

            parts = candidates[0].get("content", {}).get("parts") or []
            text_parts = [
                p.get("text", "")
                for p in parts
                if isinstance(p, dict) and p.get("text") and not p.get("thought")
            ]
            text = "\n".join(text_parts).strip()
            if not text:
                print(f"[Gemini empty text on {model}] finishReason={candidates[0].get('finishReason')}")
                continue

            # Strip accidental markdown code fences if present
            text = re.sub(r"^```(?:json)?\s*", "", text)
            text = re.sub(r"\s*```$", "", text)
            parsed = json.loads(text)
            if isinstance(parsed, dict) and parsed.get("x_gonderisi"):
                parsed["x_gonderisi"] = clean_draft_text(str(parsed["x_gonderisi"]))
            # Promote the healthy non-lite model to index 0 for remaining items in this run
            if model in models and models[0] != model and "lite" not in model.lower():
                models.remove(model)
                models.insert(0, model)
            return parsed
        except Exception as exc:
            print(f"[Gemini parse/req error on {model}] {exc}")
    return None


def send_telegram(token: str, chat_id: str, text: str, disable_preview: bool = True) -> bool:
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    try:
        resp = requests.post(
            url,
            json={
                "chat_id": chat_id,
                "text": text[:4090],
                "disable_web_page_preview": disable_preview,
            },
            timeout=15,
        )
        if resp.status_code != 200:
            print(f"[Telegram HTTP {resp.status_code}] {resp.text[:300]}")
            return False
        return True
    except Exception as exc:
        print(f"[Telegram error] {exc}")
        return False


def fetch_telegram_updates(token: str, last_update_id: int) -> list[dict[str, Any]]:
    url = f"https://api.telegram.org/bot{token}/getUpdates"
    params: dict[str, Any] = {
        "timeout": 1,
        "allowed_updates": '["message"]',
    }
    if last_update_id > 0:
        params["offset"] = last_update_id + 1
    try:
        resp = requests.get(url, params=params, timeout=15)
        if resp.status_code != 200:
            print(f"[Telegram getUpdates HTTP {resp.status_code}] {resp.text[:200]}")
            return []
        data = resp.json()
        if not data.get("ok"):
            return []
        return list(data.get("result") or [])
    except Exception as exc:
        print(f"[Telegram getUpdates error] {exc}")
        return []


def process_telegram_inbox(
    tg_token: str,
    tg_chat_id: str,
    gemini_key: str,
    gemini_models: list[str],
    last_update_id: int,
) -> tuple[int, int]:
    """Reads user-sent links or news text from Telegram and turns them into X Premium drafts."""
    updates = fetch_telegram_updates(tg_token, last_update_id)
    if not updates:
        return last_update_id, 0

    now_ts = int(time.time())
    first_init = last_update_id == 0
    new_last_id = last_update_id
    handled = 0

    for upd in updates:
        uid = int(upd.get("update_id") or 0)
        if uid > new_last_id:
            new_last_id = uid

        msg = upd.get("message") or {}
        chat = msg.get("chat") or {}
        # Security: only process messages from the owner's Telegram chat
        if str(chat.get("id", "")) != str(tg_chat_id):
            continue

        msg_date = int(msg.get("date") or 0)
        # On first boot of inbox feature, skip stale pre-setup messages (>1h old)
        if first_init and msg_date and (now_ts - msg_date) > 3600:
            continue

        raw_text = (msg.get("text") or msg.get("caption") or "").strip()
        if not raw_text:
            continue

        lower = raw_text.lower()
        if lower in ("/start", "/help", "yardım", "yardim", "merhaba", "selam"):
            send_telegram(
                tg_token,
                tg_chat_id,
                (
                    "Bana yerli veya yabancı herhangi bir haber linki ya da doğrudan haber metni "
                    "yapıştırabilirsin. En geç 15 dakika içinde senin tarzında X gönderisine çevirip geri atacağım."
                ),
            )
            continue

        if handled >= MAX_INBOX_PER_RUN:
            continue

        urls = URL_REGEX.findall(raw_text)
        extra_user_note = URL_REGEX.sub("", raw_text).strip()

        if urls:
            target_url = urls[0].rstrip(".,);]")
            print(f"[Telegram İstek] Link okunuyor: {target_url}")
            details = fetch_article_details(target_url)
            combined_body = details["body"]
            if extra_user_note:
                combined_body = f"Kullanıcı Notu: {extra_user_note}\n\n{combined_body}".strip()

            if not details["body"] and len(details["summary"]) < 100 and len(extra_user_note) < 40:
                send_telegram(
                    tg_token,
                    tg_chat_id,
                    (
                        f"Gönderdiğin linkin içeriğini site engellediği için okuyamadım ({details['domain']}). "
                        f"Ücretli veya bot korumalı bir sayfa olabilir.\n\n"
                        f"Haberin metnini kopyalayıp doğrudan buraya yapıştırırsan hemen X gönderisine çeviririm."
                    ),
                )
                handled += 1
                continue

            item = {
                "source": f"Senin Linkin ({details['domain']})",
                "title": details["title"] or extra_user_note[:120] or details["domain"],
                "link": target_url,
                "published": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
                "summary": details["summary"] or extra_user_note,
            }
            result = call_gemini(item, combined_body, gemini_key, gemini_models, manual_request=True)
            time.sleep(3)
        else:
            if len(raw_text) < 25:
                send_telegram(
                    tg_token,
                    tg_chat_id,
                    "X gönderisi hazırlayabilmem için bana bir haber linki (yerli/yabancı) veya haber metni yapıştırabilirsin.",
                )
                continue

            print(f"[Telegram İstek] Doğrudan metin işleniyor ({len(raw_text)} karakter)")
            item = {
                "source": "Senin Gönderdiğin Metin",
                "title": raw_text.splitlines()[0][:120],
                "link": "Telegram üzerinden gönderilen metin",
                "published": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
                "summary": raw_text[:600],
            }
            result = call_gemini(item, raw_text[:4500], gemini_key, gemini_models, manual_request=True)
            time.sleep(3)

        handled += 1
        if not result:
            send_telegram(
                tg_token,
                tg_chat_id,
                "Gönderdiğin içeriği şu an yoğunluk nedeniyle işleyemedim. Birkaç dakika sonra tekrar atabilirsin.",
            )
            continue

        draft = (result.get("x_gonderisi") or "").strip()
        durum = result.get("durum", "")
        print(f"  -> [Telegram İstek Sonuç] durum={durum}, taslak_var={bool(draft)}")

        if draft:
            header = (
                f"[ÖZEL İSTEĞİN HAZIR] {item['source']}\n"
                f"{result.get('kisa_baslik', item['title'])}\n\n"
                f"Teyit: {result.get('teyit_notu', 'Gönderdiğin kaynak üzerinden hazırlandı.')}\n"
            )
            if item["link"].startswith("http"):
                header += f"Kaynak: {item['link']}\n"
            header += "\nAşağıdaki mesajı basılı tutup kopyalayarak X'te paylaşabilirsin:"

            if send_telegram(tg_token, tg_chat_id, header):
                time.sleep(0.5)
                send_telegram(tg_token, tg_chat_id, draft)
        else:
            send_telegram(
                tg_token,
                tg_chat_id,
                (
                    f"Gönderdiğin içerikte X gönderisi yazmaya yetecek net veri bulamadım ({durum or 'YETERSIZ_VERI'}). "
                    f"Haberin tam metnini kopyalayıp yapıştırırsan hemen hazırlayabilirim."
                ),
            )

    return new_last_id, handled


def format_tr_num(value: float | None, decimals: int = 2) -> str:
    if value is None:
        return "-"
    formatted = f"{value:,.{decimals}f}"
    return formatted.replace(",", "_").replace(".", ",").replace("_", ".")


def parse_tr_float(raw: str) -> float | None:
    cleaned = re.sub(r"[^0-9,.\-+]", "", raw or "").strip()
    if not cleaned:
        return None
    if "," in cleaned and "." in cleaned:
        cleaned = cleaned.replace(".", "").replace(",", ".")
    elif "," in cleaned:
        cleaned = cleaned.replace(",", ".")
    try:
        return float(cleaned)
    except ValueError:
        return None


def fetch_bloomberght_bist_all() -> dict[str, dict[str, Any]]:
    """Reads verified BIST 100, BIST 30, and XBANK snapshots from Bloomberg HT's /borsa table."""
    found: dict[str, dict[str, Any]] = {}
    targets = ("XU100", "XU030", "XBANK")
    try:
        resp = requests.get("https://www.bloomberght.com/borsa", headers=HEADERS, timeout=10)
        if resp.status_code != 200:
            print(f"[BloombergHT Borsa HTTP {resp.status_code}]")
            return found
        soup = BeautifulSoup(resp.content, "html.parser")
        now_tr = datetime.now(TR_TZ)
        for row in soup.find_all("tr"):
            cells = [re.sub(r"\s+", " ", c.get_text(" ", strip=True)) for c in row.find_all(["td", "th"])]
            if len(cells) < 3:
                continue
            head = cells[0].upper()
            for code in targets:
                if code in head and code not in found:
                    price = parse_tr_float(cells[1])
                    pct = parse_tr_float(cells[2])
                    if price is not None and pct is not None:
                        prev_close = price / (1.0 + pct / 100.0) if (1.0 + pct / 100.0) != 0 else price
                        found[code] = {
                            "symbol": f"{code}.IS",
                            "price": price,
                            "prev_close": prev_close,
                            "open": None,
                            "day_high": None,
                            "day_low": None,
                            "pct": pct,
                            "dt_tr": now_tr,
                            "date_str": "",
                            "time_str": now_tr.strftime("%H:%M"),
                            "source": "Bloomberg HT",
                        }
    except Exception as exc:
        print(f"[BloombergHT Borsa error] {exc}")
    return found


def fetch_yahoo_quote(symbol: str) -> dict[str, Any] | None:
    """Optional fallback quote fetcher from Yahoo Finance chart API."""
    yahoo_headers = {
        **HEADERS,
        "Accept": "application/json,text/plain,*/*",
        "Referer": "https://finance.yahoo.com/",
    }
    for host in ("query2.finance.yahoo.com", "query1.finance.yahoo.com"):
        url = f"https://{host}/v8/finance/chart/{symbol}"
        try:
            resp = requests.get(
                url,
                headers=yahoo_headers,
                params={"interval": "15m", "range": "1d"},
                timeout=8,
            )
            if resp.status_code != 200:
                continue
            result_list = resp.json().get("chart", {}).get("result") or []
            if not result_list:
                continue
            chart = result_list[0]
            meta = chart.get("meta") or {}
            price = meta.get("regularMarketPrice")
            market_ts = meta.get("regularMarketTime")
            prev_close = meta.get("regularMarketPreviousClose") or meta.get("previousClose") or meta.get("chartPreviousClose")
            if not price or not prev_close or not market_ts:
                continue

            price_f = float(price)
            prev_f = float(prev_close)
            pct = ((price_f - prev_f) / prev_f) * 100.0
            dt_tr = datetime.fromtimestamp(int(market_ts), tz=TR_TZ)
            return {
                "symbol": symbol,
                "price": price_f,
                "prev_close": prev_f,
                "open": float(meta["regularMarketOpen"]) if meta.get("regularMarketOpen") else None,
                "day_high": float(meta["regularMarketDayHigh"]) if meta.get("regularMarketDayHigh") else None,
                "day_low": float(meta["regularMarketDayLow"]) if meta.get("regularMarketDayLow") else None,
                "pct": pct,
                "dt_tr": dt_tr,
                "date_str": dt_tr.strftime("%Y-%m-%d"),
                "time_str": dt_tr.strftime("%H:%M"),
                "source": "Yahoo Finance",
            }
        except Exception:
            continue
    return None


def collect_related_bist_headlines(all_items: list[dict[str, str]], limit: int = 5) -> str:
    relevant: list[str] = []
    seen_titles: set[str] = set()
    for it in all_items:
        text = f"{it['title']} {it['summary']}".lower()
        if any(k in text for k in ("bist", "borsa", "viop", "vıop", "banka", "tcmb", "enflasyon", "kap", "hisse", "faiz")):
            title = it["title"].strip()
            if title and title not in seen_titles:
                seen_titles.add(title)
                relevant.append(f"- ({it['source']}) {title}")
                if len(relevant) >= limit:
                    break
    return "\n".join(relevant)


def _extract_numeric(obj: Any, keys: tuple[str, ...]) -> float | None:
    if isinstance(obj, (int, float)):
        val_f = float(obj)
        return None if val_f != val_f else val_f
    if isinstance(obj, dict):
        lower_map = {str(k).lower(): v for k, v in obj.items()}
        for k in keys:
            val = lower_map.get(k)
            if val is not None:
                if isinstance(val, (int, float)):
                    val_f = float(val)
                    if val_f == val_f:
                        return val_f
                else:
                    parsed = parse_tr_float(str(val))
                    if parsed is not None and parsed == parsed:
                        return parsed
    return None


def fetch_borsapy_viop_and_fx() -> dict[str, Any]:
    """Fetches verified Turkish market data (VIOP BIST 30 futures, USD/EUR, gold, silver, Brent) via borsapy."""
    snapshot: dict[str, Any] = {"viop": None, "fx": {}}
    try:
        import borsapy as bp  # type: ignore
    except Exception as exc:
        print(f"[borsapy skip] {exc}")
        return snapshot

    # 1) VIOP BIST 30 Active Front-Month Index Futures (İş Yatırım via borsapy)
    try:
        viop_client = bp.VIOP()
        df = getattr(viop_client, "index_futures", None)
        if df is not None and len(df) > 0:
            rows = df.to_dict(orient="records") if hasattr(df, "to_dict") else []
            xu030_rows = [
                r
                for r in rows
                if str(r.get("code") or "").upper().startswith("F_XU030")
            ]
            if not xu030_rows:
                xu030_rows = [
                    r
                    for r in rows
                    if "XU030" in " ".join(str(v) for v in r.values()).upper()
                    and not str(r.get("code") or "").upper().endswith("N1")
                ]
            chosen = None
            if xu030_rows:
                chosen = max(
                    xu030_rows,
                    key=lambda r: _extract_numeric(r, ("volume_qty", "volume_tl", "volume")) or 0.0,
                )
            elif rows:
                chosen = rows[0]
            if chosen:
                price = _extract_numeric(
                    chosen,
                    ("price", "last", "last_price", "close", "son", "fiyat", "settlement"),
                )
                pct = _extract_numeric(
                    chosen,
                    ("change_pct", "change_percent", "pct_change", "daily_change_pct", "change", "degisim", "fark_yuzde"),
                )
                code = str(chosen.get("code") or chosen.get("contract") or "VİOP BIST 30").strip()
                if price is not None:
                    snapshot["viop"] = {
                        "code": code,
                        "price": price,
                        "pct": pct if pct is not None else 0.0,
                        "source": "borsapy / İş Yatırım",
                    }
                else:
                    print(f"[borsapy VIOP schema] cols={list(chosen.keys())} sample={str(chosen)[:220]}")
    except Exception as exc:
        print(f"[borsapy VIOP skip] {exc}")

    # 2) Verified Turkish FX, Gold & Commodities (doviz.com via borsapy)
    fx_targets = (
        ("USD", "Dolar/TL"),
        ("EUR", "Euro/TL"),
        ("gram-altin", "Gram Altın (TL)"),
        ("XAG-USD", "Ons Gümüş (USD)"),
        ("BRENT", "Brent Petrol (USD)"),
    )
    for sym, label in fx_targets:
        try:
            cur = bp.FX(sym).current
            price = _extract_numeric(cur, ("last", "selling", "buying", "price", "close"))
            pct = _extract_numeric(cur, ("change_percent", "change_pct", "change", "daily_change"))
            if pct is None and price is not None:
                open_px = _extract_numeric(cur, ("open",))
                if open_px and open_px > 0:
                    pct = ((price - open_px) / open_px) * 100.0
            if price is not None:
                snapshot["fx"][sym] = {
                    "label": label,
                    "price": price,
                    "pct": pct,
                }
            else:
                print(f"[borsapy FX schema {sym}] {type(cur).__name__}: {str(cur)[:180]}")
        except Exception as exc:
            print(f"[borsapy FX skip {sym}] {exc}")
            continue

    # Concise diagnostic log
    parts = []
    if snapshot["viop"]:
        v = snapshot["viop"]
        vs = "+" if v["pct"] >= 0 else ""
        parts.append(f"VİOP({v['code']})={format_tr_num(v['price'])} ({vs}%{format_tr_num(v['pct'])})")
    for sym in ("USD", "EUR", "gram-altin", "XAG-USD", "BRENT"):
        if sym in snapshot["fx"]:
            f = snapshot["fx"][sym]
            parts.append(f"{f['label']}={format_tr_num(f['price'])}")
    if parts:
        print(f"[borsapy Canlı Veri] {' | '.join(parts)}")
    return snapshot


def _send_market_draft(
    tg_token: str,
    tg_chat_id: str,
    gemini_key: str,
    gemini_models: list[str],
    event_label: str,
    headline_tag: str,
    data_lines: list[str],
    source_label: str,
    source_url: str,
    time_str: str,
    today_str: str,
) -> int:
    data_packet = "\n".join(data_lines)
    item = {
        "source": f"BIST 100 & VİOP Monitörü ({event_label})",
        "title": f"{event_label}: {headline_tag}",
        "link": source_url,
        "published": f"{today_str} {time_str} TR",
        "summary": data_packet,
    }
    result = call_gemini(item, data_packet, gemini_key, gemini_models, manual_request=True)
    if not result:
        return 0
    draft = (result.get("x_gonderisi") or "").strip()
    if not draft:
        return 0
    header = (
        f"[{event_label}] {headline_tag}\n"
        f"{result.get('kisa_baslik', item['title'])}\n\n"
        f"Kaynak: {source_label} ({time_str} TR)\n"
        f"Aşağıdaki mesajı basılı tutup kopyalayarak X'te paylaşabilirsin:"
    )
    if send_telegram(tg_token, tg_chat_id, header):
        time.sleep(0.5)
        send_telegram(tg_token, tg_chat_id, draft)
        return 1
    return 0


def check_bist_viop_market_events(
    tg_token: str,
    tg_chat_id: str,
    gemini_key: str,
    gemini_models: list[str],
    all_items: list[dict[str, str]],
    market_state: dict[str, Any],
) -> tuple[dict[str, Any], int]:
    """Monitors BIST 100 (Bloomberg HT) and VIOP/FX/Gold (borsapy) opening, sharp moves, and closing."""
    now_tr = datetime.now(TR_TZ)
    today_str = now_tr.strftime("%Y-%m-%d")

    if market_state.get("date") != today_str:
        prev_bist = market_state.get("last_bist100_price") or market_state.get("baseline_price")
        prev_viop = market_state.get("last_viop_price") or market_state.get("viop_baseline_price")
        market_state = {
            "date": today_str,
            "baseline_price": prev_bist,
            "session_active": False,
            "open_sent": False,
            "close_sent": False,
            "last_bist100_price": prev_bist,
            "last_bist100_pct": None,
            "last_move_alert_ts": 0,
            "crossed_levels": [],
            "viop_baseline_price": prev_viop,
            "viop_session_active": False,
            "viop_open_sent": False,
            "last_viop_price": prev_viop,
            "last_viop_move_ts": 0,
            "viop_crossed_levels": [],
        }

    # Skip weekends cleanly (BIST & VIOP closed Sat/Sun)
    if now_tr.weekday() >= 5:
        return market_state, 0

    bht = fetch_bloomberght_bist_all()
    bp_data = fetch_borsapy_viop_and_fx()
    xu100 = bht.get("XU100") or fetch_yahoo_quote("XU100.IS")
    viop = bp_data.get("viop")
    fx_map = bp_data.get("fx") or {}

    hm = now_tr.hour * 60 + now_tr.minute
    time_str = now_tr.strftime("%H:%M")
    sent_count = 0

    def append_supporting_fx_lines(lines: list[str]) -> None:
        for sym in ("USD", "EUR", "gram-altin", "XAG-USD", "BRENT"):
            f = fx_map.get(sym)
            if f:
                pct_part = ""
                if f.get("pct") is not None:
                    fs = "+" if f["pct"] >= 0 else ""
                    pct_part = f" ({fs}%{format_tr_num(f['pct'])})"
                lines.append(f"{f['label']}: {format_tr_num(f['price'])}{pct_part}")

    # --- A) VIOP BIST 30 Futures Monitor (Morning 09:30-09:55 & Sharp Moves 09:35-22:55 TR) ---
    if viop:
        v_sign = "+" if viop["pct"] >= 0 else ""
        if market_state.get("viop_baseline_price") is None:
            market_state["viop_baseline_price"] = viop["price"]
            market_state["last_viop_price"] = viop["price"]

        if not market_state.get("viop_session_active"):
            v_base = float(market_state["viop_baseline_price"])
            if hm >= 9 * 60 + 30 and abs(viop["price"] - v_base) > 0.01:
                market_state["viop_session_active"] = True

        viop_event = ""
        viop_label = ""
        viop_reason = ""
        if market_state.get("viop_session_active"):
            if (9 * 60 + 30 <= hm <= 9 * 60 + 55) and not market_state.get("viop_open_sent"):
                viop_event = "VIOP_ACILIS"
                viop_label = "VİOP SABAH AÇILIŞ"
                market_state["viop_open_sent"] = True
            elif 9 * 60 + 35 <= hm <= 22 * 60 + 55:
                now_ts = int(time.time())
                v_cool = (now_ts - int(market_state.get("last_viop_move_ts") or 0)) >= 45 * 60
                v_prev = market_state.get("last_viop_price")
                v_step = ((viop["price"] - float(v_prev)) / float(v_prev) * 100.0) if v_prev else 0.0
                v_crossed = list(market_state.get("viop_crossed_levels") or [])
                v_new_lvl = ""
                for level in (2, 3, 4, 5):
                    if viop["pct"] >= level and f"+{level}" not in v_crossed:
                        v_new_lvl = f"+%{level}"
                        v_crossed.append(f"+{level}")
                    elif viop["pct"] <= -level and f"-{level}" not in v_crossed:
                        v_new_lvl = f"-%{level}"
                        v_crossed.append(f"-{level}")
                market_state["viop_crossed_levels"] = v_crossed

                if v_cool and (abs(v_step) >= 1.0 or v_new_lvl):
                    viop_event = "VIOP_ANI_HAREKET"
                    sess = "AKŞAM SEANSI " if hm >= 19 * 60 else ""
                    v_dir = "ANİ YÜKSELİŞ" if (v_step >= 1.0 or viop["pct"] > 0) else "ANİ DÜŞÜŞ"
                    viop_label = f"VİOP {sess}{v_dir}"
                    descs: list[str] = []
                    if abs(v_step) >= 1.0:
                        ss = "+" if v_step >= 0 else ""
                        descs.append(f"Son ölçümde {ss}%{format_tr_num(v_step)} ani hareket")
                    if v_new_lvl:
                        descs.append(f"Günlük değişim {v_new_lvl} eşiğini geçti")
                    viop_reason = " | ".join(descs)
                    market_state["last_viop_move_ts"] = now_ts

            market_state["last_viop_price"] = viop["price"]

        if viop_event:
            v_lines = [
                f"Olay Türü: {viop_label}",
                f"Kaynak: {viop['source']} (15 dk gecikmeli piyasa verisi)",
                f"Veri Saati (TR): {today_str} {time_str}",
                f"VİOP BIST 30 Vadeli ({viop['code']}): {format_tr_num(viop['price'])} puan ({v_sign}%{format_tr_num(viop['pct'])})",
            ]
            if viop_reason:
                v_lines.append(f"Alarm Nedeni: {viop_reason}")
            append_supporting_fx_lines(v_lines)
            headlines = collect_related_bist_headlines(all_items, limit=5)
            if headlines:
                v_lines.append("\nGünün İlgili BIST/VİOP/Ekonomi Başlıkları (yalnızca ilgiliyse ve teyitliyse atıf yap, uydurma):")
                v_lines.append(headlines)
            sent_count += _send_market_draft(
                tg_token,
                tg_chat_id,
                gemini_key,
                gemini_models,
                viop_label,
                f"{viop['code']}: {format_tr_num(viop['price'])} ({v_sign}%{format_tr_num(viop['pct'])})",
                v_lines,
                viop["source"],
                "https://www.bloomberght.com/borsa",
                time_str,
                today_str,
            )

    # --- B) BIST 100 Monitor (Opening 10:00-10:50, Sharp Moves 10:15-18:05, Closing 18:05-18:55 TR) ---
    if not xu100:
        print("[BIST/VİOP Monitör] XU100 verisi alınamadı.")
        return market_state, sent_count

    sign = "+" if xu100["pct"] >= 0 else ""

    if market_state.get("baseline_price") is None:
        market_state["baseline_price"] = xu100["price"]
        market_state["last_bist100_price"] = xu100["price"]
        market_state["last_bist100_pct"] = round(xu100["pct"], 2)

    if not market_state.get("session_active"):
        baseline = float(market_state["baseline_price"])
        if xu100["date_str"] == today_str:
            market_state["session_active"] = True
        elif hm >= 10 * 60 and abs(xu100["price"] - baseline) > 0.01:
            market_state["session_active"] = True

    if not market_state.get("session_active"):
        print(
            f"[BIST/VİOP Monitör] BIST 100={format_tr_num(xu100['price'])} ({sign}%{format_tr_num(xu100['pct'])}) "
            f"[{xu100['source']}] | seans henüz açılmadı veya tatil (referans={format_tr_num(market_state['baseline_price'])})"
        )
        return market_state, sent_count

    event_type = ""
    event_label = ""
    move_reason = ""

    if (10 * 60 <= hm <= 10 * 60 + 50) and not market_state.get("open_sent"):
        event_type = "ACILIS"
        event_label = "BIST 100 AÇILIŞ"
        market_state["open_sent"] = True
    elif (18 * 60 + 5 <= hm <= 18 * 60 + 55) and not market_state.get("close_sent"):
        event_type = "KAPANIS"
        event_label = "BIST 100 KAPANIŞ"
        market_state["close_sent"] = True
    elif 10 * 60 + 15 <= hm <= 18 * 60 + 5:
        now_ts = int(time.time())
        last_alert_ts = int(market_state.get("last_move_alert_ts") or 0)
        cooldown_ok = (now_ts - last_alert_ts) >= 45 * 60

        prev_price = market_state.get("last_bist100_price")
        step_pct = ((xu100["price"] - float(prev_price)) / float(prev_price) * 100.0) if prev_price else 0.0

        crossed = list(market_state.get("crossed_levels") or [])
        newly_crossed = ""
        for level in (2, 3, 4, 5):
            if xu100["pct"] >= level and f"+{level}" not in crossed:
                newly_crossed = f"+%{level}"
                crossed.append(f"+{level}")
            elif xu100["pct"] <= -level and f"-{level}" not in crossed:
                newly_crossed = f"-%{level}"
                crossed.append(f"-{level}")
        market_state["crossed_levels"] = crossed

        if cooldown_ok and (abs(step_pct) >= 1.0 or newly_crossed):
            event_type = "ANI_HAREKET"
            direction = "ANİ YÜKSELİŞ" if (step_pct >= 1.0 or xu100["pct"] > 0) else "ANİ DÜŞÜŞ"
            event_label = f"BIST 100 {direction}"
            parts_desc: list[str] = []
            if abs(step_pct) >= 1.0:
                s_sign = "+" if step_pct >= 0 else ""
                parts_desc.append(f"Son ölçümde {s_sign}%{format_tr_num(step_pct)} ani hareket")
            if newly_crossed:
                parts_desc.append(f"Günlük değişim {newly_crossed} eşiğini geçti")
            move_reason = " | ".join(parts_desc)
            market_state["last_move_alert_ts"] = now_ts

    market_state["last_bist100_price"] = xu100["price"]
    market_state["last_bist100_pct"] = round(xu100["pct"], 2)

    print(
        f"[BIST/VİOP Monitör] BIST 100={format_tr_num(xu100['price'])} ({sign}%{format_tr_num(xu100['pct'])}) "
        f"[{xu100['source']}] @ {xu100['time_str']} TR | tetiklenen={event_type or 'yok'}"
    )

    if not event_type:
        return market_state, sent_count

    xu030 = bht.get("XU030")
    xbank = bht.get("XBANK")

    lines = [
        f"Olay Türü: {event_label}",
        f"Kaynak: {xu100['source']} + borsapy (15 dk gecikmeli piyasa verisi)",
        f"Veri Saati (TR): {today_str} {xu100['time_str']}",
        f"BIST 100 (XU100): {format_tr_num(xu100['price'])} puan ({sign}%{format_tr_num(xu100['pct'])})",
    ]
    if move_reason:
        lines.append(f"Alarm Nedeni: {move_reason}")
    if xu030:
        s30 = "+" if xu030["pct"] >= 0 else ""
        lines.append(f"BIST 30 (XU030): {format_tr_num(xu030['price'])} puan ({s30}%{format_tr_num(xu030['pct'])})")
    if xbank:
        sb = "+" if xbank["pct"] >= 0 else ""
        lines.append(f"Bankacılık Endeksi (XBANK): {format_tr_num(xbank['price'])} puan ({sb}%{format_tr_num(xbank['pct'])})")
    if viop:
        vs = "+" if viop["pct"] >= 0 else ""
        lines.append(f"VİOP BIST 30 Vadeli ({viop['code']}): {format_tr_num(viop['price'])} puan ({vs}%{format_tr_num(viop['pct'])})")
    append_supporting_fx_lines(lines)

    headlines = collect_related_bist_headlines(all_items, limit=5)
    if headlines:
        lines.append("\nGünün İlgili BIST/VİOP/Ekonomi Başlıkları (yalnızca ilgiliyse ve teyitliyse atıf yap, uydurma):")
        lines.append(headlines)

    sent_count += _send_market_draft(
        tg_token,
        tg_chat_id,
        gemini_key,
        gemini_models,
        event_label,
        f"BIST 100: {format_tr_num(xu100['price'])} ({sign}%{format_tr_num(xu100['pct'])})",
        lines,
        xu100["source"],
        "https://www.bloomberght.com/borsa",
        xu100["time_str"],
        today_str,
    )
    return market_state, sent_count


def main() -> int:
    test_mode = os.getenv("TEST_MODE", "").lower() in ("1", "true", "yes") or "--test" in sys.argv
    dry_run = os.getenv("DRY_RUN", "").lower() in ("1", "true", "yes") or "--dry-run" in sys.argv

    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    tg_token = os.getenv("TELEGRAM_TOKEN", "").strip()
    tg_chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()

    if not dry_run and (not gemini_key or not tg_token or not tg_chat_id):
        print("HATA: GEMINI_API_KEY, TELEGRAM_TOKEN ve TELEGRAM_CHAT_ID Secrets tanımlı olmalı.")
        return 1

    seen_list, last_update_id, market_state = load_state()
    seen_set = set(seen_list)
    first_boot = len(seen_list) == 0

    gemini_models: list[str] = []
    if not dry_run:
        gemini_models = discover_gemini_models(gemini_key)
        last_update_id, inbox_handled = process_telegram_inbox(
            tg_token, tg_chat_id, gemini_key, gemini_models, last_update_id
        )
        if inbox_handled:
            print(f"Telegram gelen kutusundan işlenen istek sayısı: {inbox_handled}")

    all_items = fetch_all_items(skip_age_check=test_mode)
    print(f"Toplam {len(all_items)} taze ham haber çekildi.")

    market_alerts = 0
    if dry_run:
        bht = fetch_bloomberght_bist_all()
        if bht.get("XU100"):
            x = bht["XU100"]
            s = "+" if x["pct"] >= 0 else ""
            print(f"[DRY-RUN Bloomberg HT] BIST 100={format_tr_num(x['price'])} ({s}%{format_tr_num(x['pct'])})")
        fetch_borsapy_viop_and_fx()
    else:
        market_state, market_alerts = check_bist_viop_market_events(
            tg_token, tg_chat_id, gemini_key, gemini_models, all_items, market_state
        )

    # Deduplicate inside this batch and against seen.json (both title+url and canonical url)
    now_ts = int(time.time())
    recent_sent_raw = market_state.get("recent_sent") if isinstance(market_state.get("recent_sent"), list) else []
    recent_sent: list[dict[str, Any]] = [
        r for r in recent_sent_raw if isinstance(r, dict) and (now_ts - int(r.get("ts") or 0)) <= 6 * 3600
    ]

    fresh_items: list[tuple[int, str, dict[str, str]]] = []
    batch_hashes: set[str] = set()
    topic_skipped = 0
    for item in all_items:
        h = item_hash(item["title"], item["link"])
        uh = url_hash(item["link"])
        if h in batch_hashes or (uh and uh in batch_hashes):
            continue
        batch_hashes.add(h)
        if uh:
            batch_hashes.add(uh)
        if (not test_mode) and (not dry_run) and (h in seen_set or (uh and uh in seen_set)):
            continue
        score = local_priority_score(item)
        if score < 0:
            continue
        if (not test_mode) and (not dry_run) and is_topic_duplicate(item["title"], recent_sent, now_ts):
            topic_skipped += 1
            continue
        fresh_items.append((score, h, item))

    if topic_skipped:
        print(f"Son 3 saatte benzer konu zaten gönderildiği için atlanan aday sayısı: {topic_skipped}")

    fresh_items.sort(key=lambda x: x[0], reverse=True)
    print(f"Yeni ve filtreyi geçen aday sayısı: {len(fresh_items)}")

    if dry_run:
        for score, _, it in fresh_items[:10]:
            print(f"  [{score}] ({it['source']}) {it['title']} -> {it['link']}")
        return 0

    # Mark all fetched items as seen so old backlog doesn't flood future runs
    for h in batch_hashes:
        if h not in seen_set:
            seen_list.append(h)
            seen_set.add(h)

    if not fresh_items:
        print("Yeni kayda değer haber yok.")
        market_state["recent_sent"] = recent_sent[-30:]
        save_state(seen_list, last_update_id, market_state)
        return 0

    max_calls = 5 if test_mode else (2 if first_boot else MAX_AI_CALLS)
    max_alerts = 1 if test_mode else (1 if first_boot else MAX_ALERTS_PER_RUN)
    min_score = 5 if test_mode else MIN_IMPORTANCE_SCORE

    alerts_sent = 0
    for idx, (local_score, _, item) in enumerate(fresh_items[:max_calls]):
        if alerts_sent >= max_alerts:
            break
        if (not test_mode) and is_topic_duplicate(item["title"], recent_sent, now_ts):
            print(f"Atlandı (aynı turda benzer konu zaten gönderildi): {item['title']}")
            continue
        print(f"Değerlendiriliyor ({idx + 1}/{min(len(fresh_items), max_calls)}): [{local_score}] ({item['source']}) {item['title']}")
        body = fetch_article_text(item["link"])
        result = call_gemini(item, body, gemini_key, gemini_models)
        time.sleep(4)  # Free tier RPM koruması

        if not result:
            continue

        should_post = bool(result.get("paylasilsin_mi"))
        importance = int(result.get("onem_puani") or 0)
        draft = (result.get("x_gonderisi") or "").strip()
        durum = str(result.get("durum", "")).strip()
        teyit_low = str(result.get("teyit_notu") or "").lower()
        print(f"  -> Sonuç: durum={durum}, puan={importance}, paylaş={should_post}")

        if durum in ("SPEK_RISKLI_HISSE", "ESKI_HABER", "TEYIT_EDILEMEDI"):
            continue
        # Hard guard: never publish if model's own verification note says unconfirmed
        if any(w in teyit_low for w in ("doğrulanmadı", "doğrulanmamış", "teyit edilemedi")):
            print("  -> Engellendi: Teyit notunda doğrulanmamış iddia tespit edildi.")
            continue

        if should_post and importance >= min_score and draft:
            header = (
                f"[{importance}/10] {item['source']}\n"
                f"{result.get('kisa_baslik', item['title'])}\n\n"
                f"Teyit: {result.get('teyit_notu', 'Kaynak teyitli.')}\n"
                f"Kaynak: {item['link']}\n\n"
                f"Aşağıdaki mesajı basılı tutup kopyalayarak X'te paylaşabilirsin:"
            )
            if send_telegram(tg_token, tg_chat_id, header):
                time.sleep(0.5)
                send_telegram(tg_token, tg_chat_id, draft)
                alerts_sent += 1
                recent_sent.append(
                    {
                        "ts": int(time.time()),
                        "title": item["title"][:160],
                        "tokens": sorted(tokenize_topic(item["title"])),
                    }
                )

    if test_mode and (alerts_sent + market_alerts) == 0:
        send_telegram(
            tg_token,
            tg_chat_id,
            "Test tamamlandı: Bot kaynakları taradı ancak şu an 5/10 üstü yeni piyasa haberi çıkmadı. Piyasalar açıldığında önemli haberler otomatik düşecek.",
        )

    market_state["recent_sent"] = recent_sent[-30:]
    save_state(seen_list, last_update_id, market_state)
    print(f"Tamamlandı. Telegram'a gönderilen taslak sayısı: {alerts_sent + market_alerts}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
