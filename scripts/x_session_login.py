# scripts/x_session_login.py
"""
TEK SEFERLIK kurulum scripti -- 2026-12-18, Reis'in "nitter calismiyor,
kendi X oturumumla (@saintdelyonn) otomatik cekelim" talebi uzerine
eklendi.

BU SCRIPT DOCKER ICINDE DEGIL, REIS'IN KENDI BILGISAYARINDA, GOREBILDIGI
BIR PENCEREDE calistirilir -- cunku giris ekranina (2FA dahil) elle
mudahale gerekiyor. Oturum (cookie + localStorage) bir dosyaya
kaydedilir; o dosyanin SADECE YOLU Docker'a (.env + docker-compose.yml
volume) verilir. Oturumun kendisi (icerigi) hicbir zaman Claude'a
gonderilmedi/gonderilmeyecek.

KULLANIM (PowerShell, docker_terminals/cta_erhan/ klasorunde):
    pip install playwright
    playwright install chromium
    python scripts/x_session_login.py

Acilan Chromium penceresinde @saintdelyonn ile normal sekilde giris
yap (2FA dahil). x.com/home (ana sayfa) yuklendikten sonra konsola
donup ENTER'a bas -- script oturumu kaydedip kapanacak.

OTURUM SURESI DOLUNCA: sources/x_session_scraper.py "X oturumunun
suresi dolmus/gecersiz" hatasi verir (veri_cekici.py loglarinda
gorursun) -- bu scripti TEKRAR calistirman yeterli.
"""
import os

from playwright.sync_api import sync_playwright

OUTPUT_PATH = os.path.join(os.path.dirname(__file__), "..", "x_session.json")


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        context = browser.new_context()
        page = context.new_page()
        page.goto("https://x.com/login")

        print("Tarayicida @saintdelyonn ile giris yap (2FA dahil).")
        print("x.com/home (ana sayfa) yuklendikten sonra buraya donup ENTER'a bas...")
        input()

        context.storage_state(path=OUTPUT_PATH)
        print(f"Oturum kaydedildi: {OUTPUT_PATH}")
        print(
            "Bu dosya zaten docker_terminals/cta_erhan/x_session.json konumunda -- "
            "'.env'deki CTA_ERHAN_X_SESSION_PATH ve docker-compose.yml'deki mount "
            "zaten buna gore ayarli, ek bir islem gerekmiyor."
        )
        browser.close()


if __name__ == "__main__":
    main()
