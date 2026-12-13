# scripts/accumulate_cot_weekly_history.py
"""
CTA ERHAN TERMİNALİ — Haftalık COT Geçmişi Biriktirici
=============================================================
Reis'in bulgusu (2026-12-13): `data/evidence.db` .gitignore'da (*.db),
yani her saatlik GitHub Actions çalıştırması SIFIR bir evidence.db ile
başlıyor -- CFTC adaptörü de zaten SADECE en son raporu çekiyor
($limit=1). Yani bulut pipeline'ında hiçbir yerde GEÇMİŞ haftaların
COT'u birikmiyordu.

Bu script, `fetch_cot.py`'nin HEMEN ARDINDAN (fetch.yml'de) her saat
çalışır: o anki evidence.db'deki her ürünün EN YENİ COT kaydını okur,
KALICI (gitignore'da OLMAYAN, data/ içindeki diğer JSON state dosyaları
-- last_reported_snapshot.json vb -- ile AYNI mekanizmayla "git add
data/" adımıyla commit'lenen) `data/cot_weekly_history.json` dosyasına
EKLER -- aynı report_date zaten varsa atlar (haftada bir gerçek yeni
rapor geldiğinde satır eklenir, günde 24 kez çağrılsa bile tekrar
eklenmez).

Reis'in talimatı (2026-12-13): "raporlarda olan yön versin önemli
değil -- bir tek rapor varsa yükseliş diyorsa onu alalım, ama
raporları tutmaya başlayalım; 2 hafta sonra 2 rapor, ona göre trend;
3 hafta sonra 3 rapor..." -- yani BEKLEMİYORUZ, gerçek zamanla
birikecek, ilk haftalarda kısıtlı (ama uydurma olmayan) trend bilgisi
yeterli.

FAIL-CLOSED: evidence.db yoksa/bozuksa veya bir ürün okunamazsa
sessizce atlanır, pipeline asla kilitlenmez.
"""
from __future__ import annotations

import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).parent.parent.resolve()
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

DATA_DIR = PROJECT_ROOT / "data"
EVIDENCE_DB_FILE = DATA_DIR / "evidence.db"
HISTORY_FILE = DATA_DIR / "cot_weekly_history.json"

# Her ürün için saklanan maksimum geçmiş kayıt sayısı -- trend hesabı
# sadece son 4'ü kullanır, 8 biraz pay/teşhis marjı için.
MAX_HISTORY_PER_PRODUCT = 8

from sources.ingestion import TUM_URUNLER  # noqa: E402


def _read_latest_metadata(code: str) -> dict | None:
    """evidence.db'den bir ürünün bu çalıştırmadaki EN YENİ COT kaydının
    metadata_json'ını döner (yoksa None). FAIL-CLOSED."""
    if not EVIDENCE_DB_FILE.exists():
        return None
    try:
        conn = sqlite3.connect(str(EVIDENCE_DB_FILE))
        conn.row_factory = sqlite3.Row
        try:
            row = conn.execute(
                "SELECT metadata_json FROM evidence "
                "WHERE source_type = 'COT' AND product = ? "
                "ORDER BY published_at DESC LIMIT 1",
                (code,),
            ).fetchone()
        finally:
            conn.close()
    except Exception:
        return None

    if not row:
        return None
    try:
        return json.loads(row["metadata_json"] or "{}")
    except (TypeError, json.JSONDecodeError):
        return None


def load_history() -> dict:
    if not HISTORY_FILE.exists():
        return {}
    try:
        data = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def main() -> int:
    print("=" * 60)
    print("CTA ERHAN — Haftalık COT Geçmişi Biriktirici")
    print(f"Zaman: {datetime.now(timezone.utc).isoformat()}")
    print("=" * 60)

    history = load_history()
    eklenen = 0
    atlanan = 0
    veri_yok = 0

    for code in TUM_URUNLER:
        meta = _read_latest_metadata(code)
        if not meta:
            veri_yok += 1
            continue

        report_date = meta.get("report_date")
        if not report_date:
            veri_yok += 1
            continue

        existing = history.setdefault(code, [])
        if existing and existing[0].get("report_date") == report_date:
            atlanan += 1
            continue  # bu hafta için zaten kayıtlı

        existing.insert(0, meta)  # en yeni başta
        del existing[MAX_HISTORY_PER_PRODUCT:]
        eklenen += 1
        print(f"[YENİ] {code}: {report_date} eklendi (toplam {len(existing)} kayıt)")

    HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)
    HISTORY_FILE.write_text(json.dumps(history, ensure_ascii=False, indent=2), encoding="utf-8")

    print("=" * 60)
    print(f"Yeni eklenen: {eklenen} | Zaten vardı: {atlanan} | Veri yok: {veri_yok}")
    print(f"Yazıldı: {HISTORY_FILE}")
    print("=" * 60)
    return 0


if __name__ == "__main__":
    sys.exit(main())
