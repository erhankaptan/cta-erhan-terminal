# sources/x_session_scraper.py
"""
X (Twitter) hesaplarindan GIRIS YAPILMIS bir oturumla (Playwright
storage_state) tweet ceker.

NEDEN (2026-12-18, Reis'in talebi): nitter.meowing.monster ve 10 yedek
mirror'in hepsi X'in Agustos 2026'daki hukuki baskisi sonrasi RSS servis
edemiyor (dogrulandi: hem yerel Docker'da hem GitHub Actions bulut
runner'inda ayni gun ayni sekilde basarisiz oldular). X, giris
YAPILMAMIS isteklere artik neredeyse hic izin vermiyor -- bu yuzden
Reis'in kendi ikinci X hesabiyla (@saintdelyonn) GIRIS YAPILMIS bir
oturum uzerinden taramaya geciyoruz.

GUVENLIK: Oturum dosyasinin (cookie+localStorage) YOLU
CTA_ERHAN_X_SESSION_PATH ortam degiskeninden okunur. Dosyanin
ICERIGI/degeri hicbir zaman bu kodun icine yazilmaz, Claude'a
gonderilmez -- Reis kendi bilgisayarinda scripts/x_session_login.py'yi
BIR KERE calistirip bu dosyayi kendisi olusturur (bkz. o dosyanin
basindaki aciklama).

SADECE Reis'in kendi Docker'inda (residential IP) calisir -- GitHub
Actions bulut pipeline'ina (fetch_nitter.py) KASITLI OLARAK
eklenmedi: datacenter IP'den otomatik X taramasi cok daha kolay
tespit edilir/engellenir, hesap riskini gereksiz artirir.

DONUS FORMATI: feedparser'in urettigi "entry" sozluklerine BENZER
(title/summary/published/published_parsed) nesneler uretir -- boylece
process_misterpuertas_entry, process_montoya_entry,
extract_and_process_wayne_image gibi ZATEN VAR OLAN ve nitter ile test
edilmis islevler HICBIR DEGISIKLIK olmadan calismaya devam eder. Yeni
bir veri formati UYDURULMADI.
"""
from __future__ import annotations

import os
import time
from datetime import datetime
from typing import Optional

X_SESSION_PATH = os.getenv("CTA_ERHAN_X_SESSION_PATH", "")
MAX_TWEETS_PER_PROFILE = 8

_REALISTIC_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def session_var_tanimli() -> bool:
    return bool(X_SESSION_PATH) and os.path.exists(X_SESSION_PATH)


def _entry_olustur(tweet_text: str, image_url: Optional[str], published_iso: Optional[str], baslik: str) -> dict:
    summary = tweet_text or ""
    if image_url:
        summary += f'<img src="{image_url}">'
    published_parsed = None
    if published_iso:
        try:
            dt = datetime.fromisoformat(published_iso.replace("Z", "+00:00"))
            published_parsed = time.gmtime(dt.timestamp())
        except Exception:
            published_parsed = None
    return {
        "title": baslik,
        "summary": summary,
        "published": published_iso or "",
        "published_parsed": published_parsed,
    }


class FeedLike:
    """feedparser.parse()'in dondurdugu nesneyle ayni arayuz (.entries) --
    pick_latest_entry/x_verilerini_cek bunu feedparser sonucu sanip
    aynen kullanabilsin diye."""

    def __init__(self, entries):
        self.entries = entries


def fetch_profile_entries(kullanici_adi: str) -> FeedLike:
    """Verilen kullanicinin profilinden son tweet'leri ceker.
    Oturum dosyasi yoksa/gecersizse veya X giris sayfasina
    yonlendirirse (oturum suresi dolmus) Exception firlatir --
    caller (veri_cekici.py) bunu yakalayip nitter fallback'ine duser."""
    if not session_var_tanimli():
        raise RuntimeError("CTA_ERHAN_X_SESSION_PATH tanimli degil veya dosya yok")

    from playwright.sync_api import sync_playwright

    entries = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            storage_state=X_SESSION_PATH,
            user_agent=_REALISTIC_USER_AGENT,
            viewport={"width": 1280, "height": 900},
        )
        page = context.new_page()
        try:
            page.goto(f"https://x.com/{kullanici_adi}", timeout=30000, wait_until="domcontentloaded")

            if "/login" in page.url or "/i/flow/login" in page.url:
                raise RuntimeError(
                    f"X oturumunun suresi dolmus/gecersiz (yonlendirildi: {page.url}) -- "
                    f"scripts/x_session_login.py'yi tekrar calistirip oturumu yenile."
                )

            try:
                page.wait_for_selector('article[data-testid="tweet"]', timeout=15000)
            except Exception:
                raise RuntimeError(
                    f"@{kullanici_adi}: sayfada tweet bulunamadi "
                    f"(hesap korumali/askiya alinmis/degismis olabilir, veya X bot korumasi gosterdi)"
                )

            tweet_articles = page.query_selector_all('article[data-testid="tweet"]')[:MAX_TWEETS_PER_PROFILE]
            for art in tweet_articles:
                try:
                    sosyal_baglam = art.query_selector('[data-testid="socialContext"]')
                    if sosyal_baglam:
                        sosyal_metin = sosyal_baglam.inner_text()
                        if "Pinned" in sosyal_metin or "Sabitlen" in sosyal_metin:
                            continue  # sabitlenmis tweet en guncel olmayabilir, atla

                    text_el = art.query_selector('[data-testid="tweetText"]')
                    tweet_text = text_el.inner_text() if text_el else ""

                    img_el = art.query_selector('[data-testid="tweetPhoto"] img')
                    image_url = img_el.get_attribute("src") if img_el else None

                    time_el = art.query_selector("time")
                    published_iso = time_el.get_attribute("datetime") if time_el else None

                    baslik = (tweet_text[:80] if tweet_text else f"{kullanici_adi} tweet")
                    entries.append(_entry_olustur(tweet_text, image_url, published_iso, baslik))
                except Exception:
                    continue
        finally:
            browser.close()

    return FeedLike(entries)
