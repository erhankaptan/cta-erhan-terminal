# -*- coding: utf-8 -*-
"""
cot_unwind/tolerance_loader.py
=================================
COT Unwind Motoru -- FAZ 2: CotBreakdown mutabakat toleransinin disaridan
(config/reconciliation_tolerance.json) yuklenmesi ve kalibrasyon araclari.

DUZELTME (Faz 1'den tasinan kalem 2): contracts.py'deki CotBreakdown.
tolerance ve validate_cot_breakdown() HICBIR SABIT/UYDURMA VARSAYILAN
DEGER ICERMIYORDU -- tolerance acik bir parametre olarak birakilmisti.
Bu modul o parametreyi doldurmanin TEK meşru yolunu saglar: disaridan,
config/reconciliation_tolerance.json'dan okuma. Kod icinde hicbir yerde
sabit bir tolerance sayisi YAZILMAMISTIR.

FAIL-CLOSED KURAL: config'te bir sembol icin tolerance tanimli degilse
(ne per_symbol_overrides'ta ne default_tolerance'ta, ya da ikisi de null
ise), resolve_tolerance() None doner. contracts.validate_cot_breakdown()
zaten None tolerance ile UNRESOLVED dondugu icin, bu modul o davranisi
TEKRAR UYGULAMAZ -- sadece dogru tolerance degerini (veya None'i) saglar
ve validate_cot_breakdown()'u COGRAMAZ, ona SARMALAYICI (wrapper) olarak
cagri yapar.

DOKUNULMAYAN YERLER: contracts.py'nin validate_cot_breakdown()
mantigi degistirilmedi -- bu modul onu COGALTMAZ, dogrudan CAGIRIR.
"""

from __future__ import annotations

import json
import math
import statistics
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Mapping, Optional, Sequence

from contracts import ContractValidationError, ReconciliationStatus, validate_cot_breakdown


class ToleranceConfigError(ContractValidationError):
    """reconciliation_tolerance.json semasi/icerik dogrulamasi basarisiz
    oldugunda firlatilir."""


@dataclass(frozen=True, slots=True)
class ToleranceConfig:
    schema_version: str
    default_tolerance: Optional[float]
    per_symbol_overrides: Mapping[str, float]


def _require_finite_or_none(value, field_name: str) -> None:
    if value is None:
        return
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ToleranceConfigError(f"{field_name}: sayisal deger veya null olmalidir.")
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        raise ToleranceConfigError(f"{field_name}: NaN/inf/-inf kabul edilmez.")
    if value < 0:
        raise ToleranceConfigError(f"{field_name}: negatif tolerance kabul edilmez.")


def load_tolerance_config(path: str) -> ToleranceConfig:
    """reconciliation_tolerance.json'u okur ve semasini dogrular. Bozuk/
    eksik veri -> ToleranceConfigError (fail-closed; sessizce 0.0 veya
    baska bir varsayilan sayiya DUSULMEZ)."""
    p = Path(path)
    if not p.is_file():
        raise ToleranceConfigError(f"reconciliation_tolerance.json bulunamadi: {path}")
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except Exception as exc:
        raise ToleranceConfigError(f"reconciliation_tolerance.json JSON olarak okunamadi: {exc}") from exc

    if not isinstance(raw, dict) or "schema_version" not in raw:
        raise ToleranceConfigError("reconciliation_tolerance.json 'schema_version' icermelidir.")
    if "default_tolerance" not in raw:
        raise ToleranceConfigError("reconciliation_tolerance.json 'default_tolerance' icermelidir (null olabilir).")
    _require_finite_or_none(raw["default_tolerance"], "default_tolerance")

    overrides_raw = raw.get("per_symbol_overrides", {})
    if not isinstance(overrides_raw, dict):
        raise ToleranceConfigError("per_symbol_overrides bir obje olmalidir.")
    overrides: Dict[str, float] = {}
    for sym, val in overrides_raw.items():
        _require_finite_or_none(val, f"per_symbol_overrides[{sym!r}]")
        if val is not None:
            overrides[sym] = val
        # val None ise override'a HIC KONULMAZ -- resolve_tolerance()'ta
        # default_tolerance'a dusulur (sessizce 0.0'a degil).

    return ToleranceConfig(
        schema_version=raw["schema_version"],
        default_tolerance=raw["default_tolerance"],
        per_symbol_overrides=overrides,
    )


def resolve_tolerance(config: ToleranceConfig, symbol: str) -> Optional[float]:
    """Bir sembol icin kullanilacak tolerance degerini doner. Sembole ozel
    bir override varsa o kullanilir; yoksa default_tolerance (None olabilir)
    kullanilir. HICBIR SEKILDE 0.0'a sessizce dusulmez -- yapilandirilmamis
    bir tolerance HER ZAMAN None olarak kalir."""
    if symbol in config.per_symbol_overrides:
        return config.per_symbol_overrides[symbol]
    return config.default_tolerance


def reconcile(
    config: ToleranceConfig,
    symbol: str,
    commercial_net: Optional[float],
    non_commercial_net: Optional[float],
    managed_money_net: Optional[float],
    reported_oi_delta: Optional[float],
) -> ReconciliationStatus:
    """contracts.validate_cot_breakdown()'u, config'ten cozulen tolerance
    ile cagiran ince bir sarmalayici. Mutabakat MANTIGI burada TEKRAR
    YAZILMAZ -- tek kaynak contracts.py'dir.

    FAIL-CLOSED: config bu sembol icin tolerance saglamiyorsa (ne override
    ne default), validate_cot_breakdown() zaten tolerance=None ile
    UNRESOLVED doner -- bu davranis burada degistirilmez/tekrarlanmaz."""
    tolerance = resolve_tolerance(config, symbol)
    return validate_cot_breakdown(
        commercial_net=commercial_net,
        non_commercial_net=non_commercial_net,
        managed_money_net=managed_money_net,
        reported_oi_delta=reported_oi_delta,
        tolerance=tolerance,
    )


# ----------------------------------------------------------------------------
# KALIBRASYON RAPORU
# ----------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class CalibrationReport:
    sample_size: int
    min_abs_diff: Optional[float]
    max_abs_diff: Optional[float]
    mean_abs_diff: Optional[float]
    median_abs_diff: Optional[float]
    p90_abs_diff: Optional[float]
    p99_abs_diff: Optional[float]
    suggested_tolerance_p99: Optional[float]
    note: str


def calibration_report(sample_diffs: Sequence[float]) -> CalibrationReport:
    """Gercek (veya CTA Erhan'in gecmis haftalarindan ornekleme yapilmis)
    kategori-toplami vs reported_oi_delta MUTLAK FARKLARINDAN istatistik
    cikarir. BU FONKSIYON HICBIR TOLERANS DEGERI DAYATMAZ veya config
    dosyasina YAZMAZ -- sadece Reis'in/CTA Erhan'in gercek veriyle karar
    vermesi icin bir ONERI (p99 persentili) sunar. Bos veya tek elemanli
    ornek icin, istatistiklerin cogu None doner (fail-closed: yetersiz
    orneklemle bir sayi UYDURULMAZ).

    NOT: sample_diffs cagiran tarafca SAGLANMALIDIR -- bu fonksiyon canli
    veri CEKMEZ, hesaplama YAPMAZ, sadece verilen diziyi ozetler."""
    if not isinstance(sample_diffs, (list, tuple)):
        raise ContractValidationError("calibration_report: sample_diffs bir list/tuple olmalidir.")
    for v in sample_diffs:
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            raise ContractValidationError("calibration_report: ornek degerler sayisal olmalidir.")
        if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
            raise ContractValidationError("calibration_report: NaN/inf ornek deger kabul edilmez.")

    abs_diffs = sorted(abs(v) for v in sample_diffs)
    n = len(abs_diffs)

    if n == 0:
        return CalibrationReport(
            sample_size=0, min_abs_diff=None, max_abs_diff=None,
            mean_abs_diff=None, median_abs_diff=None, p90_abs_diff=None,
            p99_abs_diff=None, suggested_tolerance_p99=None,
            note="Ornek yok (sample_size=0) -- kalibrasyon icin veri bekleniyor, "
                 "hicbir tolerance ONERILMEDI.",
        )

    def _percentile(sorted_vals, pct: float) -> float:
        if len(sorted_vals) == 1:
            return sorted_vals[0]
        k = (len(sorted_vals) - 1) * pct
        f = math.floor(k)
        c = math.ceil(k)
        if f == c:
            return sorted_vals[int(k)]
        return sorted_vals[f] + (sorted_vals[c] - sorted_vals[f]) * (k - f)

    p90 = _percentile(abs_diffs, 0.90)
    p99 = _percentile(abs_diffs, 0.99)

    note = (
        f"{n} ornek uzerinden hesaplandi. ONERI (suggested_tolerance_p99), "
        f"mutlak farklarin %99'unu kapsayacak esik olarak p99 degeridir -- "
        f"BU BIR UYGULAMA DEGIL, sadece bir baslangic noktasi. Reis/CTA "
        f"Erhan nihai tolerance'i config/reconciliation_tolerance.json'a "
        f"ELLE yazmalidir; bu fonksiyon o dosyayi degistirmez."
    )
    if n < 20:
        note += (
            " UYARI: ornek boyutu kucuk (<20) -- p99 gibi uc deger "
            "istatistikleri bu boyutta GUVENILIR DEGILDIR, daha fazla "
            "haftalik veri birikmeden bu oneriyi KALICI tolerance olarak "
            "KULLANMAYIN."
        )

    return CalibrationReport(
        sample_size=n,
        min_abs_diff=abs_diffs[0],
        max_abs_diff=abs_diffs[-1],
        mean_abs_diff=statistics.fmean(abs_diffs),
        median_abs_diff=statistics.median(abs_diffs),
        p90_abs_diff=p90,
        p99_abs_diff=p99,
        suggested_tolerance_p99=p99,
        note=note,
    )
