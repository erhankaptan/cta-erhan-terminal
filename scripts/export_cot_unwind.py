# -*- coding: utf-8 -*-
r"""
scripts/export_cot_unwind.py

cot_unwind -> data/ -> GitHub Actions kalici koprusu (Reis onayi, 2026-12-30).

Reis'in 4 kosulu:
1. Girdi: C:\cta_terminal (merkez) KILITLI/erisilemez olabilir -- bu durumda
   cot_unwind_runner.py'nin (bu oturumda eklenen) weekly_history fallback'i
   devreye girer (data/cot_weekly_history.json). Hangi kaynagin kullanildigi
   cot_unwind_runner.py icinde zaten log'lanir (source_id=WEEKLY_HISTORY_FALLBACK
   / MERKEZ_CME_COT_EXPORT). Ikisi de yoksa RunnerSymbolError ile sembol bazli
   fail-closed (pipeline KIRILMAZ, o sembol sadece HATA/disarida kalir).
2. Cikti: data/cot_unwind_export.json (CTA_ERHAN_UNWIND_EXPORT_PATH yerine
   dogrudan export_out_path parametresiyle, ayni etki). report_date
   degismediyse GEREKSIZ DIFF/COMMIT URETILMEZ -- bu script, data/
   cot_weekly_history.json'daki EN GUNCEL report_date'i daha once
   export ETMISSE (bkz. data/cot_unwind_export_marker.json) calistirmayi
   BASTAN ATLAR (runner hic cagrilmaz, audit-chain'e YENI KAYIT EKLENMEZ).
3. Kapsam: unwind_thresholds.json null alanlari, kapsam_raporu.json,
   CHURN_WATCH -- HICBIRINE DOKUNULMAZ. Bu script SADECE mevcut
   cot_unwind_runner.py'yi cagirir, yeni esik/skor/karar URETMEZ.
4. Bu script fail-closed'dir: beklenmeyen bir hata pipeline'i KIRMAZ
   (workflow'daki `continue-on-error: true` ile AYNI felsefe) -- hata
   olursa stderr'e Turkce aciklama yazar, exit code 0 ile cikar (rapor/
   fiyat adimlarini ENGELLEMESIN diye).
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Optional

_HERE = Path(__file__).resolve().parent
_PROJECT_ROOT = _HERE.parent
_COT_UNWIND_DIR = _PROJECT_ROOT / "cot_unwind"

DATA_DIR = _PROJECT_ROOT / "data"
WEEKLY_HISTORY_PATH = DATA_DIR / "cot_weekly_history.json"
EXPORT_OUT_PATH = DATA_DIR / "cot_unwind_export.json"
AUDIT_PATH = DATA_DIR / "cot_unwind_audit_chain.jsonl"
# Bu marker SADECE bu koprunun kendi defteri -- cot_unwind'in export
# semasina (Kokboru/CTA Terminali'nin okudugu JSON) HICBIR ALAN EKLEMEZ.
MARKER_PATH = DATA_DIR / "cot_unwind_export_marker.json"


def _latest_report_date_in_weekly_history(path: Path) -> Optional[str]:
    """data/cot_weekly_history.json'daki TUM sembollerin EN GUNCEL
    report_date'ini (string karsilastirmasi -- ISO 'YYYY-MM-DD' formati
    lexicographic sirayla da dogru sonuc verir) dondurur. Dosya yoksa/
    bozuksa None (fail-closed, 0/bugunku-tarih UYDURULMAZ)."""
    try:
        raw = path.read_text(encoding="utf-8")
        data = json.loads(raw)
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    latest: Optional[str] = None
    for _symbol, entries in data.items():
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            rd = entry.get("report_date")
            if isinstance(rd, str) and rd and (latest is None or rd > latest):
                latest = rd
    return latest


def _read_marker(path: Path) -> Optional[str]:
    try:
        raw = path.read_text(encoding="utf-8")
        data = json.loads(raw)
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    val = data.get("last_exported_report_date")
    return val if isinstance(val, str) else None


def _write_marker(path: Path, report_date: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"last_exported_report_date": report_date}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def main() -> int:
    sys.path.insert(0, str(_COT_UNWIND_DIR))
    try:
        import cot_unwind_runner  # type: ignore
    except Exception as exc:  # pragma: no cover - fail-closed guard
        print(f"[COT-UNWIND-EXPORT] HATA: cot_unwind_runner import edilemedi: {exc} "
              f"-- export atlaniyor, pipeline devam ediyor.")
        return 0

    latest_report_date = _latest_report_date_in_weekly_history(WEEKLY_HISTORY_PATH)
    if latest_report_date is None:
        print("[COT-UNWIND-EXPORT] data/cot_weekly_history.json'da report_date "
              "bulunamadi (dosya yok/bos/bozuk) -- export atlaniyor, pipeline devam ediyor.")
        return 0

    last_exported = _read_marker(MARKER_PATH)
    if last_exported == latest_report_date:
        print(f"[COT-UNWIND-EXPORT] En guncel report_date ({latest_report_date}) zaten "
              f"export edilmis -- GEREKSIZ DIFF/COMMIT URETILMESIN diye calistirma "
              f"atlaniyor (runner cagrilmadi, audit-chain'e yeni kayit eklenmedi).")
        return 0

    try:
        # weekly_history_path BURADA ACIKCA veriliyor -- yoksa cot_unwind_
        # runner.run_all() kendi varsayilan (gercek proje) yolunu kullanir,
        # bu da bu modulun kendi WEEKLY_HISTORY_PATH'ini (testlerde izole
        # edilen gecici dosyayi) SESSIZCE GOZ ARDI eder.
        results = cot_unwind_runner.run_all(weekly_history_path=str(WEEKLY_HISTORY_PATH))
        cot_unwind_runner._print_dry_run_report(results)
        results = cot_unwind_runner.finalize_and_export(
            results, audit_path=str(AUDIT_PATH), export_out_path=str(EXPORT_OUT_PATH)
        )
    except Exception as exc:  # pragma: no cover - fail-closed guard
        print(f"[COT-UNWIND-EXPORT] HATA: calistirma basarisiz: {exc} -- "
              f"export/marker GUNCELLENMEDI, pipeline devam ediyor.")
        return 0

    hata_sayisi = sum(1 for r in results if r.error is not None)
    basarili_sayisi = len(results) - hata_sayisi
    print(f"[COT-UNWIND-EXPORT] report_date={latest_report_date} -- "
          f"{basarili_sayisi} sembol basarili, {hata_sayisi} sembol HATA (disarida birakildi).")

    _write_marker(MARKER_PATH, latest_report_date)
    print(f"[COT-UNWIND-EXPORT] YAZILDI: {EXPORT_OUT_PATH} (marker: {MARKER_PATH})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
