#!/usr/bin/env python3
"""7/24 Piyasa X Botu: Yerli/yabancı finans kaynaklarını + KAP'ı tarar,
Gemini API ile x-piyasa-yorumcusu kurallarına göre süzer ve Telegram'a onaylı taslak atar.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import feedparser
import requests
from bs4 import BeautifulSoup

from prompt import SYSTEM_PROMPT

STATE_PATH = Path(__file__).parent / "state" / "seen.json"
MAX_SEEN = 600
MAX_AI_CALLS = 5
MAX_ALERTS_PER_RUN = 2
MIN_IMPORTANCE_SCORE = 7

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
    ("Investing TR Ekonomi", "https://tr.investing.com/rss/news_14.rss"),
    ("Investing TR Borsa", "https://tr.investing.com/rss/news_25.rss"),
    ("Investing TR Emtia", "https://tr.investing.com/rss/news_11.rss"),
    (
        "ForInvest",
        "https://news.google.com/rss/search?q=site:foreks.com+when:1d&hl=tr&gl=TR&ceid=TR:tr",
    ),
    (
        "KAP / Hedef Fiyat / Geri Alım",
        'https://news.google.com/rss/search?q=(KAP+OR+"hedef+fiyat"+OR+"geri+alım"+OR+"aracı+kurum"+OR+VİOP)+BIST+when:1d&hl=tr&gl=TR&ceid=TR:tr',
    ),
    (
        "Matriks / Finnet / Resmi Kurumlar",
        'https://news.google.com/rss/search?q=(site:matriksdata.com+OR+site:finnet2000.com+OR+"Resmi+Gazete"+OR+TCMB+OR+SPK+OR+BDDK)+(faiz+OR+vergi+OR+borsa+OR+enflasyon+OR+rezerv)+when:1d&hl=tr&gl=TR&ceid=TR:tr',
    ),
    (
        "CNBC Markets",
        "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=10000664",
    ),
    ("Investing Global Markets", "https://www.investing.com/rss/news_25.rss"),
    ("Investing Global Economy", "https://www.investing.com/rss/news_14.rss"),
    ("Investing Global Emtia", "https://www.investing.com/rss/news_11.rss"),
    ("CoinDesk", "https://www.coindesk.com/arc/outboundfeeds/rss/"),
    (
        "Küresel Bankalar & Ekonomistler",
        'https://news.google.com/rss/search?q=(Reuters+OR+Bloomberg+OR+"Goldman+Sachs"+OR+"JPMorgan"+OR+"Morgan+Stanley"+OR+"Barclays"+OR+"The+Economist")+(Fed+OR+gold+OR+silver+OR+oil+OR+copper+OR+"S%26P+500"+OR+Nasdaq+OR+Bitcoin)+when:1d&hl=en-US&gl=US&ceid=US:en',
    ),
]

PRIORITY_KEYWORDS = [
    "kap",
    "geri alım",
    "geri alim",
    "hedef fiyat",
    "aracı kurum",
    "bilanço",
    "sözleşme",
    "ihale",
    "temettü",
    "bedelsiz",
    "bedelli",
    "yapılandırma",
    "ortak",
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
    "viop",
    "bist",
    "fed",
    "faiz",
    "pce",
    "tahvil",
    "altın",
    "gümüş",
    "bakır",
    "petrol",
    "brent",
    "bitcoin",
    "gold",
    "silver",
    "copper",
    "oil",
    "treasury",
    "inflation",
    "goldman",
    "jpmorgan",
    "morgan stanley",
    "barclays",
    "ubs",
    "bofa",
    "el-erian",
    "economist",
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
    "dolar ne kadar oldu",
    "euro kaç tl",
    "gram altın ne kadar",
]


def load_seen() -> list[str]:
    if not STATE_PATH.exists():
        return []
    try:
        data = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        return list(data.get("seen", []))
    except Exception:
        return []


def save_seen(seen: list[str]) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    trimmed = seen[-MAX_SEEN:]
    STATE_PATH.write_text(
        json.dumps({"seen": trimmed}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def item_hash(title: str, url: str) -> str:
    norm_title = re.sub(r"\s+", " ", title.strip().lower())
    raw = f"{norm_title}|{url.strip()}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def clean_html(text: str) -> str:
    if not text:
        return ""
    soup = BeautifulSoup(text, "html.parser")
    return re.sub(r"\s+", " ", soup.get_text(" ", strip=True)).strip()


def fetch_article_text(url: str) -> str:
    if not url or "news.google.com" in urlparse(url).netloc:
        return ""
    try:
        resp = requests.get(url, headers=HEADERS, timeout=8)
        if resp.status_code != 200 or "text/html" not in resp.headers.get("content-type", ""):
            return ""
        soup = BeautifulSoup(resp.text, "html.parser")
        for tag in soup(["script", "style", "nav", "footer", "header", "aside", "noscript"]):
            tag.decompose()
        paragraphs = [
            re.sub(r"\s+", " ", p.get_text(" ", strip=True))
            for p in soup.find_all("p")
        ]
        good = [p for p in paragraphs if len(p) > 45]
        return "\n".join(good)[:3200]
    except Exception:
        return ""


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


def fetch_all_items() -> list[dict[str, str]]:
    collected: list[dict[str, str]] = []
    collected.extend(fetch_kap_direct())

    for source_name, feed_url in RSS_FEEDS:
        try:
            resp = requests.get(feed_url, headers=HEADERS, timeout=12)
            if resp.status_code != 200:
                print(f"[RSS skip {resp.status_code}] {source_name}")
                continue
            parsed = feedparser.parse(resp.content)
            for entry in parsed.entries[:10]:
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

    return collected


DIRECT_BODY_SOURCES = {
    "Bloomberg HT",
    "CNBC-e",
    "Investing TR Ekonomi",
    "Investing TR Borsa",
    "Investing TR Emtia",
    "Investing Global Markets",
    "Investing Global Economy",
    "Investing Global Emtia",
    "CoinDesk",
    "CNBC Markets",
}

PREFERRED_GEMINI_MODELS = [
    "gemini-3.6-flash",
    "gemini-3.5-flash-lite",
    "gemini-3.5-flash",
    "gemini-3.1-flash-lite",
    "gemini-3.8-flash",
    "gemini-flash-latest",
    "gemini-3.7-flash",
    "gemini-3.0-flash",
    "gemini-2.5-flash",
    "gemini-2.5-flash-lite",
    "gemini-2.0-flash",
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
)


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
    for kw in PRIORITY_KEYWORDS:
        if kw in text:
            score += 2
    return score


def discover_gemini_models(api_key: str) -> list[str]:
    """Queries Gemini ListModels once to pick currently active text Flash models."""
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
            return PREFERRED_GEMINI_MODELS[:6]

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
                and "flash" in m.lower()
                and not any(tok in m.lower() for tok in EXCLUDED_MODEL_TOKENS)
            ),
            reverse=True,
        )
        ordered.extend(extras)

        if not ordered:
            fallback = sorted(
                (
                    m
                    for m in available
                    if "gemini" in m.lower()
                    and not any(tok in m.lower() for tok in EXCLUDED_MODEL_TOKENS)
                ),
                reverse=True,
            )
            ordered.extend(fallback)

        selected = ordered[:5] if ordered else PREFERRED_GEMINI_MODELS[:6]
        print(f"Aktif Gemini model adayları: {selected}")
        return selected
    except Exception as exc:
        print(f"[Gemini ListModels error] {exc}")
        return PREFERRED_GEMINI_MODELS[:6]


def call_gemini(
    item: dict[str, str],
    body_text: str,
    api_key: str,
    models: list[str],
) -> dict[str, Any] | None:
    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    content_block = item["summary"]
    if body_text:
        content_block = f"{item['summary']}\n\nTam Metin Özeti:\n{body_text}"

    user_message = (
        f"<kaynak_veri>\n"
        f"Kaynak Adı: {item['source']}\n"
        f"Kaynak Linki: {item['link']}\n"
        f"Tarih/Saat: {item['published'] or now_str}\n"
        f"Başlık: {item['title']}\n"
        f"İçerik:\n{content_block}\n"
        f"</kaynak_veri>"
    )

    payload = {
        "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
        "contents": [{"role": "user", "parts": [{"text": user_message}]}],
        "generationConfig": {
            "temperature": 0.4,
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
            resp = requests.post(url, headers=req_headers, json=payload, timeout=25)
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
            # Promote the healthy fast model to index 0 for remaining items in this run
            if model in models and models[0] != model:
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


def main() -> int:
    test_mode = os.getenv("TEST_MODE", "").lower() in ("1", "true", "yes") or "--test" in sys.argv
    dry_run = "--dry-run" in sys.argv

    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    tg_token = os.getenv("TELEGRAM_TOKEN", "").strip()
    tg_chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()

    if not dry_run and (not gemini_key or not tg_token or not tg_chat_id):
        print("HATA: GEMINI_API_KEY, TELEGRAM_TOKEN ve TELEGRAM_CHAT_ID Secrets tanımlı olmalı.")
        return 1

    seen_list = load_seen()
    seen_set = set(seen_list)
    first_boot = len(seen_list) == 0

    all_items = fetch_all_items()
    print(f"Toplam {len(all_items)} ham haber çekildi.")

    # Deduplicate inside this batch and against seen.json
    fresh_items: list[tuple[int, str, dict[str, str]]] = []
    batch_hashes: set[str] = set()
    for item in all_items:
        h = item_hash(item["title"], item["link"])
        if h in batch_hashes:
            continue
        batch_hashes.add(h)
        if (not test_mode) and (h in seen_set):
            continue
        score = local_priority_score(item)
        if score >= 0:
            fresh_items.append((score, h, item))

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
        save_seen(seen_list)
        return 0

    gemini_models = discover_gemini_models(gemini_key)

    max_calls = 5 if test_mode else (2 if first_boot else MAX_AI_CALLS)
    max_alerts = 1 if test_mode else (1 if first_boot else MAX_ALERTS_PER_RUN)
    min_score = 5 if test_mode else MIN_IMPORTANCE_SCORE

    alerts_sent = 0
    for idx, (local_score, _, item) in enumerate(fresh_items[:max_calls]):
        if alerts_sent >= max_alerts:
            break
        print(f"Değerlendiriliyor ({idx + 1}/{min(len(fresh_items), max_calls)}): [{local_score}] ({item['source']}) {item['title']}")
        body = fetch_article_text(item["link"])
        result = call_gemini(item, body, gemini_key, gemini_models)
        time.sleep(4)  # Free tier RPM koruması

        if not result:
            continue

        should_post = bool(result.get("paylasilsin_mi"))
        importance = int(result.get("onem_puani") or 0)
        draft = (result.get("x_gonderisi") or "").strip()
        durum = result.get("durum", "")
        print(f"  -> Sonuç: durum={durum}, puan={importance}, paylaş={should_post}")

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

    if test_mode and alerts_sent == 0:
        send_telegram(
            tg_token,
            tg_chat_id,
            "Test tamamlandı: Bot kaynakları taradı ancak şu an 5/10 üstü yeni piyasa haberi çıkmadı. Piyasalar açıldığında önemli haberler otomatik düşecek.",
        )

    save_seen(seen_list)
    print(f"Tamamlandı. Telegram'a gönderilen taslak sayısı: {alerts_sent}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
