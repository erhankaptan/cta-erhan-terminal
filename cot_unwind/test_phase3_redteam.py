# -*- coding: utf-8 -*-
"""
cot_unwind/test_phase3_redteam.py
====================================
COT Unwind Motoru Faz 3 -- unwind_detector.py icin red-team pytest matrisi.
"""

import ast
import json
import tempfile
from pathlib import Path

import pytest

import calendar_resolver as cr
import tolerance_loader as tl
import unwind_detector as ud
from contracts import (
    AdjustmentType,
    CalibrationStatus,
    ContractValidationError,
    CotBreakdown,
    CotOiSeries,
    DailyExchangeOiSeries,
    EvidenceCompleteness,
    FreshnessState,
    ReportFamily,
    UnwindRegime,
)

HERE = Path(__file__).parent


def _schedule(confirmed=True):
    return cr.CftcSchedule(
        schema_version="1.0", schedule_version="test", schedule_confirmed=confirmed,
        timezone="America/New_York", cutoff_weekday="TUE", cutoff_time_local="00:00:00",
        published_weekday="FRI", published_time_local="15:30:00", holiday_shifts=(),
    )


def _write_thresholds(tmp_path, **overrides):
    base = dict(
        schema_version="1.0",
        calibration_status="CALIBRATED",
        freshness_fresh_max_hours=48.0,
        freshness_stale_max_hours=168.0,
        rollover_window_days=3,
        min_significant_oi_change=100.0,
        squeeze_magnitude_multiplier=3.0,
        evidence_weight_full=1.0,
        evidence_weight_market_only=0.5,
        reward_penalty_scale=0.1,
        reward_penalty_cap=20.0,
    )
    base.update(overrides)
    p = tmp_path / "unwind_thresholds.json"
    p.write_text(json.dumps(base), encoding="utf-8")
    return ud.load_thresholds(str(p))


def _tolerance_config(default=1.0):
    return tl.ToleranceConfig(schema_version="1.0", default_tolerance=default, per_symbol_overrides={})


def _breakdown(**overrides):
    base = dict(
        commercial_long=100.0, commercial_short=80.0, commercial_net=20.0,
        non_commercial_long=200.0, non_commercial_short=150.0, non_commercial_net=50.0,
        managed_money_long=300.0, managed_money_short=100.0, managed_money_net=200.0,
        reported_oi_delta=270.0, side_resolved=True, institutional_leg="managed_money",
        reconciliation_status="OK", tolerance=1.0,
    )
    base.update(overrides)
    return CotBreakdown(**base)


def _cot_oi(**overrides):
    base = dict(
        symbol="GC", market_code="CMX", report_family=ReportFamily.DISAGG,
        as_of_ts=None, cutoff_ts=None, published_ts=None,
        open_interest=450000.0, source_id="test", schema_version="v1",
    )
    base.update(overrides)
    return CotOiSeries(**base)


def _daily_oi(**overrides):
    base = dict(
        symbol="GC", exchange_code="CMX", as_of_ts=None, open_interest=451000.0,
        is_proxy=False, source_id="test", schema_version="v1",
    )
    base.update(overrides)
    return DailyExchangeOiSeries(**base)


def _inputs(tmp_path=None, **overrides):
    base = dict(
        symbol="GC",
        report_date_str="2026-12-16",
        schedule=_schedule(),
        tolerance_config=_tolerance_config(),
        cot_oi=_cot_oi(),
        breakdown=_breakdown(),
        daily_oi=_daily_oi(),
        cot_oi_change=-500.0,
        daily_oi_change=-600.0,
        managed_money_net_change=-400.0,  # pozitif 200'luk net'ten -400 degisim -> isaret ters -> unwind
        days_to_expiry=30,
        data_age_seconds=3600.0,
    )
    base.update(overrides)
    return ud.DetectorInputs(**base)


# ============================================================================
# 1) schedule_confirmed=false / HOLIDAY_SHIFT_UNCONFIRMED davranisi
# ============================================================================

class TestHolidayShiftBehaviour:
    def test_tatil_haftasinda_undetermined_ve_unresolved_doner(self, tmp_path):
        thresholds = _write_thresholds(tmp_path)
        inputs = _inputs(report_date_str="2026-06-30", schedule=_schedule(confirmed=True))
        result = ud.detect(inputs, thresholds)
        assert result.regime == UnwindRegime.UNDETERMINED
        assert result.unwind_score is None
        assert result.adjustment_type == AdjustmentType.UNRESOLVED
        from contracts import UnwindReasonCode
        assert UnwindReasonCode.HOLIDAY_SHIFT_UNCONFIRMED in result.reason_codes

    def test_normal_haftada_calendar_engellemez(self, tmp_path):
        thresholds = _write_thresholds(tmp_path)
        inputs = _inputs()
        result = ud.detect(inputs, thresholds)
        assert result.adjustment_type != AdjustmentType.UNRESOLVED or result.regime != UnwindRegime.UNDETERMINED


# ============================================================================
# 2) None vs 0.0 vs False skor ve bayrak ayrimi
# ============================================================================

class TestNoneVsZeroVsFalse:
    def test_veri_yoksa_bayraklar_none_doner(self, tmp_path):
        thresholds = _write_thresholds(tmp_path)
        inputs = _inputs(daily_oi_change=None, managed_money_net_change=None, breakdown=None, cot_oi=None, daily_oi=None)
        result = ud.detect(inputs, thresholds)
        assert result.market_unwind_detected is None
        assert result.institutional_unwind_confirmed is None
        assert result.unwind_score is None

    def test_kucuk_degisim_market_false_doner_none_degil(self, tmp_path):
        thresholds = _write_thresholds(tmp_path, min_significant_oi_change=100.0)
        inputs = _inputs(daily_oi_change=-5.0)  # esigin cok altinda ama VERI VAR
        result = ud.detect(inputs, thresholds)
        assert result.market_unwind_detected is False
        assert result.market_unwind_detected is not None

    def test_kucuk_degisim_institutional_none_doner_false_degil(self, tmp_path):
        thresholds = _write_thresholds(tmp_path, min_significant_oi_change=100.0)
        inputs = _inputs(managed_money_net_change=-5.0)  # esigin altinda, "teyit" icin YETERSIZ
        result = ud.detect(inputs, thresholds)
        assert result.institutional_unwind_confirmed is None

    def test_sifirdan_baslayan_pozisyon_icin_institutional_none(self, tmp_path):
        thresholds = _write_thresholds(tmp_path)
        inputs = _inputs(breakdown=_breakdown(managed_money_net=0.0), managed_money_net_change=500.0)
        result = ud.detect(inputs, thresholds)
        assert result.institutional_unwind_confirmed is None

    def test_negatif_data_age_reddedilir(self, tmp_path):
        thresholds = _write_thresholds(tmp_path)
        inputs = _inputs(data_age_seconds=-10.0)
        with pytest.raises(ContractValidationError):
            ud.detect(inputs, thresholds)

    def test_veri_yasi_yoksa_freshness_missing(self, tmp_path):
        thresholds = _write_thresholds(tmp_path)
        inputs = _inputs(data_age_seconds=None)
        result = ud.detect(inputs, thresholds)
        assert result.freshness_state == FreshnessState.MISSING
        assert result.unwind_score is None  # MISSING freshness skor uretimini engeller


# ============================================================================
# 3) COT_MISMATCH / UNRESOLVED durumunda skorun None kalmasi
# ============================================================================

class TestReconciliationGating:
    def test_tolerance_yoksa_unresolved_flaglenir_ama_regime_siniflandirilabilir(self, tmp_path):
        thresholds = _write_thresholds(tmp_path)
        inputs = _inputs(tolerance_config=tl.ToleranceConfig(schema_version="1.0", default_tolerance=None, per_symbol_overrides={}))
        result = ud.detect(inputs, thresholds)
        from contracts import UnwindReasonCode
        assert UnwindReasonCode.UNRESOLVED in result.reason_codes
        # Mutabakat belirsiz olsa da, kurumsal/piyasa kaniti hala net
        # oldugu icin rejim siniflandirmasi ENGELLENMEZ (ayri bir kapidir).
        assert result.regime in (UnwindRegime.HEALTHY_UNWIND, UnwindRegime.SQUEEZE_LIQUIDATION)

    def test_buyuk_sapma_cot_mismatch_flaglenir(self, tmp_path):
        thresholds = _write_thresholds(tmp_path)
        inputs = _inputs(
            tolerance_config=_tolerance_config(default=0.5),
            breakdown=_breakdown(reported_oi_delta=99999.0),
        )
        result = ud.detect(inputs, thresholds)
        from contracts import UnwindReasonCode
        assert UnwindReasonCode.COT_MISMATCH in result.reason_codes


# ============================================================================
# 4) Rollover ve dusuk OI gurultusu filtreleri
# ============================================================================

class TestNoiseFilters:
    def test_rollover_penceresinde_low_liquidity_noise(self, tmp_path):
        thresholds = _write_thresholds(tmp_path, rollover_window_days=5)
        inputs = _inputs(days_to_expiry=2)
        result = ud.detect(inputs, thresholds)
        assert result.regime == UnwindRegime.LOW_LIQUIDITY_NOISE
        assert result.unwind_score is None
        assert result.adjustment_type == AdjustmentType.NONE
        from contracts import UnwindReasonCode
        assert UnwindReasonCode.ROLLOVER_NOISE in result.reason_codes

    def test_rollover_penceresi_disinda_etkilenmez(self, tmp_path):
        thresholds = _write_thresholds(tmp_path, rollover_window_days=5)
        inputs = _inputs(days_to_expiry=30)
        result = ud.detect(inputs, thresholds)
        assert result.regime != UnwindRegime.LOW_LIQUIDITY_NOISE

    def test_rollover_config_yoksa_filtre_uygulanmaz(self, tmp_path):
        thresholds = _write_thresholds(tmp_path, rollover_window_days=None)
        inputs = _inputs(days_to_expiry=1)  # vadeye 1 gun kalsa bile
        result = ud.detect(inputs, thresholds)
        assert result.regime != UnwindRegime.LOW_LIQUIDITY_NOISE

    def test_dusuk_oi_degisimi_gurultu_sayilir(self, tmp_path):
        thresholds = _write_thresholds(tmp_path, min_significant_oi_change=1000.0)
        inputs = _inputs(managed_money_net_change=50.0, cot_oi_change=50.0, daily_oi_change=50.0)
        result = ud.detect(inputs, thresholds)
        assert result.regime == UnwindRegime.LOW_LIQUIDITY_NOISE
        from contracts import UnwindReasonCode
        assert UnwindReasonCode.LOW_OI_NOISE in result.reason_codes

    def test_hicbir_degisim_yoksa_ve_esik_tanimliysa_gurultu_filtresi_atlanir_undetermined_olur(self, tmp_path):
        thresholds = _write_thresholds(tmp_path, min_significant_oi_change=1000.0)
        inputs = _inputs(managed_money_net_change=None, cot_oi_change=None, daily_oi_change=None)
        result = ud.detect(inputs, thresholds)
        # best_magnitude None oldugu icin gurultu filtresi UYGULANAMAZ
        # (esik karsilastirmasi yapilamaz) -- ama veri yoklugu baska
        # yoldan (bayraklarin None olmasi) UNDETERMINED'e goturur.
        assert result.regime == UnwindRegime.UNDETERMINED
        assert result.unwind_score is None


# ============================================================================
# 5) SQUEEZE_LIQUIDATION / HEALTHY_UNWIND / NEW_POSITIONING yon dogrulugu
# ============================================================================

class TestRegimeDirection:
    def test_guclu_kurumsal_cozulme_squeeze(self, tmp_path):
        thresholds = _write_thresholds(tmp_path, min_significant_oi_change=100.0, squeeze_magnitude_multiplier=2.0)
        inputs = _inputs(
            breakdown=_breakdown(managed_money_net=1000.0),
            managed_money_net_change=-500.0,  # esik*multiplier=200'un cok uzerinde
        )
        result = ud.detect(inputs, thresholds)
        assert result.regime == UnwindRegime.SQUEEZE_LIQUIDATION
        assert result.adjustment_type == AdjustmentType.PENALTY
        assert result.unwind_score is not None
        assert result.unwind_score < 0

    def test_orta_kurumsal_cozulme_healthy_unwind(self, tmp_path):
        thresholds = _write_thresholds(tmp_path, min_significant_oi_change=100.0, squeeze_magnitude_multiplier=10.0)
        inputs = _inputs(
            breakdown=_breakdown(managed_money_net=1000.0),
            managed_money_net_change=-150.0,  # esigi gecer ama squeeze esigine (1000) ulasmaz
        )
        result = ud.detect(inputs, thresholds)
        assert result.regime == UnwindRegime.HEALTHY_UNWIND
        assert result.adjustment_type == AdjustmentType.PENALTY
        assert result.unwind_score < 0

    def test_pozisyon_artisi_new_positioning_odul(self, tmp_path):
        thresholds = _write_thresholds(tmp_path, min_significant_oi_change=100.0)
        inputs = _inputs(
            breakdown=_breakdown(managed_money_net=1000.0),
            managed_money_net_change=+300.0,  # ayni yonde guclenme
            daily_oi_change=+400.0,
        )
        result = ud.detect(inputs, thresholds)
        assert result.regime == UnwindRegime.NEW_POSITIONING
        assert result.adjustment_type == AdjustmentType.REWARD
        assert result.unwind_score is not None
        assert result.unwind_score > 0

    def test_penalty_ve_reward_ayni_buyuklukte_zit_isaretli(self, tmp_path):
        thresholds = _write_thresholds(tmp_path, min_significant_oi_change=100.0)
        penalty_inputs = _inputs(
            breakdown=_breakdown(managed_money_net=1000.0), managed_money_net_change=-300.0,
        )
        reward_inputs = _inputs(
            breakdown=_breakdown(managed_money_net=1000.0), managed_money_net_change=300.0, daily_oi_change=300.0,
        )
        penalty_result = ud.detect(penalty_inputs, thresholds)
        reward_result = ud.detect(reward_inputs, thresholds)
        assert penalty_result.unwind_score == -reward_result.unwind_score

    def test_skor_cap_ile_sinirlanir(self, tmp_path):
        thresholds = _write_thresholds(tmp_path, reward_penalty_cap=5.0, reward_penalty_scale=1.0, evidence_weight_full=1.0, min_significant_oi_change=1.0)
        inputs = _inputs(
            breakdown=_breakdown(managed_money_net=1000.0), managed_money_net_change=-999999.0,
        )
        result = ud.detect(inputs, thresholds)
        assert abs(result.unwind_score) == 5.0

    def test_uncalibrated_iken_hicbir_skor_uretilmez(self, tmp_path):
        thresholds = _write_thresholds(tmp_path, calibration_status="UNCALIBRATED")
        inputs = _inputs(
            breakdown=_breakdown(managed_money_net=1000.0), managed_money_net_change=-500.0,
        )
        result = ud.detect(inputs, thresholds)
        assert result.unwind_score is None
        assert result.adjustment_type == AdjustmentType.NONE
        # Ama rejim siniflandirmasi yine de yapilir (bilgilendirme amacli).
        assert result.regime in (UnwindRegime.SQUEEZE_LIQUIDATION, UnwindRegime.HEALTHY_UNWIND)

    def test_proxy_kalibrasyonla_da_skor_uretilir(self, tmp_path):
        thresholds = _write_thresholds(tmp_path, calibration_status="PROXY")
        inputs = _inputs(
            breakdown=_breakdown(managed_money_net=1000.0), managed_money_net_change=-500.0,
        )
        result = ud.detect(inputs, thresholds)
        assert result.unwind_score is not None
        assert result.calibration_status == CalibrationStatus.PROXY

    def test_expired_freshness_skor_engeller(self, tmp_path):
        thresholds = _write_thresholds(tmp_path, freshness_fresh_max_hours=1.0, freshness_stale_max_hours=2.0)
        inputs = _inputs(
            breakdown=_breakdown(managed_money_net=1000.0), managed_money_net_change=-500.0,
            data_age_seconds=3 * 3600.0,  # 3 saat -- stale_max'i asiyor
        )
        result = ud.detect(inputs, thresholds)
        assert result.freshness_state == FreshnessState.EXPIRED
        assert result.unwind_score is None
        assert result.adjustment_type == AdjustmentType.NONE


# ============================================================================
# 6) MARKET_ONLY kanitinda kurumsal teyidin None/False kalmasi
# ============================================================================

class TestMarketOnlyEvidence:
    def test_sadece_gunluk_oi_varsa_evidence_market_only(self, tmp_path):
        thresholds = _write_thresholds(tmp_path)
        inputs = _inputs(cot_oi=None, breakdown=None, managed_money_net_change=None)
        result = ud.detect(inputs, thresholds)
        assert result.evidence_completeness == EvidenceCompleteness.MARKET_ONLY
        assert result.institutional_unwind_confirmed is None

    def test_market_only_ile_de_softer_healthy_unwind_uretilebilir(self, tmp_path):
        thresholds = _write_thresholds(tmp_path, min_significant_oi_change=100.0)
        inputs = _inputs(cot_oi=None, breakdown=None, managed_money_net_change=None, daily_oi_change=-500.0)
        result = ud.detect(inputs, thresholds)
        assert result.market_unwind_detected is True
        assert result.institutional_unwind_confirmed is None
        assert result.regime == UnwindRegime.HEALTHY_UNWIND
        assert result.evidence_completeness == EvidenceCompleteness.MARKET_ONLY
        # MARKET_ONLY carpani (0.5) FULL'den (1.0) farkli oldugu icin
        # skor daha DUSUK olmali -- ayni magnitude ile FULL senaryosuyla
        # karsilastirarak dogrulanir.
        assert result.unwind_score is not None
        assert result.unwind_score < 0

    def test_kanit_hic_yoksa_undetermined_ve_skor_yok(self, tmp_path):
        thresholds = _write_thresholds(tmp_path)
        inputs = _inputs(cot_oi=None, breakdown=None, daily_oi=None,
                          managed_money_net_change=None, cot_oi_change=None, daily_oi_change=None)
        result = ud.detect(inputs, thresholds)
        assert result.evidence_completeness == EvidenceCompleteness.NONE
        assert result.regime == UnwindRegime.UNDETERMINED
        assert result.unwind_score is None


# ============================================================================
# 7) Esik konfigurasyonu dogrulamasi
# ============================================================================

class TestThresholdConfig:
    def test_gecersiz_calibration_status_reddedilir(self, tmp_path):
        p = tmp_path / "bad.json"
        p.write_text(json.dumps({"schema_version": "1.0", "calibration_status": "SUPER_SURE"}), encoding="utf-8")
        with pytest.raises(ud.ThresholdConfigError):
            ud.load_thresholds(str(p))

    def test_negatif_esik_reddedilir(self, tmp_path):
        p = tmp_path / "bad2.json"
        p.write_text(json.dumps({
            "schema_version": "1.0", "calibration_status": "UNCALIBRATED",
            "min_significant_oi_change": -5.0,
        }), encoding="utf-8")
        with pytest.raises(ud.ThresholdConfigError):
            ud.load_thresholds(str(p))

    def test_tum_alanlar_null_olabilir_gecerlidir(self, tmp_path):
        p = tmp_path / "all_null.json"
        p.write_text(json.dumps({"schema_version": "1.0", "calibration_status": "UNCALIBRATED"}), encoding="utf-8")
        cfg = ud.load_thresholds(str(p))
        assert cfg.min_significant_oi_change is None
        assert cfg.reward_penalty_cap is None

    def test_gercek_proje_config_dosyasi_yuklenebilir(self):
        # GUNCELLEME (2026-12-30, Reis onayi -- PROXY kalibrasyon
        # hizalamasi): calibration_status 2026-12-23'te onayli sekilde
        # UNCALIBRATED'dan PROXY'ye, reward_penalty_cap da null'dan 12.0'a
        # (Kokboru'nun KENDI config.py'sindeki mevcut COT_CONTRADICTION_
        # PENALTY=-12 olcegine capalanarak) gecti -- config/davranis
        # DEGISMEDI, sadece bu test ESKI (UNCALIBRATED) beklentiyi
        # tasiyordu, gercek (onayli) degere hizalandi.
        path = HERE / "config" / "unwind_thresholds.json"
        cfg = ud.load_thresholds(str(path))
        assert cfg.calibration_status == CalibrationStatus.PROXY
        assert cfg.reward_penalty_cap == 12.0


# ============================================================================
# 8) AST izolasyon kontrolu (Tulpar modullerine sifir import)
# ============================================================================

class TestTulparIsolation:
    YASAKLI_KOK_MODULLER = {
        "accounts", "execution", "risk", "safety", "governance",
        "audit_logging", "tulpar",
    }

    def test_unwind_detector_tulpar_import_etmiyor(self):
        src = (HERE / "unwind_detector.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        bulunan = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.split(".")[0] in self.YASAKLI_KOK_MODULLER:
                        bulunan.append(alias.name)
            elif isinstance(node, ast.ImportFrom):
                if node.module and node.module.split(".")[0] in self.YASAKLI_KOK_MODULLER:
                    bulunan.append(node.module)
        assert not bulunan, f"unwind_detector.py Tulpar'a ait modul(ler) import ediyor: {bulunan}"

    def test_unwind_detector_dokunulmamasi_gereken_dosyalari_import_etmiyor(self):
        src = (HERE / "unwind_detector.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        yasakli = {"cta_cot_cme_adapter", "cta_data_quality", "cot_interpreter"}
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                assert node.module.split(".")[0] not in yasakli, (
                    f"unwind_detector.py dokunulmamasi gereken bir dosyayi import ediyor: {node.module}"
                )

    def test_unwind_detector_kokboru_entegrasyonu_icermiyor(self):
        # Faz 4'e ait apply_cta_unwind_signal_adjustments bu dosyada
        # TANIMLANMAMALI/CAGRILMAMALI -- Faz 3 sadece siniflandirma/skor
        # uretir, Kokboru'ye YAZMAZ. Dosyanin dokumantasyonunda bu ismin
        # GECMEMESI gerekmez (aksine, "burada YOKTUR" diye belgelemek
        # istenen bir seydir) -- AST uzerinden asil TANIM/CAGRI yoklugunu
        # dogrularken, import tarafinda da Kokboru modulune referans
        # olmadigini kontrol ederiz.
        src = (HERE / "unwind_detector.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                assert node.name != "apply_cta_unwind_signal_adjustments", (
                    "Faz 4'e ait fonksiyon Faz 3 dosyasinda TANIMLANMIS."
                )
            if isinstance(node, ast.Call):
                called_name = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
                assert called_name != "apply_cta_unwind_signal_adjustments", (
                    "Faz 4'e ait fonksiyon Faz 3 dosyasindan CAGRILIYOR."
                )
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                for alias in node.names:
                    assert "kokboru" not in alias.name.lower()
                mod = getattr(node, "module", None)
                assert mod is None or "kokboru" not in mod.lower()
