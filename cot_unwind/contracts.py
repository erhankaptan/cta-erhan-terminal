# -*- coding: utf-8 -*-
"""
cot_unwind/contracts.py
========================
COT Pozisyon Cozulmesi (Unwind) Motoru -- FAZ 1: Sozlesmeler

OTORITE: CTA ERHAN ($HOME/mnt/cta-erhan-terminal). Tarama raporuna gore
(2026-12-22) sozlesmeler burada yasar. Bu modul SADECE tip sozlesmeleri
ve fail-closed dogrulayicilar icerir; hicbir canli veri okuma, rejim
siniflandirma motoru, Kokboru/CTA Terminali entegrasyon kodu veya
cta_cot_cme_adapter.py degisikligi ICERMEZ -- bunlar Faz 2/3/4'tedir.

KAPSAM DISI (bu dosyada ve bu fazda KESINLIKLE YOK):
  - Term structure / calendar spread hesaplamasi (yalnizca rollover/vade
    notu ileride Faz 3'te eklenecek -- burada bile degil).
  - P&L hesabi, emir gonderimi, copy-trade.
  - Yeni terminal/UI icadi.
  - CTA Terminali'ne yeni adaptor (mevcut cta_cot_cme_adapter.py / CME
    export okuma yoluna HICBIR DOKUNUS YOK).
  - Tulpar'a herhangi bir baglanti/import. kokboru_full reposundaki
    accounts/, execution/, risk/, safety/, governance/, audit_logging/
    klasorlerine bu dosyada SIFIR referans vardir (tarama raporu ile
    dogrulanmis zorunluluk).

FAIL-CLOSED KURALLAR (tarama raporuna dayanir):
  - None != 0.0 != False. Eksik/belirsiz veri HER ZAMAN None olarak
    tasinir, asla 0.0 veya False'a "normalize" edilmez.
  - Tum zaman damgalari UTC-aware OLMAK ZORUNDADIR (tz-naive reddedilir;
    DST gecis penceresinde belirsiz olan (fold=1, utcoffset degisen)
    zamanlar da reddedilir).
  - NaN/inf/-inf hicbir sayisal alanda kabul edilmez.
  - Negatif open interest kabul edilmez.
  - report_family: mevcut kod tabaninin "TFF"/"DISAGG" degerleri ile
    plan belgesinin "Combined"/"Futures Only" terimleri AYRI Enum
    degerleri olarak durur -- biri digerinin es anlamlisi DEGILDIR.
    normalize_report_family() / legacy_equivalent() ile acikca eslenir.
  - NET_ARITMETIK_CELISKI (CTA Erhan'in mevcut, sources/cot_interpreter.py
    + core/signal_engine.py'de kullanilan, CTA Erhan'in KENDI ic sinyalini
    BEKLE'ye kilitleyen ikili isaret kontrolu) BU DOSYADA DEGISTIRILMEMIS,
    YENIDEN TANIMLANMAMIS VEYA BOZULMAMISTIR. CotBreakdown.reconciliation_
    status (OK/COT_MISMATCH/UNRESOLVED) TAMAMEN AYRI, yeni ve daha genis
    kapsamli bir kategori-mutabakati kontroludur; ikisi karistirilamaz.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from typing import Literal, Mapping, Optional, Tuple


# ============================================================================
# ISTISNALAR
# ============================================================================

class ContractValidationError(ValueError):
    """Bir sozlesme nesnesi fail-closed kurallarindan birini ihlal ettiginde
    firlatilir. Asla sessizce yutulmaz, asla varsayilan degere dusulmez."""


# ============================================================================
# ENUM'LAR
# ============================================================================

class FreshnessState(Enum):
    FRESH = "FRESH"
    STALE = "STALE"
    EXPIRED = "EXPIRED"
    MISSING = "MISSING"
    UNKNOWN = "UNKNOWN"


class UnwindRegime(Enum):
    SQUEEZE_LIQUIDATION = "SQUEEZE_LIQUIDATION"
    HEALTHY_UNWIND = "HEALTHY_UNWIND"
    NEW_POSITIONING = "NEW_POSITIONING"
    LOW_LIQUIDITY_NOISE = "LOW_LIQUIDITY_NOISE"
    UNDETERMINED = "UNDETERMINED"


class Severity(Enum):
    INFO = "INFO"
    WARN = "WARN"
    BLOCK = "BLOCK"


class EvidenceCompleteness(Enum):
    FULL = "FULL"
    MARKET_ONLY = "MARKET_ONLY"
    NONE = "NONE"


class ReportFamily(Enum):
    """CTA Erhan'in mevcut kod tabanindaki ham degerler (TFF/DISAGG) ile
    bu motorun plan dokumanindaki terimler (COMBINED/FUTURES_ONLY) burada
    AYRI degerler olarak durur -- biri digerinin es anlamlisi DEGILDIR,
    aralarindaki esleme normalize_report_family()/legacy_equivalent() ile
    acikca yapilir."""
    TFF = "TFF"
    DISAGG = "DISAGG"
    COMBINED = "COMBINED"
    FUTURES_ONLY = "FUTURES_ONLY"
    UNKNOWN = "UNKNOWN"


class CalibrationStatus(Enum):
    CALIBRATED = "CALIBRATED"
    UNCALIBRATED = "UNCALIBRATED"
    PROXY = "PROXY"


class UnwindReasonCode(Enum):
    COT_MISMATCH = "COT_MISMATCH"
    UNRESOLVED = "UNRESOLVED"
    HOLIDAY_SHIFT_UNCONFIRMED = "HOLIDAY_SHIFT_UNCONFIRMED"
    STALE_FEED = "STALE_FEED"
    MISSING_SERIES = "MISSING_SERIES"
    ROLLOVER_NOISE = "ROLLOVER_NOISE"
    LOW_OI_NOISE = "LOW_OI_NOISE"
    SIDE_AMBIGUOUS = "SIDE_AMBIGUOUS"
    EVIDENCE_INCOMPLETE = "EVIDENCE_INCOMPLETE"


class AdjustmentType(Enum):
    PENALTY = "PENALTY"
    REWARD = "REWARD"
    NONE = "NONE"
    UNRESOLVED = "UNRESOLVED"


ReconciliationStatus = Literal["OK", "COT_MISMATCH", "UNRESOLVED"]
_VALID_RECONCILIATION_STATUSES = ("OK", "COT_MISMATCH", "UNRESOLVED")


# ============================================================================
# RAPOR-TIPI NORMALIZASYONU (madde 2, tarama raporu)
# ============================================================================

_LEGACY_TO_CANONICAL: Mapping[str, ReportFamily] = {
    "TFF": ReportFamily.TFF,
    "DISAGG": ReportFamily.DISAGG,
    "COMBINED": ReportFamily.COMBINED,
    "FUTURES ONLY": ReportFamily.FUTURES_ONLY,
    "FUTURES_ONLY": ReportFamily.FUTURES_ONLY,
}

# Plan belgesinin "Combined"/"Futures Only" terimleri ile mevcut kodun
# "TFF"/"DISAGG" degerleri arasindaki AÇIK eslesme (tarama raporu madde 2).
# Bu eslesme bir YORUMDUR, dogrulanmis veri degildir -- CTA Erhan'in
# gercek rapor semantigiyle celisirse Faz 2'de Reis ile teyit edilmelidir.
# UYDURULMAMISTIR: tarama sirasinda kod tabaninda bu iki terim cifti
# arasinda baska bir esleme bulunamadi; bu, en dogrudan/standart CFTC
# adlandirma karsiligidir (TFF rapor ailesi = "Combined" gorunumu icerir,
# DISAGG = "Futures Only" gorunumunun oldugu rapor ailesidir).
_PLAN_TO_LEGACY_HINT: Mapping[ReportFamily, ReportFamily] = {
    ReportFamily.COMBINED: ReportFamily.TFF,
    ReportFamily.FUTURES_ONLY: ReportFamily.DISAGG,
}


def normalize_report_family(raw: Optional[str]) -> ReportFamily:
    """Ham bir rapor-tipi string'ini (CTA Erhan kodundan ya da plan
    belgesinden gelebilir) kanonik ReportFamily degerine cevirir.
    Taninmayan/bos girdi ASLA sessizce bir degere dusurulmez --
    ReportFamily.UNKNOWN doner (fail-closed: belirsizlik veri kaybi
    degil, acik bir durumdur)."""
    if raw is None:
        return ReportFamily.UNKNOWN
    if not isinstance(raw, str):
        raise ContractValidationError(
            f"normalize_report_family: str bekleniyor, {type(raw).__name__} geldi."
        )
    key = raw.strip().upper()
    if not key:
        return ReportFamily.UNKNOWN
    return _LEGACY_TO_CANONICAL.get(key, ReportFamily.UNKNOWN)


def legacy_equivalent(family: ReportFamily) -> Optional[ReportFamily]:
    """Plan terminolojisindeki bir ReportFamily icin CTA Erhan'in mevcut
    kodundaki karsiligini doner (varsa). TFF/DISAGG icin kendini doner.
    UNKNOWN icin None doner (fail-closed: belirsiz girdi icin sahte bir
    karsilik UYDURULMAZ)."""
    if not isinstance(family, ReportFamily):
        raise ContractValidationError(
            f"legacy_equivalent: ReportFamily bekleniyor, {type(family).__name__} geldi."
        )
    if family in (ReportFamily.TFF, ReportFamily.DISAGG):
        return family
    return _PLAN_TO_LEGACY_HINT.get(family)


# ============================================================================
# ZAMAN DAMGASI / SAYISAL DOGRULAMA (ortak yardimcilar)
# ============================================================================

def _require_utc_aware(ts: Optional[datetime], field_name: str) -> None:
    if ts is None:
        return
    if not isinstance(ts, datetime):
        raise ContractValidationError(
            f"{field_name}: datetime bekleniyor, {type(ts).__name__} geldi."
        )
    if ts.tzinfo is None or ts.utcoffset() is None:
        raise ContractValidationError(
            f"{field_name}: tz-naive zaman damgasi reddedildi "
            f"(tzinfo={ts.tzinfo!r}). Tum zaman damgalari UTC-aware olmalidir."
        )
    # DST/fold belirsizligi: fold=1 olan ve utcoffset()'i fold=0'dan farkli
    # olan bir an, DST gecis penceresinde (ornegin saat geri alinirken
    # tekrar eden saat) belirsizdir -- bu an iki farkli UTC zamanina karsilik
    # gelebilir, bu yuzden reddedilir.
    if getattr(ts, "fold", 0) == 1:
        try:
            unfolded = ts.replace(fold=0)
            if unfolded.utcoffset() != ts.utcoffset():
                raise ContractValidationError(
                    f"{field_name}: DST gecis penceresinde belirsiz zaman "
                    f"damgasi (fold=1, utcoffset degisiyor) reddedildi."
                )
        except ContractValidationError:
            raise
        except Exception as exc:
            raise ContractValidationError(
                f"{field_name}: DST/fold durumu dogrulanamadi ({exc}), "
                f"fail-closed olarak reddedildi."
            ) from exc


def _require_finite(value: Optional[float], field_name: str) -> None:
    if value is None:
        return
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ContractValidationError(
            f"{field_name}: sayisal deger bekleniyor, {type(value).__name__} geldi."
        )
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        raise ContractValidationError(
            f"{field_name}: NaN/inf/-inf kabul edilmez (deger={value!r})."
        )


def _require_non_negative(value: Optional[float], field_name: str) -> None:
    if value is None:
        return
    if value < 0:
        raise ContractValidationError(
            f"{field_name}: negatif deger kabul edilmez (deger={value!r})."
        )


def _require_nonempty_str(value: str, field_name: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ContractValidationError(f"{field_name} bos olamaz.")


# ============================================================================
# OI SERILERI (bilerek ayrik tipler -- birbirine karistirilamaz)
# ============================================================================

@dataclass(frozen=True, slots=True)
class CotOiSeries:
    """Haftalik COT raporunun kendi open-interest alani (CFTC kaynakli,
    merkez_cot_loader.py'nin okudugu alanin tipli karsiligi).
    DailyExchangeOiSeries ile KARISTIRILMAZ -- tip seviyesinde ayridir
    (tarama raporu madde 2: iki modul zaten ayri, ama ortak tip yoktu)."""
    symbol: str
    market_code: str
    report_family: ReportFamily
    as_of_ts: Optional[datetime]
    cutoff_ts: Optional[datetime]
    published_ts: Optional[datetime]
    open_interest: Optional[float]
    source_id: str
    schema_version: str

    def __post_init__(self) -> None:
        _require_nonempty_str(self.symbol, "CotOiSeries.symbol")
        _require_nonempty_str(self.market_code, "CotOiSeries.market_code")
        _require_nonempty_str(self.source_id, "CotOiSeries.source_id")
        _require_nonempty_str(self.schema_version, "CotOiSeries.schema_version")
        if not isinstance(self.report_family, ReportFamily):
            raise ContractValidationError(
                "CotOiSeries.report_family bir ReportFamily olmalidir."
            )
        _require_utc_aware(self.as_of_ts, "CotOiSeries.as_of_ts")
        _require_utc_aware(self.cutoff_ts, "CotOiSeries.cutoff_ts")
        _require_utc_aware(self.published_ts, "CotOiSeries.published_ts")
        _require_finite(self.open_interest, "CotOiSeries.open_interest")
        _require_non_negative(self.open_interest, "CotOiSeries.open_interest")


@dataclass(frozen=True, slots=True)
class DailyExchangeOiSeries:
    """Borsadan gunluk/canli OI (ornegin cme_oi_loader.py'nin okudugu
    cme_oi_history.json). CotOiSeries ile KARISTIRILMAZ -- haftalik COT
    raporunun OI'siyle ayni anlama gelmez, farkli guncellik/kaynak
    dinamigine sahiptir (tarama raporu madde 2)."""
    symbol: str
    exchange_code: str
    as_of_ts: Optional[datetime]
    open_interest: Optional[float]
    is_proxy: bool
    source_id: str
    schema_version: str

    def __post_init__(self) -> None:
        _require_nonempty_str(self.symbol, "DailyExchangeOiSeries.symbol")
        _require_nonempty_str(self.exchange_code, "DailyExchangeOiSeries.exchange_code")
        _require_nonempty_str(self.source_id, "DailyExchangeOiSeries.source_id")
        _require_nonempty_str(self.schema_version, "DailyExchangeOiSeries.schema_version")
        if not isinstance(self.is_proxy, bool):
            raise ContractValidationError(
                "DailyExchangeOiSeries.is_proxy bir bool olmalidir (None degil --"
                " proxy olup olmadigi her zaman bilinmek zorundadir)."
            )
        _require_utc_aware(self.as_of_ts, "DailyExchangeOiSeries.as_of_ts")
        _require_finite(self.open_interest, "DailyExchangeOiSeries.open_interest")
        _require_non_negative(self.open_interest, "DailyExchangeOiSeries.open_interest")


# ============================================================================
# COT BREAKDOWN + MUTABAKAT (madde 3, tarama raporu)
# ============================================================================

@dataclass(frozen=True, slots=True)
class CotBreakdown:
    """Kategori bazli long/short/net kirilimi + bu motorun YENI, genis
    kapsamli mutabakat kontrolu (reconciliation_status).

    DIKKAT -- KARISTIRILMAMALI: Bu, CTA Erhan'in MEVCUT
    NET_ARITMETIK_CELISKI kontrolunden (sources/cot_interpreter.py,
    sadece PRIMARY kategorinin ikili isaret tutarliligi, CTA Erhan'in
    KENDI ic sinyalini core/signal_engine.py'de BEKLE'ye kilitler)
    TAMAMEN AYRIDIR ve onu DEGISTIRMEZ/YENIDEN TANIMLAMAZ.
    reconciliation_status SADECE bu yeni CotBreakdown sozlesmesinin
    TUM kategorilerin toplaminin reported_oi_delta ile tutarliligini
    ifade eder."""
    commercial_long: Optional[float]
    commercial_short: Optional[float]
    commercial_net: Optional[float]
    non_commercial_long: Optional[float]
    non_commercial_short: Optional[float]
    non_commercial_net: Optional[float]
    managed_money_long: Optional[float]
    managed_money_short: Optional[float]
    managed_money_net: Optional[float]
    reported_oi_delta: Optional[float]
    side_resolved: Optional[bool]
    institutional_leg: Optional[str]
    reconciliation_status: ReconciliationStatus
    tolerance: Optional[float]

    def __post_init__(self) -> None:
        for fname in (
            "commercial_long", "commercial_short", "commercial_net",
            "non_commercial_long", "non_commercial_short", "non_commercial_net",
            "managed_money_long", "managed_money_short", "managed_money_net",
            "reported_oi_delta",
        ):
            _require_finite(getattr(self, fname), f"CotBreakdown.{fname}")
        _require_finite(self.tolerance, "CotBreakdown.tolerance")
        _require_non_negative(self.tolerance, "CotBreakdown.tolerance")
        if self.reconciliation_status not in _VALID_RECONCILIATION_STATUSES:
            raise ContractValidationError(
                f"CotBreakdown.reconciliation_status gecersiz: "
                f"{self.reconciliation_status!r} (beklenen: "
                f"{_VALID_RECONCILIATION_STATUSES})"
            )
        if self.side_resolved is not None and not isinstance(self.side_resolved, bool):
            raise ContractValidationError(
                "CotBreakdown.side_resolved None veya bool olmalidir."
            )
        if self.institutional_leg is not None and not isinstance(self.institutional_leg, str):
            raise ContractValidationError(
                "CotBreakdown.institutional_leg None veya str olmalidir."
            )


def validate_cot_breakdown(
    commercial_net: Optional[float],
    non_commercial_net: Optional[float],
    managed_money_net: Optional[float],
    reported_oi_delta: Optional[float],
    tolerance: Optional[float],
) -> ReconciliationStatus:
    """Kategori net degerlerinin toplami ile reported_oi_delta arasindaki
    farki tolerans bandina gore denetler.

    FAIL-CLOSED: Girdilerden herhangi biri None ise ya da tolerance
    tanimsiz (None) ise, kesin bir OK/COT_MISMATCH hukmu VERILEMEZ --
    UNRESOLVED donulur. Bu, "veri yok" durumunu "uyumlu" (OK) ile
    KARISTIRMAMAK icindir (None != 0.0 kurali: eksik bir kategori 0.0
    kabul edilip toplamin "tutarli cikmasi" saglanamaz).
    """
    inputs = (commercial_net, non_commercial_net, managed_money_net,
              reported_oi_delta, tolerance)
    if any(v is None for v in inputs):
        return "UNRESOLVED"
    for v, name in zip(
        inputs,
        ("commercial_net", "non_commercial_net", "managed_money_net",
         "reported_oi_delta", "tolerance"),
    ):
        _require_finite(v, f"validate_cot_breakdown.{name}")
    if tolerance < 0:
        raise ContractValidationError("validate_cot_breakdown: tolerance negatif olamaz.")
    category_sum = commercial_net + non_commercial_net + managed_money_net
    diff = abs(category_sum - reported_oi_delta)
    if diff <= tolerance:
        return "OK"
    return "COT_MISMATCH"


# ============================================================================
# KANIT TAMLIGI
# ============================================================================

def resolve_evidence_completeness(
    cot_oi: Optional[CotOiSeries],
    breakdown: Optional[CotBreakdown],
    daily_oi: Optional[DailyExchangeOiSeries],
) -> EvidenceCompleteness:
    """Elde mevcut seri/kirilim kombinasyonuna gore kanit tamligini
    belirler.

    FAIL-CLOSED: hicbir seri yoksa (ne COT ne gunluk OI) NONE; sadece
    piyasa (gunluk borsa OI) verisi varsa ama kurumsal COT kirilimi
    (hem CotOiSeries hem CotBreakdown birlikte) yoksa MARKET_ONLY; hem
    COT (seri + kirilim) hem gunluk OI mevcutsa FULL. Kismi COT verisi
    (ornegin sadece CotOiSeries var, CotBreakdown yok) FULL SAYILMAZ --
    kurumsal kirilim olmadan "tam kanit" iddia edilemez."""
    has_full_cot = cot_oi is not None and breakdown is not None
    has_daily = daily_oi is not None
    if has_full_cot and has_daily:
        return EvidenceCompleteness.FULL
    if has_daily and not has_full_cot:
        return EvidenceCompleteness.MARKET_ONLY
    return EvidenceCompleteness.NONE


# ============================================================================
# SEMBOL-BAZLI ODUL/CEZA SOZLESMESI (madde: Kokboru tuketim sozlesmesi)
# ============================================================================

@dataclass(frozen=True, slots=True)
class SymbolUnwindAdjustment:
    """Kokboru'nun (kokboru/main.py icindeki apply_cta_signal_adjustments
    ve apply_cot_signal_adjustments'in YANINA eklenecek bir
    apply_cta_unwind_signal_adjustments icin, tarama raporu madde 6)
    tuketecegi nihai, sembol-bazli sozlesme.

    TULPAR IZOLASYONU: Bu tip, Tulpar'a ait oldugu tarama ile dogrulanan
    hicbir klasore (accounts/, execution/, risk/, safety/, governance/,
    audit_logging/) referans vermez ve bu alanlardan hicbirini icermez."""
    symbol: str
    regime: UnwindRegime
    evidence_completeness: EvidenceCompleteness
    calibration_status: CalibrationStatus
    freshness_state: FreshnessState
    unwind_score: Optional[float]
    adjustment_type: AdjustmentType
    reason_codes: Tuple[UnwindReasonCode, ...]
    inputs_hash: str
    chain_prev_hash: Optional[str]
    chain_hash: Optional[str]
    evidence_only_note: Optional[str]

    def __post_init__(self) -> None:
        _require_nonempty_str(self.symbol, "SymbolUnwindAdjustment.symbol")
        if not isinstance(self.regime, UnwindRegime):
            raise ContractValidationError(
                "SymbolUnwindAdjustment.regime bir UnwindRegime olmalidir."
            )
        if not isinstance(self.evidence_completeness, EvidenceCompleteness):
            raise ContractValidationError(
                "SymbolUnwindAdjustment.evidence_completeness bir "
                "EvidenceCompleteness olmalidir."
            )
        if not isinstance(self.calibration_status, CalibrationStatus):
            raise ContractValidationError(
                "SymbolUnwindAdjustment.calibration_status bir "
                "CalibrationStatus olmalidir."
            )
        if not isinstance(self.freshness_state, FreshnessState):
            raise ContractValidationError(
                "SymbolUnwindAdjustment.freshness_state bir FreshnessState "
                "olmalidir."
            )
        if not isinstance(self.adjustment_type, AdjustmentType):
            raise ContractValidationError(
                "SymbolUnwindAdjustment.adjustment_type bir AdjustmentType "
                "olmalidir."
            )
        _require_finite(self.unwind_score, "SymbolUnwindAdjustment.unwind_score")

        if not isinstance(self.reason_codes, tuple):
            raise ContractValidationError(
                "SymbolUnwindAdjustment.reason_codes bir tuple olmalidir "
                "(liste degil -- degismezlik ve hash determinizmi icin)."
            )
        for rc in self.reason_codes:
            if not isinstance(rc, UnwindReasonCode):
                raise ContractValidationError(
                    f"SymbolUnwindAdjustment.reason_codes gecersiz eleman: {rc!r}"
                )
        _require_nonempty_str(self.inputs_hash, "SymbolUnwindAdjustment.inputs_hash")
        if self.chain_prev_hash is not None:
            _require_nonempty_str(self.chain_prev_hash, "SymbolUnwindAdjustment.chain_prev_hash")
        if self.chain_hash is not None:
            _require_nonempty_str(self.chain_hash, "SymbolUnwindAdjustment.chain_hash")

        # ------------------------------------------------------------------
        # FAIL-CLOSED CAPRAZ KONTROLLER
        # Kural: None != 0.0 != False.
        # ------------------------------------------------------------------

        # (1) Skor None ise, etki sadece NONE veya UNRESOLVED olabilir --
        # eksik veriyle asla PENALTY/REWARD uretilemez.
        if self.unwind_score is None:
            if self.adjustment_type not in (AdjustmentType.NONE, AdjustmentType.UNRESOLVED):
                raise ContractValidationError(
                    "unwind_score None iken adjustment_type sadece NONE "
                    "veya UNRESOLVED olabilir (fail-closed: eksik veriyle "
                    "odul/ceza uretilemez)."
                )

        # (2) UNRESOLVED durumunda sayisal bir skor TASINAMAZ -- belirsizlik
        # ile bir sayi ayni anda var olamaz (ikisi birbiriyle celisir).
        if self.adjustment_type == AdjustmentType.UNRESOLVED and self.unwind_score is not None:
            raise ContractValidationError(
                "adjustment_type UNRESOLVED iken unwind_score None DISINDA "
                "bir deger tasiyamaz (belirsizlik sayisal skorla bir arada "
                "bulunamaz)."
            )

        # (3) Kanit NONE ise (ne COT ne piyasa verisi) PENALTY/REWARD
        # uretilemez -- kanit yoksa etki yok.
        if self.evidence_completeness == EvidenceCompleteness.NONE:
            if self.adjustment_type in (AdjustmentType.PENALTY, AdjustmentType.REWARD):
                raise ContractValidationError(
                    "evidence_completeness=NONE iken PENALTY/REWARD "
                    "uretilemez (fail-closed: kanit yoksa etki yok)."
                )

        # (4) Rejim UNDETERMINED ise PENALTY/REWARD uretilemez -- rejim
        # belirlenemediyse yon/buyukluk de belirlenemez.
        if self.regime == UnwindRegime.UNDETERMINED:
            if self.adjustment_type in (AdjustmentType.PENALTY, AdjustmentType.REWARD):
                raise ContractValidationError(
                    "regime=UNDETERMINED iken PENALTY/REWARD uretilemez."
                )

        # (5) LOW_LIQUIDITY_NOISE de kasitli olarak etkisiz rejimdir --
        # plan dokumanina gore (DD maddesi) gurultu etkisiz kalmalidir.
        if self.regime == UnwindRegime.LOW_LIQUIDITY_NOISE:
            if self.adjustment_type in (AdjustmentType.PENALTY, AdjustmentType.REWARD):
                raise ContractValidationError(
                    "regime=LOW_LIQUIDITY_NOISE iken PENALTY/REWARD "
                    "uretilemez (plan karari: gurultu rejimi kayitsiz "
                    "kalmalidir)."
                )


@dataclass(frozen=True, slots=True)
class KokboruUnwindInput:
    """Kokboru'nun bir karar dongusunde tuketecegi, bir veya daha fazla
    SymbolUnwindAdjustment'i tasiyan disaridan-gelen giris paketi."""
    generated_at: datetime
    adjustments: Tuple[SymbolUnwindAdjustment, ...]
    source_id: str
    schema_version: str

    def __post_init__(self) -> None:
        if self.generated_at is None:
            raise ContractValidationError(
                "KokboruUnwindInput.generated_at None olamaz (paketin "
                "kendisinin ne zaman uretildigi her zaman bilinmelidir)."
            )
        _require_utc_aware(self.generated_at, "KokboruUnwindInput.generated_at")
        if not isinstance(self.adjustments, tuple):
            raise ContractValidationError(
                "KokboruUnwindInput.adjustments bir tuple olmalidir."
            )
        for adj in self.adjustments:
            if not isinstance(adj, SymbolUnwindAdjustment):
                raise ContractValidationError(
                    f"KokboruUnwindInput.adjustments gecersiz eleman: {adj!r}"
                )
        _require_nonempty_str(self.source_id, "KokboruUnwindInput.source_id")
        _require_nonempty_str(self.schema_version, "KokboruUnwindInput.schema_version")


# ============================================================================
# HASH ZINCIRI (append-only audit) -- madde: inputs_hash / chain_*
# ============================================================================

def _json_default(obj: object) -> object:
    if isinstance(obj, Enum):
        return obj.value
    if isinstance(obj, datetime):
        _require_utc_aware(obj, "compute_canonical_inputs_hash.datetime_field")
        return obj.astimezone(timezone.utc).isoformat()
    if isinstance(obj, tuple):
        return list(obj)
    raise TypeError(f"JSON serilestirilemeyen tip: {type(obj).__name__}")


def compute_canonical_inputs_hash(payload: Mapping[str, object]) -> str:
    """Bir girdi sozlugunden (ornegin bir SymbolUnwindAdjustment'in
    uretildigi ham girdiler) DETERMINISTIK bir SHA-256 hash'i uretir.

    Anahtarlar sort_keys=True ile alfabetik sirada serilestirilir, boylece
    ayni mantiksal icerik -- sozlugun olusturulma sirasindan bagimsiz
    olarak -- HER ZAMAN ayni hash'i verir. Enum degerleri .value'larina,
    datetime'lar UTC-aware ISO string'lerine, tuple'lar liste'lere
    cevrilerek serilestirilir; bunlarin disinda serilestirilemeyen bir
    tip gelirse TypeError firlatilir (sessizce str()'a dusulmez)."""
    canonical = json.dumps(
        dict(payload), sort_keys=True, default=_json_default, separators=(",", ":")
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
