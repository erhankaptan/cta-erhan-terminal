# -*- coding: utf-8 -*-
"""
cot_unwind/symbol_mapper.py
=============================
COT Unwind Motoru -- FAZ 2: Sembol <-> COT piyasa kodu eslemesi ve
ReportFamily dogrulama/teyit katmani.

ONEMLI DUZELTME (Faz 1'den tasinan kalem 1): Faz 1'deki contracts.py
icinde `legacy_equivalent()` fonksiyonu, plan belgesinin "Combined"/
"Futures Only" terimlerini dogrudan CTA Erhan'in "TFF"/"DISAGG" rapor
ailesi degerlerine esliyordu (COMBINED->TFF, FUTURES_ONLY->DISAGG). Bu
tarama (2026-12-22, Faz 2) BU VARSAYIMIN YANLIS OLDUGUNU dogrulamistir:

  - "TFF" (Traders in Financial Futures) ve "DISAGG" (Disaggregated COT)
    CFTC'nin IKI AYRI RAPOR AILESIDIR (hangi urun grubunun -- finansal
    vadeliler vs emtialar -- hangi kategorilerle raporlandigini belirler).
    CTA Erhan'in kod tabaninda SADECE bu iki aile vardir (bkz.
    sources/adapters/cftc_cot.py::CFTC_TFF_ENDPOINT / CFTC_DISAGG_ENDPOINT
    -- "Legacy" rapor ailesi icin hicbir endpoint/kod yoktur).
  - "Combined" (futures + options birlikte sayilmis) ve "Futures Only"
    (sadece futures sayilmis) ise CFTC'nin HER rapor ailesi (Legacy,
    Disaggregated, TFF) icin AYRI AYRI yayinladigi, TAMAMEN ORTOGONAL
    bir POZISYON-SAYIM eksenidir -- rapor ailesinin kendisi degildir.
  - Dolayisiyla "Combined" tek basina "TFF" anlamina GELMEZ; bir TFF
    raporu da Combined ya da Futures-Only varyantinda olabilir, ayni
    sekilde bir DISAGG raporu da. contracts.py'deki legacy_equivalent()
    bu nedenle ARTIK TEK BASINA GUVENILIR DEGILDIR ve bu modulun disinda,
    dogrudan report_family karsilastirmasi icin KULLANILMAMALIDIR.

Bu modul contracts.py'yi BOZMADAN (frozen sozlesmeler degistirilmedi),
bu iki ekseni ACIKCA AYRI tutan, dogru bir cozumleme katmani saglar:
`resolve_report_type()` (TFF/DISAGG/UNKNOWN -- CTA Erhan'in gercekte
tasidigi eksen) ve `resolve_position_count_family()` (COMBINED/
FUTURES_ONLY/UNKNOWN -- CTA Erhan'in SU AN HIC TASIMADIGI, ayri eksen).
`verify_report_family_mapping()` bu iki ekseni birbirine KARISTIRMAYA
calisan cagrilari ACIKCA REDDEDER (sessiz donusum yapmaz).

DOKUNULMAYAN YERLER: contracts.py'nin enum/dataclass/hash sozlesmeleri,
sources/cot_interpreter.py, cta_cot_cme_adapter.py, cta_data_quality.py.
Tulpar'a ait hicbir modul import edilmez.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, FrozenSet, Literal, Mapping, Optional, Tuple

from contracts import ContractValidationError, ReportFamily

ReportTypeAxis = Literal["TFF", "DISAGG", "UNKNOWN"]
PositionCountAxis = Literal["COMBINED", "FUTURES_ONLY", "UNKNOWN"]

_VALID_REPORT_TYPES: FrozenSet[str] = frozenset({"TFF", "DISAGG"})
_VALID_POSITION_COUNT: FrozenSet[str] = frozenset({"COMBINED", "FUTURES_ONLY"})


class SymbolMapConfigError(ContractValidationError):
    """symbol_map.json semasi/icerik dogrulamasi basarisiz oldugunda."""


class AmbiguousReportFamilyAxisError(ContractValidationError):
    """Bir cagrinin report_type (TFF/DISAGG) eksenini position_count
    (Combined/Futures-Only) ekseniyle KARISTIRMAYA calistigi, yani Faz
    1'in duzeltilen hatasini tekrar etmeye calistigi durumda firlatilir."""


@dataclass(frozen=True, slots=True)
class SymbolMapping:
    symbol: str
    cot_market_code: str
    report_type: ReportTypeAxis
    position_count_family: PositionCountAxis
    expected_leg: Optional[str]
    schema_version: str


@dataclass(frozen=True, slots=True)
class SymbolMap:
    schema_version: str
    mappings: Mapping[str, SymbolMapping]


def load_symbol_map(path: str) -> SymbolMap:
    """symbol_map.json'u okur ve semasini dogrular. Bozuk/eksik veri ->
    SymbolMapConfigError (fail-closed, sessizce bos bir harita DONULMEZ)."""
    p = Path(path)
    if not p.is_file():
        raise SymbolMapConfigError(f"symbol_map.json bulunamadi: {path}")
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except Exception as exc:
        raise SymbolMapConfigError(f"symbol_map.json JSON olarak okunamadi: {exc}") from exc

    if not isinstance(raw, dict) or "schema_version" not in raw or "symbols" not in raw:
        raise SymbolMapConfigError(
            "symbol_map.json 'schema_version' ve 'symbols' alanlarini icermelidir."
        )
    if not isinstance(raw["symbols"], dict) or not raw["symbols"]:
        raise SymbolMapConfigError("symbol_map.json 'symbols' bos olamaz.")

    mappings: Dict[str, SymbolMapping] = {}
    for sym, entry in raw["symbols"].items():
        if not isinstance(entry, dict):
            raise SymbolMapConfigError(f"symbols[{sym!r}] bir obje olmalidir.")
        report_type = entry.get("report_type")
        if report_type not in _VALID_REPORT_TYPES:
            raise SymbolMapConfigError(
                f"symbols[{sym!r}].report_type gecersiz: {report_type!r} "
                f"(beklenen: {sorted(_VALID_REPORT_TYPES)})"
            )
        position_count_family = entry.get("position_count_family")
        if position_count_family is None:
            position_count_axis: PositionCountAxis = "UNKNOWN"
        elif position_count_family in _VALID_POSITION_COUNT:
            position_count_axis = position_count_family
        else:
            raise SymbolMapConfigError(
                f"symbols[{sym!r}].position_count_family gecersiz: "
                f"{position_count_family!r}"
            )
        cot_market_code = entry.get("cot_market_code")
        if not cot_market_code or not isinstance(cot_market_code, str):
            raise SymbolMapConfigError(f"symbols[{sym!r}].cot_market_code bos olamaz.")
        expected_leg = entry.get("expected_leg")
        if expected_leg is not None and not isinstance(expected_leg, str):
            raise SymbolMapConfigError(f"symbols[{sym!r}].expected_leg None veya str olmalidir.")

        mappings[sym] = SymbolMapping(
            symbol=sym,
            cot_market_code=cot_market_code,
            report_type=report_type,
            position_count_family=position_count_axis,
            expected_leg=expected_leg,
            schema_version=raw["schema_version"],
        )

    return SymbolMap(schema_version=raw["schema_version"], mappings=mappings)


def resolve_report_type(raw: Optional[str]) -> ReportTypeAxis:
    """SADECE rapor-ailesi eksenini (TFF/DISAGG) cozer -- Combined/
    Futures-Only terimleri BU FONKSIYONA VERILMEMELIDIR (asagidaki
    verify_report_family_mapping bu karisikligi yakalar)."""
    if raw is None:
        return "UNKNOWN"
    key = raw.strip().upper()
    if key in _VALID_REPORT_TYPES:
        return key  # type: ignore[return-value]
    return "UNKNOWN"


def resolve_position_count_family(raw: Optional[str]) -> PositionCountAxis:
    """SADECE pozisyon-sayim eksenini (Combined/Futures Only) cozer --
    TFF/DISAGG terimleri BU FONKSIYONA VERILMEMELIDIR."""
    if raw is None:
        return "UNKNOWN"
    key = raw.strip().upper().replace(" ", "_")
    if key in _VALID_POSITION_COUNT:
        return key  # type: ignore[return-value]
    return "UNKNOWN"


def verify_report_family_mapping(
    report_type_raw: Optional[str],
    position_count_raw: Optional[str] = None,
) -> Tuple[ReportTypeAxis, PositionCountAxis, Optional[str]]:
    """Faz 1'in duzeltilen hatasini kalici olarak engelleyen tek giris
    noktasi: report_type_raw VE position_count_raw AYRI ayrı cozulur,
    birbirine KARISTIRILMAZ.

    FAIL-CLOSED / REDDEDEN DAVRANISLAR:
      - report_type_raw alanina yanlislikla "Combined"/"Futures Only"
        gibi bir pozisyon-sayim terimi verilirse -> AmbiguousReportFamilyAxisError
        (Faz 1'in COMBINED->TFF, FUTURES_ONLY->DISAGG varsayimini
        TEKRARLAMAYA calisan bir cagriyi acikca engeller).
      - position_count_raw alanina "TFF"/"DISAGG" verilirse de ayni
        sekilde AmbiguousReportFamilyAxisError.
      - Her iki eksen de UNKNOWN cikarsa, uculu (UNKNOWN, UNKNOWN, not)
        doner -- cagiran taraf bunu "rapor ailesi belirlenemedi" olarak
        ele almali, asla varsayilan bir aileye DUSMEMELIDIR.

    Donus: (report_type, position_count_family, uyari_notu_veya_None)
    """
    if report_type_raw is not None:
        norm = report_type_raw.strip().upper().replace(" ", "_")
        if norm in _VALID_POSITION_COUNT:
            raise AmbiguousReportFamilyAxisError(
                f"report_type_raw={report_type_raw!r} aslinda bir pozisyon-sayim "
                f"terimi (Combined/Futures Only) -- bu, Faz 1'in duzeltilen "
                f"COMBINED->TFF/FUTURES_ONLY->DISAGG varsayim hatasidir. "
                f"report_type ve position_count_family AYRI alanlardir, "
                f"birbirinin yerine KULLANILAMAZ."
            )
    if position_count_raw is not None:
        norm2 = position_count_raw.strip().upper()
        if norm2 in _VALID_REPORT_TYPES:
            raise AmbiguousReportFamilyAxisError(
                f"position_count_raw={position_count_raw!r} aslinda bir rapor-"
                f"ailesi terimi (TFF/DISAGG) -- bu iki eksen birbirine "
                f"KARISTIRILAMAZ."
            )

    report_type = resolve_report_type(report_type_raw)
    position_count = resolve_position_count_family(position_count_raw)

    note = None
    if report_type == "UNKNOWN" and report_type_raw is not None:
        note = f"Taninmayan report_type: {report_type_raw!r} -- UNKNOWN olarak isaretlendi."
    if position_count == "UNKNOWN" and position_count_raw is not None and note is None:
        note = f"Taninmayan position_count_family: {position_count_raw!r} -- UNKNOWN olarak isaretlendi."

    return report_type, position_count, note


def resolve_contracts_report_family(report_type: ReportTypeAxis) -> ReportFamily:
    """contracts.py'nin ReportFamily enum'una SADECE report_type ekseni
    uzerinden, DOGRUDAN (yorumsuz) esleme yapar -- TFF->ReportFamily.TFF,
    DISAGG->ReportFamily.DISAGG, UNKNOWN->ReportFamily.UNKNOWN. Bu,
    contracts.normalize_report_family()'den FARKLI olarak, Combined/
    Futures-Only terimlerini HIC DEVREYE SOKMAZ -- cunku bu fonksiyon
    SADECE report_type eksenini (zaten dogrulanmis) tasir."""
    if report_type == "TFF":
        return ReportFamily.TFF
    if report_type == "DISAGG":
        return ReportFamily.DISAGG
    return ReportFamily.UNKNOWN


# ----------------------------------------------------------------------------
# KAPSAMA ORANI (coverage_ratio)
# ----------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class CoverageResult:
    coverage_ratio: float
    mapped_symbols: Tuple[str, ...]
    unmapped_symbols: Tuple[str, ...]
    is_blocking: bool


def check_coverage(
    symbol_map: SymbolMap,
    active_symbols: Tuple[str, ...],
    min_coverage_ratio: float = 0.0,
) -> CoverageResult:
    """active_symbols listesindeki kac sembolun symbol_map'te eslestigini
    hesaplar. min_coverage_ratio verilirse ve kapsama bunun altindaysa
    is_blocking=True doner (cagiran taraf bunu BLOCK severity olarak ele
    alabilir) -- ama bu fonksiyon KENDISI hicbir yerde kilitleme/engelleme
    YAPMAZ, sadece bilgiyi doner (karar Faz 3/4'un is mantigina aittir)."""
    if not isinstance(active_symbols, tuple):
        raise ContractValidationError("check_coverage: active_symbols bir tuple olmalidir.")
    if not (0.0 <= min_coverage_ratio <= 1.0):
        raise ContractValidationError("check_coverage: min_coverage_ratio [0,1] araliginda olmalidir.")

    mapped = tuple(s for s in active_symbols if s in symbol_map.mappings)
    unmapped = tuple(s for s in active_symbols if s not in symbol_map.mappings)
    ratio = (len(mapped) / len(active_symbols)) if active_symbols else 0.0

    return CoverageResult(
        coverage_ratio=ratio,
        mapped_symbols=mapped,
        unmapped_symbols=unmapped,
        is_blocking=ratio < min_coverage_ratio,
    )
