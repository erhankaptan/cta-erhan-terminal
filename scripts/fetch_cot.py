"""
CTA ERHAN TERMİNALİ — COT Fetch (GitHub Actions / bulut, v1)
==============================================================
Reis'in talimati (2026-12-09): sistem hicbir TEK noktaya (Wayne, MERKEZ,
Reis'in kendi Windows makinesi) bagimli olmasin, otonom calissin. COT
verisi su ana kadar SADECE Reis'in lokal makinesinde (Windows Task
Scheduler + merkez_cot_loader.py, C:\\cta_terminal export'una bagimli)
cekiliyordu -- GitHub Actions pipeline'inin (bulut) bundan HABERI bile
yoktu, data/snapshots/latest.json'a hic COT kanit'i girmiyordu.

Bu script, CFTC'nin GENEL/UCRETSIZ API'sinden (publicreporting.cftc.gov)
TUM_URUNLER listesindeki (sources/ingestion.py) urunlerin COT verisini
DOGRUDAN ceker -- sources/adapters/cftc_cot.py +
sources/ingestion.py'de zaten var olan, test edilmis kod yolunu kullanir
(run_ingestion_pipelineForProduct). Reis'in makinesine/MERKEZ'e HIC
ihtiyac yok -- bu da COT'u gercekten otonom/bulut-ici hale getirir.

FAIL-CLOSED (Reis'in acik talimati, 2026-12-09: "sistem kilitlenmesin,
veri gelmedi/gecikme oldu rapor onsuz ciksin"): her urun kendi try/except
icinde -- bir urunun CFTC istegi basarisiz olsa/timeout olsa bile DIGER
urunler ve butun pipeline etkilenmez. should_fetch_cot() zaten her urun
icin 6 gunluk bir cooldown uyguluyor, yani COT gercekte haftada bir
tazelenir -- saatlik calistirmalarin geri kalaninda bu adim ani/ucuz
sekilde "zaten guncel" deyip gecer.
"""
import os
import sys
from pathlib import Path
from datetime import datetime, timezone

PROJECT_ROOT = Path(__file__).parent.parent.resolve()
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# sources/evidence_pool.py'nin varsayilani Reis'in Windows masaustu yoluna
# SABIT -- bulutta (Linux) bu yola yazilmamasi icin repo-relative'e
# ceviriyoruz (ayni degisken build_evidence_pool.py'nin okudugu
# data/evidence.db ile UYUSUYOR).
os.environ.setdefault("CTA_ERHAN_PROJECT_ROOT", str(PROJECT_ROOT))

from sources.ingestion import run_ingestion_pipelineForProduct, TUM_URUNLER  # noqa: E402


def main():
    print("=" * 60)
    print("CTA ERHAN TERMİNALİ — COT Fetch v1 (CFTC dogrudan, bulut)")
    print(f"Zaman: {datetime.now(timezone.utc).isoformat()}")
    print(f"Urun sayisi: {len(TUM_URUNLER)}")
    print("=" * 60)

    toplam_added = 0
    basarisiz = []

    for i, urun in enumerate(TUM_URUNLER, start=1):
        try:
            sonuc = run_ingestion_pipelineForProduct(urun)
            added = sonuc.get("added", 0)
            unavailable = sonuc.get("unavailable_sources", 0)
            toplam_added += added
            if added == 0 and unavailable > 0:
                print(f"[{i}/{len(TUM_URUNLER)}] {urun}: yeni veri yok (zaten guncel / cooldown icinde)")
            else:
                print(f"[{i}/{len(TUM_URUNLER)}] {urun}: +{added} yeni COT kaniti")
        except Exception as e:
            # FAIL-CLOSED: bir urun patlasa bile digerleri ve butun
            # pipeline devam eder -- hicbir sey kilitlenmez.
            basarisiz.append(urun)
            print(f"[{i}/{len(TUM_URUNLER)}] {urun}: [HATA] {type(e).__name__}: {e}")

    print("=" * 60)
    print(f"Toplam yeni COT kaniti: {toplam_added}")
    if basarisiz:
        print(f"[UYARI] Basarisiz urunler: {', '.join(basarisiz)} -- "
              f"digerleri ve rapor akisi ETKILENMEDI, bir sonraki "
              f"calistirmada tekrar denenecek.")
    print("=" * 60)


if __name__ == "__main__":
    main()
