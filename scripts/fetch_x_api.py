"""
CTA ERHAN TERMINALI -- Resmi X (Twitter) API v2 Fetch Script
==============================================================
Nitter mirror'larinin tukenmesi (bkz. fetch_nitter.py'deki
MIRROR_LISTESI_YENILEME_V1 notu, 2026-12-22) ve ucretli-ama-gayriresmi
twitterapi.io'nun da 19 Aralik 2026'da KALICI OLARAK KAPANMASI uzerine
(ikisi de ayni hafta icinde tukendi -- gayriresmi/ucretli ucuncu parti X
veri kaynaklarinin ne kadar kirilgan oldugunun kaniti), Reis'in onayiyla
resmi X API v2'ye gecildi (X_API_V2_GECIS_V1).

MALIYET OPTIMIZASYONU (Reis'in acik talimati, kritik):
  1. user_id COZUMLEME BIR KEZ yapilir ve data/x_api_user_ids.json'a
     kaydedilir -- her calistirmada tekrar /users/by cagrisi YAPILMAZ
     (ekstra $0.010/kullanici ucreti yakmamak icin).
  2. SADECE GET /2/users/:id/tweets kullanilir, since_id ile SADECE
     yeni tweet'ler cekilir -- bos yanit ucretsizdir, donen her tweet
     $0.005'tir.
  3. expansions= gibi ekstra obje donduren parametreler ACILMAZ (maliyeti
     katlar); sadece tweet.fields=created_at,text istenir.
  4. Fail-closed: 401/402/429/ag hatasinda since_id state'i BOZULMAZ
     (bir sonraki calistirma ayni noktadan tekrar dener), durum acikca
     loglanir, hata sessizce yutulmaz ama diger hesaplari da DURDURMAZ.

CIKTI FORMATI: fetch_nitter.py ile AYNI semaya yazar (data/tweets/tweets_*.json
-- id/username/text/url/published/images/collected_at) boylece
analyze_tweets.py / build_evidence_pool.py hicbir degisiklik gerektirmeden
bu kaynaktan gelen tweet'leri de isler. State dosyalari Nitter'in
data/last_run.json'undan AYRIDIR (data/x_api_user_ids.json,
data/x_api_since_id.json) -- iki script birbirinin durumunu BOZMAZ, ikisi
de ayni anda (gecis donemi) calisabilir.
"""

import os
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import requests

try:
    from dotenv import load_dotenv
    load_dotenv()  # Yerel/manuel test icin. GitHub Actions'ta .env dosyasi
    # yok (gitignore'da) -- bu yuzden burada no-op olur, bulut davranisini
    # ETKILEMEZ; secrets.X_BEARER_TOKEN zaten env'e GHA tarafindan enjekte edilir.
except ImportError:
    pass

# ============================================================
# AYARLAR
# ============================================================

TARGET_ACCOUNTS = [
    "wayneterprises",
    "JuanJesusMontoy",
    "misterpuertas",
]

X_BEARER_TOKEN = (os.environ.get("X_BEARER_TOKEN") or "").strip() or None
# GUVENLIK (2026-12-22, canli test sirasinda bulundu): .env Windows/CRLF
# ile kaydedildiginde satir sonu \r token'a karisiyordu, requests bunu
# "Invalid leading whitespace/return character" hatasiyla reddediyordu --
# .strip() bu sinifa giren tum bosluk/CR/LF karakterlerini temizler.

API_BASE = "https://api.twitter.com/2"
REQUEST_TIMEOUT = 15

DATA_DIR = Path("data")
TWEETS_DIR = DATA_DIR / "tweets"
USER_ID_CACHE_FILE = DATA_DIR / "x_api_user_ids.json"
SINCE_ID_STATE_FILE = DATA_DIR / "x_api_since_id.json"

# X API'nin izin verdigi minimum 5; biz 10 aliyoruz (bir saatlik pencerede
# makul bir tavan -- since_id zaten eskileri elemis olur, maliyet
# max_results'a degil GERCEKTEN DONEN tweet sayisina gore hesaplanir).
MAX_RESULTS = 10


def ensure_dirs():
    TWEETS_DIR.mkdir(parents=True, exist_ok=True)


def load_json(path):
    if path.exists():
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}
    return {}


def save_json(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def _auth_headers():
    return {"Authorization": f"Bearer {X_BEARER_TOKEN}"}


# ============================================================
# ADIM 1 -- user_id COZUMLEME (BIR KEZ, cache'lenir)
# ============================================================

def resolve_user_ids(usernames):
    """Verilen kullanici adlarini numeric user_id'ye cevirir, TEK bir
    /users/by cagrisiyla (batch). Bu fonksiyon SADECE cache'de eksik
    olan kullanicilar icin cagrilir (maliyet optimizasyonu)."""
    if not usernames:
        return {}
    url = f"{API_BASE}/users/by"
    params = {"usernames": ",".join(usernames)}
    try:
        resp = requests.get(
            url, headers=_auth_headers(), params=params, timeout=REQUEST_TIMEOUT
        )
    except Exception as e:
        # GUVENLIK: {e} BASILMAZ -- bazi istek hatalarinda (ornegin gecersiz
        # header) exception mesaji Authorization header'inin (token dahil)
        # TAMAMINI icerebiliyor (canli testte bu sekilde bulundu). Sadece
        # hata TIPI loglanir, token asla terminale/log'a yazilmaz.
        print(f"  [FAIL] user_id cozumleme: {type(e).__name__} (detay gizlendi -- olasi token sizintisi onlemi)")
        return {}

    if resp.status_code != 200:
        print(f"  [FAIL] user_id cozumleme: HTTP {resp.status_code} - {resp.text[:200]}")
        return {}

    try:
        body = resp.json()
    except Exception:
        print("  [FAIL] user_id cozumleme: JSON parse edilemedi")
        return {}

    result = {}
    for u in body.get("data", []):
        uname = u.get("username")
        uid = u.get("id")
        if uname and uid:
            result[uname] = uid

    missing = [u for u in usernames if u not in result]
    if missing:
        print(f"  [UYARI] user_id bulunamadi: {', '.join(missing)} "
              f"(hesap adi yanlis/suspended olabilir)")

    return result


def get_user_ids():
    """Cache'den okur, eksik olanlari cozup cache'i gunceller. Zaten
    cozulmus kullanicilar icin HICBIR API cagrisi yapilmaz (maliyet
    optimizasyonu, Reis'in acik talimati)."""
    cache = load_json(USER_ID_CACHE_FILE)
    missing = [u for u in TARGET_ACCOUNTS if u not in cache]

    if missing:
        print(f"[USER_ID] Cache'de eksik: {', '.join(missing)} -- cozuluyor...")
        resolved = resolve_user_ids(missing)
        if resolved:
            cache.update(resolved)
            save_json(USER_ID_CACHE_FILE, cache)
            print(f"[USER_ID] Cache guncellendi: {list(resolved.keys())}")
    else:
        print("[USER_ID] Tum hesaplar zaten cache'de, ek API cagrisi yok.")

    return cache


# ============================================================
# ADIM 2 -- TWEET CEKME (since_id ile, SADECE yeni tweet'ler)
# ============================================================

def fetch_new_tweets(username, user_id, since_id):
    """Tek bir hesabin yeni tweet'lerini ceker.
    Donus: (basarili_mi: bool, tweets: list[dict], yeni_since_id: str|None).
    HTTP/ag hatasinda basarili_mi=False doner, since_id DEGISTIRILMEDEN
    aynen geri doner (caller eski since_id'yi korur) -- boylece hicbir
    tweet atlanmaz, bir sonraki calistirma ayni noktadan tekrar dener."""
    url = f"{API_BASE}/users/{user_id}/tweets"
    params = {
        "max_results": MAX_RESULTS,
        "tweet.fields": "created_at,text",
    }
    if since_id:
        params["since_id"] = since_id

    try:
        resp = requests.get(
            url, headers=_auth_headers(), params=params, timeout=REQUEST_TIMEOUT
        )
    except Exception as e:
        # GUVENLIK: ayni sebeple {e} BASILMAZ (bkz. yukaridaki not).
        print(f"  [FAIL] {username}: {type(e).__name__} (detay gizlendi -- olasi token sizintisi onlemi)")
        return False, [], since_id

    if resp.status_code == 401:
        print(f"  [FAIL] {username}: HTTP 401 - Bearer token gecersiz/suresi dolmus")
        return False, [], since_id
    if resp.status_code == 402:
        print(f"  [FAIL] {username}: HTTP 402 - Odeme/kredi sorunu "
              f"(bakiye/aylik spend cap tukenmis olabilir)")
        return False, [], since_id
    if resp.status_code == 429:
        print(f"  [FAIL] {username}: HTTP 429 - Rate limit asildi")
        return False, [], since_id
    if resp.status_code != 200:
        print(f"  [FAIL] {username}: HTTP {resp.status_code} - {resp.text[:200]}")
        return False, [], since_id

    try:
        body = resp.json()
    except Exception:
        print(f"  [FAIL] {username}: JSON parse edilemedi")
        return False, [], since_id

    meta = body.get("meta", {})
    result_count = meta.get("result_count", 0)
    newest_id = meta.get("newest_id")

    if result_count == 0 or "data" not in body:
        print(f"  [OK] {username}: yeni tweet yok (ucretsiz)")
        return True, [], since_id

    tweets = []
    now_iso = datetime.now(timezone.utc).isoformat()
    for t in body["data"]:
        tid = t.get("id", "")
        tweets.append({
            "id": tid,
            "username": username,
            "text": (t.get("text") or "").strip(),
            "url": f"https://x.com/{username}/status/{tid}",
            "published": t.get("created_at", ""),
            "images": [],  # media expansion ACILMADI (maliyet optimizasyonu)
            "collected_at": now_iso,
        })

    print(f"  [OK] {username}: {len(tweets)} yeni tweet (~${len(tweets) * 0.005:.3f})")
    return True, tweets, (newest_id or since_id)


# ============================================================
# ANA FONKSIYON
# ============================================================

def main():
    print("=" * 60)
    print("CTA ERHAN TERMINALI -- Resmi X API v2 Fetch")
    print(f"Zaman: {datetime.now(timezone.utc).isoformat()}")
    print("=" * 60)

    dry_run = "--dry-run" in sys.argv

    if not X_BEARER_TOKEN:
        print("[FATAL] X_BEARER_TOKEN tanimli degil -- ortam degiskenini "
              "(.env veya GitHub Secrets) kontrol et. Fail-closed: hicbir "
              "API cagrisi yapilmadi, bu adim veri uretmeden duruyor "
              "(digerleri etkilenmez).")
        sys.exit(0)

    ensure_dirs()

    user_ids = get_user_ids()
    since_state = load_json(SINCE_ID_STATE_FILE)

    all_new_tweets = []
    account_results = {}

    for username in TARGET_ACCOUNTS:
        print(f"[HESAP] {username}")
        user_id = user_ids.get(username)
        if not user_id:
            print(f"  [FAIL] {username}: user_id yok (cozumleme basarisiz olmus olabilir)")
            account_results[username] = (False, 0)
            continue

        since_id = since_state.get(username, {}).get("since_id")
        ok, tweets, new_since_id = fetch_new_tweets(username, user_id, since_id)
        account_results[username] = (ok, len(tweets))

        if not ok:
            continue  # since_id state'i DOKUNULMADAN kalir (fail-closed)

        if tweets:
            all_new_tweets.extend(tweets)

        if new_since_id and new_since_id != since_id:
            if username not in since_state:
                since_state[username] = {}
            since_state[username]["since_id"] = new_since_id
            since_state[username]["last_update"] = datetime.now(timezone.utc).isoformat()

    if dry_run:
        print("-" * 60)
        print("[DRY-RUN] Hicbir dosya yazilmadi/state guncellenmedi "
              "(sadece baglanti/format dogrulamasi).")
    else:
        if all_new_tweets:
            timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
            output_file = TWEETS_DIR / f"tweets_x_api_{timestamp}.json"
            with open(output_file, "w", encoding="utf-8") as f:
                json.dump(all_new_tweets, f, ensure_ascii=False, indent=2)
            print(f"[SAVE] {output_file}: {len(all_new_tweets)} tweet")

        save_json(SINCE_ID_STATE_FILE, since_state)

    print("=" * 60)
    total_new = sum(n for _, n in account_results.values())
    print(f"Toplam yeni tweet: {total_new}")
    for username, (ok, n) in account_results.items():
        durum = f"OK ({n} yeni)" if ok else "FAIL (since_id korunuyor, bir sonraki calistirmada tekrar denenecek)"
        print(f"  {username}: {durum}")
    print("=" * 60)


if __name__ == "__main__":
    main()
