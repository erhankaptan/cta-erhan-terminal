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
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).parent.parent.resolve()
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

DATA_DIR = PROJECT_ROOT / "data"
OUT_FILE = DATA_DIR / "weekly_prices.json"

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


def fetch_all() -> dict:
    try:
        import yfinance as yf
    except ImportError:
        print("[FATAL] yfinance kurulu değil -- pip install -r requirements.txt")
        return {}

    fetched_at = datetime.now(timezone.utc).isoformat()
    results = {}

    for root in ROOT_SYMBOLS:
        ticker = f"{root}=F"
        try:
            hist = yf.Ticker(ticker).history(period="5d", interval="1d")
            if hist is None or hist.empty:
                print(f"[UYARI] {ticker}: veri dönmedi")
                continue
            last_row = hist.iloc[-1]
            close_price = float(last_row["Close"])
            as_of = hist.index[-1].strftime("%Y-%m-%d")
            results[root] = {
                "price": round(close_price, 4),
                "as_of": as_of,
                "fetched_at": fetched_at,
            }
            print(f"[OK] {ticker}: {close_price:.4f}  (as_of={as_of})")
        except Exception as e:
            print(f"[HATA] {ticker}: {type(e).__name__}: {e}")
            continue

    return results


def main() -> int:
    print("=" * 60)
    print("CTA ERHAN — Haftalık Fiyat Çekimi (Yahoo Finance)")
    print(f"Zaman : {datetime.now(timezone.utc).isoformat()}")
    print(f"Sembol: {len(ROOT_SYMBOLS)} ({', '.join(ROOT_SYMBOLS)})")
    print("=" * 60)

    existing = load_existing()
    fresh = fetch_all()

    # Bu calistirmada basarili olanlar eskinin uzerine yazar, basarisiz
    # olanlar icin eski kayit (varsa) KORUNUR -- fail-closed, veri
    # kaybı değil "gecikmiş veri açıkça etiketli" tercih edilir.
    merged = dict(existing)
    merged.update(fresh)

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    OUT_FILE.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")

    basarisiz = [r for r in ROOT_SYMBOLS if r not in fresh]
    print("=" * 60)
    print(f"Bu çalıştırmada başarılı: {len(fresh)}/{len(ROOT_SYMBOLS)}")
    if basarisiz:
        print(f"[UYARI] Bu çalıştırmada çekilemeyenler: {', '.join(basarisiz)} "
              f"-- dosyada eski değer varsa (varsa) o kalır, yoksa hiç girilmez.")
    print(f"Yazıldı: {OUT_FILE}")
    print("=" * 60)
    return 0


if __name__ == "__main__":
    sys.exit(main())
