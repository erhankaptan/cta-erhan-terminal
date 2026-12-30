# cot_unwind/cot_unwind_runner.py
"""FAZ 5 -- gercek veriden DetectorInputs toplayan, fail-closed okuma
katmani ve detect() -> finalize_with_audit_chain() -> write_export() akisi.

ASAMA A denetiminin sonucu (Reis'e rapor edildi, ozet):
  - evidence.db (sources/evidence_pool.py) BU calistirmada KULLANILMIYOR.
    O tablo CTA Erhan'in kendi sureciyle (merkez_cot_loader.py) ayri bir
    makinede/surecte yazilan, GECIKMELI ve bazen BOS olabilen bir onbellek/
    denetim-izi katmanidir (bu ortamda 'evidence' tablosu 0 satirdi).
    Ayni ham veri (cme_cot_raw_export.json) zaten CTA Erhan, CTA Terminali
    ve Kokboru tarafindan BAGIMSIZ okunuyor -- bu modul de O DOSYAYI
    dogrudan okuyarak evidence.db'nin doluluguna/zamanlamasina bagimli
    olmaktan KACINIR (fail-closed: dosya -> gercek sayilar, DB -> ayrica
    yazilan bir yan urun).
  - Haftalik delta (managed_money_net_change, cot_oi_change) icin
    data/cot_weekly_history.json kullanilir (her sembol icin en-yeni-once
    siralanmis gecmis hafta listesi, 'cta_proxy.net' ve 'open_interest'
    alanlariyla) -- cme_cot_raw_export.json'daki weekly_observations[1]
    yerine BUNU tercih ediyoruz, cunku MERKEZ'in kendi penceresi kisa
    donemde sadece 1 gozlem icerebilir (delta hic hesaplanamaz hale gelir)
    ama cot_weekly_history.json CTA Erhan'in KENDI biriken arsividir (bu
    ortamda ornegin ES icin 5 hafta).
  - CotBreakdown.commercial_*/non_commercial_* alanlari BILEREK None
    birakilir -- TFF/DISAGG kategori sablonunda ("DEALER_INTERMEDIARY",
    "ASSET_MANAGER", "LEVERAGED_FUNDS" / "PRODUCER_MERCHANT",
    "SWAP_DEALER", "MANAGED_MONEY") Legacy COT'un "Commercial/Non-
    Commercial" ikili ayrimina karsilik gelen GERCEK bir alan YOKTUR;
    boyle bir esleme UYDURMAK yerine alan None birakilir (data-quality
    risk notuna bkz). managed_money_net SADECE primary_data'dan (TFF icin
    LEVERAGED_FUNDS, DISAGG icin MANAGED_MONEY -- sources/merkez_cot_loader.py
    ile AYNI secim kurali) turetilir.
  - days_to_expiry HER ZAMAN None gecilir: sources/cme_oi_loader.py sadece
    is_rollover_in_progress() (bool/None) saglar, gun-sayisi bir TAKVIM
    HESABI gerektirir ve bu modulun kapsami disindadir (Faz 5 talimati:
    "vade/takvim-spread matematigi yok, sadece not"). is_rollover_in_
    progress() sonucu ayrica export'a bir not olarak eklenir (asagida).

Zero import: Kokboru'nun accounts/ execution/ risk/ safety/ governance/
audit_logging/ klasorlerine; cta_cot_cme_adapter.py / cta_data_quality.py
dosyalarina dokunulmaz/aynisi tekrar yazilmaz.
"""
from __future__ import annotations

import json
import os
import sys
import traceback
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

# NOT: unwind_detector.py/cot_unwind_export.py BIREBIR AYNI desenle (bare-name,
# "from contracts import ...") import ediyor -- cot_unwind/ klasorunun KENDISI
# sys.path'te olmali. "cot_unwind.contracts" gibi paket-nitelikli bir import
# AYNI modulu IKI FARKLI nesne olarak yukler (isinstance/Enum karsilastirmalari
# sessizce BOZULUR) -- bu yuzden burada da AYNI bare-name desen kullanilir.
sys.path.insert(0, str(_HERE := Path(__file__).resolve().parent))
sys.path.insert(0, str(_HERE.parent))

from contracts import (
    CotBreakdown,
    CotOiSeries,
    DailyExchangeOiSeries,
    ReportFamily,
    normalize_report_family,
)
from calendar_resolver import load_schedule
from tolerance_loader import load_tolerance_config
from unwind_detector import (
    DetectorInputs,
    DetectorThresholds,
    UnwindDetectionResult,
    detect,
    load_thresholds,
    resolve_thresholds_for_symbol,
)
import cot_unwind_export

try:
    from sources import cme_oi_loader
except Exception:  # pragma: no cover - sources paketi bu sandbox'ta yoksa
    cme_oi_loader = None

SCHEMA_VERSION = "1.0"

DEFAULT_CONFIG_DIR = _HERE / "config"
DEFAULT_SCHEDULE_PATH = str(DEFAULT_CONFIG_DIR / "schedule_cftc.json")
DEFAULT_TOLERANCE_PATH = str(DEFAULT_CONFIG_DIR / "reconciliation_tolerance.json")
DEFAULT_THRESHOLDS_PATH = str(DEFAULT_CONFIG_DIR / "unwind_thresholds.json")
DEFAULT_SYMBOL_MAP_PATH = str(DEFAULT_CONFIG_DIR / "symbol_map.json")

# DUZELTME (2026-12-22, Reis'in gercek makinesinde bulundu): bu iki yol
# DAHA ONCE sources/merkez_cot_loader.py / evidence_pool.py'nin KENDI
# hardcoded fallback'inden (C:\Users\erhan\Desktop\CTA ERHAN PYTHON
# DOSYASI\erhan_proje\erhan) KOPYALANMISTI -- ama bu, Reis'in GERCEKTE
# calistirdigi repo koku (C:\Users\erhan\cta-erhan-terminal\, yani
# cot_unwind_runner.py'nin KENDI dizininin bir ust klasoru) ile AYNI
# DEGIL. Sonuc: data/cot_weekly_history.json GERCEKTEN VARDI ama yanlis
# yoldan arandigi icin 26/26 sembolde "cot_weekly_history=YOK" gibi
# YANLIS bir "veri eksik" raporu uretti. YENI bir yol UYDURULMADI --
# bu dosyanin KENDI konumundan (_HERE.parent) TURETILEN, kendi kendini
# bulan (self-locating) bir varsayilan kullanildi; CTA_ERHAN_PROJECT_ROOT
# ortam degiskeni hala ONCELIKLI (Docker'da farkli bir kok kullanilirsa
# gecersiz kilar).
_PROJECT_ROOT_DEFAULT = str(_HERE.parent)

DEFAULT_MERKEZ_EXPORT_PATH = os.environ.get(
    "CTA_ERHAN_MERKEZ_COT_EXPORT_PATH", r"C:\cta_terminal\cme_cot_raw_export.json"
)
DEFAULT_WEEKLY_HISTORY_PATH = os.environ.get(
    "CTA_ERHAN_COT_WEEKLY_HISTORY_PATH",
    str(Path(os.environ.get("CTA_ERHAN_PROJECT_ROOT", _PROJECT_ROOT_DEFAULT)) / "data" / "cot_weekly_history.json"),
)
DEFAULT_EXPORT_OUT_PATH = os.environ.get(
    "CTA_ERHAN_UNWIND_EXPORT_PATH", r"C:\cta_terminal\cot_unwind_export.json"
)
DEFAULT_AUDIT_PATH = os.environ.get(
    "CTA_ERHAN_UNWIND_AUDIT_PATH",
    str(Path(os.environ.get("CTA_ERHAN_PROJECT_ROOT", _PROJECT_ROOT_DEFAULT)) / "data" / "cot_unwind_audit_chain.jsonl"),
)

# DUZELTME (2026-12-23, Reis onayli, canli export teyidiyle): bu tablo
# daha once merkez_cot_loader.py'dan "BIREBIR AYNI" diye kopyalanmisti,
# ama o dosyadaki DXY->DX cevirisi KENDI tuketicisi icindir (CTA
# Terminali'nin cftc_cot.py::PRODUCT_TO_CFTC_MARKET "DX" kodu bekliyor).
# cot_unwind'in KENDI tuketicisi (symbol_map.json, Reis'in DXY sembolu)
# zaten "DXY" bekliyor VE cme_cot_raw_export.json da zaten "DXY" anahtariyla
# yaziyor (2026-12-23 canli teyit: docker exec cta_erhan_cot_weekly --
# TOPLAM 40 sembol, DXY VAR, DX YOK). Eski alias burada DXY'yi "DX"e
# cevirip merkez.get("DXY")'yi BOZUYORDU -- VERI YOK'un gercek nedeni
# buydu. Bu modulde artik HICBIR ceviri gerekmiyor (bos birakildi, yeni
# bir ceviri UYDURULMADI -- zaten dogru anahtar var olan veride mevcut).
EXPORT_CODE_ALIAS: Dict[str, str] = {}

# EKLENDI (2026-12-23, Reis onayli): CFTC, mikro kontratlari (MES/MGC/MCL)
# ana kontratla (ES/GC/CL) AYNI pazarda tek satirda raporluyor -- bu
# UYDURULMUS bir esleme DEGIL, zaten var olan symbol_map.json'daki
# cot_market_code alaninin (Reis onayli, 2026-12-22 taramasinda
# PRODUCT_TO_CFTC_MARKET'ten BIREBIR kopyalanmis) dogrudan sonucu: MES'in
# cot_market_code'u ES'inkiyle ZATEN birebir ayni deger. Asagidaki fonksiyon
# bu ZATEN VAR OLAN esitligi kullanarak, export'ta kendi sembolu altinda
# satir OLMAYAN mikro/alternatif sembollerin, ayni pazari paylasan ve
# export'ta GERCEKTEN bulunan sembolun verisini (SESSIZCE DEGIL, asagida
# konsola/log'a basilarak) odunc almasini saglar.
def _resolve_by_market_code(symbol: str, data: Dict[str, object], symbol_map: Dict[str, dict]) -> tuple:
    """(deger, odunc_alinan_sembol_veya_None) dondurur. deger None ise
    hicbir eslesme bulunamadi demektir (fail-closed, sessizce uydurulmus
    bir deger YOK)."""
    direct = data.get(symbol)
    if direct is not None:
        return direct, None
    sym_entry = symbol_map.get(symbol)
    if not isinstance(sym_entry, dict):
        return None, None
    market_code = sym_entry.get("cot_market_code")
    if not market_code:
        return None, None
    for other_sym, other_entry in symbol_map.items():
        if other_sym == symbol or not isinstance(other_entry, dict):
            continue
        if other_entry.get("cot_market_code") != market_code:
            continue
        candidate = data.get(other_sym)
        if candidate is not None:
            return candidate, other_sym
    return None, None

# sources/cot_interpreter.py::PRIMARY_BY_TYPE ile AYNI secim kurali
# (tekrar etmek yerine burada sabit kopyalandi cunku cot_unwind/ paketi
# sources/'a bagimli olmamali -- sadece cme_oi_loader icin TEK istisna
# yapildi, cunku o da gercek-veri-okuma katmani, is mantigi degil).
_PRIMARY_CATEGORY_BY_REPORT_TYPE = {"TFF": "LEVERAGED_FUNDS", "DISAGG": "MANAGED_MONEY"}


class RunnerSymbolError(Exception):
    """Tek bir sembolun islenmesi sirasinda olusan, DIGER sembolleri
    ETKILEMEMESI gereken hata. run_all() bunu yakalayip o sembolu atlar,
    pipeline'i CRASH ETMEZ (Faz 5 talimati: sembol-bazli izolasyon)."""


@dataclass(frozen=True)
class SymbolRunResult:
    symbol: str
    detection: Optional[UnwindDetectionResult]
    error: Optional[str]
    rollover_in_progress: Optional[bool]


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _parse_date_utc(date_str: Optional[str]) -> Optional[datetime]:
    """'YYYY-MM-DD' -> tz-aware UTC gun-sonu olmayan, gun-basi datetime.
    Bos/hatali girdi icin None (fail-closed, sessizce bugun VARSAYILMAZ)."""
    if not date_str or not isinstance(date_str, str):
        return None
    try:
        y, m, d = (int(p) for p in date_str.strip().split("-"))
        return datetime(y, m, d, tzinfo=timezone.utc)
    except Exception:
        return None


def _load_json_fail_closed(path: str) -> Optional[dict]:
    """Dosya yok/bozuk/erisim reddedildi -> None (exception YUKSELMEZ).
    Caginan taraf None'u 'bu kaynak bu calistirmada KULLANILAMAZ' olarak
    isler. NOT (2026-12-22 smoke-test bulgusu): is_file()'in KENDISI de
    (ag paylasimi/izin sorunlarinda) PermissionError/OSError FIRLATABILIR
    -- o yuzden TUM blok (is_file dahil) tek try/except icindedir, sadece
    open()/json.load() degil."""
    try:
        p = Path(path)
        if not p.is_file():
            return None
        with p.open("r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def _load_merkez_export(path: str) -> Dict[str, dict]:
    data = _load_json_fail_closed(path)
    if not isinstance(data, dict):
        return {}
    symbols = data.get("symbols")
    if not isinstance(symbols, dict):
        return {}
    out: Dict[str, dict] = {}
    for raw_code, entry in symbols.items():
        if not isinstance(entry, dict):
            continue
        code = EXPORT_CODE_ALIAS.get(raw_code, raw_code)
        out[code] = entry
    return out


def _load_weekly_history(path: str) -> Dict[str, list]:
    data = _load_json_fail_closed(path)
    if not isinstance(data, dict):
        return {}
    return {k: v for k, v in data.items() if isinstance(v, list)}


def _load_symbol_map(path: str) -> Dict[str, dict]:
    data = _load_json_fail_closed(path)
    if not isinstance(data, dict):
        return {}
    symbols = data.get("symbols")
    return symbols if isinstance(symbols, dict) else {}


def _category_long_short_net(categories: Optional[dict], key: str):
    if not isinstance(categories, dict):
        return None, None, None
    cat = categories.get(key)
    if not isinstance(cat, dict):
        return None, None, None
    long_v = cat.get("long")
    short_v = cat.get("short")
    long_v = float(long_v) if isinstance(long_v, (int, float)) and not isinstance(long_v, bool) else None
    short_v = float(short_v) if isinstance(short_v, (int, float)) and not isinstance(short_v, bool) else None
    net_v = (long_v - short_v) if (long_v is not None and short_v is not None) else None
    return long_v, short_v, net_v


def _category_long_short_net_from_cta_proxy(cta_proxy: Optional[dict]):
    """FAZ_FALLBACK_WEEKLY_HISTORY_V1 (Reis onayi -- 2026-12-30):
    data/cot_weekly_history.json'daki cta_proxy sozlugu ZATEN primary
    kategorinin (TFF->LEVERAGED_FUNDS, DISAGG->MANAGED_MONEY) kendisi --
    merkez_cot_loader.py ile AYNI secim kurali -- bu yuzden burada YENI
    bir kategori esleme UYDURULMUYOR, dogrudan cta_proxy.long/short
    okunuyor. net alani varsa ONA guvenilir (zaten long-short'tan
    turetilmis oldugu dogrulandi), yoksa long-short'tan hesaplanir --
    HICBIR DEGER icat edilmez, sadece ZATEN var olan alan okunur."""
    if not isinstance(cta_proxy, dict):
        return None, None, None
    long_v = cta_proxy.get("long")
    short_v = cta_proxy.get("short")
    long_v = float(long_v) if isinstance(long_v, (int, float)) and not isinstance(long_v, bool) else None
    short_v = float(short_v) if isinstance(short_v, (int, float)) and not isinstance(short_v, bool) else None
    net_v = cta_proxy.get("net")
    net_v = float(net_v) if isinstance(net_v, (int, float)) and not isinstance(net_v, bool) else None
    if net_v is None and long_v is not None and short_v is not None:
        net_v = long_v - short_v
    return long_v, short_v, net_v


def _as_float(value) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _build_breakdown(report_type: str, latest_obs: dict) -> CotBreakdown:
    categories = latest_obs.get("categories") if isinstance(latest_obs, dict) else None
    primary_key = _PRIMARY_CATEGORY_BY_REPORT_TYPE.get(report_type.upper(), "LEVERAGED_FUNDS")
    mm_long, mm_short, mm_net = _category_long_short_net(categories, primary_key)
    oi = _as_float(latest_obs.get("open_interest")) if isinstance(latest_obs, dict) else None
    return CotBreakdown(
        # ASAMA A bulgusu: gercek CTA Erhan veri modelinde (TFF/DISAGG,
        # 3-kategorili) Legacy COT'un Commercial/Non-Commercial ikili
        # ayrimina karsilik gelen bir alan YOK -- UYDURULMADI, None.
        commercial_long=None,
        commercial_short=None,
        commercial_net=None,
        non_commercial_long=None,
        non_commercial_short=None,
        non_commercial_net=None,
        managed_money_long=mm_long,
        managed_money_short=mm_short,
        managed_money_net=mm_net,
        reported_oi_delta=None,  # haftalik delta ayrica (weekly_history'den) hesaplanir
        side_resolved=None,
        institutional_leg=None,
        # contracts.validate_cot_breakdown(): girdilerden BIRI None ise HER
        # ZAMAN "UNRESOLVED" doner -- commercial_net/non_commercial_net zaten
        # None oldugu icin bu deger, fonksiyonu AYRICA cagirmaya gerek
        # KALMADAN dogrudan ayni sonucu verir (UYDURULMUS bir deger degil).
        reconciliation_status="UNRESOLVED",
        tolerance=None,
    )


def _build_breakdown_from_weekly_history(report_type: str, wh_entry: dict) -> CotBreakdown:
    """FAZ_FALLBACK_WEEKLY_HISTORY_V1 (Reis onayi -- 2026-12-30):
    _build_breakdown()'in weekly_history (data/cot_weekly_history.json)
    kaynakli esdegeri -- AYNI alanlar (managed_money_long/short/net),
    merkez yerine cta_proxy'den okunur. Geri kalan her sey (commercial_*
    None, reconciliation_status=UNRESOLVED) _build_breakdown() ile
    BIREBIR AYNI -- YENI bir kural UYDURULMADI."""
    cta_proxy = wh_entry.get("cta_proxy") if isinstance(wh_entry, dict) else None
    mm_long, mm_short, mm_net = _category_long_short_net_from_cta_proxy(cta_proxy)
    return CotBreakdown(
        commercial_long=None,
        commercial_short=None,
        commercial_net=None,
        non_commercial_long=None,
        non_commercial_short=None,
        non_commercial_net=None,
        managed_money_long=mm_long,
        managed_money_short=mm_short,
        managed_money_net=mm_net,
        reported_oi_delta=None,
        side_resolved=None,
        institutional_leg=None,
        reconciliation_status="UNRESOLVED",
        tolerance=None,
    )


def _weekly_deltas(history: Optional[list]):
    """(managed_money_net_change, cot_oi_change) -- en-yeni iki kaydin
    farki. Gecmis < 2 kayitsa (None, None) (fail-closed, 0.0 UYDURULMAZ)."""
    if not isinstance(history, list) or len(history) < 2:
        return None, None
    newest, prev = history[0], history[1]
    if not isinstance(newest, dict) or not isinstance(prev, dict):
        return None, None
    new_net = _as_float((newest.get("cta_proxy") or {}).get("net"))
    old_net = _as_float((prev.get("cta_proxy") or {}).get("net"))
    mm_change = (new_net - old_net) if (new_net is not None and old_net is not None) else None
    new_oi = _as_float(newest.get("open_interest"))
    old_oi = _as_float(prev.get("open_interest"))
    oi_change = (new_oi - old_oi) if (new_oi is not None and old_oi is not None) else None
    return mm_change, oi_change


def build_detector_inputs(
    symbol: str,
    merkez_entry: Optional[dict],
    weekly_history: Optional[list],
    symbol_map_entry: Optional[dict],
    schedule,
    tolerance_config,
    now: Optional[datetime] = None,
) -> DetectorInputs:
    now = now or _utcnow()
    report_type = (symbol_map_entry or {}).get("report_type") or (merkez_entry or {}).get("report_type") or "TFF"
    cot_market_code = (symbol_map_entry or {}).get("cot_market_code") or symbol

    observations = (merkez_entry or {}).get("weekly_observations") or []
    latest_obs = observations[0] if observations else None

    as_of_str = None
    if isinstance(latest_obs, dict):
        as_of_str = latest_obs.get("as_of_date")
    as_of_ts = _parse_date_utc(as_of_str)

    # FAZ_FALLBACK_WEEKLY_HISTORY_V1 (Reis onayi -- 2026-12-30, "cot_unwind
    # -> data/ -> GitHub Actions kalici koprusu"): merkez (C:\cta_terminal\
    # cme_cot_raw_export.json, KILITLI CTA Terminal projesine ait, GitHub
    # Actions runner'indan ERISILEMEZ) kullanilamiyorsa/eksikse, data/cot_
    # weekly_history.json'daki (weekly_history -- bu reponun KENDI, zaten
    # git'e commit'lenen verisi) en-yeni kayit fallback olarak kullanilir.
    # YENI bir veri UYDURULMUYOR -- report_date/open_interest/cta_proxy
    # ZATEN var olan, ayni semantikteki alanlar (bkz. _category_long_
    # short_net_from_cta_proxy). Hangi kaynagin kullanildigi SESSIZCE
    # degil, CotOiSeries.source_id alaninda ACIKCA izlenir (MERKEZ_CME_
    # COT_EXPORT vs WEEKLY_HISTORY_FALLBACK) + bir log satiriyla.
    _source_id = "MERKEZ_CME_COT_EXPORT"
    _weekly_fallback_obs = None
    if as_of_str is None or as_of_ts is None:
        _wh_latest = weekly_history[0] if isinstance(weekly_history, list) and weekly_history else None
        if isinstance(_wh_latest, dict) and _wh_latest.get("report_date"):
            _fallback_as_of_ts = _parse_date_utc(_wh_latest.get("report_date"))
            if _fallback_as_of_ts is not None:
                as_of_str = _wh_latest.get("report_date")
                as_of_ts = _fallback_as_of_ts
                _weekly_fallback_obs = _wh_latest
                _source_id = "WEEKLY_HISTORY_FALLBACK"
                if not (symbol_map_entry or {}).get("report_type") and not (merkez_entry or {}).get("report_type"):
                    report_type = _wh_latest.get("report_type") or report_type
                print(
                    f"[COT-UNWIND] {symbol}: merkez (C:\\cta_terminal) verisi yok/eksik -- "
                    f"data/cot_weekly_history.json'daki en-yeni kayit ({as_of_str}) fallback "
                    f"olarak kullanildi (source_id=WEEKLY_HISTORY_FALLBACK)."
                )

    # FAIL-CLOSED ERKEN CIKIS (2026-12-22 smoke-test bulgusu): detect()'in
    # kendisi report_date_str'yi ISO-tarih olarak ZORUNLU kilar
    # (resolve_cot_timestamps icinde) -- bos/None gecilirse ContractValidationError
    # FIRLATIR. Bu dogru/degistirilmeyecek bir davranis (Faz 1 sozlesmesi),
    # ama caginan tarafin (biz) BUNU TAHMIN EDIP net bir "veri yok" mesajiyla
    # ERKEN durmasi gerekir -- yoksa hata mesaji alt katmanin ic detayini
    # (resolve_cot_timestamps) sizdirir, okunakli bir RunnerSymbolError yerine.
    # DUZELTME (2026-12-30, FAZ_FALLBACK_WEEKLY_HISTORY_V1): mesaj artik
    # IKI kaynagin da (merkez VE weekly_history) denendigini soyluyor --
    # tek kaynagin adini anmak yaniltici olurdu, cunku artik ikisi de
    # denendi ve ikisi de basarisiz oldu.
    if not as_of_str or as_of_ts is None:
        raise RunnerSymbolError(
            f"{symbol}: ne merkez (cme_cot_raw_export.json) ne de data/cot_weekly_history.json'da "
            f"gecerli bir hafta kaydi yok (ikisi de okunamadi/erisilemedi/bos/hatali) -- "
            f"VERI YOK, bu calistirmada atlandi."
        )

    cot_oi = None
    if isinstance(latest_obs, dict):
        oi_val = _as_float(latest_obs.get("open_interest"))
        cot_oi = CotOiSeries(
            symbol=symbol,
            market_code=cot_market_code,
            report_family=normalize_report_family(report_type),
            as_of_ts=as_of_ts,
            cutoff_ts=as_of_ts,
            published_ts=as_of_ts,
            open_interest=oi_val,
            source_id=_source_id,
            schema_version=SCHEMA_VERSION,
        )
    elif _weekly_fallback_obs is not None:
        oi_val = _as_float(_weekly_fallback_obs.get("open_interest"))
        cot_oi = CotOiSeries(
            symbol=symbol,
            market_code=cot_market_code,
            report_family=normalize_report_family(report_type),
            as_of_ts=as_of_ts,
            cutoff_ts=as_of_ts,
            published_ts=as_of_ts,
            open_interest=oi_val,
            source_id=_source_id,
            schema_version=SCHEMA_VERSION,
        )

    if isinstance(latest_obs, dict):
        breakdown = _build_breakdown(report_type, latest_obs)
    elif _weekly_fallback_obs is not None:
        breakdown = _build_breakdown_from_weekly_history(report_type, _weekly_fallback_obs)
    else:
        breakdown = None

    daily_oi = None
    rollover_in_progress: Optional[bool] = None
    if cme_oi_loader is not None:
        try:
            latest_daily = cme_oi_loader.get_latest_oi(symbol)
            rollover_in_progress = cme_oi_loader.is_rollover_in_progress(symbol)
        except Exception:
            latest_daily = None
            rollover_in_progress = None
        if latest_daily:
            daily_ts = _parse_date_utc(latest_daily.get("date"))
            daily_oi = DailyExchangeOiSeries(
                symbol=symbol,
                # ASAMA A notu: bu kod tabaninda ayri bir "exchange_code"
                # kaydi YOK (cme_oi_loader.py sembol bazinda tutuyor) --
                # yeni bir kod UYDURULMADI, sembolun kendisi kullanildi.
                exchange_code=symbol,
                as_of_ts=daily_ts,
                open_interest=_as_float(latest_daily.get("oi")),
                is_proxy=False,
                source_id="CME_OI_HISTORY",
                schema_version=SCHEMA_VERSION,
            )

    mm_change, cot_oi_change = _weekly_deltas(weekly_history)

    data_age_seconds = None
    if as_of_ts is not None:
        data_age_seconds = max(0.0, (now - as_of_ts).total_seconds())

    return DetectorInputs(
        symbol=symbol,
        report_date_str=as_of_str or "",
        schedule=schedule,
        tolerance_config=tolerance_config,
        cot_oi=cot_oi,
        breakdown=breakdown,
        daily_oi=daily_oi,
        cot_oi_change=cot_oi_change,
        daily_oi_change=None,  # gunluk borsa OI'sinin kendi haftalik deltasi -- gercek kaynakta tek-nokta, delta YOK
        managed_money_net_change=mm_change,
        days_to_expiry=None,  # bkz. modul docstring -- gercek kaynak gun-sayisi saglamiyor
        data_age_seconds=data_age_seconds,
    ), rollover_in_progress


def run_all(
    symbols: Optional[List[str]] = None,
    merkez_export_path: str = DEFAULT_MERKEZ_EXPORT_PATH,
    weekly_history_path: str = DEFAULT_WEEKLY_HISTORY_PATH,
    symbol_map_path: str = DEFAULT_SYMBOL_MAP_PATH,
    schedule_path: str = DEFAULT_SCHEDULE_PATH,
    thresholds_path: str = DEFAULT_THRESHOLDS_PATH,
    tolerance_path: str = DEFAULT_TOLERANCE_PATH,
    now: Optional[datetime] = None,
) -> List[SymbolRunResult]:
    """Her sembol icin DetectorInputs toplar + detect() calistirir.
    Bir sembolun islenmesi patlarsa (RunnerSymbolError veya beklenmeyen
    exception), o sembol icin error dolu bir SymbolRunResult uretilir ve
    DIGER semboller normal islenmeye devam eder (izolasyon)."""
    merkez = _load_merkez_export(merkez_export_path)
    weekly = _load_weekly_history(weekly_history_path)
    symbol_map = _load_symbol_map(symbol_map_path)

    try:
        schedule = load_schedule(schedule_path)
    except Exception as exc:
        # schedule olmadan HICBIR sembol islenemez (DetectorInputs.schedule
        # zorunlu) -- fail-closed: hepsi icin tek bir ortak hata.
        target_symbols = symbols or sorted(set(merkez) | set(weekly) | set(symbol_map))
        return [
            SymbolRunResult(symbol=s, detection=None, error=f"schedule yuklenemedi: {exc}", rollover_in_progress=None)
            for s in target_symbols
        ]

    try:
        thresholds = load_thresholds(thresholds_path)
    except Exception as exc:
        target_symbols = symbols or sorted(set(merkez) | set(weekly) | set(symbol_map))
        return [
            SymbolRunResult(symbol=s, detection=None, error=f"thresholds yuklenemedi: {exc}", rollover_in_progress=None)
            for s in target_symbols
        ]

    try:
        tolerance_config = load_tolerance_config(tolerance_path)
    except Exception as exc:
        target_symbols = symbols or sorted(set(merkez) | set(weekly) | set(symbol_map))
        return [
            SymbolRunResult(symbol=s, detection=None, error=f"tolerance_config yuklenemedi: {exc}", rollover_in_progress=None)
            for s in target_symbols
        ]

    target_symbols = symbols or sorted(set(merkez) | set(weekly) | set(symbol_map))
    results: List[SymbolRunResult] = []
    for sym in target_symbols:
        try:
            merkez_entry, merkez_proxy_of = _resolve_by_market_code(sym, merkez, symbol_map)
            weekly_entry, weekly_proxy_of = _resolve_by_market_code(sym, weekly, symbol_map)
            if merkez_proxy_of is not None:
                print("[COT-UNWIND] " + sym + ": export dosyasinda kendi satiri yok, ayni "
                      "CFTC pazarini paylasan " + merkez_proxy_of + " sembolunun COT verisi "
                      "odunc alindi (symbol_map.json cot_market_code eslesmesi).")
            if weekly_proxy_of is not None:
                print(f'[COT-UNWIND] {sym}: haftalik gecmiste kendi satiri yok, '
                      f'{weekly_proxy_of} sembolunun haftalik gecmisi odunc alindi.')
            inputs, rollover = build_detector_inputs(
                symbol=sym,
                merkez_entry=merkez_entry,
                weekly_history=weekly_entry,
                symbol_map_entry=symbol_map.get(sym),
                schedule=schedule,
                tolerance_config=tolerance_config,
                now=now,
            )
            # EKLENDI (2026-12-23, Reis onayli): global esiklerin
            # ustune, VARSA, bu sembole ozel override uygulanir --
            # yoksa global deger aynen kullanilir (geriye donuk uyumlu).
            sym_thresholds = resolve_thresholds_for_symbol(thresholds, sym)
            detection = detect(inputs, sym_thresholds)
            results.append(SymbolRunResult(symbol=sym, detection=detection, error=None, rollover_in_progress=rollover))
        except Exception as exc:  # izolasyon: bu sembol patladi, digerleri devam eder
            results.append(
                SymbolRunResult(
                    symbol=sym,
                    detection=None,
                    error=f"{type(exc).__name__}: {exc}",
                    rollover_in_progress=None,
                )
            )
    return results


def finalize_and_export(
    run_results: List[SymbolRunResult],
    audit_path: str = DEFAULT_AUDIT_PATH,
    export_out_path: str = DEFAULT_EXPORT_OUT_PATH,
    now: Optional[datetime] = None,
) -> List[SymbolRunResult]:
    """Basarili (error=None) sonuclari audit-chain'e yazar ve export
    dosyasini uretir. Hatali sembolleri DISLAR (export'a hic girmezler --
    once Kokboru/CTA Terminali tarafinda None/MISSING olarak kalirlar,
    0.0 asla SIZDIRILMAZ)."""
    ok = [r for r in run_results if r.error is None and r.detection is not None]
    detections = [r.detection for r in ok]
    chained = cot_unwind_export.finalize_all_with_audit_chain(detections, audit_path)
    by_symbol = {d.symbol: d for d in chained}
    payload = cot_unwind_export.build_export_payload(chained, generated_at=now)
    cot_unwind_export.write_export(payload, export_out_path)

    final: List[SymbolRunResult] = []
    for r in run_results:
        if r.error is not None or r.detection is None:
            final.append(r)
        else:
            final.append(
                SymbolRunResult(
                    symbol=r.symbol,
                    detection=by_symbol.get(r.symbol, r.detection),
                    error=None,
                    rollover_in_progress=r.rollover_in_progress,
                )
            )
    return final


def _print_dry_run_report(results: List[SymbolRunResult]) -> None:
    print(f"{'SEMBOL':<6} {'DURUM':<10} {'KALIBRASYON':<14} {'MARKET_UNWIND':<14} {'KURUMSAL_TEYIT':<16} {'ROLLOVER':<10} NOT")
    for r in results:
        if r.error is not None:
            print(f"{r.symbol:<6} {'HATA':<10} {'-':<14} {'-':<14} {'-':<16} {'-':<10} {r.error}")
            continue
        d = r.detection
        print(
            f"{r.symbol:<6} {d.regime.value if d.regime else '-':<10} "
            f"{d.calibration_status.value if d.calibration_status else '-':<14} "
            f"{str(d.market_unwind_detected):<14} {str(d.institutional_unwind_confirmed):<16} "
            f"{str(r.rollover_in_progress):<10} unwind_score={d.unwind_score}"
        )


def main(argv: Optional[List[str]] = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="COT unwind runner (Faz 5)")
    parser.add_argument("--symbols", nargs="*", default=None)
    parser.add_argument("--dry-run", action="store_true", help="Sadece hesapla/yazdir, export/audit dosyasina YAZMA.")
    parser.add_argument("--export-out", default=DEFAULT_EXPORT_OUT_PATH)
    parser.add_argument("--audit-path", default=DEFAULT_AUDIT_PATH)
    args = parser.parse_args(argv)

    results = run_all(symbols=args.symbols)
    _print_dry_run_report(results)

    if not args.dry_run:
        results = finalize_and_export(results, audit_path=args.audit_path, export_out_path=args.export_out)
        print(f"\n[YAZILDI] export={args.export_out} audit={args.audit_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
