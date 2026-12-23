# -*- coding: utf-8 -*-
"""
cot_unwind/test_phase4_cot_unwind_export_redteam.py
====================================================
FAZ 4 -- cot_unwind_export.py (serialization + audit-zinciri baglama)
icin red-team test matrisi.

Kapsam: hash-zinciri manipulasyonu, None/0.0 sizintisi export'ta da
korunuyor mu, JSON semasinin Kokboru/CTA Terminali okuyucularinin
bekledigi alanlari tasiyip tasimadigi, atomik yazma.
"""
from __future__ import annotations

import json
import os

import pytest

import cot_unwind_export as cue
from audit_writer import append_record, verify_audit_chain
from contracts import (
    AdjustmentType,
    CalibrationStatus,
    EvidenceCompleteness,
    FreshnessState,
    SymbolUnwindAdjustment,
    UnwindRegime,
    compute_canonical_inputs_hash,
)
from unwind_detector import UnwindDetectionResult


def _adj(symbol="ES", score=-3.5, adj_type=AdjustmentType.PENALTY,
         regime=UnwindRegime.HEALTHY_UNWIND,
         evidence=EvidenceCompleteness.FULL,
         calib=CalibrationStatus.CALIBRATED,
         fresh=FreshnessState.FRESH, note=None):
    h = compute_canonical_inputs_hash({"symbol": symbol, "score": score})
    return SymbolUnwindAdjustment(
        symbol=symbol, regime=regime, evidence_completeness=evidence,
        calibration_status=calib, freshness_state=fresh,
        unwind_score=score, adjustment_type=adj_type, reason_codes=(),
        inputs_hash=h, chain_prev_hash=None, chain_hash=None,
        evidence_only_note=note,
    )


def _result(**kw):
    market = kw.pop("market_unwind_detected", True)
    inst = kw.pop("institutional_unwind_confirmed", True)
    return UnwindDetectionResult(
        adjustment=_adj(**kw),
        market_unwind_detected=market,
        institutional_unwind_confirmed=inst,
    )


class TestAuditChainFinalize:
    def test_ilk_kayit_genesis_prev_hash_alir(self, tmp_path):
        audit_path = str(tmp_path / "audit.jsonl")
        r = _result(symbol="ES")
        finalized = cue.finalize_with_audit_chain(r, audit_path)
        assert finalized.adjustment.chain_prev_hash is not None
        assert finalized.adjustment.chain_hash is not None
        # Orijinal nesne DEGISMEDI (frozen -- immutability kaniti)
        assert r.adjustment.chain_hash is None

    def test_ardisik_kayitlar_zincirlenir(self, tmp_path):
        audit_path = str(tmp_path / "audit.jsonl")
        r1 = cue.finalize_with_audit_chain(_result(symbol="ES"), audit_path)
        r2 = cue.finalize_with_audit_chain(_result(symbol="NQ"), audit_path)
        assert r2.adjustment.chain_prev_hash == r1.adjustment.chain_hash
        assert r2.adjustment.chain_hash != r1.adjustment.chain_hash

    def test_finalize_all_sirali_zincirler(self, tmp_path):
        audit_path = str(tmp_path / "audit.jsonl")
        results = [_result(symbol=s) for s in ("ES", "NQ", "RTY")]
        finalized = cue.finalize_all_with_audit_chain(results, audit_path)
        assert finalized[1].adjustment.chain_prev_hash == finalized[0].adjustment.chain_hash
        assert finalized[2].adjustment.chain_prev_hash == finalized[1].adjustment.chain_hash

    def test_verify_audit_chain_temiz_zinciri_onaylar(self, tmp_path):
        audit_path = str(tmp_path / "audit.jsonl")
        cue.finalize_all_with_audit_chain(
            [_result(symbol=s) for s in ("ES", "NQ")], audit_path
        )
        result = verify_audit_chain(audit_path)
        assert result.ok is True

    def test_tek_satir_manipule_edilince_zincir_kirilir(self, tmp_path):
        audit_path = str(tmp_path / "audit.jsonl")
        cue.finalize_all_with_audit_chain(
            [_result(symbol=s) for s in ("ES", "NQ", "RTY")], audit_path
        )
        lines = open(audit_path, "r", encoding="utf-8").read().splitlines()
        tampered = json.loads(lines[1])
        tampered["payload"]["unwind_score"] = -999.0
        lines[1] = json.dumps(tampered, sort_keys=True, separators=(",", ":"))
        with open(audit_path, "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(lines) + "\n")

        result = verify_audit_chain(audit_path)
        assert result.ok is False
        assert result.broken_at_seq is not None

    def test_satir_silinince_zincir_kirilir(self, tmp_path):
        audit_path = str(tmp_path / "audit.jsonl")
        cue.finalize_all_with_audit_chain(
            [_result(symbol=s) for s in ("ES", "NQ", "RTY")], audit_path
        )
        lines = open(audit_path, "r", encoding="utf-8").read().splitlines()
        del lines[1]
        with open(audit_path, "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(lines) + "\n")

        result = verify_audit_chain(audit_path)
        assert result.ok is False


class TestExportSchema:
    def test_none_skor_export_edilince_de_none_kalir(self, tmp_path):
        """UNRESOLVED/UNCALIBRATED -- unwind_score None iken export'ta da
        None olarak kalmali, 0.0'a ASLA dusurulmemeli."""
        r = _result(
            symbol="ES", score=None, adj_type=AdjustmentType.UNRESOLVED,
            calib=CalibrationStatus.UNCALIBRATED,
            market_unwind_detected=None, institutional_unwind_confirmed=None,
        )
        payload = cue.build_export_payload([r])
        entry = payload["symbols"]["ES"]
        assert entry["unwind_score_adjustment"] is None
        assert entry["unwind_score_adjustment"] != 0.0
        assert entry["market_unwind_detected"] is None
        assert entry["institutional_unwind_confirmed"] is None

    def test_false_ile_none_export_sonrasi_da_ayri_kalir(self, tmp_path):
        r = _result(symbol="ES", market_unwind_detected=False,
                     institutional_unwind_confirmed=None)
        payload = cue.build_export_payload([r])
        entry = payload["symbols"]["ES"]
        assert entry["market_unwind_detected"] is False
        assert entry["institutional_unwind_confirmed"] is None
        assert entry["market_unwind_detected"] is not None

    def test_payload_beklenen_tum_alanlari_tasir(self, tmp_path):
        r = _result(symbol="ES")
        payload = cue.build_export_payload([r])
        assert payload["schema_version"] == "1.0"
        assert "generated_at" in payload
        entry = payload["symbols"]["ES"]
        for field in (
            "symbol", "regime", "evidence_completeness", "calibration_status",
            "freshness_state", "unwind_score_adjustment", "adjustment_type",
            "reason_codes", "market_unwind_detected",
            "institutional_unwind_confirmed", "evidence_only_note",
            "inputs_hash", "chain_prev_hash", "chain_hash",
        ):
            assert field in entry, f"export semasinda eksik alan: {field}"

    def test_enumlar_json_safe_string_olarak_cikar(self, tmp_path):
        r = _result(symbol="ES", regime=UnwindRegime.SQUEEZE_LIQUIDATION)
        payload = cue.build_export_payload([r])
        entry = payload["symbols"]["ES"]
        assert entry["regime"] == "SQUEEZE_LIQUIDATION"
        assert isinstance(entry["regime"], str)
        json.dumps(payload)  # gercekten JSON-serialize edilebiliyor mu

    def test_naive_generated_at_reddedilir(self):
        import datetime as _dt
        with pytest.raises(cue.ExportError):
            cue.build_export_payload([_result(symbol="ES")], generated_at=_dt.datetime(2026, 1, 1))

    def test_chain_bilgisi_finalize_sonrasi_export_e_tasinir(self, tmp_path):
        audit_path = str(tmp_path / "audit.jsonl")
        finalized = cue.finalize_with_audit_chain(_result(symbol="ES"), audit_path)
        payload = cue.build_export_payload([finalized])
        entry = payload["symbols"]["ES"]
        assert entry["chain_hash"] == finalized.adjustment.chain_hash
        assert entry["chain_prev_hash"] == finalized.adjustment.chain_prev_hash


class TestAtomicWrite:
    def test_write_export_dosyayi_gercekten_yazar_ve_okunabilir(self, tmp_path):
        out_path = str(tmp_path / "cot_unwind_export.json")
        r = _result(symbol="ES")
        payload = cue.build_export_payload([r])
        cue.write_export(payload, out_path)
        assert os.path.isfile(out_path)
        with open(out_path, "r", encoding="utf-8") as f:
            reloaded = json.load(f)
        assert reloaded["symbols"]["ES"]["symbol"] == "ES"

    def test_write_export_sonrasi_temp_dosya_kalmaz(self, tmp_path):
        out_path = str(tmp_path / "cot_unwind_export.json")
        cue.write_export(cue.build_export_payload([_result(symbol="ES")]), out_path)
        remaining = [p for p in os.listdir(tmp_path) if p.endswith(".tmp")]
        assert remaining == []

    def test_write_export_var_olan_dosyanin_uzerine_guvenle_yazar(self, tmp_path):
        out_path = str(tmp_path / "cot_unwind_export.json")
        cue.write_export(cue.build_export_payload([_result(symbol="ES")]), out_path)
        cue.write_export(cue.build_export_payload([_result(symbol="NQ")]), out_path)
        with open(out_path, "r", encoding="utf-8") as f:
            reloaded = json.load(f)
        assert "NQ" in reloaded["symbols"]
        assert "ES" not in reloaded["symbols"]
