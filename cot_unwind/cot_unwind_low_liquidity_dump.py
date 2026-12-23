# cot_unwind/cot_unwind_low_liquidity_dump.py
"""TEK SEFERLIK dokum: cot_unwind_calibration_candidate.py'nin aday
(PROXY) esikleriyle LOW_LIQUIDITY_NOISE'a dusen 8 sembolu (6S, BZ, GC,
NG, PA, PL, RB, YM) detayli gosterir.

HICBIR dosyaya YAZMAZ: config/unwind_thresholds.json OKUNMAZ bile (bu
script SADECE config/unwind_thresholds_candidate_PROXY.json'u -- zaten
bir onceki adimda yazilmis, AYRI, draft dosyayi -- kullanir), export/
audit cagrilmaz (finalize_and_export() hic cagrilmiyor).

Kapsam disi import YOK: SADECE cot_unwind_runner + unwind_detector
(ikisi de zaten Faz 5'in onayli kapsami).

Calistirma:
    cd C:\\Users\\erhan\\cta-erhan-terminal\\cot_unwind
    python cot_unwind_low_liquidity_dump.py
"""
from __future__ import annotations

import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE))

import cot_unwind_runner as runner
from unwind_detector import UnwindReasonCode, _pick_best_magnitude

CANDIDATE_THRESHOLDS_PATH = str(_HERE / "config" / "unwind_thresholds_candidate_PROXY.json")
TARGET_SYMBOLS = ["6S", "BZ", "GC", "NG", "PA", "PL", "RB", "YM"]


def _reconciliation_status(reason_codes) -> str:
    if UnwindReasonCode.COT_MISMATCH in reason_codes:
        return "COT_MISMATCH"
    if UnwindReasonCode.UNRESOLVED in reason_codes:
        return "UNRESOLVED"
    if any(rc in reason_codes for rc in (UnwindReasonCode.EVIDENCE_INCOMPLETE, UnwindReasonCode.MISSING_SERIES)):
        return "N/A (breakdown yok)"
    return "OK"


def main() -> int:
    merkez = runner._load_merkez_export(runner.DEFAULT_MERKEZ_EXPORT_PATH)
    weekly = runner._load_weekly_history(runner.DEFAULT_WEEKLY_HISTORY_PATH)
    symbol_map = runner._load_symbol_map(runner.DEFAULT_SYMBOL_MAP_PATH)

    schedule_errors = []
    try:
        from calendar_resolver import load_schedule
        schedule = load_schedule(runner.DEFAULT_SCHEDULE_PATH)
    except Exception as exc:
        schedule_errors.append(str(exc))
        schedule = None

    try:
        from tolerance_loader import load_tolerance_config
        tolerance_config = load_tolerance_config(runner.DEFAULT_TOLERANCE_PATH)
    except Exception as exc:
        schedule_errors.append(str(exc))
        tolerance_config = None

    if schedule_errors:
        print("HATA -- schedule/tolerance yuklenemedi, dokum CIKARILAMAZ:", schedule_errors)
        return 1

    results = runner.run_all(
        symbols=TARGET_SYMBOLS,
        merkez_export_path=runner.DEFAULT_MERKEZ_EXPORT_PATH,
        weekly_history_path=runner.DEFAULT_WEEKLY_HISTORY_PATH,
        symbol_map_path=runner.DEFAULT_SYMBOL_MAP_PATH,
        thresholds_path=CANDIDATE_THRESHOLDS_PATH,  # SADECE aday/draft dosya -- gercek config'e DOKUNULMADI
    )

    header = (
        f"{'SEMBOL':<6} {'RAPOR_TARIHI':<13} {'MM_NET_CHANGE':<15} {'COT_OI_CHANGE':<15} "
        f"{'BEST_MAGNITUDE':<15} {'KANIT_TAMLIGI':<14} {'MUTABAKAT':<20} {'REJIM':<20} {'SKOR'}"
    )
    print(header)
    print("-" * len(header))

    for r in results:
        if r.error is not None:
            print(f"{r.symbol:<6} HATA: {r.error}")
            continue

        merkez_entry = merkez.get(r.symbol)
        observations = (merkez_entry or {}).get("weekly_observations") or []
        latest_obs = observations[0] if observations else {}
        report_date = latest_obs.get("as_of_date", "?")

        inputs, _ = runner.build_detector_inputs(
            symbol=r.symbol,
            merkez_entry=merkez_entry,
            weekly_history=weekly.get(r.symbol),
            symbol_map_entry=symbol_map.get(r.symbol),
            schedule=schedule,
            tolerance_config=tolerance_config,
        )
        best_mag = _pick_best_magnitude(inputs)

        d = r.detection
        print(
            f"{r.symbol:<6} {report_date:<13} {str(inputs.managed_money_net_change):<15} "
            f"{str(inputs.cot_oi_change):<15} {str(best_mag):<15} "
            f"{d.evidence_completeness.value:<14} {_reconciliation_status(d.reason_codes):<20} "
            f"{d.regime.value:<20} {d.unwind_score}"
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
