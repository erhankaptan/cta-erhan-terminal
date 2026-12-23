# cot_unwind/cot_unwind_ui_card.py
"""FAZ 6 -- CTA ERHAN'in kendi Streamlit arayuzu (app.py) icin TEK, SADE
COT Unwind (Pozisyon Cozulmesi) ozet karti.

Reis'in bu faz talimati (verbatim ozet):
  "CTA Terminal/Kokboru'de secili urunun altinda onlarca teknik rozet
  veya ham alan gormek istemiyorum. Tek satir hukum + tek cumlelik
  sonuc + acilir-kapanir rehber -- fail-closed bozulmadan."

KESIN SINIRLAR (bu dosya boyunca harfiyen uygulanir):
  - config/unwind_thresholds.json (GERCEK, KILITLI dosya) icindeki null
    alanlara TEK SATIR DOKUNULMAZ, CALIBRATED gecisi YAPILMAZ -- bu
    modul SADECE OKUR (cot_unwind_runner.run_all()'un kendi varsayilan
    thresholds_path'i = config/unwind_thresholds.json uzerinden, hicbir
    override YAPILMADAN).
  - unwind_thresholds_candidate_PROXY.json BU KARTTA HIC KULLANILMAZ --
    o dosya deneysel/onaysiz bir kalibrasyon TASLAGIdir, canli kullanici
    arayuzune hic yansitilmaz. Kart HER ZAMAN gercek, kilitli esik
    dosyasini okur (varsayilan parametre degistirilmeden).
  - contracts.py / cot_interpreter.py / cta_cot_cme_adapter.py /
    cta_data_quality.py / cme_oi_loader.py dosyalarina TEK SATIR
    dokunulmadi -- bu modul SADECE contracts.py'nin PUBLIC enum'larini
    (UnwindRegime, CalibrationStatus, FreshnessState, UnwindReasonCode)
    import eder, hicbirini DEGISTIRMEZ.
  - cot_unwind_export.json HICBIR ZAMAN yazilmaz, audit_writer zincirine
    kayit EKLENMEZ -- bu modul SADECE cot_unwind_runner.run_all()'u
    cagirir (salt-okunur hesaplama), finalize_and_export()'u ASLA
    CAGIRMAZ. Export/audit FAZ'i bu kartin kapsami DISINDA, bilerek
    kapali birakildi.
  - unwind_score None iken ASLA 0.0/N/A/"notr" YAZILMAZ -- None durumu
    SADECE duz Turkce cumleyle (sayi olmadan) anlatilir. Skor gercekten
    bir sayi URETTIGINDE (yani calibration_status gelecekte CALIBRATED/
    PROXY'ye gecerse VE score None olmaktan cikarsa) o sayi GOSTERILIR --
    bu, "hicbir sayi gosterme" degil, "sayi YOKKEN sayi UYDURMA" kuralidir.

Bu dosya `cot_unwind/` klasorunun KENDISINE konur ve Faz 5'teki AYNI
bare-name import deseniyle (sys.path'e _HERE + _HERE.parent eklenerek,
"cot_unwind.xxx" gibi paket-nitelikli DEGIL) kendi kardeslerini
(cot_unwind_runner, contracts) import eder -- cunku cot_unwind/ klasoru
bilerek bir Python paketi (__init__.py) DEGIL, Faz 1-5 boyunca hep bu
sekilde kullanildi, bu dosya o kurali BOZMAZ.
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Optional

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))
if str(_HERE.parent) not in sys.path:
    sys.path.insert(0, str(_HERE.parent))

import streamlit as st

import cot_unwind_runner as _runner  # noqa: E402  (sys.path ayarindan SONRA import -- bilerek)
from contracts import (  # noqa: E402
    CalibrationStatus,
    FreshnessState,
    UnwindReasonCode,
    UnwindRegime,
)

# TTL (saniye) -- Reis'in "kisa sureli onbellek" talebinin somut sayisal
# karsiligi. YENI bir esik/kavram ICAT EDILMEDI -- bu sadece Streamlit'in
# kendi st.cache_data mekanizmasinin bir parametresi. 300sn (5 dk) secildi
# cunku: (a) Faz 5'in kendi MERKEZ_CFTC_INTERVAL_SECONDS'i (604800sn =
# 7 gun) ile kiyaslandiginda COK kisa -- kullanici "az once guncellendi
# mi" diye sayfa yeniledikce disk/IO'yu GEREKSIZ YERE tekrar tekrar
# tetiklemez; (b) yine de kullanicinin "hemen simdi taze gormek
# istiyorum" ihtiyacina, asagidaki CACHE_CLEAR_NOTU'nda aciklanan
# st.cache_data.clear() ile ANINDA karsilik verir -- 5 dakika beklemek
# ZORUNLU degildir.
_CACHE_TTL_SECONDS = 300

CACHE_CLEAR_NOTU = (
    "Bu kart st.cache_data(ttl=300) ile 5 dakika onbelleklenir -- "
    "MERKEZ'in kendi dongusu (haftada bir) zaten bundan cok daha yavas, "
    "bu yuzden 5 dakikalik gecikme pratikte veri kaybina yol acmaz. "
    "Daha hizli bir yenileme gerekiyorsa (ornegin bu kart deploy edildikten "
    "hemen sonra test icin) 'cot_unwind_ui_card._cached_run_single_symbol."
    "clear()' cagrisi ya da Streamlit'in kendi 'C' klavye kisayolu "
    "(clear cache + rerun) kullanilabilir -- ayri bir buton/yeni bir "
    "mekanizma BU FAZDA eklenmedi, Streamlit'in zaten var olan ozelligi "
    "yeterli sayildi."
)

_GUIDE_TEXT = (
    "Bu pencere, seçili ürünün CFTC haftalık COT raporundaki büyük oyuncu "
    "(Managed Money / Leveraged Funds) pozisyonlarının son hafta nasıl "
    "değiştiğini tek bir hükme indirger.\n\n"
    "— **Çözülme var**: büyük oyuncular pozisyon azaltıyor (bazen bu, "
    "beklenenin çok üzerinde büyüklükte bir tasfiye/sıkışma şeklinde "
    "olabilir — sonuç cümlesi bunu ayırt eder).\n"
    "— **Pozisyon artırma var**: büyük oyuncular aynı yönde pozisyon "
    "büyütüyor.\n"
    "— **Net sinyal yok / Gürültü**: ya değişim bu kontrat için önemsiz "
    "sayılan büyüklükte, ya da yön belirsiz/karışık.\n"
    "— **Veri Yok**: bu üründe güvenilir bir hüküm vermek için yeterli "
    "veri şu an mevcut değil.\n\n"
    "Bu motor henüz kalibre edilmediği için (aşağıdaki dipnota bakın) "
    "hiçbir zaman bir sayısal güven skoru veya yüzde göstermez — sadece "
    "yön/durum bilgisi verir. Bayatlık uyarısı varsa, hükmün altta yatan "
    "veri yaşına göre temkinli okunması gerektiğini gösterir.\n\n"
    "**📆 Hafta İçi Ara Takip** (2026-12-23 eklendi): yukarıdaki hüküm "
    "sadece bir sonraki haftalık COT raporu yayınlanınca güncellenir. "
    "Bu bölüm, o rapor gelmeden önceki günlerde (Çarşamba-Perşembe-"
    "Cuma-Pazartesi-Salı) neler olduğuna dair erken ama TEYİTSİZ bir "
    "ipucu verir: günlük borsa açık pozisyonu (OI) ve hacim bir önceki "
    "işlem gününe göre artıyor mu azalıyor mu, ve son COT raporundan "
    "bu yana OI toplamda ne kadar değişti. Bu rakamlar KATEGORİ-KÖRDÜR "
    "— hangi tarafın (Managed Money, Asset Manager vb.) pozisyon "
    "değiştirdiğini söylemez, sadece piyasa genelini gösterir — bu "
    "yüzden yukarıdaki asıl hükümle birleştirilmez, ayrı durur. Vade "
    "yenileme (roll) günlerinde OI/hacim mekanik olarak sıçrayabileceği "
    "için, roll devam ederken bu bölüm sayı göstermez, sadece uyarır.\n\n"
    "⚠️ Bilinen sınır (2026-12-23 teyit edildi): 'Son COT raporundan bu "
    "yana OI' satırı, karşılaştırdığı iki tarih arasına bir vade "
    "yenileme (roll) günü girdiyse YAPAY bir sıçrama gösterebilir — "
    "çünkü borsa OI kaynağı her zaman 'o günkü ön kontrat'ı takip eder, "
    "ve roll sırasında ön kontrat tanımı değiştiği için gerçek pozisyon "
    "değişmese bile rakam büyük sıçrayabilir. is_rollover_in_progress "
    "yalnızca ANLIK (bugünün) durumunu bilir, roll'un geçmişte hangi "
    "günde olduğunu kaydetmez — bu yüzden bu satır, vade yenileme "
    "dönemlerinde (çeyreklik kontratlarda yılda ~4 kez) temkinli "
    "okunmalı; günlük (bir gün önceye göre) OI/Hacim satırları bu "
    "riskten çok daha az etkilenir."
)


@st.cache_data(ttl=_CACHE_TTL_SECONDS, show_spinner=False)
def _cached_run_single_symbol(symbol: str) -> dict:
    """Tek sembol icin cot_unwind_runner.run_all()'u CAGIRIR (salt-okunur,
    finalize_and_export() ASLA cagirilmaz -- export/audit yazilmaz).
    Donen deger, Streamlit'in cache'leyebilecegi DUZ bir dict (enum'lar
    .value ile string'e cevrilir) -- UnwindDetectionResult nesnesinin
    KENDISI don-DURULMEZ, sadece kartin ihtiyac duydugu alanlar."""
    try:
        results = _runner.run_all(symbols=[symbol])
    except Exception as exc:  # fail-closed: cagiran taraf "Veri Yok" gorur
        return {"error": f"{symbol}: run_all calisirken beklenmeyen hata -- {type(exc).__name__}: {exc}"}

    if not results:
        return {"error": f"{symbol}: run_all hicbir sonuc dondurmedi."}

    r = results[0]
    if r.error is not None or r.detection is None:
        return {"error": r.error or f"{symbol}: bilinmeyen bir nedenle sonuc uretilemedi."}

    d = r.detection
    return {
        "symbol": d.symbol,
        "regime": d.regime.value,
        "reason_codes": [rc.value for rc in d.reason_codes],
        "calibration_status": d.calibration_status.value,
        "freshness_state": d.freshness_state.value,
        "unwind_score": d.unwind_score,
        "evidence_only_note": d.evidence_only_note,
    }


def _judgment_and_sentence(data: dict) -> "tuple[str, str]":
    """Rejim + sebep kodlarindan TEK satir hukum + TEK cumlelik sonuc
    yorumu uretir. unwind_score None oldugu surece cumle hic bir SAYI
    icermez (fail-closed kurali burada UYGULANIR, sadece ANLATILMAZ)."""
    regime = data["regime"]
    reasons = set(data["reason_codes"])
    score: Optional[float] = data["unwind_score"]

    if UnwindReasonCode.HOLIDAY_SHIFT_UNCONFIRMED.value in reasons:
        note = data.get("evidence_only_note") or (
            "Takvim/tatil kayması nedeniyle bu haftaki rapor tarihi henüz teyit edilemedi."
        )
        return "Veri Yok", note

    if regime == UnwindRegime.UNDETERMINED.value:
        # DUZELTME (2026-12-22, Reis'in geri bildirimi): SIDE_AMBIGUOUS
        # durumunda veri ASLINDA mevcut, sadece yon belirsiz -- bu yuzden
        # "Veri Yok" hukmuyle "Veri var ama..." cumlesi CELISIYORDU. Veri
        # gercekten eksikse (EVIDENCE_INCOMPLETE/MISSING_SERIES) hukum hala
        # "Veri Yok"; yon belirsizse hukum "Net sinyal yok / Gurultu"ye
        # cekildi -- yeni bir kategori UYDURULMADI, zaten var olan 4
        # hukumden biri kullanildi.
        if UnwindReasonCode.SIDE_AMBIGUOUS.value in reasons:
            return (
                "Net sinyal yok / Gürültü",
                "Pozisyon değişiminin yönü net değil — büyük oyuncular arasında kararsız/karışık bir görünüm var.",
            )
        return (
            "Veri Yok",
            "Bu ürün için şu an güvenilir bir COT sinyali hesaplanamıyor — altta yatan veri eksik.",
        )

    if regime == UnwindRegime.LOW_LIQUIDITY_NOISE.value:
        return (
            "Net sinyal yok / Gürültü",
            "Son haftaki pozisyon değişimi, bu kontrat için anlamlı sayılan eşiğin altında — "
            "rastgele gürültüden ayırt edilemiyor.",
        )

    if regime == UnwindRegime.NEW_POSITIONING.value:
        sentence = "Büyük oyuncular (Managed Money) aynı yönde pozisyon büyütüyor görünüyor."
        if score is not None:
            sentence += f" (hesaplanan şiddet: {score:.2f})"
        return "Pozisyon artırma var", sentence

    if regime == UnwindRegime.HEALTHY_UNWIND.value:
        sentence = (
            "Büyük oyuncular pozisyon azaltıyor; bu hareket şiddetli/anormal bir tasfiye olarak işaretlenmedi."
        )
        if score is not None:
            sentence += f" (hesaplanan şiddet: {score:.2f})"
        return "Çözülme var", sentence

    if regime == UnwindRegime.SQUEEZE_LIQUIDATION.value:
        sentence = (
            "Pozisyon azalması beklenenin çok üzerinde büyüklükte — zorlanmış bir tasfiye (sıkışma) "
            "işareti taşıyor."
        )
        if score is not None:
            sentence += f" (hesaplanan şiddet: {score:.2f})"
        return "Çözülme var", sentence

    # Buraya hic ulasilmamasi gerekir (UnwindRegime'in 5 degeri yukarida
    # kapsandi) -- yine de fail-closed: taninmayan bir deger "Veri Yok"a
    # duser, SESSIZCE bir varsayima SIZMAZ.
    return "Veri Yok", f"Tanınmayan rejim değeri ({regime}) -- hüküm verilemiyor."


def _freshness_banner(data: dict) -> Optional[str]:
    fs = data["freshness_state"]
    if fs in (FreshnessState.STALE.value, FreshnessState.EXPIRED.value):
        return f"⚠️ Altta yatan veri bayat olabilir (tazelik durumu: {fs}) — aşağıdaki hükmü temkinli okuyun."
    if fs == FreshnessState.MISSING.value:
        return "⚠️ Veri yaşı hiç belirlenemedi (zaman damgası eksik) — aşağıdaki hüküm bu haliyle değerlendirilmeli."
    return None


def _freshness_footnote(data: dict) -> Optional[str]:
    if data["freshness_state"] == FreshnessState.UNKNOWN.value:
        return "ℹ️ Veri tazeliği şu an ölçülemiyor (tazelik eşikleri henüz tanımlanmadı)."
    return None


def _calibration_footnote(data: dict) -> str:
    cs = data["calibration_status"]
    if cs == CalibrationStatus.CALIBRATED.value:
        return "✅ Bu motor tam kalibre edilmiş eşiklerle çalışıyor."
    if cs == CalibrationStatus.PROXY.value:
        return "🟡 Bu motorun eşikleri yalnızca yaklaşık (PROXY) değerlerle çalışıyor — kesin kalibre edilmemiş."
    # Varsayilan/gercek durum (su an icin): UNCALIBRATED.
    return "🔒 Bu motor henüz kalibre edilmedi — sayısal bir güven skoru üretmiyor, sadece yön/durum bilgisi veriyor."


def _last_report_date_str(symbol: str) -> Optional[str]:
    """Son yayinlanmis COT raporunun kesit tarihi (as_of_date) --
    cot_unwind_runner'in KENDI merkez-export okuyucusunu (ayni varsayilan
    yol, YENI bir yol ACILMADI) kullanarak salt-okunur alir."""
    try:
        merkez = _runner._load_merkez_export(_runner.DEFAULT_MERKEZ_EXPORT_PATH)
    except Exception:
        return None
    entry = merkez.get(symbol) if isinstance(merkez, dict) else None
    obs = (entry or {}).get("weekly_observations") or []
    if not obs or not isinstance(obs[0], dict):
        return None
    return obs[0].get("as_of_date")


def _step_back_trading_day(getter, symbol: str, start_date_str: str, max_lookback_days: int = 6):
    """start_date_str'den GERIYE (haric), getter(symbol, date) None
    DONMEYEN ilk (tarih, deger) ciftini bulur -- hafta sonu/resmi tatil
    gunlerini DOGAL olarak atlar (sabit 'bir gun once' varsayimi
    YAPILMAZ, cunku piyasa kapali gunlerde veri olmaz). max_lookback_days
    asilirsa (None, None) doner -- cok eski bir veriyi 'dunku' diye
    GOSTERMEMEK icin sabit bir sinir, YENI bir esik UYDURULMADI."""
    from datetime import datetime, timedelta

    try:
        base = datetime.strptime(str(start_date_str)[:10], "%Y-%m-%d")
    except (ValueError, TypeError):
        return None, None
    for i in range(1, max_lookback_days + 1):
        d = (base - timedelta(days=i)).strftime("%Y-%m-%d")
        v = getter(symbol, d)
        if v is not None:
            return d, v
    return None, None


def _pct_change(old_v: Optional[float], new_v: Optional[float]) -> Optional[float]:
    if old_v is None or new_v is None or old_v == 0:
        return None
    return (new_v - old_v) / abs(old_v) * 100.0


@st.cache_data(ttl=_CACHE_TTL_SECONDS, show_spinner=False)
def _cached_interim_tracking(symbol: str) -> dict:
    """Hafta ici ara takip (2026-12-23, Reis onayli): gunluk OI/Hacim
    degisimi (bugun vs bir onceki islem gunu) + son COT raporundan bu
    yana OI degisimi. YENI bir veri koprusu ACILMADI -- hepsi zaten
    bagli olan sources/cme_oi_loader.py (KILITLI, SADECE OKUNUR) ve
    sources/historical_daily_loader.py (bu faz icin SADECE yeni bir
    get_volume_on_date() fonksiyonu eklendi, mevcutlar degismedi)
    uzerinden."""
    try:
        from sources import cme_oi_loader as _oi
        from sources import historical_daily_loader as _price
    except Exception as exc:
        return {"error": f"veri köprüsü yüklenemedi — {type(exc).__name__}: {exc}"}

    try:
        latest_oi = _oi.get_latest_oi(symbol)
    except Exception:
        latest_oi = None
    if not latest_oi or latest_oi.get("date") is None:
        return {"error": "günlük borsa OI verisi şu an mevcut değil."}

    today_str = latest_oi["date"]
    today_oi = latest_oi.get("oi")

    prev_date, prev_oi = _step_back_trading_day(_oi.get_oi_on_date, symbol, today_str)
    daily_oi_pct = _pct_change(prev_oi, today_oi)

    try:
        today_volume = _price.get_volume_on_date(symbol, today_str)
    except Exception:
        today_volume = None
    prev_volume = None
    if prev_date:
        try:
            prev_volume = _price.get_volume_on_date(symbol, prev_date)
        except Exception:
            prev_volume = None
    daily_volume_pct = _pct_change(prev_volume, today_volume)

    last_report_date = _last_report_date_str(symbol)
    weekly_oi_pct = None
    if last_report_date:
        try:
            report_oi = _oi.get_oi_on_date(symbol, last_report_date)
        except Exception:
            report_oi = None
        weekly_oi_pct = _pct_change(report_oi, today_oi)

    try:
        rollover = _oi.is_rollover_in_progress(symbol)
    except Exception:
        rollover = None

    return {
        "today_date": today_str,
        "prev_date": prev_date,
        "last_report_date": last_report_date,
        "weekly_oi_pct": weekly_oi_pct,
        "daily_oi_pct": daily_oi_pct,
        "daily_volume_pct": daily_volume_pct,
        "rollover": rollover,
    }


def _render_pct_line(label: str, pct: Optional[float], up_word: str, down_word: str) -> None:
    """Tek satir, tek rakam, renkli -- Reis'in talebi: 'artiyorsa yesil,
    azaliyorsa kirmizi, bir gun oncesine gore'. Veri yoksa duz 'Veri Yok',
    asla 0% UYDURULMAZ."""
    if pct is None:
        st.markdown(f"{label}: Veri Yok")
        return
    if pct >= 0:
        st.markdown(f"{label} :green[%{pct:.1f} {up_word}]")
    else:
        st.markdown(f"{label} :red[%{abs(pct):.1f} {down_word}]")


def _render_interim_tracking(symbol: str) -> None:
    """Ana kartin ALTINA, ayri ve acikca etiketli hafta-ici ara takip
    bolumu. KATEGORI-KOR (hangi tarafin pozisyon degistirdigini
    SOYLEMEZ) -- bu yuzden yukarinin TEK SATIR hukmuyle HICBIR ZAMAN
    ayni cumlede birlesmez, kendi basligi ve kendi teyitsizlik
    notuyla ayri durur."""
    data = _cached_interim_tracking(symbol)

    st.markdown(
        '<h4 style="color:#FFD700;">📆 Hafta İçi Ara Takip</h4>',
        unsafe_allow_html=True,
    )

    if "error" in data:
        st.caption(f"Veri Yok — {data['error']}")
        return

    if data.get("rollover") is True:
        st.caption(
            "⚠️ Roll (vade yenileme) devam ediyor — bu günün OI/hacim "
            "karşılaştırmaları güvenilmez olduğu için gösterilmiyor."
        )
    else:
        _render_pct_line("Son COT raporundan bu yana OI", data.get("weekly_oi_pct"), "arttı", "azaldı")
        _render_pct_line("OI bir gün önceye göre", data.get("daily_oi_pct"), "artıyor", "azalıyor")
        _render_pct_line("Hacim bir gün önceye göre", data.get("daily_volume_pct"), "artıyor", "azalıyor")

    st.caption(
        "ℹ️ Teyitsiz — hangi tarafın (Managed Money, Asset Manager vb.) "
        "pozisyon değiştirdiğini söylemez, sadece piyasa geneli günlük gözlem."
    )


def render_unwind_card(symbol: str) -> None:
    """CTA ERHAN app.py icinden cagrilacak TEK giris noktasi. `symbol`,
    `selected_product` ile AYNI formatta (orn. 'GC', 'ES') beklenir --
    cot_unwind_runner.run_all()'un kendi sembol kodlariyla BIREBIR AYNI."""
    st.markdown(
        f'<h3>🧭 COT DEĞİŞİM ÖZETİ: <span class="cta-code-white">{symbol}</span></h3>',
        unsafe_allow_html=True,
    )

    data = _cached_run_single_symbol(symbol)

    if "error" in data:
        st.warning(f"**Veri Yok** — {data['error']}")
        st.divider()
        _render_interim_tracking(symbol)
        with st.expander("ℹ️ Bu pencere nasıl okunur?", expanded=False):
            st.caption(_GUIDE_TEXT)
        return

    judgment, sentence = _judgment_and_sentence(data)
    banner = _freshness_banner(data)
    footnote = _freshness_footnote(data)
    calib_note = _calibration_footnote(data)

    if banner:
        st.warning(banner)

    # DUZELTME (2026-12-23, Reis onayli -- secenek B): "Net sinyal yok /
    # Gurultu" ve "Veri Yok" hukumlerinde (su an icin gercek bir yon
    # bilgisi tasimiyor, kalibrasyon da yok) tek-satir hukum GIZLENIR.
    # Gercek bir yon sinyali varsa (Pozisyon artirma var / Cozulme var --
    # ileride kalibre olunca siddet sayisi da bu satirda cikacak) hukum
    # YINE GOSTERILIR, cunku o zaman gercek bilgi tasir.
    if judgment == "Çözülme var" and data["regime"] == UnwindRegime.SQUEEZE_LIQUIDATION.value:
        st.error(f"**{judgment}**  \n{sentence}")
    elif judgment == "Çözülme var":
        st.info(f"**{judgment}**  \n{sentence}")
    elif judgment == "Pozisyon artırma var":
        st.info(f"**{judgment}**  \n{sentence}")
    # "Net sinyal yok / Gürültü" ve "Veri Yok" icin ARTIK satir basilmiyor.

    if footnote:
        st.caption(footnote)
    st.caption(calib_note)

    st.divider()
    _render_interim_tracking(symbol)

    with st.expander("ℹ️ Bu pencere nasıl okunur?", expanded=False):
        st.caption(_GUIDE_TEXT)
