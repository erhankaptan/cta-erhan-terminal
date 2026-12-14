# scripts/backfill_cot_history_from_local.py
"""
COT Haftalik Gecmisi -- TEK SEFERLIK Yerel Backfill
=============================================================
Reis'in bulgusu (2026-12-14): bulut tarafindaki data/cot_weekly_history.json
dun basladigi icin cogu urunde sadece 1 kayit var (Delta hesaplanamiyor,
rapor ham sayiya duşuyor). Ama Reis'in PC'sinde surekli calisan
"cta_erhan_cot_weekly" Docker container'inin KENDI evidence.db'sinde
COT icin GERCEK, coktan-biriken 5+ haftalik kayit zaten var (ayni
sema: categories icinde spread/traders_spread dahil) -- cunku o
container gunlerdir/haftalardir calisiyor, biz bulut tarafini
(GitHub Actions) sadece dun kurduk.

Bu script o container'dan `docker cp` ile cikarilan evidence.db'yi okuyup
TUM urunler icin TUM COT kayitlarini data/cot_weekly_history.json'a
yazar -- mevcut (1 kayitlik) tembel durumu GERCEK coklu-hafta veriyle
DEGISTIRIR (uydurma/tahmin degil, ayni evidence.db'den okunan gercek
CFTC verisi).

KULLANIM (Reis'in PC'sinde, repo kok dizininde):
    docker cp cta_erhan_cot_weekly:/app/data/evidence.db %TEMP%\\cta_erhan_evidence.db
    set EVIDENCE_DB_PATH=%TEMP%\\cta_erhan_evidence.db
    python scripts\\backfill_cot_history_from_local.py

TEK SEFERLIK: bu script BULUTTA calismiyor, pipeline'in parcasi degil.
Bundan sonra scripts/accumulate_cot_weekly_history.py (bulutta, her
saat) kendi basina biriktirmeye devam edecek -- bu backfill sadece
baslangic noktasini gercek gecmisle doldurur.

FAIL-CLOSED: evidence.db yoksa/bozuksa veya bir kayit okunamazsa o
kayit/urun sessizce atlanir, pipeline/script asla kilitlenmez.
"""
from __future__ import annotations

import json
import os
import sqlite3
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).parent.parent.resolve()
DATA_DIR = PROJECT_ROOT / "data"
HISTORY_FILE = DATA_DIR / "cot_weekly_history.json"

EVIDENCE_DB_PATH = Path(
    os.environ.get("EVIDENCE_DB_PATH", str(Path.home() / "cta_erhan_evidence.db"))
)

MAX_HISTORY_PER_PRODUCT = 8  # accumulate_cot_weekly_history.py ile AYNI sabit


def _flatten(meta: dict):
    """Yerel container'in evidence.db'sindeki HAM (ic ice: categories +
    interpreter) metadata_json'ini, send_weekly_cot_report.py'nin
    bekledigi DUZ (flat: cta_proxy/cot_yon/consensus ust seviyede)
    semaya cevirir -- OLMAYAN/UYDURULAN bir alan YOK, sadece var olan
    (categories[primary_category] + interpreter) alanlari DUZLESTIRIYOR.
    DUZELTME (2026-12-14, ilk backfill denemesi bozuk cikti -- Spread
    kayboldu, yon/yildizlar sifirlandi -- cunku HAM (ic ice) sema
    oldugu gibi yazilmisti): artik DOGRU sekilde duzlestiriliyor.
    Eksik/bozuksa None doner (fail-closed, o kayit atlanir)."""
    report_date = meta.get("report_date")
    if not report_date or not isinstance(meta, dict):
        return None

    categories = meta.get("categories") or {}
    interp = meta.get("interpreter") or {}
    primary_cat = interp.get("primary_category") or "LEVERAGED_FUNDS"
    cat = categories.get(primary_cat) or {}

    return {
        "report_date": report_date,
        "report_type": meta.get("report_type"),
        "market": meta.get("market"),
        "open_interest": meta.get("open_interest"),
        "cta_proxy": {
            "long": cat.get("long"),
            "short": cat.get("short"),
            "net": cat.get("net"),
            "spread": cat.get("spread"),
            "traders_spread": cat.get("traders_spread"),
        },
        "cot_yon": interp.get("cot_yon", "NOTR"),
        "consensus": interp.get("consensus"),
        "momentum": interp.get("momentum"),
    }


def load_existing() -> dict:
    if not HISTORY_FILE.exists():
        return {}
    try:
        data = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def main() -> int:
    print("=" * 60)
    print("COT Haftalik Gecmisi -- Yerel Backfill (TEK SEFERLIK)")
    print(f"Evidence DB: {EVIDENCE_DB_PATH}")
    print("=" * 60)

    if not EVIDENCE_DB_PATH.exists():
        print(f"[FATAL] evidence.db bulunamadi: {EVIDENCE_DB_PATH}")
        return 1

    try:
        conn = sqlite3.connect(str(EVIDENCE_DB_PATH))
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT product, published_at, metadata_json FROM evidence "
            "WHERE source_type = 'COT' ORDER BY product, published_at DESC"
        ).fetchall()
        conn.close()
    except Exception as e:
        print(f"[FATAL] evidence.db okunamadi: {type(e).__name__}: {e}")
        return 1

    by_product: dict[str, list] = {}
    okunamayan = 0
    for row in rows:
        code = (row["product"] or "").strip().upper()
        if not code:
            continue
        try:
            raw_meta = json.loads(row["metadata_json"] or "{}")
        except (TypeError, json.JSONDecodeError):
            okunamayan += 1
            continue
        flat = _flatten(raw_meta) if isinstance(raw_meta, dict) else None
        if flat is None:
            okunamayan += 1
            continue
        by_product.setdefault(code, []).append(flat)

    history = load_existing()
    toplam_kayit = 0
    for code, metas in by_product.items():
        seen = set()
        dedup = []
        # zaten published_at DESC sirali geldi (SQL ORDER BY) -- report_date
        # ile de ayni yonde dogrulayip tekrar tarihleri eliyoruz.
        for m in sorted(metas, key=lambda x: x.get("report_date", ""), reverse=True):
            rd = m.get("report_date")
            if rd in seen:
                continue
            seen.add(rd)
            dedup.append(m)
        history[code] = dedup[:MAX_HISTORY_PER_PRODUCT]
        toplam_kayit += len(history[code])
        print(f"[OK] {code}: {len(history[code])} haftalik kayit "
              f"({dedup[-1]['report_date']} -> {dedup[0]['report_date']})")

    HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)
    HISTORY_FILE.write_text(json.dumps(history, ensure_ascii=False, indent=2), encoding="utf-8")

    print("=" * 60)
    print(f"Toplam: {len(by_product)} urun, {toplam_kayit} kayit yazildi.")
    if okunamayan:
        print(f"[UYARI] {okunamayan} satir okunamadi/eksikti, atlandi.")
    print(f"Yazildi: {HISTORY_FILE}")
    print("=" * 60)
    return 0


if __name__ == "__main__":
    sys.exit(main())
