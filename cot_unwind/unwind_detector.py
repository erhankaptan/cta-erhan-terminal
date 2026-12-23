# -*- coding: utf-8 -*-
"""
cot_unwind/unwind_detector.py
================================
COT Pozisyon Cozulmesi (Unwind) Motoru -- FAZ 3: Rejim siniflandirma ve
skor uretim motoru.

Faz 2'den gelen acik nokta (schedule_confirmed): .github/workflows/
weekly_cot_report.yml ve fetch.yml ile karsilastirildi (2026-12-22).
SONUC: weekly_cot_report.yml, CTA Erhan'in KENDI downstream raporunu
GONDERME zamanlamasidir (CFTC'nin ne zaman yayinladigiyla ilgili
degildir); asil COT cekimi (fetch.yml -> fetch_cot.py) SAATLIK calisir
ve should_fetch_cot()'un 6 gunluk kendi-kendine soguma penceresiyle
sinirlanir -- CTA Erhan'in kodu CFTC'nin Sali-kesim/Cuma-15:30-yayin
varsayimina HICBIR YERDE BAGLI DEGILDIR, sadece CFTC'nin verdigi
report_date'i alir. Bu yuzden schedule_cftc.json'daki schedule_confirmed
FALSE OLARAK KALMISTIR (ne dogrulanan ne celisen bir ic kanit var). BU
MODUL O KARARA SAYGI DUYAR: takvimden tahmin edilen cutoff/published
zaman damgalarina KORKOREZMEZ -- Adim 1'de freshness_state'i, VERININ
KENDI ingested_at/age bilgisinden (cagiran tarafca saglanan
data_age_seconds) hesaplar; takvim SADECE tatil-kaymasi/DST
belirsizligini yakalamak icin kullanilir (HOLIDAY_SHIFT_UNCONFIRMED
devam eden fail-closed kilidi olarak).

REJIM-ONCELIKLI AKIS (sira bozulmaz):
  1) Takvim + Freshness        -> HOLIDAY_SHIFT_UNCONFIRMED ise dur.
  2) CotBreakdown mutabakati   -> reconciliation_status + evidence_completeness.
  3) Gurultu filtreleri        -> rollover penceresi + dusuk-OI esigi.
  4) Rejim siniflandirmasi     -> SQUEEZE_LIQUIDATION/HEALTHY_UNWIND/
                                   NEW_POSITIONING/LOW_LIQUIDITY_NOISE/
                                   UNDETERMINED.
  5) Iki ayri kanit bayragi    -> market_unwind_detected (Optional[bool]),
                                   institutional_unwind_confirmed
                                   (Optional[bool]) -- TEK bool'a INDIRGENMEZ.
  6) Skor + yon                -> SADECE calibration_status CALIBRATED/
                                   PROXY VE izinli rejim VE tum config
                                   esikleri doluysa unwind_score/
                                   AdjustmentType uretilir; aksi halde
                                   unwind_score=None, adjustment_type=NONE
                                   (veya takvim/mutabakat belirsizse
                                   UNRESOLVED).

DOKUNULMAYAN YERLER: contracts.py ve audit_writer.py'nin sozlesmeleri
degistirilmedi (sadece cagrildi). sources/cot_interpreter.py'deki
NET_ARITMETIK_CELISKI'ye, cta_cot_cme_adapter.py'ye, cta_data_quality.py'ye
HIC DOKUNULMADI/IMPORT EDILMEDI. Tulpar'a ait hicbir modul import
edilmez. Term structure/calendar spread hesabi, P&L, emir iletimi, UI
icadi ve Kokboru entegrasyonu (apply_cta_unwind_signal_adjustments) BU
DOSYADA YOKTUR -- Faz 4'e aittir.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Dict, List, Mapping, Optional, Tuple

from contracts import (
    AdjustmentType,
    CalibrationStatus,
    CotBreakdown,
    CotOiSeries,
    ContractValidationError,
    DailyExchangeOiSeries,
    EvidenceCompleteness,
    FreshnessState,
    SymbolUnwindAdjustment,
    UnwindReasonCode,
    UnwindRegime,
    compute_canonical_inputs_hash,
    resolve_evidence_completeness,
)
from calendar_resolver import CftcSchedule, resolve_cot_timestamps
from tolerance_loader import ToleranceConfig, reconcile as reconcile_breakdown

_VALID_CALIBRATION_STATUSES = {"CALIBRATED", "UNCALIBRATED", "PROXY"}
_REGIMES_ELIGIBLE_FOR_SCORE = (
    UnwindRegime.SQUEEZE_LIQUIDATION,
    UnwindRegime.HEALTHY_UNWIND,
    UnwindRegime.NEW_POSITIONING,
)
_PENALTY_REGIMES = (UnwindRegime.SQUEEZE_LIQUIDATION, UnwindRegime.HEALTHY_UNWIND)


class ThresholdConfigError(ContractValidationError):
    """unwind_thresholds.json semasi/icerik dogrulamasi basarisiz oldugunda."""


# ============================================================================
# ESIK KONFIGURASYONU
# ============================================================================

@dataclass(frozen=True, slots=True)
class DetectorThresholds:
    schema_version: str
    calibration_status: CalibrationStatus
    freshness_fresh_max_hours: Optional[float]
    freshness_stale_max_hours: Optional[float]
    rollover_window_days: Optional[int]
    min_significant_oi_change: Optional[float]
    squeeze_magnitude_multiplier: Optional[float]
    evidence_weight_full: Optional[float]
    evidence_weight_market_only: Optional[float]
    reward_penalty_scale: Optional[float]
    reward_penalty_cap: Optional[float]
    # EKLENDI (2026-12-23, Reis onayli): sembol-basi esik asimi.
    # Tek bir GLOBAL esik, 26 urun arasindaki ~53x-547x olcek
    # farkina (bkz. cot_unwind_calibration_candidate.py'nin kendi
    # 'OLCEK UYARISI') ESIT DUYARLILIKTA calisamiyordu -- bu yuzden
    # SADECE olcege bagli iki alan (min_significant_oi_change,
    # squeeze_magnitude_multiplier) sembol bazinda EZILEBILIR hale
    # getirildi. Bir sembol burada YOKSA veya alan belirtilmemisse,
    # yukaridaki GLOBAL deger (varsayilan/fallback olarak) aynen
    # kullanilmaya devam eder -- GERIYE DONUK TAM UYUMLU, mevcut
    # davranis DEGISMEZ.
    per_symbol_overrides: Mapping[str, Mapping[str, float]] = field(default_factory=dict)


def _opt_positive_number(raw, field_name: str) -> Optional[float]:
    if raw is None:
        return None
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        raise ThresholdConfigError(f"{field_name}: sayisal deger veya null olmalidir.")
    if raw < 0:
        raise ThresholdConfigError(f"{field_name}: negatif deger kabul edilmez.")
    return float(raw)


def load_thresholds(path: str) -> DetectorThresholds:
    """unwind_thresholds.json'u okur ve semasini dogrular. Bozuk/eksik
    veri -> ThresholdConfigError (fail-closed; sessizce varsayilan bir
    sayiya DUSULMEZ -- butun alanlar zaten null baslayabilir, bu
    GECERLI bir durumdur, sadece skor uretimini kapatir)."""
    p = Path(path)
    if not p.is_file():
        raise ThresholdConfigError(f"unwind_thresholds.json bulunamadi: {path}")
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except Exception as exc:
        raise ThresholdConfigError(f"unwind_thresholds.json JSON olarak okunamadi: {exc}") from exc

    if not isinstance(raw, dict) or "schema_version" not in raw or "calibration_status" not in raw:
        raise ThresholdConfigError(
            "unwind_thresholds.json 'schema_version' ve 'calibration_status' icermelidir."
        )
    if raw["calibration_status"] not in _VALID_CALIBRATION_STATUSES:
        raise ThresholdConfigError(
            f"calibration_status gecersiz: {raw['calibration_status']!r} "
            f"(beklenen: {sorted(_VALID_CALIBRATION_STATUSES)})"
        )

    rollover_raw = raw.get("rollover_window_days")
    if rollover_raw is not None and (isinstance(rollover_raw, bool) or not isinstance(rollover_raw, int) or rollover_raw < 0):
        raise ThresholdConfigError("rollover_window_days negatif olmayan bir tam sayi veya null olmalidir.")

    return DetectorThresholds(
        schema_version=raw["schema_version"],
        calibration_status=CalibrationStatus(raw["calibration_status"]),
        freshness_fresh_max_hours=_opt_positive_number(raw.get("freshness_fresh_max_hours"), "freshness_fresh_max_hours"),
        freshness_stale_max_hours=_opt_positive_number(raw.get("freshness_stale_max_hours"), "freshness_stale_max_hours"),
        rollover_window_days=rollover_raw,
        min_significant_oi_change=_opt_positive_number(raw.get("min_significant_oi_change"), "min_significant_oi_change"),
        squeeze_magnitude_multiplier=_opt_positive_number(raw.get("squeeze_magnitude_multiplier"), "squeeze_magnitude_multiplier"),
        evidence_weight_full=_opt_positive_number(raw.get("evidence_weight_full"), "evidence_weight_full"),
        evidence_weight_market_only=_opt_positive_number(raw.get("evidence_weight_market_only"), "evidence_weight_market_only"),
        reward_penalty_scale=_opt_positive_number(raw.get("reward_penalty_scale"), "reward_penalty_scale"),
        reward_penalty_cap=_opt_positive_number(raw.get("reward_penalty_cap"), "reward_penalty_cap"),
        per_symbol_overrides=_parse_per_symbol_overrides(raw.get("per_symbol_overrides")),
    )


_ALLOWED_OVERRIDE_FIELDS = {"min_significant_oi_change", "squeeze_magnitude_multiplier"}


def _parse_per_symbol_overrides(raw) -> Dict[str, Dict[str, float]]:
    """per_symbol_overrides semasini dogrular (fail-closed): anahtar
    olmayan bir alan veya gecersiz bir sayi SESSIZCE ATLANMAZ,
    ThresholdConfigError FIRLATILIR -- bu, yanlis yazilmis bir sembol
    kodunun fark edilmeden gozden kacmasini ONLER."""
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ThresholdConfigError("per_symbol_overrides bir sozluk (dict) veya null olmalidir.")
    result: Dict[str, Dict[str, float]] = {}
    for symbol, overrides in raw.items():
        if not isinstance(overrides, dict):
            raise ThresholdConfigError(f"per_symbol_overrides.{symbol} bir sozluk olmalidir.")
        resolved: Dict[str, float] = {}
        for field_name, value in overrides.items():
            if field_name not in _ALLOWED_OVERRIDE_FIELDS:
                raise ThresholdConfigError(
                    f"per_symbol_overrides.{symbol}.{field_name} desteklenmiyor "
                    f"(izinli alanlar: {sorted(_ALLOWED_OVERRIDE_FIELDS)})."
                )
            resolved[field_name] = _opt_positive_number(value, f"per_symbol_overrides.{symbol}.{field_name}")
        result[symbol] = resolved
    return result


def resolve_thresholds_for_symbol(base: DetectorThresholds, symbol: str) -> DetectorThresholds:
    """EKLENDI (2026-12-23, Reis onayli): base (global) esiklerin
    uzerine, VARSA, bu sembole ozel override'lari uygular. Override
    yoksa (sembol hic listede degilse veya o alan belirtilmemisse)
    base'in GLOBAL degeri degismeden kalir -- sessizce 0/None
    UYDURULMAZ, sadece global fallback AYNEN kullanilir."""
    overrides = base.per_symbol_overrides.get(symbol)
    if not overrides:
        return base
    changes = {k: v for k, v in overrides.items() if v is not None}
    if not changes:
        return base
    return replace(base, **changes)


# ============================================================================
# DEDEKTOR GIRDI PAKETI
# ============================================================================

@dataclass(frozen=True, slots=True)
class UnwindDetectionResult:
    """Faz 3'e ait, bu dosyanin KENDI sahip oldugu sarmalayici sonuc tipi.

    DIKKAT -- NEDEN BU TIP VAR: Faz 3 prompt'u iki AYRI kanit bayragi
    (market_unwind_detected, institutional_unwind_confirmed) ister, ama
    contracts.py'nin DONDURULMUS (frozen) SymbolUnwindAdjustment sozlesmesi
    (Faz 1) bu iki alani ICERMIYOR ve contracts.py'ye DOKUNULAMAZ ("Faz 1'i
    bozma" kurali). Bu yuzden bu iki bayrak, contracts.py'ye zorla
    eklenmek/sikistirilmak yerine, bu YENI, SADECE Faz 3'e ait sarmalayici
    tipte tasinir. `adjustment` alani, Faz 2'nin audit zincirine ve Faz 4'un
    Kokboru entegrasyonuna dogrudan verilebilecek, contracts.py ile TAM
    UYUMLU, degismemis SymbolUnwindAdjustment nesnesidir. Diger tum alanlar
    (regime, unwind_score, vb.) kolay erisim icin bu ic nesneye delege eden
    salt-okunur property'lerdir -- veri ikinci bir yerde TUTULMAZ/kopyalanmaz."""
    adjustment: SymbolUnwindAdjustment
    market_unwind_detected: Optional[bool]
    institutional_unwind_confirmed: Optional[bool]

    @property
    def symbol(self) -> str:
        return self.adjustment.symbol

    @property
    def regime(self) -> UnwindRegime:
        return self.adjustment.regime

    @property
    def evidence_completeness(self) -> EvidenceCompleteness:
        return self.adjustment.evidence_completeness

    @property
    def calibration_status(self) -> CalibrationStatus:
        return self.adjustment.calibration_status

    @property
    def freshness_state(self) -> FreshnessState:
        return self.adjustment.freshness_state

    @property
    def unwind_score(self) -> Optional[float]:
        return self.adjustment.unwind_score

    @property
    def adjustment_type(self) -> AdjustmentType:
        return self.adjustment.adjustment_type

    @property
    def reason_codes(self) -> Tuple[UnwindReasonCode, ...]:
        return self.adjustment.reason_codes

    @property
    def inputs_hash(self) -> str:
        return self.adjustment.inputs_hash

    @property
    def chain_prev_hash(self) -> Optional[str]:
        return self.adjustment.chain_prev_hash

    @property
    def chain_hash(self) -> Optional[str]:
        return self.adjustment.chain_hash

    @property
    def evidence_only_note(self) -> Optional[str]:
        return self.adjustment.evidence_only_note


@dataclass(frozen=True, slots=True)
class DetectorInputs:
    """unwind_detector.detect()'in tek giris noktasi. Haftalik deltalar
    (managed_money_net_change, cot_oi_change, daily_oi_change) BU MODUL
    TARAFINDAN HESAPLANMAZ -- cagiran taraf (orn. data/cot_weekly_history.json
    uzerinden iki ardisik haftayi karsilastiran bir Faz 3.5/4 bilesen)
    bu deltalari ONCEDEN hesaplayip saglar. Bu ayrim, bu dosyanin SADECE
    siniflandirma/skor mantigina odaklanmasini, veri birikimi/diff
    hesaplama sorumlulugunu KARISTIRMAMASINI saglar."""
    symbol: str
    report_date_str: str
    schedule: CftcSchedule
    tolerance_config: ToleranceConfig
    cot_oi: Optional[CotOiSeries]
    breakdown: Optional[CotBreakdown]
    daily_oi: Optional[DailyExchangeOiSeries]
    cot_oi_change: Optional[float]
    daily_oi_change: Optional[float]
    managed_money_net_change: Optional[float]
    days_to_expiry: Optional[int]
    data_age_seconds: Optional[float]


# ============================================================================
# ADIM 1: TAKVIM + FRESHNESS
# ============================================================================

def _classify_freshness(data_age_seconds: Optional[float], thresholds: DetectorThresholds) -> FreshnessState:
    if data_age_seconds is None:
        return FreshnessState.MISSING
    if data_age_seconds < 0:
        raise ContractValidationError(
            "data_age_seconds negatif olamaz (gelecekteki bir zamana "
            "isaret ediyor olamaz)."
        )
    age_hours = data_age_seconds / 3600.0
    if thresholds.freshness_fresh_max_hours is None and thresholds.freshness_stale_max_hours is None:
        return FreshnessState.UNKNOWN
    if thresholds.freshness_fresh_max_hours is not None and age_hours <= thresholds.freshness_fresh_max_hours:
        return FreshnessState.FRESH
    if thresholds.freshness_stale_max_hours is not None and age_hours <= thresholds.freshness_stale_max_hours:
        return FreshnessState.STALE
    if thresholds.freshness_stale_max_hours is not None:
        return FreshnessState.EXPIRED
    # Sadece fresh_max tanimli, stale_max tanimsiz VE yas fresh_max'i
    # asiyor -- stale/expired ayrimi YAPILAMAZ, UNKNOWN'a dusulur
    # (fail-closed: EXPIRED gibi kesin/olumsuz bir hukum UYDURULMAZ).
    return FreshnessState.UNKNOWN


# ============================================================================
# ADIM 5: IKI AYRI KANIT BAYRAGI (Adim 4'un siniflandirmasinda kullanilir)
# ============================================================================

def _market_unwind_detected(
    daily_oi_change: Optional[float], min_significant: Optional[float]
) -> Optional[bool]:
    """Piyasa (borsa gunluk OI) kanitina gore unwind TESPITI.
    None = veri yok (karar verilemez). False = veri var, dusus GORULMEDI.
    True = veri var, anlamli bir dusus GORULDU."""
    if daily_oi_change is None:
        return None
    if min_significant is not None and abs(daily_oi_change) < min_significant:
        return False
    return daily_oi_change < 0


def _institutional_unwind_confirmed(
    breakdown: Optional[CotBreakdown],
    managed_money_net_change: Optional[float],
    min_significant: Optional[float],
) -> Optional[bool]:
    """Kurumsal (COT managed money) kanitina gore unwind TEYIDI.
    None = veri yok VEYA buyukluk belirsiz/yetersiz (teyit EDILEMEZ --
    "teyit" guclu bir iddia oldugu icin kucuk/belirsiz bir isaretle
    False'a da DUSULMEZ). False = acikca TERSI yonde (pozisyon
    GUCLENIYOR, unwind degil). True = acikca unwind yonunde (pozisyon
    sifira dogru KUCULUYOR)."""
    if breakdown is None or breakdown.managed_money_net is None or managed_money_net_change is None:
        return None
    if min_significant is not None and abs(managed_money_net_change) < min_significant:
        return None
    if breakdown.managed_money_net == 0:
        # Sifirdan baslayan bir pozisyon icin "cozulme" tanimsizdir --
        # bu YENI bir pozisyonun baslangici olabilir, unwind DEGIL.
        return None
    same_sign = (managed_money_net_change > 0) == (breakdown.managed_money_net > 0)
    return not same_sign


# ============================================================================
# ADIM 4: REJIM SINIFLANDIRMASI
# ============================================================================

def _classify_regime(
    evidence_completeness: EvidenceCompleteness,
    market_unwind_detected: Optional[bool],
    institutional_unwind_confirmed: Optional[bool],
    managed_money_net_change: Optional[float],
    breakdown: Optional[CotBreakdown],
    best_magnitude: Optional[float],
    thresholds: DetectorThresholds,
) -> Tuple[UnwindRegime, Tuple[UnwindReasonCode, ...]]:
    reasons: List[UnwindReasonCode] = []

    if evidence_completeness == EvidenceCompleteness.NONE:
        reasons.append(UnwindReasonCode.EVIDENCE_INCOMPLETE)
        reasons.append(UnwindReasonCode.MISSING_SERIES)
        return UnwindRegime.UNDETERMINED, tuple(reasons)

    if institutional_unwind_confirmed is True:
        magnitude = abs(managed_money_net_change) if managed_money_net_change is not None else best_magnitude
        if (
            magnitude is not None
            and thresholds.min_significant_oi_change is not None
            and thresholds.squeeze_magnitude_multiplier is not None
            and magnitude >= thresholds.min_significant_oi_change * thresholds.squeeze_magnitude_multiplier
        ):
            return UnwindRegime.SQUEEZE_LIQUIDATION, tuple(reasons)
        return UnwindRegime.HEALTHY_UNWIND, tuple(reasons)

    if institutional_unwind_confirmed is False and market_unwind_detected is False:
        if (
            managed_money_net_change is not None
            and breakdown is not None
            and breakdown.managed_money_net is not None
            and breakdown.managed_money_net != 0
            and (managed_money_net_change > 0) == (breakdown.managed_money_net > 0)
            and (thresholds.min_significant_oi_change is None or abs(managed_money_net_change) >= thresholds.min_significant_oi_change)
        ):
            return UnwindRegime.NEW_POSITIONING, tuple(reasons)
        reasons.append(UnwindReasonCode.SIDE_AMBIGUOUS)
        return UnwindRegime.UNDETERMINED, tuple(reasons)

    if institutional_unwind_confirmed is None and market_unwind_detected is True:
        reasons.append(UnwindReasonCode.EVIDENCE_INCOMPLETE)
        return UnwindRegime.HEALTHY_UNWIND, tuple(reasons)

    reasons.append(UnwindReasonCode.SIDE_AMBIGUOUS)
    return UnwindRegime.UNDETERMINED, tuple(reasons)


# ============================================================================
# ANA GIRIS NOKTASI
# ============================================================================

def detect(inputs: DetectorInputs, thresholds: DetectorThresholds) -> UnwindDetectionResult:
    """6 adimli rejim-oncelikli akisi calistirir ve nihai bir
    UnwindDetectionResult doner (icinde contracts.py ile TAM UYUMLU,
    degismemis bir SymbolUnwindAdjustment -- bkz. yukaridaki sinif notu).

    chain_prev_hash/chain_hash BILEREK None birakilir -- bu fonksiyon
    audit_writer.py'yi CAGIRMAZ (yan etki uretmez); audit zincirine
    eklemek cagiran tarafin (Faz 4) sorumlulugundadir, donen nesnenin
    inputs_hash'i audit_writer.append_record()'a payload olarak
    verilebilir."""
    reason_codes: List[UnwindReasonCode] = []

    # ---- ADIM 1: Takvim + Freshness -----------------------------------
    resolved_calendar = resolve_cot_timestamps(inputs.report_date_str, inputs.schedule)
    freshness_state = _classify_freshness(inputs.data_age_seconds, thresholds)

    if UnwindReasonCode.HOLIDAY_SHIFT_UNCONFIRMED in resolved_calendar.reason_codes:
        return _finalize(
            inputs, regime=UnwindRegime.UNDETERMINED,
            evidence_completeness=EvidenceCompleteness.NONE,
            freshness_state=FreshnessState.UNKNOWN,
            calibration_status=thresholds.calibration_status,
            market_unwind_detected=None, institutional_unwind_confirmed=None,
            unwind_score=None, adjustment_type=AdjustmentType.UNRESOLVED,
            reason_codes=(UnwindReasonCode.HOLIDAY_SHIFT_UNCONFIRMED,),
            evidence_only_note=resolved_calendar.note,
        )

    if freshness_state in (FreshnessState.STALE, FreshnessState.EXPIRED):
        reason_codes.append(UnwindReasonCode.STALE_FEED)

    # ---- ADIM 2: CotBreakdown mutabakati + evidence_completeness -----
    evidence_completeness = resolve_evidence_completeness(inputs.cot_oi, inputs.breakdown, inputs.daily_oi)

    reconciliation_status: Optional[str] = None
    if inputs.breakdown is not None:
        reconciliation_status = reconcile_breakdown(
            inputs.tolerance_config, inputs.symbol,
            inputs.breakdown.commercial_net, inputs.breakdown.non_commercial_net,
            inputs.breakdown.managed_money_net, inputs.breakdown.reported_oi_delta,
        )
        if reconciliation_status == "COT_MISMATCH":
            reason_codes.append(UnwindReasonCode.COT_MISMATCH)
        elif reconciliation_status == "UNRESOLVED":
            reason_codes.append(UnwindReasonCode.UNRESOLVED)

    # ---- ADIM 3: Gurultu filtreleri -----------------------------------
    best_magnitude = _pick_best_magnitude(inputs)

    forced_noise = False
    if (
        thresholds.rollover_window_days is not None
        and inputs.days_to_expiry is not None
        and inputs.days_to_expiry <= thresholds.rollover_window_days
    ):
        forced_noise = True
        reason_codes.append(UnwindReasonCode.ROLLOVER_NOISE)

    if (
        not forced_noise
        and thresholds.min_significant_oi_change is not None
        and best_magnitude is not None
        and abs(best_magnitude) < thresholds.min_significant_oi_change
    ):
        forced_noise = True
        reason_codes.append(UnwindReasonCode.LOW_OI_NOISE)

    if forced_noise:
        return _finalize(
            inputs, regime=UnwindRegime.LOW_LIQUIDITY_NOISE,
            evidence_completeness=evidence_completeness, freshness_state=freshness_state,
            calibration_status=thresholds.calibration_status,
            market_unwind_detected=None, institutional_unwind_confirmed=None,
            unwind_score=None, adjustment_type=AdjustmentType.NONE,
            reason_codes=tuple(reason_codes),
            evidence_only_note=(
                f"{inputs.symbol}: gurultu filtresi devreye girdi "
                f"({', '.join(rc.value for rc in reason_codes)}) -- etkisiz "
                f"birakildi."
            ),
        )

    # ---- ADIM 5 (ADIM 4'TEN ONCE HESAPLANIR -- siniflandirma bu
    # bayraklara bagimlidir, ama her ikisi de NIHAI ciktida AYRI AYRI
    # raporlanir, tek bir bool'a indirgenmez) -----------------------------
    market_unwind = _market_unwind_detected(inputs.daily_oi_change, thresholds.min_significant_oi_change)
    institutional_unwind = _institutional_unwind_confirmed(
        inputs.breakdown, inputs.managed_money_net_change, thresholds.min_significant_oi_change,
    )

    # ---- ADIM 4: Rejim siniflandirmasi --------------------------------
    regime, regime_reasons = _classify_regime(
        evidence_completeness, market_unwind, institutional_unwind,
        inputs.managed_money_net_change, inputs.breakdown, best_magnitude, thresholds,
    )
    reason_codes.extend(regime_reasons)

    # ---- ADIM 6: Skor + yon --------------------------------------------
    adjustment_type, unwind_score = _score(
        regime=regime, evidence_completeness=evidence_completeness,
        freshness_state=freshness_state, thresholds=thresholds,
        best_magnitude=best_magnitude, managed_money_net_change=inputs.managed_money_net_change,
    )

    note = None
    if adjustment_type in (AdjustmentType.NONE, AdjustmentType.UNRESOLVED):
        note = (
            f"{inputs.symbol}: rejim={regime.value}, kanit={evidence_completeness.value}, "
            f"tazelik={freshness_state.value}, kalibrasyon={thresholds.calibration_status.value} "
            f"-- skor uretilmedi (bilgilendirme amacli, kilit/veto degil)."
        )

    return _finalize(
        inputs, regime=regime, evidence_completeness=evidence_completeness,
        freshness_state=freshness_state, calibration_status=thresholds.calibration_status,
        market_unwind_detected=market_unwind, institutional_unwind_confirmed=institutional_unwind,
        unwind_score=unwind_score, adjustment_type=adjustment_type,
        reason_codes=tuple(reason_codes), evidence_only_note=note,
    )


def _pick_best_magnitude(inputs: DetectorInputs) -> Optional[float]:
    """Kurumsal (COT) > COT OI > gunluk borsa OI onceligiyle, mevcut EN
    SPESIFIK degisim buyuklugunu secer -- hicbiri yoksa None (fail-closed,
    sifir UYDURULMAZ)."""
    if inputs.managed_money_net_change is not None:
        return inputs.managed_money_net_change
    if inputs.cot_oi_change is not None:
        return inputs.cot_oi_change
    if inputs.daily_oi_change is not None:
        return inputs.daily_oi_change
    return None


def _score(
    regime: UnwindRegime,
    evidence_completeness: EvidenceCompleteness,
    freshness_state: FreshnessState,
    thresholds: DetectorThresholds,
    best_magnitude: Optional[float],
    managed_money_net_change: Optional[float],
) -> Tuple[AdjustmentType, Optional[float]]:
    if regime not in _REGIMES_ELIGIBLE_FOR_SCORE:
        return AdjustmentType.NONE, None
    if thresholds.calibration_status not in (CalibrationStatus.CALIBRATED, CalibrationStatus.PROXY):
        return AdjustmentType.NONE, None
    if freshness_state in (FreshnessState.EXPIRED, FreshnessState.MISSING):
        return AdjustmentType.NONE, None
    if evidence_completeness == EvidenceCompleteness.NONE:
        return AdjustmentType.NONE, None

    magnitude = abs(managed_money_net_change) if managed_money_net_change is not None else (
        abs(best_magnitude) if best_magnitude is not None else None
    )
    if magnitude is None:
        return AdjustmentType.NONE, None

    evidence_weight = (
        thresholds.evidence_weight_full if evidence_completeness == EvidenceCompleteness.FULL
        else thresholds.evidence_weight_market_only
    )
    if evidence_weight is None or thresholds.reward_penalty_scale is None or thresholds.reward_penalty_cap is None:
        return AdjustmentType.NONE, None

    raw = evidence_weight * magnitude * thresholds.reward_penalty_scale
    capped = min(raw, thresholds.reward_penalty_cap)

    if regime in _PENALTY_REGIMES:
        return AdjustmentType.PENALTY, -capped
    return AdjustmentType.REWARD, capped


def _finalize(
    inputs: DetectorInputs,
    regime: UnwindRegime,
    evidence_completeness: EvidenceCompleteness,
    freshness_state: FreshnessState,
    calibration_status: CalibrationStatus,
    market_unwind_detected: Optional[bool],
    institutional_unwind_confirmed: Optional[bool],
    unwind_score: Optional[float],
    adjustment_type: AdjustmentType,
    reason_codes: Tuple[UnwindReasonCode, ...],
    evidence_only_note: Optional[str],
) -> UnwindDetectionResult:
    hash_payload: Mapping[str, object] = {
        "symbol": inputs.symbol,
        "report_date_str": inputs.report_date_str,
        "cot_oi_change": inputs.cot_oi_change,
        "daily_oi_change": inputs.daily_oi_change,
        "managed_money_net_change": inputs.managed_money_net_change,
        "days_to_expiry": inputs.days_to_expiry,
        "data_age_seconds": inputs.data_age_seconds,
        "regime": regime,
        "evidence_completeness": evidence_completeness,
        "freshness_state": freshness_state,
        "calibration_status": calibration_status,
        "market_unwind_detected": market_unwind_detected,
        "institutional_unwind_confirmed": institutional_unwind_confirmed,
        "unwind_score": unwind_score,
        "adjustment_type": adjustment_type,
        "reason_codes": tuple(sorted(rc.value for rc in reason_codes)),
    }
    inputs_hash = compute_canonical_inputs_hash(hash_payload)

    # reason_codes'daki yinelenenleri KALDIRMADAN sirayi KORUYARAK
    # temizle (ayni kod birden fazla adimdan eklenmis olabilir).
    seen = set()
    deduped: List[UnwindReasonCode] = []
    for rc in reason_codes:
        if rc not in seen:
            seen.add(rc)
            deduped.append(rc)

    adjustment = SymbolUnwindAdjustment(
        symbol=inputs.symbol,
        regime=regime,
        evidence_completeness=evidence_completeness,
        calibration_status=calibration_status,
        freshness_state=freshness_state,
        unwind_score=unwind_score,
        adjustment_type=adjustment_type,
        reason_codes=tuple(deduped),
        inputs_hash=inputs_hash,
        chain_prev_hash=None,
        chain_hash=None,
        evidence_only_note=evidence_only_note,
    )
    return UnwindDetectionResult(
        adjustment=adjustment,
        market_unwind_detected=market_unwind_detected,
        institutional_unwind_confirmed=institutional_unwind_confirmed,
    )
