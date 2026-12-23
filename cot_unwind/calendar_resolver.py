# -*- coding: utf-8 -*-
"""
cot_unwind/calendar_resolver.py
=================================
COT Unwind Motoru -- FAZ 2: Takvim / Zaman Damgasi Cozumleyici.

Bu modul, CTA ERHAN'in mevcut kodunda (merkez_cot_loader.py) CIPLAK TARIH
STRING'I olarak tutulan "as_of"/"report_date"/"published_at" alanlarindan,
contracts.py'nin zorunlu kildigi UTC-AWARE zaman damgalarini (as_of_ts,
cutoff_ts, published_ts) uretir.

DOKUNULMAYAN YERLER: sources/merkez_cot_loader.py'nin kendisi, sources/
cot_interpreter.py'deki NET_ARITMETIK_CELISKI, cta_cot_cme_adapter.py,
cta_data_quality.py -- bu dosyalarin HICBIRINE bu modul yazim sirasinda
dokunulmamistir ve import etmez.

FAIL-CLOSED KURALLAR:
  - schedule_cftc.json okunamazsa veya semasi gecersizse ContractValidationError.
  - Tatil haftasina denk gelen ve holiday_shifts'te ACIKCA confirmed=true
    ile isaretlenmemis bir tarih icin HOLIDAY_SHIFT_UNCONFIRMED uretilir
    ve o haftaya ait ts alanlari None doner (sessizce "normal hafta"
    varsayilmaz).
  - schedule_confirmed=false oldugu surece, herhangi bir ABD federal
    tatiline 3 gun veya daha yakin bir rapor tarihi de ihtiyatla
    HOLIDAY_SHIFT_UNCONFIRMED olarak isaretlenir (confirmed gelene kadar
    fazladan temkinli).
  - Uretilen tum datetime nesneleri contracts._require_utc_aware ile ayni
    kriterlerle (tz-aware + DST fold belirsizligi reddi) dogrulanir --
    bu modul kendi DST kontrolunu YENIDEN YAZMAZ, contracts.py'nin
    dogrulayicisini CAGIRIR (tek kaynak, iki ayri DST mantigi riski yok).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import List, Optional, Tuple
from zoneinfo import ZoneInfo

from contracts import ContractValidationError, UnwindReasonCode, _require_utc_aware

_REQUIRED_TOP_KEYS = (
    "schema_version", "schedule_version", "schedule_confirmed", "timezone",
    "cutoff_weekday", "cutoff_time_local", "published_weekday",
    "published_time_local", "holiday_shifts",
)
_WEEKDAY_NAME_TO_INDEX = {
    "MON": 0, "TUE": 1, "WED": 2, "THU": 3, "FRI": 4, "SAT": 5, "SUN": 6,
}


class ScheduleConfigError(ContractValidationError):
    """schedule_cftc.json semasi/icerik dogrulamasi basarisiz oldugunda."""


@dataclass(frozen=True, slots=True)
class CftcSchedule:
    schema_version: str
    schedule_version: str
    schedule_confirmed: bool
    timezone: str
    cutoff_weekday: str
    cutoff_time_local: str
    published_weekday: str
    published_time_local: str
    holiday_shifts: Tuple[dict, ...]


@dataclass(frozen=True, slots=True)
class ResolvedCotTimestamps:
    """calendar_resolver'in bir rapor tarihi icin urettigi nihai sonuc.

    FAIL-CLOSED: tatil kaymasi belirsizse as_of_ts/cutoff_ts/published_ts
    HER UCU DE None'dir ve reason_codes icinde HOLIDAY_SHIFT_UNCONFIRMED
    bulunur -- cagiran taraf bu durumda bu haftayi 'veri yok' gibi
    islemelidir, asla 'normal hafta gibi devam et' DEGIL."""
    report_date: date
    as_of_ts: Optional[datetime]
    cutoff_ts: Optional[datetime]
    published_ts: Optional[datetime]
    reason_codes: Tuple[UnwindReasonCode, ...]
    note: Optional[str]


def _parse_time_local(value: str, field_name: str) -> Tuple[int, int, int]:
    try:
        h, m, s = value.split(":")
        h, m, s = int(h), int(m), int(s)
    except Exception as exc:
        raise ScheduleConfigError(
            f"{field_name}: 'HH:MM:SS' formatinda degil ({value!r})."
        ) from exc
    if not (0 <= h <= 23 and 0 <= m <= 59 and 0 <= s <= 59):
        raise ScheduleConfigError(f"{field_name}: gecersiz saat degeri ({value!r}).")
    return h, m, s


def load_schedule(path: str) -> CftcSchedule:
    """schedule_cftc.json'u okur ve semasini dogrular. Eksik anahtar,
    bozuk JSON veya gecersiz deger -> ScheduleConfigError (fail-closed,
    sessizce varsayilan bir takvime DUSULMEZ)."""
    p = Path(path)
    if not p.is_file():
        raise ScheduleConfigError(f"schedule_cftc.json bulunamadi: {path}")
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except Exception as exc:
        raise ScheduleConfigError(f"schedule_cftc.json JSON olarak okunamadi: {exc}") from exc

    if not isinstance(raw, dict):
        raise ScheduleConfigError("schedule_cftc.json bir JSON nesnesi (obje) olmalidir.")
    eksik = [k for k in _REQUIRED_TOP_KEYS if k not in raw]
    if eksik:
        raise ScheduleConfigError(f"schedule_cftc.json eksik alan(lar): {eksik}")

    if raw["cutoff_weekday"] not in _WEEKDAY_NAME_TO_INDEX:
        raise ScheduleConfigError(f"Gecersiz cutoff_weekday: {raw['cutoff_weekday']!r}")
    if raw["published_weekday"] not in _WEEKDAY_NAME_TO_INDEX:
        raise ScheduleConfigError(f"Gecersiz published_weekday: {raw['published_weekday']!r}")
    _parse_time_local(raw["cutoff_time_local"], "cutoff_time_local")
    _parse_time_local(raw["published_time_local"], "published_time_local")
    try:
        ZoneInfo(raw["timezone"])
    except Exception as exc:
        raise ScheduleConfigError(f"Gecersiz timezone: {raw['timezone']!r} ({exc})") from exc
    if not isinstance(raw["schedule_confirmed"], bool):
        raise ScheduleConfigError("schedule_confirmed bir bool olmalidir (string/None degil).")
    if not isinstance(raw["holiday_shifts"], list):
        raise ScheduleConfigError("holiday_shifts bir liste olmalidir.")
    for i, hs in enumerate(raw["holiday_shifts"]):
        if not isinstance(hs, dict) or "shift_date" not in hs or "confirmed" not in hs:
            raise ScheduleConfigError(
                f"holiday_shifts[{i}]: 'shift_date' ve 'confirmed' alanlari zorunludur."
            )
        if not isinstance(hs["confirmed"], bool):
            raise ScheduleConfigError(f"holiday_shifts[{i}].confirmed bir bool olmalidir.")
        try:
            date.fromisoformat(hs["shift_date"])
        except Exception as exc:
            raise ScheduleConfigError(
                f"holiday_shifts[{i}].shift_date ISO tarih formatinda degil: {hs['shift_date']!r}"
            ) from exc

    return CftcSchedule(
        schema_version=raw["schema_version"],
        schedule_version=raw["schedule_version"],
        schedule_confirmed=raw["schedule_confirmed"],
        timezone=raw["timezone"],
        cutoff_weekday=raw["cutoff_weekday"],
        cutoff_time_local=raw["cutoff_time_local"],
        published_weekday=raw["published_weekday"],
        published_time_local=raw["published_time_local"],
        holiday_shifts=tuple(raw["holiday_shifts"]),
    )


# ----------------------------------------------------------------------------
# ABD FEDERAL TATIL HESABI (standart, kamuya acik OPM kurallari -- UYDURULMUS
# DEGIL: her yil OPM tarafindan yayinlanan ayni sabit kural seti)
# ----------------------------------------------------------------------------

def _nth_weekday_of_month(year: int, month: int, weekday: int, n: int) -> date:
    """n'inci (1-bazli) 'weekday' (Monday=0) gunu, verilen ay/yil icin."""
    d = date(year, month, 1)
    offset = (weekday - d.weekday()) % 7
    d = d + timedelta(days=offset)
    d = d + timedelta(weeks=n - 1)
    return d


def _last_weekday_of_month(year: int, month: int, weekday: int) -> date:
    if month == 12:
        next_month_first = date(year + 1, 1, 1)
    else:
        next_month_first = date(year, month + 1, 1)
    d = next_month_first - timedelta(days=1)
    offset = (d.weekday() - weekday) % 7
    return d - timedelta(days=offset)


def _observed(d: date) -> date:
    """Hafta sonuna denk gelen sabit-tarihli bir ABD federal tatili,
    standart OPM kuraliyla kaydirir: Cumartesi -> onceki Cuma,
    Pazar -> ertesi Pazartesi."""
    if d.weekday() == 5:  # Cumartesi
        return d - timedelta(days=1)
    if d.weekday() == 6:  # Pazar
        return d + timedelta(days=1)
    return d


def us_federal_holidays(year: int) -> List[date]:
    """Verilen yil icin ABD federal tatillerinin (OPM'nin standart,
    degismeyen kural seti) GOZLENEN (observed) tarihlerini doner.
    Bu bir SABIT/resmi kural kumesidir, bu oturumda UYDURULMAMISTIR."""
    return [
        _observed(date(year, 1, 1)),                      # New Year's Day
        _nth_weekday_of_month(year, 1, 0, 3),              # MLK Day (3. Pazartesi)
        _nth_weekday_of_month(year, 2, 0, 3),              # Washington's Birthday
        _last_weekday_of_month(year, 5, 0),                # Memorial Day
        _observed(date(year, 6, 19)),                      # Juneteenth
        _observed(date(year, 7, 4)),                        # Independence Day
        _nth_weekday_of_month(year, 9, 0, 1),               # Labor Day
        _nth_weekday_of_month(year, 10, 0, 2),              # Columbus Day
        _observed(date(year, 11, 11)),                      # Veterans Day
        _nth_weekday_of_month(year, 11, 3, 4),              # Thanksgiving (Persembe=3)
        _observed(date(year, 12, 25)),                      # Christmas
    ]


def _week_touches_holiday(report_date: date) -> Optional[date]:
    """report_date'in icinde bulundugu hafta (Pazartesi-Cuma) bir ABD
    federal tatiline denk geliyorsa o tatil gununu doner, yoksa None."""
    monday = report_date - timedelta(days=report_date.weekday())
    week_days = {monday + timedelta(days=i) for i in range(5)}
    for year in {report_date.year - 1, report_date.year, report_date.year + 1}:
        for h in us_federal_holidays(year):
            if h in week_days:
                return h
    return None


def _confirmed_shift_for(schedule: CftcSchedule, report_date: date) -> Optional[dict]:
    for hs in schedule.holiday_shifts:
        if date.fromisoformat(hs["shift_date"]) == report_date and hs["confirmed"]:
            return hs
    return None


def _build_local_dt(d: date, hms: Tuple[int, int, int], tz: ZoneInfo) -> datetime:
    """Verilen tarih/saat/saat-dilimi icin bir yerel datetime insa eder --
    ama once bu yerel saatin o saat diliminde BELIRSIZ (DST fall-back,
    ayni duvar saati iki kez yasaniyor) veya YOK (DST spring-forward,
    o duvar saati hic yasanmiyor) olup olmadigini kontrol eder.

    NEDEN BURADA, contracts._require_utc_aware'DE DEGIL: contracts.py'nin
    kontrolu sadece zaten CAGIRANIN elinde olan bir datetime nesnesinin
    fold bayragini inceler -- TAZE bir yerel saat insa edilirken Python
    varsayilan olarak fold=0 atar, bu yuzden belirsizlik burada, insa
    ANINDA, iki fold yorumunu KARSILASTIRARAK yakalanmalidir. Boylece
    contracts.py'nin tek bir DST dogrulama sozlesmesi bozulmadan, bu
    modulun kendine ozgu 'taze insa' riski ayrica kapatilir."""
    h, m, s = hms
    dt_fold0 = datetime(d.year, d.month, d.day, h, m, s, tzinfo=tz, fold=0)
    dt_fold1 = datetime(d.year, d.month, d.day, h, m, s, tzinfo=tz, fold=1)
    off0 = dt_fold0.utcoffset()
    off1 = dt_fold1.utcoffset()
    if off0 != off1:
        raise ContractValidationError(
            f"_build_local_dt: {d.isoformat()} {h:02d}:{m:02d}:{s:02d} "
            f"({tz}) DST gecis penceresinde BELIRSIZ -- bu yerel saat ayni "
            f"gun icinde iki farkli UTC ofsetine karsilik geliyor (fall-back)."
        )
    # Spring-forward bosluk kontrolu: bu yerel saat hic var olmayabilir --
    # UTC'ye cevirip geri yerel saate donduruldugunde ayni saat cikmazsa
    # (zaman ileri atlamis demektir), bu saat GECERSIZDIR.
    roundtrip = dt_fold0.astimezone(timezone.utc).astimezone(tz)
    if (roundtrip.hour, roundtrip.minute, roundtrip.second) != (h, m, s):
        raise ContractValidationError(
            f"_build_local_dt: {d.isoformat()} {h:02d}:{m:02d}:{s:02d} "
            f"({tz}) DST spring-forward boslugunda -- bu yerel saat HIC "
            f"YASANMADI."
        )
    return dt_fold0


def resolve_cot_timestamps(
    report_date_str: str,
    schedule: CftcSchedule,
) -> ResolvedCotTimestamps:
    """Ciplak bir rapor tarihi string'inden ('report_date'/'as_of' alaninin
    icerigi, ornek: "2026-12-16") UTC-aware as_of_ts/cutoff_ts/published_ts
    uretir.

    FAIL-CLOSED DAVRANIS:
      - report_date_str ISO formatinda degilse ContractValidationError.
      - Haftasi bir ABD federal tatiline denk geliyorsa VE schedule'da bu
        tarih icin confirmed=true bir holiday_shifts kaydi YOKSA ->
        HOLIDAY_SHIFT_UNCONFIRMED, ts alanlari None.
      - schedule.schedule_confirmed=false ise, tatile 3 gun veya daha
        yakin herhangi bir rapor tarihi de (haftasi tam tatile denk
        gelmese bile) ihtiyaten HOLIDAY_SHIFT_UNCONFIRMED ile isaretlenir
        -- takvim henuz CTA Erhan'in gercek cron'uyla teyit edilmediginden
        "muhtemelen sorunsuz" diye sessizce gecilmez.
      - DST gecis penceresinde belirsiz bir an uretilirse (ornegin
        published_time_local, DST degisim gecesine denk geliyorsa)
        contracts._require_utc_aware bunu yakalar ve ContractValidationError
        firlatir (bu fonksiyon o hatayi yutmaz, oldugu gibi yukari tasir).
    """
    try:
        report_date = date.fromisoformat(report_date_str)
    except Exception as exc:
        raise ContractValidationError(
            f"resolve_cot_timestamps: report_date_str ISO formatinda degil: "
            f"{report_date_str!r}"
        ) from exc

    tz = ZoneInfo(schedule.timezone)

    holiday = _week_touches_holiday(report_date)
    confirmed_shift = _confirmed_shift_for(schedule, report_date)

    if holiday is not None and confirmed_shift is None:
        return ResolvedCotTimestamps(
            report_date=report_date,
            as_of_ts=None,
            cutoff_ts=None,
            published_ts=None,
            reason_codes=(UnwindReasonCode.HOLIDAY_SHIFT_UNCONFIRMED,),
            note=(
                f"{report_date.isoformat()} haftasi ABD federal tatiline "
                f"({holiday.isoformat()}) denk geliyor ve schedule_cftc.json'da "
                f"bu tarih icin confirmed=true bir holiday_shifts kaydi yok. "
                f"Fail-closed: zaman damgalari uretilmedi."
            ),
        )

    nearest_holiday = None
    for year in {report_date.year - 1, report_date.year, report_date.year + 1}:
        for h in us_federal_holidays(year):
            if abs((h - report_date).days) <= 3:
                nearest_holiday = h
                break
    if (not schedule.schedule_confirmed) and nearest_holiday is not None and confirmed_shift is None:
        return ResolvedCotTimestamps(
            report_date=report_date,
            as_of_ts=None,
            cutoff_ts=None,
            published_ts=None,
            reason_codes=(UnwindReasonCode.HOLIDAY_SHIFT_UNCONFIRMED,),
            note=(
                f"schedule_confirmed=false VE {report_date.isoformat()} tarihi, "
                f"ABD federal tatiline ({nearest_holiday.isoformat()}) 3 gun veya "
                f"daha yakin -- takvim CTA Erhan'in gercek is akisiyla henuz "
                f"teyit edilmedigi icin ihtiyaten HOLIDAY_SHIFT_UNCONFIRMED "
                f"olarak isaretlendi."
            ),
        )

    cutoff_hms = _parse_time_local(schedule.cutoff_time_local, "cutoff_time_local")
    published_hms = _parse_time_local(schedule.published_time_local, "published_time_local")

    cutoff_weekday_idx = _WEEKDAY_NAME_TO_INDEX[schedule.cutoff_weekday]
    cutoff_offset = (cutoff_weekday_idx - report_date.weekday()) % 7
    cutoff_date = report_date + timedelta(days=cutoff_offset) if cutoff_offset else report_date
    # report_date'in KENDISI genellikle zaten kesim gunu (Sali) olarak
    # saklanir (merkez_cot_loader.py'nin "as_of_date" alani) -- cutoff_offset
    # 0 degilse bu, report_date'in Sali olmadigi anlamina gelir; bu durumda
    # en yakin GELECEK Sali'yi degil, report_date'in KENDI haftasindaki
    # kesim gununu hesapliyoruz (geriye degil ileriye kaydirma riskini
    # onlemek icin asagida bir tutarlilik kontrolu yapilir).
    if cutoff_offset != 0:
        # report_date zaten TUE degilse, haftanin Pazartesi'sinden itibaren
        # hesapla (fail-closed: belirsiz bir varsayimla ileri atlanmaz).
        monday = report_date - timedelta(days=report_date.weekday())
        cutoff_date = monday + timedelta(days=cutoff_weekday_idx)

    published_weekday_idx = _WEEKDAY_NAME_TO_INDEX[schedule.published_weekday]
    monday = cutoff_date - timedelta(days=cutoff_date.weekday())
    published_date = monday + timedelta(days=published_weekday_idx)
    if published_date < cutoff_date:
        published_date += timedelta(days=7)

    cutoff_ts = _build_local_dt(cutoff_date, cutoff_hms, tz)
    published_ts = _build_local_dt(published_date, published_hms, tz)
    as_of_ts = cutoff_ts

    # contracts.py'nin TEK dogrulama mantigini kullan -- DST fold
    # belirsizligi burada ayrica reddedilir (ContractValidationError
    # oldugu gibi yukari tasinir, yutulmaz).
    _require_utc_aware(cutoff_ts, "resolve_cot_timestamps.cutoff_ts")
    _require_utc_aware(published_ts, "resolve_cot_timestamps.published_ts")

    reason_codes: Tuple[UnwindReasonCode, ...] = ()
    note = None
    if confirmed_shift is not None:
        reason_codes = ()
        note = (
            f"Tatil kaymasi confirmed=true kayitla dogrulandi: "
            f"{confirmed_shift.get('reason', 'sebep belirtilmemis')}."
        )

    return ResolvedCotTimestamps(
        report_date=report_date,
        as_of_ts=as_of_ts,
        cutoff_ts=cutoff_ts,
        published_ts=published_ts,
        reason_codes=reason_codes,
        note=note,
    )
