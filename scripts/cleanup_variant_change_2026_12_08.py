# -*- coding: utf-8 -*-
"""
TEK SEFERLİK BAKIM SCRIPTİ (2026-12-08, Reis onayı) -- Futures Only/
Combined CFTC rapor varyantı değişikliği sonrası, evidence.db'de SIKIŞMIŞ
eski kayıtları temizler.

KÖK SEBEP: sources/evidence_pool.py'deki `add_evidence()` INSERT OR IGNORE
kullanıyor; evidence_id SADECE (product, as_of_date)'den üretiliyor,
rapor varyantından BAĞIMSIZ. MERKEZ artık 15 ürünü (ES/NQ/YM/RTY/NK/
MSCI_EM/MSCI_EAFE/6N/DXY/6E/6B/6J/6A/6C/6S) Combined'dan çekiyor, ama bu
ürünlerin fix-öncesi (yanlışlıkla Futures-Only'den çekilmiş) kayıtları
evidence.db'de zaten vardı -- aynı ID'ye sahip oldukları için yeni
Combined verisi hiçbir zaman yazılamıyor, eski yanlış veri sonsuza kadar
kalıyor.

BU SCRIPT NE YAPAR: `evidence` tablosunda product IN (asağıdaki 15 ürün)
VE source_id='SRC_COT_MERKEZ' olan SATIRLARI SİLER -- başka hiçbir ürünü,
başka hiçbir kaynağı ETKİLEMEZ. `evidences` tablosuna DOKUNMAZ (o tablo
zaten INSERT OR REPLACE kullanıyor, otomatik düzeliyor).

BİLİNEN SINIRLAMA (Reis'e açıkça söylendi): MERKEZ'in export'u sadece
son ~4 haftayı taşıyor, bu yüzden silinen eski kayıtların 4 haftadan
ESKİ olan kısmı (arşiv) BİR DAHA geri gelmez -- sadece en güncel ~4
hafta, cta_erhan_sync'in bir sonraki çalışmasında doğru (Combined)
veriyle yeniden dolacak.

ÇALIŞTIRMA (Docker container içinde):
    docker exec cta_erhan_sync python scripts/cleanup_variant_change_2026_12_08.py
"""
from __future__ import annotations

import os
import sqlite3
from pathlib import Path

AFFECTED_PRODUCTS = [
    "ES", "NQ", "YM", "RTY", "NK", "MSCI_EM", "MSCI_EAFE",
    "6N", "DXY", "6E", "6B", "6J", "6A", "6C", "6S",
]

PROJECT_ROOT = Path(os.environ.get(
    "CTA_ERHAN_PROJECT_ROOT",
    r"C:\Users\erhan\Desktop\CTA ERHAN PYTHON DOSYASI\erhan_proje\erhan",
))
DB_PATH = PROJECT_ROOT / "data" / "evidence.db"


def main() -> int:
    if not DB_PATH.is_file():
        print(f"HATA: evidence.db bulunamadı: {DB_PATH}")
        return 1

    conn = sqlite3.connect(str(DB_PATH))
    try:
        placeholders = ",".join("?" for _ in AFFECTED_PRODUCTS)
        before_rows = conn.execute(
            f"SELECT product, COUNT(*) FROM evidence "
            f"WHERE source_id='SRC_COT_MERKEZ' AND product IN ({placeholders}) "
            f"GROUP BY product",
            AFFECTED_PRODUCTS,
        ).fetchall()
        total_before = sum(c for _, c in before_rows)
        print(f"Silinecek kayit sayisi (urun bazinda): {dict(before_rows)}")
        print(f"TOPLAM silinecek: {total_before}")

        cur = conn.execute(
            f"DELETE FROM evidence WHERE source_id='SRC_COT_MERKEZ' AND product IN ({placeholders})",
            AFFECTED_PRODUCTS,
        )
        conn.commit()
        print(f"BASARILI: {cur.rowcount} satir silindi (sadece yukaridaki 15 urun, "
              f"sadece SRC_COT_MERKEZ kaynakli).")
        print("Diger urunler ve diger kaynaklar ETKILENMEDI.")
        print("Simdi 'cta_erhan_sync' konteynerini yeniden baslat (veya "
              "onun dongusunu bekle) ki MERKEZ'in guncel (Combined) verisiyle "
              "bu urunler yeniden dolsun.")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
