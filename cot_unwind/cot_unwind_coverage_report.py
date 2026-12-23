# cot_unwind/cot_unwind_coverage_report.py
"""FAZ 5 SONRASI -- symbol_map.json'daki TUM semboller icin --dry-run
kapsam envanteri. HICBIR dosyaya YAZMAZ (ne export.json, ne audit
zinciri, ne de config/unwind_thresholds.json) -- SADECE cot_unwind_
runner.py'nin ZATEN VAR OLAN okuma/hesaplama fonksiyonlarini (run_all,
ozel yukleyiciler) cagirip ekrana/JSON'a bir rapor basar.

Kapsam disi hicbir modul import edilmez: SADECE cot_unwind_runner,
contracts, unwind_detector (hepsi zaten Faz 5'in kendi, onaylanmis
kapsami). contracts.py/cot_interpreter.py/cta_cot_cme_adapter.py/
cta_data_quality.py'ye DOKUNULMAZ (okunmaz bile) -- cot_unwind_runner.py
zaten onlari import ETMIYOR (bkz. test_phase5_runner_redteam.py::
TestStaticIsolation), bu rapor da onun uzerine kurulu oldugu icin ayni
izolasyonu miras alir.

Calistirma (Windows/PowerShell):

    cd C:\\Users\\erhan\\cta-erhan-terminal\\cot_unwind
    python cot_unwind_coverage_report.py
    python cot_unwind_coverage_report.py --json kapsam_raporu.json
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Dict, List, Optional

_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE))

import cot_unwind_runner as runner
from unwind_detector import UnwindReasonCode


def _reconciliation_status(reason_codes) -> str:
    """detect() reconciliation_status'u DOGRUDAN DISARI VERMIYOR (sadece
    reason_codes'a COT_MISMATCH/UNRESOLVED olarak yansitiyor) -- burada
    YENI bir hesap YAPILMAZ, sadece zaten uretilmis reason_codes'tan
    GERIYE OKUNUR (contracts.validate_cot_breakdown()'un dondurdugu 3
    deger -- OK/COT_MISMATCH/UNRESOLVED -- ile BIREBIR AYNI anlam)."""
    if UnwindReasonCode.COT_MISMATCH in reason_codes:
        return "COT_MISMATCH"
    if UnwindReasonCode.UNRESOLVED in reason_codes:
        return "UNRESOLVED"
    if any(rc in reason_codes for rc in (UnwindReasonCode.EVIDENCE_INCOMPLETE, UnwindReasonCode.MISSING_SERIES)):
        # breakdown hic yoktu (mutabakat denenemedi) -- OK/MISMATCH/UNRESOLVED
        # UCLUSUNUN DISINDA, "degerlendirilemedi" durumu -- UYDURULMAZ.
        return "N/A (breakdown yok)"
    return "OK"


def _missing_sources_for_symbol(
    symbol: str,
    merkez: Dict[str, dict],
    weekly: Dict[str, list],
) -> Dict[str, object]:
    merkez_entry = merkez.get(symbol)
    observations = (merkez_entry or {}).get("weekly_observations") or []
    weekly_hist = weekly.get(symbol)

    rollover = None
    cme_oi_present = False
    if runner.cme_oi_loader is not None:
        try:
            latest_daily = runner.cme_oi_loader.get_latest_oi(symbol)
            cme_oi_present = bool(latest_daily)
            rollover = runner.cme_oi_loader.is_rollover_in_progress(symbol)
        except Exception:
            cme_oi_present = False
            rollover = None

    return {
        "weekly_observations": bool(observations),
        "cot_weekly_history": isinstance(weekly_hist, list) and len(weekly_hist) >= 2,
        "cme_oi_history": cme_oi_present,
        "rollover": rollover,
    }


def build_coverage_report(
    merkez_export_path: str = runner.DEFAULT_MERKEZ_EXPORT_PATH,
    weekly_history_path: str = runner.DEFAULT_WEEKLY_HISTORY_PATH,
    symbol_map_path: str = runner.DEFAULT_SYMBOL_MAP_PATH,
) -> List[dict]:
    symbol_map = runner._load_symbol_map(symbol_map_path)
    all_symbols = sorted(symbol_map.keys())
    if not all_symbols:
        raise RuntimeError(
            f"symbol_map.json bos/okunamadi ({symbol_map_path}) -- envanter CIKARILAMAZ "
            f"(fail-closed: bos liste uzerinden 'her sey eksik' gibi YANLIS bir rapor UYDURULMAZ)."
        )

    merkez = runner._load_merkez_export(merkez_export_path)
    weekly = runner._load_weekly_history(weekly_history_path)

    # run_all() -- HICBIR export/audit dosyasina YAZMAZ (sadece detect() calistirir,
    # finalize_and_export() cagrilmiyor).
    results = runner.run_all(
        symbols=all_symbols,
        merkez_export_path=merkez_export_path,
        weekly_history_path=weekly_history_path,
        symbol_map_path=symbol_map_path,
    )

    rows = []
    for r in results:
        missing = _missing_sources_for_symbol(r.symbol, merkez, weekly)
        if r.error is not None:
            rows.append({
                "symbol": r.symbol,
                "regime": None,
                "calibration_status": None,
                "freshness_state": None,
                "evidence_completeness": None,
                "reconciliation_status": None,
                "missing_sources": missing,
                "hata": r.error,
            })
            continue
        d = r.detection
        rows.append({
            "symbol": r.symbol,
            "regime": d.regime.value,
            "calibration_status": d.calibration_status.value,
            "freshness_state": d.freshness_state.value,
            "evidence_completeness": d.evidence_completeness.value,
            "reconciliation_status": _reconciliation_status(d.reason_codes),
            "missing_sources": missing,
            "hata": None,
        })
    return rows


def _fmt_missing(missing: Dict[str, object]) -> str:
    parts = []
    for key in ("weekly_observations", "cot_weekly_history", "cme_oi_history"):
        parts.append(f"{key}={'VAR' if missing[key] else 'YOK'}")
    parts.append(f"rollover={missing['rollover']}")
    return " ".join(parts)


def print_report(rows: List[dict]) -> None:
    header = (
        f"{'SEMBOL':<6} {'REGIME':<20} {'KALIBRASYON':<14} {'FRESHNESS':<10} "
        f"{'KANIT_TAMLIGI':<14} {'MUTABAKAT':<22} EKSIK_KAYNAKLAR"
    )
    print(header)
    print("-" * len(header))
    for row in rows:
        if row["hata"] is not None:
            print(f"{row['symbol']:<6} {'HATA':<20} {'-':<14} {'-':<10} {'-':<14} {'-':<22} {row['hata']}")
            continue
        print(
            f"{row['symbol']:<6} {row['regime']:<20} {row['calibration_status']:<14} "
            f"{row['freshness_state']:<10} {row['evidence_completeness']:<14} "
            f"{row['reconciliation_status']:<22} {_fmt_missing(row['missing_sources'])}"
        )

    print()
    total = len(rows)
    hatali = [r for r in rows if r["hata"] is not None]
    tamamlar = [r for r in rows if r["hata"] is None]
    full_count = sum(1 for r in tamamlar if r["evidence_completeness"] == "FULL")
    market_only_count = sum(1 for r in tamamlar if r["evidence_completeness"] == "MARKET_ONLY")
    none_evidence_count = sum(1 for r in tamamlar if r["evidence_completeness"] not in ("FULL", "MARKET_ONLY"))
    unresolved_or_missing = [
        r for r in tamamlar
        if r["reconciliation_status"] in ("UNRESOLVED", "N/A (breakdown yok)")
        or not r["missing_sources"]["weekly_observations"]
    ]

    print(f"TOPLAM sembol (symbol_map.json): {total}")
    print(f"  Hata/VERI YOK (bu calistirmada atlandi): {len(hatali)}")
    print(f"  Islenebilen (detect() calisti): {len(tamamlar)}")
    print(f"    evidence_completeness=FULL        : {full_count}")
    print(f"    evidence_completeness=MARKET_ONLY  : {market_only_count}")
    print(f"    evidence_completeness=diger/YOK     : {none_evidence_count}")
    print(f"  Mutabakat UNRESOLVED veya kaynak eksikligi yuzunden ")
    print(f"  kalibrasyon orneklemine GUVENILMEZ sayilmasi gereken sembol sayisi: {len(unresolved_or_missing)}")
    if unresolved_or_missing:
        print(f"    -> {', '.join(r['symbol'] for r in unresolved_or_missing)}")
    if hatali:
        print(f"  VERI YOK (hic islenemeyen) semboller: {', '.join(r['symbol'] for r in hatali)}")


def main(argv: Optional[List[str]] = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Faz 5 sonrasi tam kapsam envanteri (dry-run, hicbir dosyaya YAZMAZ)")
    parser.add_argument("--json", default=None, help="Raporu bu yola JSON olarak da yaz (export/audit DEGIL, sadece bu analiz raporu).")
    args = parser.parse_args(argv)

    rows = build_coverage_report()
    print_report(rows)

    if args.json:
        Path(args.json).write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"\n[YAZILDI] kapsam raporu -> {args.json}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
