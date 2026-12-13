# scripts/fetch_weekly_prices.py
"""
CTA ERHAN TERMİNALİ — Haftalık Fiyat Çekimi (Yahoo Finance)
=============================================================
Reis'in talimati (2026-12-13, haftalik COT raporu): her urunun "son
kapanis fiyatini" gostermek icin, Cuma NY kapanisindan ~30dk sonra
(piyasa rakamlarinin oturmasi icin -- Reis'in kendi talimati: "yarim
saat sonra cekeriz hepsi rakamlarin oturmus olur") yfinance ile
cekilir. Bu script Cuma 22:30 UTC (~17:30 New York) calisacak sekilde
weekly_cot_report.yml tarafindan tetiklenir.

KAPSAM: master_source/asset_catalog.py'deki TUM urunlerin ROOT SEMBOLLERI
(mikrolar -- MES/MNQ/MCL/MGC -- ana urunle AYNI CFTC piyasasini/fiyatini
paylastigi icin TEKRAR cekilmiyor; benzersiz kok sayisi kataloga gore
degisebilir, kod ASSET_CATALOG'u DINAMIK okur, sabit sayi varsaymaz).

FAIL-CLOSED (bu projenin genel kurali): bir sembol basarisiz olursa/
Yahoo'dan veri gelmezse SADECE o sembol atlanir, diger semboller ve
pipeline etkilenmez. Hicbir fiyat TAHMIN EDILMEZ veya eskiden
KOPYALANMAZ -- eski bir basarili cekim varsa dosyada KALIR ama kendi
gercek `as_of` tarihiyle birlikte (rapor bu tarihi gosterip gecikmeyi
ACIKCA belli eder, sessizce "guncel" gibi sunmaz).

DUZELTME (2026-12-13, Reis'in bulgusu "neden Son Fiyat: Veri Yok"):
Onceki surum 26 sembolu TEK TEK, ayri ayri `yf.Ticker(...).history()`
cagrisiyla cekiyordu -- GitHub Actions'in paylasimli bulut IP'sinden
bu kadar ardisik istek Yahoo'nun rate-limit'ine (YFRateLimitError:
"Too Many Requests") takildi, 26/26 basarisiz oldu. Simdi TEK bir
TOPLU (batch) `yf.download()` cagrisiyla hepsi BIR istekte cekiliyor
(yfinance'in kendi, zaten var olan toplu API'si -- yeni bir veri
kaynagi/format icat edilmedi), ayrica rate-limit/gecici hata icin
3 denemeli, artan bekleme sureli (5s/15s/30s) retry eklendi.

GUNCELLEME (2026-12-13, Reis'in talimati -- Yahoo bulut IP'lerini TOPLU
cagriyla bile engellemeye devam etti, gercek GitHub Actions logunda
dogrulandi): ARTIK 3 KATMANLI, ONCELIK SIRALI kaynak zinciri var:
  1. MERKEZ (data/merkez_weekly_prices.json) -- Reis'in kendi IBKR/TWS
     tabanli terminali bu dosyayi KENDI tarafinda uretip repoya commit
     eder, biz burada SADECE okuruz (bu script o dosyaya YAZMAZ). Bulut
     bu makineye dogrudan erisemedigi icin PUSH'u Reis'in makinesi
     yapar -- bkz. asagidaki MERKEZ_FILE sozlesmesi. "Bayat" (7 gunden
     eski as_of) MERKEZ verisi KULLANILMAZ, fail-closed Yahoo'ya duser.
  2. Yahoo (mevcut toplu+retry mantigi) -- MERKEZ'in kapsamadigi
     semboller icin.
  3. Stooq (son care, best-effort) -- Yahoo da basarisiz olursa, tek
     tek CSV indirme (stooq.com'un KENDI dokumante ettigi surekli
     futures konvansiyonu: kok+'.f', orn. es.f/cl.f/gc.f -- yeni bir
     format ICAT EDILMEDI). ONEMLI DURUSTLUK NOTU: bu ortamdan canli
     Stooq erisimi test EDILEMEDI (sandbox agi kisitli) -- bu yuzden
     Stooq cagrisi TAMAMEN fail-closed: hata/beklenmeyen format/CSV
     parse sorunu olursa SESSIZCE None doner, hicbir sey FABRIKASYON
     edilmez, sadece "Veri Yok" olarak kalir (Yahoo'nun bugune kadarki
     hata disipliniyle AYNI).
Her kaynaktan gelen deger "kaynak" alaniyla ISARETLENIR (seffaflik --
hangi fiyatin nereden geldigi rapor/log'da gorulebilir).
"""
from __future__ import annotations

import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).parent.parent.resolve()
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

DATA_DIR = PROJECT_ROOT / "data"
OUT_FILE = DATA_DIR / "weekly_prices.json"
# MERKEZ'in (Reis'in kendi makinesindeki IBKR/TWS terminali) commit edip
# push ettiği dosya -- bu script buraya ASLA YAZMAZ, sadece okur.
MERKEZ_FILE = DATA_DIR / "merkez_weekly_prices.json"
MERKEZ_MAX_YAS_GUN = 7  # bu kadar gunden eski as_of -> "bayat", kullanilmaz

from master_source.asset_catalog import ASSET_CATALOG  # noqa: E402

# Mikro kontratlar ana sembole eşleniyor (aynı CFTC piyasası/fiyatı
# paylaşırlar) -- benzersiz kök sembol listesi.
ROOT_SYMBOLS = sorted({a["root_symbol"] for a in ASSET_CATALOG.values()})


def load_existing() -> dict:
    """Onceki basarili cekimleri okur (yoksa bos) -- bu calistirmada
    basarisiz olan semboller icin eski (ama kendi gercek tarihiyle
    isaretli) deger KORUNUR, sessizce silinmez."""
    if not OUT_FILE.exists():
        return {}
    try:
        data = json.loads(OUT_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def load_merkez(fetched_at: str) -> dict:
    """MERKEZ'in (Reis'in IBKR/TWS tabanli terminali) KENDI tarafinda
    uretip repoya commit ettigi dosyayi okur -- bu script o dosyaya HIC
    YAZMAZ. Beklenen format (Reis'e iletildi):
        {"ES": {"price": 6050.25, "as_of": "2026-12-12"}, ...}
    "as_of" MERKEZ_MAX_YAS_GUN'den eskiyse (bayat) KULLANILMAZ, fail-closed
    bir sonraki kaynaga (Yahoo) birakilir -- sessizce eski deger
    "guncelmis gibi" sunulmaz."""
    if not MERKEZ_FILE.exists():
        return {}
    try:
        data = json.loads(MERKEZ_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(data, dict):
        return {}

    bugun = datetime.now(timezone.utc).date()
    taze = {}
    for root, info in data.items():
        if root not in ROOT_SYMBOLS or not isinstance(info, dict):
            continue
        fiyat = info.get("price")
        as_of = info.get("as_of")
        if fiyat is None or not as_of:
            continue
        try:
            as_of_tarih = datetime.strptime(as_of, "%Y-%m-%d").date()
        except (ValueError, TypeError):
            continue
        if (bugun - as_of_tarih).days > MERKEZ_MAX_YAS_GUN:
            print(f"[ATLA] MERKEZ/{root}: {as_of} bayat (>{MERKEZ_MAX_YAS_GUN} gün) -- kullanılmadı")
            continue
        try:
            taze[root] = {
                "price": round(float(fiyat), 4),
                "as_of": as_of,
                "fetched_at": fetched_at,
                "kaynak": "MERKEZ",
            }
        except (TypeError, ValueError):
            continue
    return taze


def _stooq_fiyat_cek(root: str, fetched_at: str):
    """Son çare, best-effort: Stooq'un kendi dokümante ettiği sürekli
    futures sembol kuralı (kök+'.f', örn. es.f/cl.f/gc.f) ile tek sembol
    CSV indirir. DÜRÜSTLÜK NOTU: bu kural TÜM 26 ürün için (özellikle
    6E/6J gibi CME kodlu döviz vadelileri ve yeni eklenen BZ/RB/HO/PA/DX
    için) bu ortamdan CANLI DOĞRULANAMADI -- bu yüzden TAMAMEN fail-closed:
    herhangi bir hata/beklenmeyen CSV formatı/eksik sütun durumunda
    SESSİZCE None döner, hiçbir fiyat FABRİKASYON edilmez."""
    import urllib.request
    import urllib.error

    sembol = f"{root.lower()}.f"
    url = f"https://stooq.com/q/d/l/?s={sembol}&i=d"
    # DUZELTME (2026-12-13, Reis'in canli test sonucu -- tum semboller
    # HTTPError ile basarisiz oldu): varsayilan urllib User-Agent'i
    # ("Python-urllib/3.x") birçok sitede (Stooq dahil olabilir) bot
    # olarak algilanip engelleniyor -- tarayici gibi gorunen bir
    # User-Agent header'i ekliyoruz, YENİ bir veri kaynağı/format DEĞİL,
    # sadece isteğin kendisini normal bir tarayıcı isteğine benzetiyoruz.
    istek = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(istek, timeout=15) as resp:
            metin = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        print(f"[ATLA] STOOQ/{root}: HTTP {e.code} {e.reason}")
        return None
    except (urllib.error.URLError, OSError, TimeoutError) as e:
        print(f"[ATLA] STOOQ/{root}: erişilemedi ({type(e).__name__}: {e})")
        return None

    satirlar = [s for s in metin.strip().splitlines() if s.strip()]
    if len(satirlar) < 2 or not satirlar[0].lower().startswith("date"):
        # TEŞHİS (2026-12-13, Reis'in talimatı -- sembol formatı
        # doğrulanamadığı için neyin döndüğünü GÖRMEMİZ lazım): ilk
        # 150 karakteri logla, böylece bir sonraki denemede gerçek
        # neden (yanlış sembol mü, hata sayfası mı) netleşir.
        print(f"[ATLA] STOOQ/{root}: beklenmeyen format/sembol bulunamadı -- "
              f"yanıt (ilk 150 krk): {metin[:150]!r}")
        return None
    sutunlar = satirlar[-1].split(",")
    if len(sutunlar) < 5:
        print(f"[ATLA] STOOQ/{root}: eksik sütun")
        return None
    try:
        close_price = float(sutunlar[4])
        as_of = sutunlar[0]
        datetime.strptime(as_of, "%Y-%m-%d")  # format doğrulama
    except (ValueError, IndexError):
        print(f"[ATLA] STOOQ/{root}: fiyat/tarih parse edilemedi")
        return None

    return {
        "price": round(close_price, 4),
        "as_of": as_of,
        "fetched_at": fetched_at,
        "kaynak": "STOOQ",
    }


RETRY_BEKLEME_SANIYE = [5, 15, 30]  # rate-limit/gecici hata icin artan bekleme


def _topla_indir(tickers: list):
    """Tek TOPLU yf.download() cagrisi -- 26 ayri istek yerine 1 istek,
    rate-limit riski cok daha dusuk. Rate-limit/gecici hatada, ayni
    toplu cagriyi RETRY_BEKLEME_SANIYE kadar bekleyip tekrar dener."""
    import yfinance as yf

    son_hata = None
    for deneme, bekleme in enumerate([0] + RETRY_BEKLEME_SANIYE):
        if bekleme:
            print(f"[BEKLE] {bekleme}s sonra yeniden denenecek (deneme {deneme + 1})...")
            time.sleep(bekleme)
        try:
            data = yf.download(
                tickers=" ".join(tickers),
                period="5d",
                interval="1d",
                group_by="ticker",
                threads=False,
                progress=False,
                auto_adjust=True,
            )
            if data is not None and not data.empty:
                return data
            son_hata = "boş veri döndü"
        except Exception as e:
            son_hata = f"{type(e).__name__}: {e}"
            print(f"[UYARI] Toplu indirme denemesi {deneme + 1} başarısız: {son_hata}")
    print(f"[HATA] Toplu indirme {1 + len(RETRY_BEKLEME_SANIYE)} denemede de başarısız: {son_hata}")
    return None


def fetch_all(roots: list, fetched_at: str) -> dict:
    """Yahoo katmani -- ARTIK TUM ROOT_SYMBOLS'u degil, sadece MERKEZ'in
    kapsamadigi `roots` listesini ceker (gereksiz Yahoo cagrisi yapmamak
    icin)."""
    if not roots:
        return {}
    try:
        import yfinance as yf  # noqa: F401 (import kontrolü için)
    except ImportError:
        print("[FATAL] yfinance kurulu değil -- pip install -r requirements.txt")
        return {}

    results = {}

    tickers = [f"{root}=F" for root in roots]
    data = _topla_indir(tickers)
    if data is None:
        return results  # fail-closed: hic veri yok, mevcut dosya aynen korunur

    tek_sembol = len(tickers) == 1

    for root in roots:
        ticker = f"{root}=F"
        try:
            sub = data if tek_sembol else data[ticker]
            sub = sub.dropna(subset=["Close"]) if "Close" in sub else sub.dropna()
            if sub is None or sub.empty:
                print(f"[UYARI] {ticker}: veri dönmedi")
                continue
            last_row = sub.iloc[-1]
            close_price = float(last_row["Close"])
            as_of = sub.index[-1].strftime("%Y-%m-%d")
            results[root] = {
                "price": round(close_price, 4),
                "as_of": as_of,
                "fetched_at": fetched_at,
                "kaynak": "YAHOO",
            }
            print(f"[OK] YAHOO/{ticker}: {close_price:.4f}  (as_of={as_of})")
        except Exception as e:
            print(f"[HATA] YAHOO/{ticker}: {type(e).__name__}: {e}")
            continue

    return results


def main() -> int:
    print("=" * 60)
    print("CTA ERHAN — Haftalık Fiyat Çekimi (MERKEZ → Yahoo → Stooq)")
    print(f"Zaman : {datetime.now(timezone.utc).isoformat()}")
    print(f"Sembol: {len(ROOT_SYMBOLS)} ({', '.join(ROOT_SYMBOLS)})")
    print("=" * 60)

    fetched_at = datetime.now(timezone.utc).isoformat()
    existing = load_existing()

    # 1) MERKEZ (Reis'in kendi terminali, varsa ve tazeyse ONCELIKLI)
    merkez = load_merkez(fetched_at)
    fresh = dict(merkez)

    # 2) Yahoo -- MERKEZ'in kapsamadigi semboller icin
    eksik = [r for r in ROOT_SYMBOLS if r not in fresh]
    if eksik:
        fresh.update(fetch_all(eksik, fetched_at))

    # 3) Stooq -- Yahoo da basarisiz olursa son care, best-effort
    hala_eksik = [r for r in ROOT_SYMBOLS if r not in fresh]
    stooq_basarili = 0
    for root in hala_eksik:
        veri = _stooq_fiyat_cek(root, fetched_at)
        if veri:
            fresh[root] = veri
            stooq_basarili += 1
            print(f"[OK] STOOQ/{root}: {veri['price']}  (as_of={veri['as_of']})")

    # Bu calistirmada basarili olanlar eskinin uzerine yazar, basarisiz
    # olanlar icin eski kayit (varsa) KORUNUR -- fail-closed, veri
    # kaybı değil "gecikmiş veri açıkça etiketli" tercih edilir.
    merged = dict(existing)
    merged.update(fresh)

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    OUT_FILE.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")

    basarisiz = [r for r in ROOT_SYMBOLS if r not in fresh]
    merkez_sayi = len(merkez)
    yahoo_sayi = len(fresh) - merkez_sayi - stooq_basarili
    print("=" * 60)
    print(f"Bu çalıştırmada başarılı: {len(fresh)}/{len(ROOT_SYMBOLS)}"
          f"  (MERKEZ: {merkez_sayi}, Yahoo: {yahoo_sayi}, Stooq: {stooq_basarili})")
    if basarisiz:
        print(f"[UYARI] Bu çalıştırmada çekilemeyenler: {', '.join(basarisiz)} "
              f"-- dosyada eski değer varsa (varsa) o kalır, yoksa hiç girilmez.")
    print(f"Yazıldı: {OUT_FILE}")
    print("=" * 60)
    return 0


if __name__ == "__main__":
    sys.exit(main())
