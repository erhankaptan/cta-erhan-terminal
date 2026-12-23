# scripts/x_cookies_to_session.py
"""
X_session.json'u OTOMATIK GIRIS YAPMADAN olusturan alternatif yol --
2026-12-18, Playwright'in "ciplak" Chromium'uyla yapilan otomatik giris
denemesi X tarafindan "gecici olarak kisitlandi" diye isaretlenince
eklendi (Reis'in hesabinin kendisinde sorun olmadigi, normal tarayicida
acik oldugu dogrulandi -- demek ki sorun otomasyon izleriydi).

MANTIK: Reis zaten kendi NORMAL Chrome'unda @saintdelyonn ile giris
yapmis durumda. Biz o oturumun cookie'lerini (bir tarayici eklentisiyle)
disa aktarip Playwright'in storage_state formatina CEVIRIYORUZ --
otomatik giris adimi TAMAMEN ATLANIYOR, sadece "zaten girilmis" durumu
kopyalaniyor.

KULLANIM (Reis'in kendi bilgisayarinda, normal Chrome'unda):
  1) "Cookie-Editor" eklentisini Chrome Web Store'dan kur (ucretsiz,
     cok kullanilan bir arac -- https://chromewebstore.google.com/detail/cookie-editor/hlkenndednhfkekhgcdicdfddnkalmdm).
  2) x.com'da @saintdelyonn ile giris yapmis halde, Cookie-Editor
     ikonuna tikla -> "Export" -> "Export as JSON" -> panoya kopyalanir.
  3) O JSON'u bu klasore "x_cookies_raw.json" adiyla yapistir/kaydet
     (docker_terminals/cta_erhan/x_cookies_raw.json).
  4) PowerShell'de:
         python scripts/x_cookies_to_session.py
     Bu, x_session.json'u OTOMATIK olusturur (Playwright'in beklegi
     format). x_cookies_raw.json'u SIL (artik gerek yok, ham cookie
     iceriyor).

GUVENLIK: Bu script SADECE Reis'in kendi bilgisayarinda calisir --
cookie degerleri hicbir zaman Claude'a/baska bir yere gonderilmez.
"""
import json
import os
import sys

RAW_PATH = os.path.join(os.path.dirname(__file__), "..", "x_cookies_raw.json")
OUTPUT_PATH = os.path.join(os.path.dirname(__file__), "..", "x_session.json")

_SAME_SITE_MAP = {
    "no_restriction": "None",
    "unspecified": "Lax",
    "lax": "Lax",
    "strict": "Strict",
    "none": "None",
}


def _convert_same_site(raw_value):
    if not raw_value:
        return "Lax"
    return _SAME_SITE_MAP.get(str(raw_value).lower(), "Lax")


def main():
    if not os.path.exists(RAW_PATH):
        print(f"HATA: {RAW_PATH} bulunamadi.")
        print("Once Cookie-Editor'dan x.com cookie'lerini JSON olarak export edip")
        print("bu dosya adiyla kaydet: docker_terminals/cta_erhan/x_cookies_raw.json")
        sys.exit(1)

    with open(RAW_PATH, "r", encoding="utf-8") as f:
        raw_cookies = json.load(f)

    if not isinstance(raw_cookies, list) or not raw_cookies:
        print("HATA: x_cookies_raw.json beklenen formatta degil (bos veya liste degil).")
        print("Cookie-Editor'dan 'Export as JSON' ile aldigin cikti dogrudan bu dosyaya gitmeli.")
        sys.exit(1)

    x_cookies = [c for c in raw_cookies if "x.com" in str(c.get("domain", "")) or "twitter.com" in str(c.get("domain", ""))]
    if not x_cookies:
        print("HATA: x_cookies_raw.json icinde x.com/twitter.com'a ait cookie bulunamadi.")
        print("Export'u x.com sekmesindeyken yaptigindan emin ol.")
        sys.exit(1)

    onemli_cookie_adlari = {"auth_token", "ct0"}
    bulunan_adlar = {c.get("name") for c in x_cookies}
    eksikler = onemli_cookie_adlari - bulunan_adlar
    if eksikler:
        print(f"UYARI: Beklenen oturum cookie'lerinden eksik: {eksikler} -- "
              f"export sirasinda giris yapilmamis olabilir. Yine de devam ediliyor.")

    playwright_cookies = []
    for c in x_cookies:
        expires = c.get("expirationDate")
        if c.get("session") or expires is None:
            expires = -1
        playwright_cookies.append({
            "name": c.get("name", ""),
            "value": c.get("value", ""),
            "domain": c.get("domain", ""),
            "path": c.get("path", "/"),
            "expires": expires,
            "httpOnly": bool(c.get("httpOnly", False)),
            "secure": bool(c.get("secure", True)),
            "sameSite": _convert_same_site(c.get("sameSite")),
        })

    storage_state = {"cookies": playwright_cookies, "origins": []}

    with open(OUTPUT_PATH, "w", encoding="utf-8") as f:
        json.dump(storage_state, f, ensure_ascii=False, indent=2)

    print(f"OK: {len(playwright_cookies)} cookie donusturuldu -> {OUTPUT_PATH}")
    print("Simdi x_cookies_raw.json dosyasini SILEBILIRSIN (artik gerek yok).")


if __name__ == "__main__":
    main()
