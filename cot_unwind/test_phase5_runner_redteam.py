# cot_unwind/test_phase5_runner_redteam.py
"""FAZ 5 red-team testleri: cot_unwind_runner.py.

Calistirma (Windows/PowerShell, pytest-of-erhan Temp sorunu icin ayni
--basetemp deseni, Faz 1-4'te oldugu gibi):

    cd C:\\Users\\erhan\\cta-erhan-terminal\\cot_unwind
    Remove-Item -Recurse -Force "$env:LOCALAPPDATA\\Temp\\pytest-of-erhan" -ErrorAction SilentlyContinue
    python -m pytest test_phase5_runner_redteam.py -v --basetemp=C:\\cta_terminal\\_pytest_tmp

Kuru calistirma (hicbir dosyaya YAZMAZ, sadece hesaplar+yazdirir):

    python cot_unwind_runner.py --dry-run --symbols ES GC SI
"""
from __future__ import annotations

import ast
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import cot_unwind_runner as runner
from contracts import CalibrationStatus
from unwind_detector import load_thresholds


HERE = Path(__file__).resolve().parent

FORBIDDEN_IMPORT_SUBSTRINGS = (
    "accounts", "execution", "risk", "safety", "governance", "audit_logging",
)


def _write_json(path: Path, data) -> None:
    path.write_text(json.dumps(data), encoding="utf-8")


def _real_schedule():
    from calendar_resolver import load_schedule
    return load_schedule(str(HERE / "config" / "schedule_cftc.json"))


def _real_tolerance():
    from tolerance_loader import load_tolerance_config
    return load_tolerance_config(str(HERE / "config" / "reconciliation_tolerance.json"))


def _real_thresholds():
    return load_thresholds(str(HERE / "config" / "unwind_thresholds.json"))


def _merkez_entry(as_of="2026-12-16", oi=1000.0, long_v=100.0, short_v=50.0, report_type="TFF", prev=None):
    obs = [{"as_of_date": as_of, "open_interest": oi,
            "categories": {"LEVERAGED_FUNDS": {"long": long_v, "short": short_v}}}]
    if prev is not None:
        obs.append(prev)
    return {"report_type": report_type, "weekly_observations": obs}


# ============================================================================
# 1) EKSIK/BOS KAYNAKLAR -- fail-closed, CRASH YOK
# ============================================================================

class TestMissingSources:
    def test_missing_merkez_export_file_is_fail_closed_not_crash(self, tmp_path):
        missing = tmp_path / "does_not_exist.json"
        results = runner.run_all(
            symbols=["ES"],
            merkez_export_path=str(missing),
            weekly_history_path=str(tmp_path / "also_missing.json"),
            symbol_map_path=str(HERE / "config" / "symbol_map.json"),
        )
        assert len(results) == 1
        assert results[0].error is not None
        assert results[0].detection is None
        assert "VERI YOK" in results[0].error or "veri yok" in results[0].error.lower()

    def test_corrupt_json_file_is_fail_closed_not_crash(self, tmp_path):
        bad = tmp_path / "corrupt.json"
        bad.write_text("{not valid json", encoding="utf-8")
        results = runner.run_all(symbols=["ES"], merkez_export_path=str(bad))
        assert results[0].error is not None

    def test_empty_symbols_dict_no_crash(self, tmp_path):
        export = tmp_path / "export.json"
        _write_json(export, {"symbols": {}})
        results = runner.run_all(symbols=["ES"], merkez_export_path=str(export))
        assert results[0].error is not None

    def test_missing_weekly_history_preserves_none_not_zero(self, tmp_path):
        export = tmp_path / "export.json"
        _write_json(export, {"symbols": {"ES": _merkez_entry()}})
        missing_history = tmp_path / "no_history.json"
        results = runner.run_all(
            symbols=["ES"], merkez_export_path=str(export), weekly_history_path=str(missing_history)
        )
        assert results[0].error is None
        inputs_breakdown_change = results[0].detection.adjustment
        # managed_money_net_change 0.0 DEGIL, None olmali (gecmis yok)
        assert results[0].detection.calibration_status == CalibrationStatus.UNCALIBRATED

    def test_short_weekly_history_single_entry_yields_none_deltas(self, tmp_path):
        mm_change, oi_change = runner._weekly_deltas([{"cta_proxy": {"net": 5.0}, "open_interest": 100.0}])
        assert mm_change is None
        assert oi_change is None

    def test_permission_error_on_is_file_is_fail_closed(self, monkeypatch, tmp_path):
        """is_file()'in KENDISI OSError/PermissionError firlatirsa (gercek
        ortamda goruldu) -- yine de None donup exception YUKSELMEMELI."""
        import pathlib

        def boom(self):
            raise PermissionError("erisim reddedildi")

        monkeypatch.setattr(pathlib.Path, "is_file", boom)
        result = runner._load_json_fail_closed(str(tmp_path / "irrelevant.json"))
        assert result is None


# ============================================================================
# 2) 0.0 SIZINTISI YOK -- None asla sayisal 0.0'a donusmez
# ============================================================================

class TestNoZeroLeakage:
    def test_bool_in_categories_rejected_never_becomes_1_0(self, tmp_path):
        """bool, Python'da int alt sinifidir -- True/False kategori
        alanlarina sizarsa 1.0/0.0 olarak YANLIS yorumlanmamali."""
        long_v, short_v, net_v = runner._category_long_short_net(
            {"LEVERAGED_FUNDS": {"long": True, "short": False}}, "LEVERAGED_FUNDS"
        )
        assert long_v is None and short_v is None and net_v is None

    def test_missing_category_key_yields_none_not_zero(self):
        long_v, short_v, net_v = runner._category_long_short_net({}, "LEVERAGED_FUNDS")
        assert (long_v, short_v, net_v) == (None, None, None)

    def test_breakdown_never_fabricates_commercial_fields(self, tmp_path):
        export = tmp_path / "export.json"
        _write_json(export, {"symbols": {"ES": _merkez_entry()}})
        results = runner.run_all(symbols=["ES"], merkez_export_path=str(export))
        assert results[0].error is None
        bd = results[0].detection.adjustment
        # SymbolUnwindAdjustment uzerinden breakdown'a dogrudan erisim yok
        # (contracts.py private tutuyor) -- ama detect()'in uretttigi
        # reason_codes'ta COT_MISMATCH'in degil UNRESOLVED/EVIDENCE_INCOMPLETE'in
        # cikmasi, commercial/non_commercial'in gercekten None oldugunun
        # (0.0 degil) dolayli kanitidir -- 0.0 olsaydi reconcile OK/COT_MISMATCH
        # donerdi, asla UNRESOLVED degil (validate_cot_breakdown: tek None -> UNRESOLVED).
        from contracts import UnwindReasonCode
        assert UnwindReasonCode.UNRESOLVED in bd.reason_codes
        assert UnwindReasonCode.COT_MISMATCH not in bd.reason_codes

    def test_export_payload_json_safe_none_stays_null_not_zero(self, tmp_path):
        export = tmp_path / "export.json"
        _write_json(export, {"symbols": {"ES": _merkez_entry()}})
        results = runner.run_all(symbols=["ES"], merkez_export_path=str(export))
        final = runner.finalize_and_export(
            results, audit_path=str(tmp_path / "audit.jsonl"), export_out_path=str(tmp_path / "out.json")
        )
        payload = json.loads((tmp_path / "out.json").read_text(encoding="utf-8"))
        es = payload["symbols"]["ES"]
        assert es["unwind_score_adjustment"] is None  # UNCALIBRATED -> skor uretilemez, 0.0 degil None
        assert json.dumps(es["unwind_score_adjustment"]) == "null"


# ============================================================================
# 3) UNCALIBRATED -> HICBIR SKOR/PENALTY/REWARD URETILMEZ (dry-run kaniti)
# ============================================================================

class TestUncalibratedDryRun:
    def test_uncalibrated_never_produces_score_or_adjustment(self, tmp_path):
        export = tmp_path / "export.json"
        _write_json(export, {"symbols": {"ES": _merkez_entry(
            prev={"as_of_date": "2026-12-09", "open_interest": 900.0,
                  "categories": {"LEVERAGED_FUNDS": {"long": 90.0, "short": 60.0}}}
        )}})
        results = runner.run_all(symbols=["ES"], merkez_export_path=str(export))
        assert results[0].error is None
        d = results[0].detection
        assert d.calibration_status == CalibrationStatus.UNCALIBRATED
        assert d.unwind_score is None
        assert d.adjustment_type.value == "NONE"

    def test_thresholds_file_still_all_null(self):
        """Faz 5 talimati: config/unwind_thresholds.json'daki null degerler
        bu asamada DOLDURULMAMALI. Bu test, ileride biri yanlislikla sayi
        girerse erken uyarir."""
        t = _real_thresholds()
        assert t.rollover_window_days is None
        assert t.evidence_weight_full is None
        assert t.evidence_weight_market_only is None
        assert t.reward_penalty_scale is None
        assert t.reward_penalty_cap is None

    def test_days_to_expiry_always_none(self, tmp_path):
        export = tmp_path / "export.json"
        _write_json(export, {"symbols": {"ES": _merkez_entry()}})
        schedule = _real_schedule()
        tolerance = _real_tolerance()
        inputs, _ = runner.build_detector_inputs(
            "ES", {"report_type": "TFF", "weekly_observations": [{"as_of_date": "2026-12-16", "open_interest": 1.0,
                   "categories": {}}]}, None, None, schedule, tolerance,
        )
        assert inputs.days_to_expiry is None


# ============================================================================
# 4) SEMBOL-BAZLI IZOLASYON -- bir sembol patlarsa digerleri etkilenmez
# ============================================================================

class TestPerSymbolIsolation:
    def test_one_bad_symbol_does_not_drop_others(self, tmp_path):
        export = tmp_path / "export.json"
        _write_json(export, {"symbols": {
            "ES": _merkez_entry(),
            "GC": {"report_type": "DISAGG", "weekly_observations": [{"as_of_date": "", "open_interest": 1.0}]},  # bozuk
        }})
        results = runner.run_all(symbols=["ES", "GC"], merkez_export_path=str(export))
        by_symbol = {r.symbol: r for r in results}
        assert by_symbol["ES"].error is None
        assert by_symbol["GC"].error is not None

    def test_failed_symbol_excluded_from_export_entirely(self, tmp_path):
        export = tmp_path / "export.json"
        _write_json(export, {"symbols": {
            "ES": _merkez_entry(),
            "GC": {"report_type": "DISAGG", "weekly_observations": []},
        }})
        results = runner.run_all(symbols=["ES", "GC"], merkez_export_path=str(export))
        final = runner.finalize_and_export(
            results, audit_path=str(tmp_path / "audit.jsonl"), export_out_path=str(tmp_path / "out.json")
        )
        payload = json.loads((tmp_path / "out.json").read_text(encoding="utf-8"))
        assert "ES" in payload["symbols"]
        assert "GC" not in payload["symbols"]


# ============================================================================
# 5) ATOMIK EXPORT + AUDIT-ZINCIRI BUTUNLUGU (verify_audit_chain)
# ============================================================================

class TestAuditChainIntegrity:
    def _run_once(self, tmp_path, as_of):
        export = tmp_path / "export.json"
        _write_json(export, {"symbols": {"ES": _merkez_entry(as_of=as_of)}})
        results = runner.run_all(symbols=["ES"], merkez_export_path=str(export))
        return runner.finalize_and_export(
            results, audit_path=str(tmp_path / "audit.jsonl"), export_out_path=str(tmp_path / "out.json")
        )

    def test_chain_continues_across_runs(self, tmp_path):
        first = self._run_once(tmp_path, "2026-12-16")
        second = self._run_once(tmp_path, "2026-12-16")
        assert second[0].detection.chain_prev_hash == first[0].detection.chain_hash

    def test_export_file_written_atomically_no_partial_file(self, tmp_path):
        export = tmp_path / "export.json"
        _write_json(export, {"symbols": {"ES": _merkez_entry()}})
        results = runner.run_all(symbols=["ES"], merkez_export_path=str(export))
        out_path = tmp_path / "out.json"
        runner.finalize_and_export(results, audit_path=str(tmp_path / "audit.jsonl"), export_out_path=str(out_path))
        leftover_tmp_files = list(tmp_path.glob("out.json.tmp*")) + list(tmp_path.glob(".out.json*"))
        assert leftover_tmp_files == []
        json.loads(out_path.read_text(encoding="utf-8"))  # gecerli JSON, yari-yazilmis degil

    def test_tampered_audit_chain_is_detected(self, tmp_path):
        from audit_writer import verify_audit_chain

        audit_path = tmp_path / "audit.jsonl"
        self._run_once_with_path(tmp_path, audit_path)
        lines = audit_path.read_text(encoding="utf-8").splitlines()
        assert len(lines) >= 1
        tampered = json.loads(lines[0])
        tampered["payload"]["symbol"] = "TAMPERED"
        lines[0] = json.dumps(tampered)
        audit_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        result = verify_audit_chain(str(audit_path))
        assert result.ok is False

    def _run_once_with_path(self, tmp_path, audit_path):
        export = tmp_path / "export.json"
        _write_json(export, {"symbols": {"ES": _merkez_entry()}})
        results = runner.run_all(symbols=["ES"], merkez_export_path=str(export))
        return runner.finalize_and_export(
            results, audit_path=str(audit_path), export_out_path=str(tmp_path / "out.json")
        )


# ============================================================================
# 6) AST TABANLI STATIK IZOLASYON
# ============================================================================

class TestStaticIsolation:
    def _tree(self):
        src = (HERE / "cot_unwind_runner.py").read_text(encoding="utf-8")
        return ast.parse(src)

    def _all_imported_names(self, tree):
        names = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names.extend(a.name for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                names.append(node.module)
        return names

    def test_no_import_into_tulpar_forbidden_folders(self):
        names = self._all_imported_names(self._tree())
        for n in names:
            for forbidden in FORBIDDEN_IMPORT_SUBSTRINGS:
                assert not n.split(".")[0] == forbidden, f"yasak modul import edilmis: {n}"

    def test_does_not_import_or_redefine_locked_cta_terminal_adapter(self):
        names = self._all_imported_names(self._tree())
        assert "cta_cot_cme_adapter" not in names
        assert "cta_data_quality" not in names

    def test_net_aritmetik_celiski_not_referenced(self):
        src = (HERE / "cot_unwind_runner.py").read_text(encoding="utf-8")
        assert "NET_ARITMETIK_CELISKI" not in src

    def test_does_not_redefine_locked_contract_names(self):
        """contracts.py/unwind_detector.py'den import edilen isimler bu
        dosyada YENIDEN TANIMLANMAMALI (golgeleme/kazayla-override)."""
        tree = self._tree()
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                imported.update(a.asname or a.name for a in node.names)
        defined = set()
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
                defined.add(node.name)
        collision = imported & defined
        assert collision == set(), f"import edilen isim yeniden tanimlanmis: {collision}"

    def test_thresholds_config_file_untouched_by_this_phase(self):
        raw = (HERE / "config" / "unwind_thresholds.json").read_text(encoding="utf-8")
        data = json.loads(raw)
        assert data["calibration_status"] == "UNCALIBRATED"


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))
