"""
CTA ERHAN TERMİNALİ — Nitter Fetch Script v2
==========================================
Nitter RSS üzerinden X (Twitter) hesaplarından tweet çeker.
- 10 instance fallback
- XML parse (feedparser yerine xml.etree)
- Tweet ID deduplication (last_run.json)
- 0 TL — tamamen ücretsiz
"""

import os
import json
import time
import re
from datetime import datetime, timezone
from pathlib import Path
from html import unescape

import requests
import xml.etree.ElementTree as ET

# ============================================================
# AYARLAR
# ============================================================

TARGET_ACCOUNTS = [
    "wayneterprises",
    "JuanJesusMontoy",
    "misterpuertas",
]
# MIRROR_LISTESI_YENILEME_V1 (Reis onayli, 2026-12-22): eski 11 mirror GitHub Actions
# calistirmalarinda (son 5+ run, 2026-12-20/21) hepsi hata verdi (ConnectionError / HTTP 502 /
# HTTP 401 / HTTP 403 / gecersiz RSS) -- kamuya acik nitter aynalarinin cogu X'in 2026 yasal
# baskisi sonucu kapandi. Liste, bu tarihte ayakta oldugu bildirilen aynalarla degistirildi.
# Bu kalici bir cozum DEGIL (aynalar haftalar icinde tekrar olebilir); kalici cozum (resmi X API)
# ayri konu, butce musait oldugunda degerlendirilecek.
NITTER_INSTANCES = [
    "https://xcancel.com",
    "https://nitter.pussthecat.org",
    "https://nitter.nixnet.services",
    "https://nitter.fdn.fr",
    "https://nitter.1d4.us",
    "https://nitter.kavin.rocks",
    "https://nitter.vxempire.xyz",
    "https://nitter.unixfox.eu",
    "https://nitter.eu",
    "https://nitter.ethibox.fr",
    "https://nitter.namazso.eu",
    "https://nitter.mailstation.de",
    "https://nitter.actionsack.com",
]

DATA_DIR = Path("data")
TWEETS_DIR = DATA_DIR / "tweets"
STATE_FILE = DATA_DIR / "last_run.json"

# ============================================================
# YARDIMCI FONKSİYONLAR
# ============================================================

def ensure_dirs():
    TWEETS_DIR.mkdir(parents=True, exist_ok=True)


def load_state() -> dict:
    if STATE_FILE.exists():
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}
    return {}


def save_state(state: dict):
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)


# DUZELTME (2026-12-09, Reis'in talimati): ESKIDEN burada tek bir
# get_working_instance() fonksiyonu vardi -- SADECE wayneterprises'in
# feed'ini test ederek "calisan" bir mirror seciyordu ve o mirror'u
# UCUNE de (Wayne + misterpuertas + JuanJesusMontoy) uyguluyordu. Wayne
# o anda sessizse / rate-limit yemisse / o mirror'da cache'lenmemisse,
# TUM mirror'lar "calismiyor" sayilip [FATAL] ile UC HESAP DA atlaniyordu
# -- digerleri aktif tweet atiyor olsa bile. Reis'in acik talimati:
# "terminalin gonderdigi e mail wayneye bagli olmayacak ... wayne durunca
# neden digerleri dursun ki" -- sistem hicbir TEK hesaba/noktaya bagimli
# olmayacak, otonom calisacak.
#
# YENI TASARIM: health-check hesap bazli degil, HER HESAP KENDI ICIN
# bagimsiz calisir. Her hesap icin mirror listesi sirayla denenir, ilgili
# hesabin feed'i o mirror'da basariyla (HTTP 200 + gecerli XML) donene
# kadar. 0 tweet donmesi BASARISIZLIK sayilmaz (hesap gercekten sessiz
# olabilir) -- sadece HTTP hatasi / timeout / XML parse hatasi basarisiz
# sayilir ve bir sonraki mirror denenir. Bir hesap icin TUM mirror'lar
# basarisiz olsa bile, DIGER hesaplar etkilenmez.

def _try_fetch_from_instance(instance: str, username: str):
    """Tek bir mirror'dan tek bir hesabi cekmeyi dener.
    Donus: (basarili_mi: bool, tweets: list). 0 tweet = basarili (hesap
    sessiz olabilir), sadece HTTP/parse hatasi basarisizliktir."""
    try:
        url = f"{instance}/{username}/rss"
        response = requests.get(
            url,
            timeout=15,
            headers={"User-Agent": "Mozilla/5.0 (CTA-Erhan-Terminal)"},
        )
        if response.status_code != 200:
            print(f"    [SKIP] {instance}: HTTP {response.status_code}")
            return False, []
        if b"<rss" not in response.content[:500]:
            print(f"    [SKIP] {instance}: RSS degil (muhtemelen hata sayfasi)")
            return False, []
        try:
            tweets = _parse_rss(response.content, username)
        except ET.ParseError:
            print(f"    [SKIP] {instance}: XML parse edilemedi")
            return False, []
        print(f"    [OK] {instance}: {len(tweets)} tweet")
        return True, tweets
    except Exception as e:
        print(f"    [SKIP] {instance}: {type(e).__name__}")
        return False, []


def fetch_account_with_fallback(username: str):
    """Bir hesabi, calisan ilk mirror bulunana kadar sirayla dener.
    Donus: (basarili_mi: bool, tweets: list, kullanilan_instance: str|None).
    Bu hesap icin TUM mirror'lar basarisiz olursa basarili_mi=False doner
    ama exception FIRLATMAZ -- caller diger hesaplarla devam eder."""
    print(f"[HESAP] {username}")
    for instance in NITTER_INSTANCES:
        ok, tweets = _try_fetch_from_instance(instance, username)
        if ok:
            return True, tweets, instance
    print(f"  [FAIL] {username}: hicbir mirror'dan cekilemedi (bu calistirmada veri yok, "
          f"digerleri etkilenmez)")
    return False, [], None


def clean_text(text: str) -> str:
    if not text:
        return ""
    text = re.sub(r"<[^>]+>", "", text)
    text = unescape(text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def extract_images(description: str) -> list:
    if not description:
        return []
    urls = re.findall(r'<img\s+src="([^"]+)"', description)
    return [url for url in urls if url]


def _parse_rss(content: bytes, username: str) -> list:
    """RSS XML icerigini tweet listesine cevirir. Gecersiz XML icin
    ET.ParseError FIRLATIR (caller bunu 'bu mirror basarisiz' olarak
    yorumlar)."""
    root = ET.fromstring(content)
    items = root.findall(".//item")

    tweets = []
    for item in items:
        title_elem = item.find("title")
        title = title_elem.text if title_elem is not None else ""

        guid_elem = item.find("guid")
        guid = guid_elem.text if guid_elem is not None else ""

        pubdate_elem = item.find("pubDate")
        pub_date = pubdate_elem.text if pubdate_elem is not None else ""

        link_elem = item.find("link")
        link = link_elem.text if link_elem is not None else ""

        desc_elem = item.find("description")
        description = desc_elem.text if desc_elem is not None else ""

        images = extract_images(description)

        tweet = {
            "id": guid,
            "username": username,
            "text": clean_text(title),
            "url": link,
            "published": pub_date,
            "images": images,
            "collected_at": datetime.now(timezone.utc).isoformat(),
        }
        tweets.append(tweet)

    return tweets


def get_processed_ids(username: str, state: dict) -> set:
    return set(state.get(username, {}).get("processed_ids", []))


def update_state(username: str, new_ids: list, state: dict):
    if username not in state:
        state[username] = {"processed_ids": []}

    existing = set(state[username]["processed_ids"])
    existing.update(new_ids)

    state[username]["processed_ids"] = list(existing)[-500:]
    state[username]["last_update"] = datetime.now(timezone.utc).isoformat()


# ============================================================
# ANA FONKSİYON
# ============================================================

def main():
    print("=" * 60)
    print("CTA ERHAN TERMİNALİ — Nitter Fetch v2")
    print(f"Zaman: {datetime.now(timezone.utc).isoformat()}")
    print("=" * 60)

    ensure_dirs()
    state = load_state()

    all_new_tweets = []
    total_fetched = 0
    total_new = 0
    account_results = {}  # username -> (basarili_mi, kullanilan_instance)

    # DUZELTME (2026-12-09): her hesap BAGIMSIZ cekilir -- biri (orn.
    # Wayne) tum mirror'larda basarisiz olsa bile digerleri (misterpuertas,
    # JuanJesusMontoy) normal sekilde cekilmeye devam eder. Tek bir hesabin
    # basarisizligi artik asla butun calistirmayi durdurmaz.
    for username in TARGET_ACCOUNTS:
        ok, tweets, instance = fetch_account_with_fallback(username)
        account_results[username] = (ok, instance)
        total_fetched += len(tweets)

        if not ok:
            # Bu hesap icin bu turda veri yok -- fail-closed: sessizce
            # atlanir, diger hesaplari ETKILEMEZ.
            time.sleep(1)
            continue

        if not tweets:
            time.sleep(1)
            continue

        processed_ids = get_processed_ids(username, state)
        new_tweets = [t for t in tweets if t["id"] and t["id"] not in processed_ids]

        if new_tweets:
            all_new_tweets.extend(new_tweets)
            update_state(username, [t["id"] for t in new_tweets], state)
            total_new += len(new_tweets)
            print(f"[NEW] {username}: {len(new_tweets)} yeni tweet")
        else:
            print(f"[SAME] {username}: yeni tweet yok")

        time.sleep(1)

    save_state(state)

    if all_new_tweets:
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        output_file = TWEETS_DIR / f"tweets_{timestamp}.json"

        with open(output_file, "w", encoding="utf-8") as f:
            json.dump(all_new_tweets, f, ensure_ascii=False, indent=2)

        print(f"[SAVE] {output_file}: {len(all_new_tweets)} tweet")

    print("=" * 60)
    print(f"Toplam çekilen: {total_fetched}")
    print(f"Yeni: {total_new}")
    for username, (ok, instance) in account_results.items():
        durum = f"OK ({instance})" if ok else "VERI YOK (bu turda hicbir mirror calismadi)"
        print(f"  {username}: {durum}")
    basarisiz = [u for u, (ok, _) in account_results.items() if not ok]
    if basarisiz:
        print(f"[UYARI] Bu hesaplar icin veri cekilemedi: {', '.join(basarisiz)} "
              f"-- digerleri etkilenmedi, pipeline normal devam ediyor.")
    print("=" * 60)


if __name__ == "__main__":
    main()
