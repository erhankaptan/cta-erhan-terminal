# -*- coding: utf-8 -*-
"""
cot_unwind/test_contracts_redteam.py
=====================================
COT Unwind Motoru Faz 1 -- contracts.py icin red-team pytest matrisi.

Amac: contracts.py'nin fail-closed kurallarini KASITLI OLARAK kirmaya
calisan girdilerle test etmek. Her test, ya bir ContractValidationError
beklemeli (kural dogru ihlal edilmisse reddediliyor mu?) ya da belirli
bir fail-closed sonucu (None/UNRESOLVED/NONE) dogrulamali (belirsizlik
sessizce "iyi" bir degere donusturuluyor mu, diye).
"""

import math
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from contracts import (
    AdjustmentType,
    CalibrationStatus,
    ContractValidationError,
    CotBreakdown,
    CotOiSeries,
    DailyExchangeOiSeries,
    EvidenceCompleteness,
    FreshnessState,
    KokboruUnwindInput,
    ReportFamily,
    SymbolUnwindAdjustment,
    UnwindReasonCode,
    UnwindRegime,
    compute_canonical_inputs_hash,
    legacy_equivalent,
    normalize_report_family,
    resolve_evidence_completeness,
    validate_cot_breakdown,
)


UTC = timezone.utc


def _utc(y, m, d, h=0, mi=0, s=0):
    return datetime(y, m, d, h, mi, s, tzinfo=UTC)


def _valid_cot_oi(**overrides):
    base = dict(
        symbol="GC",
        market_code="CMX",
        report_family=ReportFamily.TFF,
        as_of_ts=_utc(2026, 12, 19),
        cutoff_ts=_utc(2026, 12, 16, 13, 30),
        published_ts=_utc(2026, 12, 19, 20, 30),
        open_interest=450000.0,
        source_id="cta_erhan.merkez_cot_loader",
        schema_version="v1",
    )
    base.update(overrides)
    return CotOiSeries(**base)


def _valid_breakdown(**overrides):
    base = dict(
        commercial_long=100.0,
        commercial_short=80.0,
        commercial_net=20.0,
        non_commercial_long=200.0,
        non_commercial_short=150.0,
        non_commercial_net=50.0,
        managed_money_long=120.0,
        managed_money_short=100.0,
        managed_money_net=20.0,
        reported_oi_delta=90.0,
        side_resolved=True,
        institutional_leg="managed_money",
        reconciliation_status="OK",
        tolerance=1.0,
    )
    base.update(overrides)
    return CotBreakdown(**base)


def _valid_daily_oi(**overrides):
    base = dict(
        symbol="GC",
        exchange_code="CMX",
        as_of_ts=_utc(2026, 12, 19),
        open_interest=451000.0,
        is_proxy=False,
        source_id="cme_oi_loader",
        schema_version="v1",
    )
    base.update(overrides)
    return DailyExchangeOiSeries(**base)


def _valid_adjustment(**overrides):
    base = dict(
        symbol="GC",
        regime=UnwindRegime.NEW_POSITIONING,
        evidence_completeness=EvidenceCompleteness.FULL,
        calibration_status=CalibrationStatus.CALIBRATED,
        freshness_state=FreshnessState.FRESH,
        unwind_score=12.5,
        adjustment_type=AdjustmentType.REWARD,
        reason_codes=(),
        inputs_hash="a" * 64,
        chain_prev_hash=None,
        chain_hash="b" * 64,
        evidence_only_note=None,
    )
    base.update(overrides)
    return SymbolUnwindAdjustment(**base)


# ============================================================================
# 1) None vs 0.0 -- hicbir yerde eksik veri "sifir" olarak gecmemeli
# ============================================================================

class TestNoneVsZero:
    def test_open_interest_none_kabul_edilir_sifir_degildir(self):
        s = _valid_cot_oi(open_interest=None)
        assert s.open_interest is None  # sessizce 0.0 olmadi

    def test_unwind_score_none_iken_penalty_reddedilir(self):
        with pytest.raises(ContractValidationError):
            _valid_adjustment(unwind_score=None, adjustment_type=AdjustmentType.PENALTY)

    def test_unwind_score_none_iken_reward_reddedilir(self):
        with pytest.raises(ContractValidationError):
            _valid_adjustment(unwind_score=None, adjustment_type=AdjustmentType.REWARD)

    def test_unwind_score_none_ile_none_adjustment_gecerli(self):
        adj = _valid_adjustment(unwind_score=None, adjustment_type=AdjustmentType.NONE)
        assert adj.unwind_score is None
        assert adj.adjustment_type == AdjustmentType.NONE

    def test_unwind_score_none_ile_unresolved_gecerli(self):
        adj = _valid_adjustment(unwind_score=None, adjustment_type=AdjustmentType.UNRESOLVED)
        assert adj.unwind_score is None

    def test_validate_cot_breakdown_eksik_girdi_zero_degil_unresolved_doner(self):
        # commercial_net eksik (None) -- 0.0 VARSAYILMAZ, UNRESOLVED doner.
        status = validate_cot_breakdown(
            commercial_net=None,
            non_commercial_net=50.0,
            managed_money_net=20.0,
            reported_oi_delta=70.0,
            tolerance=1.0,
        )
        assert status == "UNRESOLVED"

    def test_validate_cot_breakdown_tum_degerler_dolu_ve_tutarli_ok_doner(self):
        status = validate_cot_breakdown(
            commercial_net=20.0,
            non_commercial_net=50.0,
            managed_money_net=20.0,
            reported_oi_delta=90.0,
            tolerance=1.0,
        )
        assert status == "OK"

    def test_is_proxy_false_ile_none_karistirilamaz(self):
        # is_proxy bool olmak zorunda; None kabul edilmez (proxy olup
        # olmadigi bilgisi "bilinmiyor" diye sessizce False'a dusmemeli).
        with pytest.raises(ContractValidationError):
            DailyExchangeOiSeries(
                symbol="GC", exchange_code="CMX", as_of_ts=_utc(2026, 12, 19),
                open_interest=1000.0, is_proxy=None,  # type: ignore[arg-type]
                source_id="x", schema_version="v1",
            )


# ============================================================================
# 2) NaN / inf / -inf reddi
# ============================================================================

class TestNanInf:
    @pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
    def test_open_interest_nan_inf_reddedilir(self, bad):
        with pytest.raises(ContractValidationError):
            _valid_cot_oi(open_interest=bad)

    @pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
    def test_unwind_score_nan_inf_reddedilir(self, bad):
        with pytest.raises(ContractValidationError):
            _valid_adjustment(unwind_score=bad, adjustment_type=AdjustmentType.NONE)

    @pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
    def test_breakdown_alaninda_nan_inf_reddedilir(self, bad):
        with pytest.raises(ContractValidationError):
            _valid_breakdown(commercial_net=bad)

    def test_validate_cot_breakdown_nan_girdi_reddedilir(self):
        with pytest.raises(ContractValidationError):
            validate_cot_breakdown(
                commercial_net=math.nan,
                non_commercial_net=50.0,
                managed_money_net=20.0,
                reported_oi_delta=90.0,
                tolerance=1.0,
            )

    def test_bool_sayisal_alan_olarak_kabul_edilmez(self):
        # bool, int'in alt sinifi oldugu icin sessizce sayi gibi gecebilir --
        # bunu ayrica reddediyoruz.
        with pytest.raises(ContractValidationError):
            _valid_cot_oi(open_interest=True)


# ============================================================================
# 3) Negatif OI reddi
# ============================================================================

class TestNegativeOi:
    def test_cot_oi_negatif_reddedilir(self):
        with pytest.raises(ContractValidationError):
            _valid_cot_oi(open_interest=-1.0)

    def test_daily_oi_negatif_reddedilir(self):
        with pytest.raises(ContractValidationError):
            _valid_daily_oi(open_interest=-0.01)

    def test_negatif_net_degerler_kabul_edilir_sadece_oi_pozitif_zorunlu(self):
        # Net pozisyon degerleri (long-short) negatif olabilir (net short) --
        # sadece OI (acik pozisyon SAYISI) negatif olamaz.
        s = _valid_cot_oi(open_interest=100.0)
        b = _valid_breakdown(commercial_net=-30.0, reported_oi_delta=-30.0,
                              non_commercial_net=0.0, managed_money_net=0.0)
        assert s.open_interest == 100.0
        assert b.commercial_net == -30.0

    def test_negatif_tolerance_reddedilir(self):
        with pytest.raises(ContractValidationError):
            _valid_breakdown(tolerance=-0.5)
        with pytest.raises(ContractValidationError):
            validate_cot_breakdown(
                commercial_net=1.0, non_commercial_net=1.0, managed_money_net=1.0,
                reported_oi_delta=3.0, tolerance=-1.0,
            )


# ============================================================================
# 4) tz-naive ve DST gecisi reddi
# ============================================================================

class TestTimezones:
    def test_tz_naive_as_of_ts_reddedilir(self):
        naive = datetime(2026, 12, 19)  # tzinfo yok
        with pytest.raises(ContractValidationError):
            _valid_cot_oi(as_of_ts=naive)

    def test_tz_naive_generated_at_reddedilir_kokboru_input(self):
        naive = datetime(2026, 12, 19, 12, 0, 0)
        with pytest.raises(ContractValidationError):
            KokboruUnwindInput(
                generated_at=naive,  # type: ignore[arg-type]
                adjustments=(),
                source_id="cot_unwind_engine",
                schema_version="v1",
            )

    def test_utc_aware_kabul_edilir(self):
        s = _valid_cot_oi(as_of_ts=_utc(2026, 12, 19, 9, 0))
        assert s.as_of_ts.tzinfo is not None
        assert s.as_of_ts.utcoffset() == timedelta(0)

    def test_dst_gecis_penceresinde_belirsiz_an_reddedilir(self):
        # Avrupa/Paris: 2026-10-25 03:00 yerel saat saat geri alinir (CEST->CET).
        # 02:30 yerel saat bu gun fold=0 (CEST, UTC+2) VE fold=1 (CET, UTC+1)
        # olarak iki kez yasanir -- bu, fold belirtilmeden ya da fold=1 ile
        # belirsiz birakilmis bir an icin reddedilmesi gereken klasik DST
        # belirsizligi senaryosudur.
        paris = ZoneInfo("Europe/Paris")
        ambiguous = datetime(2026, 10, 25, 2, 30, 0, tzinfo=paris, fold=1)
        with pytest.raises(ContractValidationError):
            _valid_cot_oi(published_ts=ambiguous)

    def test_dst_gecisi_disinda_fold1_ama_offset_degismeyen_an_kabul_edilir(self):
        # fold=1 olsa bile DST gecis penceresinde degilse (utcoffset
        # degismiyorsa) bu bir belirsizlik degildir -- reddedilmemeli.
        paris = ZoneInfo("Europe/Paris")
        ordinary = datetime(2026, 12, 19, 10, 0, 0, tzinfo=paris, fold=1)
        s = _valid_cot_oi(published_ts=ordinary)
        assert s.published_ts == ordinary

    def test_none_zaman_damgasi_kabul_edilir_naive_degil(self):
        # Eksik bir zaman damgasi None olarak tasinabilir (fail-closed:
        # veri eksikligi acikca isaretlenir) -- ama tz-naive bir deger
        # ASLA kabul edilmez.
        s = _valid_cot_oi(cutoff_ts=None)
        assert s.cutoff_ts is None


# ============================================================================
# 5) TFF/DISAGG <-> Combined/Futures Only eslemesi
# ============================================================================

class TestReportFamilyNormalization:
    @pytest.mark.parametrize("raw,expected", [
        ("TFF", ReportFamily.TFF),
        ("tff", ReportFamily.TFF),
        ("  TFF  ", ReportFamily.TFF),
        ("DISAGG", ReportFamily.DISAGG),
        ("Combined", ReportFamily.COMBINED),
        ("combined", ReportFamily.COMBINED),
        ("Futures Only", ReportFamily.FUTURES_ONLY),
        ("FUTURES_ONLY", ReportFamily.FUTURES_ONLY),
    ])
    def test_bilinen_degerler_dogru_eslenir(self, raw, expected):
        assert normalize_report_family(raw) is expected

    def test_bilinmeyen_deger_unknown_doner_uydurulmaz(self):
        assert normalize_report_family("SUPPLEMENTAL") is ReportFamily.UNKNOWN
        assert normalize_report_family("") is ReportFamily.UNKNOWN

    def test_none_girdi_unknown_doner(self):
        assert normalize_report_family(None) is ReportFamily.UNKNOWN

    def test_gecersiz_tip_reddedilir(self):
        with pytest.raises(ContractValidationError):
            normalize_report_family(123)  # type: ignore[arg-type]

    def test_legacy_equivalent_combined_tff_ile_eslenir(self):
        assert legacy_equivalent(ReportFamily.COMBINED) is ReportFamily.TFF

    def test_legacy_equivalent_futures_only_disagg_ile_eslenir(self):
        assert legacy_equivalent(ReportFamily.FUTURES_ONLY) is ReportFamily.DISAGG

    def test_legacy_equivalent_tff_disagg_kendini_doner(self):
        assert legacy_equivalent(ReportFamily.TFF) is ReportFamily.TFF
        assert legacy_equivalent(ReportFamily.DISAGG) is ReportFamily.DISAGG

    def test_legacy_equivalent_unknown_icin_none_doner_uydurulmaz(self):
        assert legacy_equivalent(ReportFamily.UNKNOWN) is None

    def test_tff_disagg_combined_futures_only_ayni_deger_degildir(self):
        # Kritik: bu dort deger birbirinin es anlamlisi OLARAK Enum'da
        # BIRLESTIRILMEMIS -- her biri ayri bir Enum uyesidir.
        values = {ReportFamily.TFF, ReportFamily.DISAGG,
                  ReportFamily.COMBINED, ReportFamily.FUTURES_ONLY}
        assert len(values) == 4


# ============================================================================
# 6) COT_MISMATCH
# ============================================================================

class TestCotMismatch:
    def test_tolerans_disi_fark_mismatch_doner(self):
        status = validate_cot_breakdown(
            commercial_net=20.0,
            non_commercial_net=50.0,
            managed_money_net=20.0,
            reported_oi_delta=200.0,  # kategori toplami 90, buyuk sapma
            tolerance=1.0,
        )
        assert status == "COT_MISMATCH"

    def test_tolerans_siniri_tam_uzerinde_ok_doner(self):
        # category_sum=90, delta=91, tolerance=1.0 -> diff=1.0 <= 1.0 -> OK
        status = validate_cot_breakdown(
            commercial_net=20.0, non_commercial_net=50.0, managed_money_net=20.0,
            reported_oi_delta=91.0, tolerance=1.0,
        )
        assert status == "OK"

    def test_tolerans_siniri_hemen_disinda_mismatch_doner(self):
        status = validate_cot_breakdown(
            commercial_net=20.0, non_commercial_net=50.0, managed_money_net=20.0,
            reported_oi_delta=91.01, tolerance=1.0,
        )
        assert status == "COT_MISMATCH"

    def test_cot_breakdown_dataclass_gecersiz_status_reddeder(self):
        with pytest.raises(ContractValidationError):
            _valid_breakdown(reconciliation_status="YANLIS_DEGER")

    def test_mismatch_ile_penalty_uretilebilir_evidence_full_ise(self):
        # COT_MISMATCH tek basina PENALTY/REWARD uretimini ENGELLEMEZ --
        # bu motorun kendi is mantigina (Faz 3) birakilmistir; sozlesme
        # seviyesinde yasaklanan tek sey evidence=NONE veya regime=
        # UNDETERMINED/LOW_LIQUIDITY_NOISE ile birlikte PENALTY/REWARD'dir.
        adj = _valid_adjustment(
            regime=UnwindRegime.HEALTHY_UNWIND,
            adjustment_type=AdjustmentType.PENALTY,
            unwind_score=-8.0,
            reason_codes=(UnwindReasonCode.COT_MISMATCH,),
        )
        assert adj.adjustment_type == AdjustmentType.PENALTY
        assert UnwindReasonCode.COT_MISMATCH in adj.reason_codes


# ============================================================================
# 7) UNRESOLVED (taraf belirsizligi / "T21" senaryosu)
# ============================================================================

class TestUnresolvedSideAmbiguity:
    def test_side_resolved_none_ile_breakdown_gecerli_ama_isaretli(self):
        # side_resolved=None: hangi tarafin (long/short) hareketi
        # tetikledigi belirlenemedi -- bu durum None olarak acikca
        # tasinir, asla True/False'a zorlanmaz.
        b = _valid_breakdown(side_resolved=None, reconciliation_status="UNRESOLVED")
        assert b.side_resolved is None
        assert b.reconciliation_status == "UNRESOLVED"

    def test_side_resolved_false_ile_none_karistirilamaz(self):
        b_false = _valid_breakdown(side_resolved=False)
        b_none = _valid_breakdown(side_resolved=None)
        assert b_false.side_resolved is False
        assert b_none.side_resolved is None
        assert b_false.side_resolved is not b_none.side_resolved

    def test_side_resolved_gecersiz_tip_reddedilir(self):
        with pytest.raises(ContractValidationError):
            _valid_breakdown(side_resolved="evet")  # type: ignore[arg-type]

    def test_unresolved_adjustment_type_ile_reason_code_unresolved_tasinabilir(self):
        adj = _valid_adjustment(
            unwind_score=None,
            adjustment_type=AdjustmentType.UNRESOLVED,
            reason_codes=(UnwindReasonCode.UNRESOLVED, UnwindReasonCode.SIDE_AMBIGUOUS),
            regime=UnwindRegime.UNDETERMINED,
            evidence_completeness=EvidenceCompleteness.MARKET_ONLY,
        )
        assert adj.adjustment_type == AdjustmentType.UNRESOLVED
        assert UnwindReasonCode.SIDE_AMBIGUOUS in adj.reason_codes

    def test_unresolved_ile_sayisal_skor_birlikte_olamaz(self):
        with pytest.raises(ContractValidationError):
            _valid_adjustment(
                unwind_score=5.0,
                adjustment_type=AdjustmentType.UNRESOLVED,
            )

    def test_eksik_tum_girdilerle_validate_cot_breakdown_unresolved(self):
        status = validate_cot_breakdown(
            commercial_net=None, non_commercial_net=None, managed_money_net=None,
            reported_oi_delta=None, tolerance=None,
        )
        assert status == "UNRESOLVED"


# ============================================================================
# 8) MARKET_ONLY ayrimi
# ============================================================================

class TestEvidenceCompleteness:
    def test_hicbir_seri_yoksa_none_doner(self):
        assert resolve_evidence_completeness(None, None, None) == EvidenceCompleteness.NONE

    def test_sadece_gunluk_oi_varsa_market_only_doner(self):
        daily = _valid_daily_oi()
        assert resolve_evidence_completeness(None, None, daily) == EvidenceCompleteness.MARKET_ONLY

    def test_sadece_cot_oi_var_breakdown_yoksa_none_doner_market_only_degil(self):
        # Kismi COT verisi (seri var, kirilim yok) "tam kanit" degildir --
        # ama "piyasa verisi" de degildir, bu yuzden NONE (ne FULL ne
        # MARKET_ONLY'ye sessizce yukseltilmez).
        cot = _valid_cot_oi()
        assert resolve_evidence_completeness(cot, None, None) == EvidenceCompleteness.NONE

    def test_hem_cot_hem_gunluk_oi_varsa_full_doner(self):
        cot = _valid_cot_oi()
        breakdown = _valid_breakdown()
        daily = _valid_daily_oi()
        assert resolve_evidence_completeness(cot, breakdown, daily) == EvidenceCompleteness.FULL

    def test_cot_breakdown_var_ama_gunluk_oi_yoksa_market_only_degil_none(self):
        cot = _valid_cot_oi()
        breakdown = _valid_breakdown()
        # Gunluk borsa OI'si olmadan sadece COT ile "piyasa kanitine"
        # sahip olundugu iddia edilemez -- MARKET_ONLY sadece gunluk/canli
        # OI'nin varligini ifade eder.
        assert resolve_evidence_completeness(cot, breakdown, None) == EvidenceCompleteness.NONE

    def test_evidence_none_iken_penalty_sozlesme_seviyesinde_reddedilir(self):
        with pytest.raises(ContractValidationError):
            _valid_adjustment(
                evidence_completeness=EvidenceCompleteness.NONE,
                adjustment_type=AdjustmentType.PENALTY,
                unwind_score=-5.0,
            )

    def test_evidence_market_only_iken_reward_uretilebilir(self):
        # MARKET_ONLY, NONE'dan farklidir -- kisitli ama sifir degil bir
        # kanit seviyesidir; sozlesme seviyesinde PENALTY/REWARD'i
        # yasaklamaz (Faz 3'un kendi esikleri karar verir).
        adj = _valid_adjustment(
            evidence_completeness=EvidenceCompleteness.MARKET_ONLY,
            adjustment_type=AdjustmentType.REWARD,
            unwind_score=3.0,
            calibration_status=CalibrationStatus.PROXY,
        )
        assert adj.evidence_completeness == EvidenceCompleteness.MARKET_ONLY


# ============================================================================
# 9) inputs_hash determinizmi
# ============================================================================

class TestHashDeterminism:
    def test_ayni_icerik_farkli_sira_ile_ayni_hash_uretir(self):
        payload_a = {"symbol": "GC", "regime": UnwindRegime.NEW_POSITIONING, "score": 12.5}
        payload_b = {"score": 12.5, "regime": UnwindRegime.NEW_POSITIONING, "symbol": "GC"}
        assert compute_canonical_inputs_hash(payload_a) == compute_canonical_inputs_hash(payload_b)

    def test_farkli_icerik_farkli_hash_uretir(self):
        h1 = compute_canonical_inputs_hash({"symbol": "GC", "score": 12.5})
        h2 = compute_canonical_inputs_hash({"symbol": "GC", "score": 12.6})
        assert h1 != h2

    def test_enum_degeri_ile_hash_tutarlidir(self):
        h1 = compute_canonical_inputs_hash({"regime": UnwindRegime.HEALTHY_UNWIND})
        h2 = compute_canonical_inputs_hash({"regime": UnwindRegime.HEALTHY_UNWIND})
        assert h1 == h2

    def test_datetime_tz_naive_hash_icin_reddedilir(self):
        with pytest.raises(ContractValidationError):
            compute_canonical_inputs_hash({"ts": datetime(2026, 12, 19)})

    def test_datetime_utc_aware_hash_deterministiktir(self):
        ts = _utc(2026, 12, 19, 10, 0)
        h1 = compute_canonical_inputs_hash({"ts": ts})
        h2 = compute_canonical_inputs_hash({"ts": ts})
        assert h1 == h2

    def test_ayni_ofsetli_farkli_tz_nesnesi_ayni_hash_verir(self):
        # UTC+0 olarak esdeger iki farkli tzinfo nesnesi (timezone.utc vs
        # ZoneInfo("UTC")) ayni ISO string'e normalize edilmeli.
        ts_a = datetime(2026, 12, 19, 10, 0, tzinfo=timezone.utc)
        ts_b = datetime(2026, 12, 19, 10, 0, tzinfo=ZoneInfo("UTC"))
        h1 = compute_canonical_inputs_hash({"ts": ts_a})
        h2 = compute_canonical_inputs_hash({"ts": ts_b})
        assert h1 == h2

    def test_serilestirilemeyen_tip_sessizce_yutulmaz(self):
        class Garip:
            pass
        with pytest.raises(TypeError):
            compute_canonical_inputs_hash({"x": Garip()})

    def test_reason_codes_tuple_listeye_cevrilip_hashlenir(self):
        h1 = compute_canonical_inputs_hash({"codes": (UnwindReasonCode.COT_MISMATCH,)})
        h2 = compute_canonical_inputs_hash({"codes": [UnwindReasonCode.COT_MISMATCH.value]})
        assert h1 == h2


# ============================================================================
# 10) Degismezlik (frozen) ve yapisal garantiler
# ============================================================================

class TestImmutability:
    def test_cot_oi_series_degistirilemez(self):
        s = _valid_cot_oi()
        with pytest.raises(Exception):
            s.open_interest = 999.0  # type: ignore[misc]

    def test_symbol_unwind_adjustment_degistirilemez(self):
        adj = _valid_adjustment()
        with pytest.raises(Exception):
            adj.unwind_score = 1.0  # type: ignore[misc]

    def test_reason_codes_liste_verilirse_reddedilir(self):
        with pytest.raises(ContractValidationError):
            _valid_adjustment(reason_codes=[UnwindReasonCode.STALE_FEED])  # type: ignore[arg-type]

    def test_kokboru_input_adjustments_liste_verilirse_reddedilir(self):
        with pytest.raises(ContractValidationError):
            KokboruUnwindInput(
                generated_at=_utc(2026, 12, 19),
                adjustments=[_valid_adjustment()],  # type: ignore[arg-type]
                source_id="x", schema_version="v1",
            )

    def test_tulpar_dizinlerine_hicbir_import_yok(self):
        # Statik guvenlik kontrolu: bu modulun KOD satirlari (import/from),
        # tarama raporuyla dogrulanan Tulpar'a ait klasor adlarindan
        # hicbirini import ETMEMELIDIR. Docstring/yorum satirlarinda bu
        # klasor adlarinin GECMESI (tam olarak bu izolasyon kuralini
        # belgelemek icin) beklenir ve burada test edilmez -- aranan,
        # fiilen bir baglanti kuran kod satiridir.
        import ast
        import contracts as contracts_module
        src = open(contracts_module.__file__, encoding="utf-8").read()
        tree = ast.parse(src)
        yasakli_kok_modulller = {
            "accounts", "execution", "risk", "safety", "governance",
            "audit_logging", "tulpar",
        }
        bulunan = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    kok = alias.name.split(".")[0]
                    if kok in yasakli_kok_modulller:
                        bulunan.append(alias.name)
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    kok = node.module.split(".")[0]
                    if kok in yasakli_kok_modulller:
                        bulunan.append(node.module)
        assert not bulunan, f"contracts.py Tulpar'a ait modul(ler)i import ediyor: {bulunan}"
