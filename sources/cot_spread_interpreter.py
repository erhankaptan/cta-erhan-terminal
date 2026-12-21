# sources/cot_spread_interpreter.py
"""COT SPREAD / NET-OI YORUMLAMA MOTORU.

DUZELTME (2026-12-07, Reis talebi): CTA Erhan'in "COT RAPORU" panelinde
sadece yon/momentum/konsensus vardi (bkz. cot_interpreter.py) -- spread
(kararsiz para) ve Net Pozisyon vs Open Interest iliskisi HIC
YORUMLANMIYORDU. Reis'in paylastigi iki COT-teori dokumanina gore:

  - Spread = ayni tacirin ayni anda tuttugu offsetting long+short --
    yonsel degil, "potansiyel enerji" / kararsiz para olcusu.
  - Spread alt-metrikleri oncelik sirasi: Degisim (Change) > Trader
    Sayisi (Number of Traders) > Open Interest Yuzdesi (Pct of OI).
  - Leveraged Funds (TFF) / Managed Money (DIS) = "En Kritik Sinif" --
    Reis'in acik talimati: KARAR MOTORU'ndaki COT-kaynakli katkinin EN
    BUYUK agirligi bu sinifin spread sonucundan gelsin.
  - Net Pozisyon vs Open Interest 4+1 senaryo matrisi:
      Net ARTAR + OI ARTAR  -> TAZE GIRIS (yeni yonlu para)
      Net ARTAR + OI AZALIR -> KISA KAPATMA (short covering)
      Net AZALIR + OI ARTAR -> TAZE KISA BASKISI
      Net AZALIR + OI AZALIR -> KALDIRAC AZALTMA (de-leveraging)
      Net SABIT + OI HIZLA ARTAR -> IKI YONLU SIKISMA (en kolay
        kacirilan senaryo -- kirilim oncesi, henuz yonsuz)

Fail-closed: herhangi bir girdi (spread, trader sayisi, OI, onceki
hafta) eksikse ilgili alan None/"VERI_YOK" kalir, ASLA 0 ile doldurulup
sanki veri varmis gibi gosterilmez.

GENISLETME (2026-12-08, Reis'in paylastigi UCUNCU COT-Spread metni
sonrasi, "eksikleri eksiksiz uygula" talebi): asagidaki 8 yeni fonksiyon
METNIN KENDI ONERDIGI mantigi birebir kodluyor -- hicbir yerde metinde
olmayan bir esik/format UYDURULMADI. Metnin somut bir sayi vermedigi
yerlerde (ornegin "spread cok yuksekse" ifadesindeki "cok yuksek"in net
bir rakami yok) sabit bir esik ICAT EDILMEDI, bunun yerine YON/TREND
bazli (artiyor/azaliyor, bir onceki haftaya gore) karsilastirmali bir
mantik kullanildi -- bu, projenin kendi var olan kaliplariyla (ornegin
cot_extremity.py'nin yuzdelik-dilim yontemi, _oi_normalized ile [-1,1]
kirpma) tutarli, yeni bir kural ailesi degil.

8. madde (GEX + Spread "Magnet Effect" cakismasi) HARIC: bu CTA Erhan'a
hic GEX verisi akmadigi icin (ayri bir terminal, CBOE/GEX), fonksiyon
HAZIR ama veri gelene kadar daima VERI_YOK doner -- bu BIR KOD EKSIGI
DEGIL, bir VERI KAYNAGI KABLOLAMA kararidir, Reis'e ayrica bildirildi.
"""
from __future__ import annotations
from typing import Any, Dict, Optional

from sources.cot_interpreter import PRIMARY_BY_TYPE, _net

# Vade sonu (roll-over) aylari -- CME/CFTC kontrat dongulerinin standart
# teslim/roll aylari (Mart/Haziran/Eylul/Aralik, "H/M/U/Z" kodlari) --
# bu metnin kendi belirttigi 4 ay, baska bir ay UYDURULMADI.
ROLLOVER_MONTHS = {3, 6, 9, 12}


def _num(v) -> Optional[float]:
    if v is None:
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _trend_label(delta: Optional[float]) -> str:
    if delta is None:
        return "VERI_YOK"
    if delta > 0:
        return "ARTIYOR"
    if delta < 0:
        return "AZALIYOR"
    return "SABIT"


def _oi_normalized(value: Optional[float], oi: Optional[float]) -> Optional[float]:
    # DUZELTME: cta_cot_measurement.py'deki compute_oi_normalized_change ile
    # AYNI kurali (OI'ya gore normalize, [-1,1] kirp) burada da uyguluyoruz --
    # yeni bir esik/format UYDURMUYORUZ, projenin kendi yerlesik normalize
    # kuralini tekrar kullaniyoruz.
    if value is None or oi is None or oi <= 0:
        return None
    try:
        return max(-1.0, min(1.0, value / oi))
    except ZeroDivisionError:
        return None


def _net_oi_scenario(
    net_now: Optional[int], net_prev: Optional[int],
    oi_now: Optional[float], oi_prev: Optional[float],
) -> str:
    if net_now is None or net_prev is None or oi_now is None or oi_prev is None:
        return "VERI_YOK"
    net_delta = net_now - net_prev
    oi_delta = oi_now - oi_prev
    # 5. ozel durum: Net hemen hemen sabit ama OI hizla artiyor --
    # Reis'in dokumanlarindaki "en kolay kacirilan" iki-yonlu sikisma.
    oi_pct_change = (oi_delta / oi_prev) if oi_prev else None
    net_is_flat = abs(net_delta) <= max(1, abs(net_prev) * 0.02) if net_prev else (net_delta == 0)
    if net_is_flat and oi_pct_change is not None and oi_pct_change > 0.03:
        return "IKI_YONLU_SIKISMA"
    if net_delta > 0 and oi_delta > 0:
        return "TAZE_GIRIS"
    if net_delta > 0 and oi_delta <= 0:
        return "KISA_KAPATMA"
    if net_delta < 0 and oi_delta > 0:
        return "TAZE_KISA_BASKISI"
    if net_delta < 0 and oi_delta <= 0:
        return "KALDIRAC_AZALTMA"
    return "NOTR"


def compute_spread_signal(
    categories: Dict[str, Dict[str, Any]],
    *,
    report_type: str = "TFF",
    prev_categories: Optional[Dict[str, Dict[str, Any]]] = None,
    oi_now: Optional[float] = None,
    oi_prev: Optional[float] = None,
    product: Optional[str] = None,
    report_date: Optional[str] = None,
) -> Dict[str, Any]:
    """Birincil sinif (Leveraged Funds / Managed Money) icin spread + Net/OI
    yorumu uretir. Donen 'spread_score' KARAR MOTORU'na beslenecek sayidir.

    GENISLETME (2026-12-08): `product`/`report_date` verilirse (merkez_
    cot_loader.py'nin cagrisinda oldugu gibi), asagidaki 8 yeni analiz de
    HESAPLANIP AYNI sozlukte dondurulur -- verilmezse (eski cagiran kod,
    geriye donuk uyumluluk icin) o alanlar sadece eksik kalir, hicbir
    exception firlatilmaz."""
    primary_cat = PRIMARY_BY_TYPE.get(report_type.upper(), "LEVERAGED_FUNDS")
    cat_now = (categories or {}).get(primary_cat) or {}
    cat_prev = (prev_categories or {}).get(primary_cat) if prev_categories else None

    spread_now = _num(cat_now.get("spread"))
    spread_prev = _num(cat_prev.get("spread")) if cat_prev else None
    traders_spread_now = _num(cat_now.get("traders_spread"))
    traders_spread_prev = _num(cat_prev.get("traders_spread")) if cat_prev else None

    net_now = _net(cat_now) if cat_now else None
    net_prev = _net(cat_prev) if cat_prev else None

    # --- Oncelik 1: Spread'deki DEGISIM (en kritik -- momentum tetikleyici)
    spread_change = None
    if spread_now is not None and spread_prev is not None:
        spread_change = spread_now - spread_prev

    # --- Oncelik 2: Trader SAYISINDAKI degisim (spread acan/kapayan kisi sayisi)
    traders_spread_change = None
    if traders_spread_now is not None and traders_spread_prev is not None:
        traders_spread_change = traders_spread_now - traders_spread_prev

    # --- Oncelik 3: Spread'in Open-Interest'e orani (yapısal taban/tavan)
    pct_of_oi = None
    if spread_now is not None and oi_now:
        pct_of_oi = _oi_normalized(spread_now, oi_now)

    # Hangi oncelik seviyesinden veri geldigini kaydet (seffaflik icin).
    if spread_change is not None:
        used_metric = "DEGISIM"
    elif traders_spread_change is not None:
        used_metric = "TRADER_SAYISI"
    elif pct_of_oi is not None:
        used_metric = "OI_YUZDESI"
    else:
        used_metric = "VERI_YOK"

    # "Kararsiz para" yogunlugu (conviction carpani), 0..0.5 araliginda --
    # yon degil, mevcut net-yon okumasinin GUVENILIRLIGINI artirir/azaltir.
    conviction = 0.0
    if used_metric == "DEGISIM" and oi_now:
        norm = _oi_normalized(abs(spread_change), oi_now)
        conviction = (norm or 0.0) * 0.5
    elif used_metric == "TRADER_SAYISI" and traders_spread_prev:
        try:
            rel = abs(traders_spread_change) / max(1.0, traders_spread_prev)
            conviction = max(0.0, min(0.5, rel))
        except ZeroDivisionError:
            conviction = 0.0
    elif used_metric == "OI_YUZDESI" and pct_of_oi is not None:
        conviction = max(0.0, min(0.5, abs(pct_of_oi)))

    scenario = _net_oi_scenario(net_now, net_prev, oi_now, oi_prev)

    # FAZ_B_3_TAZE_GIRIS_GATE_V1 (Reis talebi, Faz B madde 3 -- "Taze Giris kapisi":
    # zorunlu esikler/kosullar saglanmadan (MM spread'i COZULURKEN veya
    # spread/net orani SISERKEN) Taze Giris basilmayacak). YENI bir esik
    # UYDURULMADI -- zaten var olan iki fonksiyonun (asagida) kategorik
    # sonuclari kapi kosulu olarak kullaniliyor; bu iki fonksiyon normalde
    # asagida (out["unwinding_classification"]/out["spread_to_net"] icin)
    # ZATEN cagriliyordu -- burada SADECE erkene alindi, tekrar
    # hesaplanmiyor (asagida out'a atanirken bu degiskenler kullanilacak).
    unwinding_classification = compute_spread_unwinding_classification(
        categories, prev_categories, oi_now, oi_prev, report_type,
    )
    spread_to_net = compute_spread_to_net_trend(categories, prev_categories, report_type)

    taze_giris_gated = False
    taze_giris_gate_reason = None
    if scenario in ("TAZE_GIRIS", "TAZE_KISA_BASKISI"):
        _unwind_cls = unwinding_classification.get("classification")
        if _unwind_cls not in (None, "VERI_YOK", "UNWIND_YOK"):
            taze_giris_gated = True
            taze_giris_gate_reason = f"MM_SPREAD_COZULUYOR:{_unwind_cls}"
        elif spread_to_net.get("trend") == "ARTIYOR":
            taze_giris_gated = True
            taze_giris_gate_reason = "SPREAD_NET_ORANI_SISIYOR"

    # Net/OI senaryosuna gore conviction'i ayarla:
    #  - IKI_YONLU_SIKISMA: Reis'in dokumanlarinda "henuz yonsuz, kirilim
    #    oncesi" olarak tanimli -- conviction'i BASKILA (yanlis guven verme).
    #  - TAZE_GIRIS / TAZE_KISA_BASKISI: taze yonlu para -- conviction'i artir
    #    (SADECE yukaridaki kapi kosulu tetiklenmemisse; tetiklenmisse
    #    artirilmiyor -- bkz. FAZ_B_3_TAZE_GIRIS_GATE_V1).
    #  - KISA_KAPATMA / KALDIRAC_AZALTMA: yon ayni ama "taze" degil -- hafif azalt.
    if scenario == "IKI_YONLU_SIKISMA":
        conviction *= 0.3
    elif scenario in ("TAZE_GIRIS", "TAZE_KISA_BASKISI") and not taze_giris_gated:
        conviction = min(0.5, conviction * 1.3)
    elif scenario in ("KISA_KAPATMA", "KALDIRAC_AZALTMA"):
        conviction *= 0.7

    # Son skor: mevcut net/OI yonune conviction carpani uygulanir --
    # spread kendisi yonsuzdur (dokumanlarda acikca boyle), yonu net/OI verir.
    base_dir_score = _oi_normalized(net_now, oi_now) if (net_now is not None and oi_now) else None
    spread_score: Optional[float] = None
    if base_dir_score is not None:
        spread_score = max(-1.0, min(1.0, base_dir_score * (1.0 + conviction)))

    out: Dict[str, Any] = {
        "primary_category": primary_cat,
        "spread_now": spread_now,
        "spread_change": spread_change,
        "traders_spread_now": traders_spread_now,
        "traders_spread_change": traders_spread_change,
        "pct_of_oi": pct_of_oi,
        "used_metric": used_metric,
        "conviction": round(conviction, 4) if conviction else conviction,
        "net_oi_scenario": scenario,
        "spread_score": round(spread_score, 4) if spread_score is not None else None,
        "taze_giris_gated": taze_giris_gated,
        "taze_giris_gate_reason": taze_giris_gate_reason,
    }

    # ================================================================
    # GENISLETME (2026-12-08) -- metnin 9 maddesinden 8'i (GEX haric,
    # ayri bir fonksiyon olarak asagida, veri kablolanana kadar hep
    # VERI_YOK doner).
    # ================================================================
    out["group_focus"] = compute_group_focus_signals(
        categories, prev_categories, oi_now, report_type,
    )
    out["sentiment_check"] = compute_sentiment_check(categories, oi_now, report_type)
    out["spread_to_net"] = spread_to_net
    out["rollover_context"] = compute_rollover_context(report_date)
    out["whale_check"] = compute_whale_check(categories, prev_categories, report_type)
    out["unwinding_classification"] = unwinding_classification

    if product:
        from sources.cot_extremity import get_cot_spread_extremity
        out["spread_extremity"] = get_cot_spread_extremity(product, report_type=report_type)
    else:
        out["spread_extremity"] = {"spread_extremity_level": None, "status": "YETERSIZ", "weeks_available": 0}

    price_change_pct = None
    if product:
        try:
            from sources.price_loader import get_price_data
            _pd = get_price_data(product)
            price_change_pct = _pd.get("change_pct")
        except Exception:
            price_change_pct = None
    out["zero_dte_strategy"] = compute_zero_dte_strategy(
        categories, prev_categories, report_type, price_change_pct=price_change_pct,
    )

    # GENISLETME (2026-12-16, Reis talebi -- GEX koprusu baglandiktan sonra):
    # madde 8 (GEX + Spread "Magnet Effect" Cakismasi) artik gercek veriyle
    # calisiyor. current_price yukarida zaten price_loader'dan cekildi
    # (price_change_pct icin); burada ayrica "last" fiyati aliniyor.
    # GEX verisi de ayni "product" uzerinden sources/gex_loader.py'den
    # cekiliyor -- app.py'deki panoyla AYNI kaynak, ikinci bir veri yolu
    # UYDURULMUYOR.
    current_price = None
    if product:
        try:
            from sources.price_loader import get_price_data
            _pd2 = get_price_data(product)
            current_price = _pd2.get("last")
        except Exception:
            current_price = None

    gex_call_wall = gex_put_wall = gex_magnet_strike = None
    gex_spot_fallback = None
    if product:
        try:
            from sources.gex_loader import get_gex_data
            _gex2 = get_gex_data(product)
            if _gex2:
                gex_call_wall = _gex2.get("call_wall")
                gex_put_wall = _gex2.get("put_wall")
                gex_magnet_strike = _gex2.get("magnet_strike")
                gex_spot_fallback = _gex2.get("spot")
        except Exception:
            pass

    # DUZELTME (2026-12-16, Reis onayli -- ES'de price_loader'in
    # historical_bars.json'da veri bulamadigi, "current_price=None"
    # dondugu, dolayisiyla cakismanin hep VERI_YOK kaldigi canli testte
    # bulundu): price_loader birincil kaynak olmaya devam ediyor, SADECE
    # o "last" doneremezse (None), merkez_cme_gex'in ZATEN okudugumuz
    # ayni veri sozlugundeki "spot" alanina (duvarlari hesaplarken
    # kullandigi ayni canli fiyat) dusuluyor -- YENI bir veri kaynagi
    # ICAT EDILMEDI, ikisi de zaten kodda var olan alanlar, sadece ikinci
    # bir fail-closed yedek olarak eklendi. Ikisi de yoksa hala None
    # kalir, hicbir sey UYDURULMAZ.
    if current_price is None:
        current_price = gex_spot_fallback

    out["gex_spread_confluence"] = compute_gex_spread_confluence(
        spread_now=spread_now,
        spread_extremity_level=(out["spread_extremity"] or {}).get("spread_extremity_level"),
        current_price=current_price,
        gex_call_wall=gex_call_wall,
        gex_put_wall=gex_put_wall,
        gex_magnet_strike=gex_magnet_strike,
    )

    return out


# ════════════════════════════════════════════════════════════════════
# 1) OYUNCU GRUBUNA GORE ODAK METRIGI (metin Bolum 4 -- "Hangi Oyuncu
#    Grubu Hangi Metriginden Daha Fazla Etkilenir" tablosu):
#      Dealer/Intermediary -> Number of Traders (sistemik korku olcusu)
#      Asset Manager       -> Pct of Open Interest (muhafazakar kilitlenme)
#      Leveraged Funds     -> Positions & Change (kar odakli, momentum kaynagi)
#    Metin SADECE TFF (Dealer/Asset Manager/Leveraged Funds) uclusu icin
#    bu eslemeyi veriyor -- DIS (Managed Money/Producer/Swap Dealer) icin
#    metinde esdeger bir tablo YOK, bu yuzden DIS'e UYDURULMUS bir esleme
#    EKLENMEDI, bos sozluk donulur.
# ════════════════════════════════════════════════════════════════════
def compute_group_focus_signals(
    categories: Optional[Dict[str, Dict[str, Any]]],
    prev_categories: Optional[Dict[str, Dict[str, Any]]],
    oi_now: Optional[float],
    report_type: str,
) -> Dict[str, Any]:
    if report_type.upper() != "TFF":
        return {}

    out: Dict[str, Any] = {}

    # --- Dealer/Intermediary -> Number of Traders
    d_now = (categories or {}).get("DEALER_INTERMEDIARY") or {}
    d_prev = (prev_categories or {}).get("DEALER_INTERMEDIARY") if prev_categories else None
    td_now = _num(d_now.get("traders_spread"))
    td_prev = _num(d_prev.get("traders_spread")) if d_prev else None
    td_change = (td_now - td_prev) if (td_now is not None and td_prev is not None) else None
    td_trend = _trend_label(td_change)
    if td_trend == "AZALIYOR":
        d_note = ("Dealer/Intermediary grubunda spread tutan trader sayısı azalıyor — "
                   "bankalar/piyasa yapıcıları hedge pozisyonlarından çekiliyor olabilir "
                   "(metindeki 'sistemik korku' sinyali).")
    elif td_trend == "ARTIYOR":
        d_note = ("Dealer/Intermediary grubunda spread tutan trader sayısı artıyor — "
                   "daha fazla banka/piyasa yapıcı aynı anda hedge pozisyonu açıyor.")
    else:
        d_note = "Veri Yok" if td_trend == "VERI_YOK" else "Trader sayısında belirgin değişim yok."
    out["DEALER_INTERMEDIARY"] = {
        "focus_metric": "TRADER_SAYISI",
        "traders_spread_now": td_now,
        "traders_spread_change": td_change,
        "trend": td_trend,
        "yorum": d_note,
    }

    # --- Asset Manager -> Pct of Open Interest
    am_now = (categories or {}).get("ASSET_MANAGER") or {}
    am_prev = (prev_categories or {}).get("ASSET_MANAGER") if prev_categories else None
    am_spread_now = _num(am_now.get("spread"))
    am_spread_prev = _num(am_prev.get("spread")) if am_prev else None
    am_pct_oi_now = _oi_normalized(am_spread_now, oi_now) if am_spread_now is not None else None
    am_pct_oi_prev = _oi_normalized(am_spread_prev, oi_now) if (am_spread_prev is not None and oi_now) else None
    am_pct_trend = (
        _trend_label(am_pct_oi_now - am_pct_oi_prev)
        if (am_pct_oi_now is not None and am_pct_oi_prev is not None)
        else "VERI_YOK"
    )
    if am_pct_trend == "ARTIYOR":
        am_note = ("Asset Manager'ın spread'inin Açık Pozisyon'a oranı yükseliyor — "
                   "normalde yönlü/uzun vadeli duran bu grup bile her zamankinden "
                   "daha fazla hedge'leniyor olabilir (muhafazakar fonların kendini "
                   "kilitleme derecesi artıyor).")
    elif am_pct_trend == "AZALIYOR":
        am_note = "Asset Manager'ın spread/OI oranı düşüyor — hedge baskısı hafifliyor."
    else:
        am_note = "Veri Yok" if am_pct_trend == "VERI_YOK" else "Belirgin değişim yok."
    out["ASSET_MANAGER"] = {
        "focus_metric": "OI_YUZDESI",
        "pct_of_oi_now": round(am_pct_oi_now, 4) if am_pct_oi_now is not None else None,
        "trend": am_pct_trend,
        "yorum": am_note,
    }

    # --- Leveraged Funds -> Positions & Change (zaten primary sinif)
    lf_now = (categories or {}).get("LEVERAGED_FUNDS") or {}
    lf_prev = (prev_categories or {}).get("LEVERAGED_FUNDS") if prev_categories else None
    lf_spread_now = _num(lf_now.get("spread"))
    lf_spread_prev = _num(lf_prev.get("spread")) if lf_prev else None
    lf_change = (lf_spread_now - lf_spread_prev) if (lf_spread_now is not None and lf_spread_prev is not None) else None
    lf_trend = _trend_label(lf_change)
    if lf_trend == "AZALIYOR":
        lf_note = ("Leveraged Funds spread'i azalıyor — kâr odaklı bu grup hedge'den "
                   "çözülüp yön seçiyor olabilir; metne göre 0DTE için en olası "
                   "momentum kaynağı burası.")
    elif lf_trend == "ARTIYOR":
        lf_note = "Leveraged Funds spread'i artıyor — kârlı arbitraj/hedge pozisyonları büyüyor, henüz yön seçilmemiş."
    else:
        lf_note = "Veri Yok" if lf_trend == "VERI_YOK" else "Belirgin değişim yok."
    out["LEVERAGED_FUNDS"] = {
        "focus_metric": "POZISYON_VE_DEGISIM",
        "spread_now": lf_spread_now,
        "spread_change": lf_change,
        "trend": lf_trend,
        "yorum": lf_note,
    }

    return out


# ════════════════════════════════════════════════════════════════════
# 2) DUYGU ANALIZI (metin Bolum 5.3 -- "Sentiment Check"):
#      Dusuk Spread / Yuksek Net  -> piyasa tam yonlu taahhut etmis
#      Yuksek Spread / Dusuk Net  -> piyasa kararsiz, straddle/strangle
#    Metin "dusuk"/"yuksek" icin sabit bir rakam vermiyor -- burada
#    MEVCUT _oi_normalized ile ayni olcege (OI'ya gore normalize)
#    getirilip HANGISI DAHA BUYUK oldugu (goreli/relative) karsilastirmasi
#    yapilir; sabit bir esik UYDURULMAZ.
# ════════════════════════════════════════════════════════════════════
def compute_sentiment_check(
    categories: Optional[Dict[str, Dict[str, Any]]],
    oi_now: Optional[float],
    report_type: str,
) -> Dict[str, Any]:
    primary_cat = PRIMARY_BY_TYPE.get(report_type.upper(), "LEVERAGED_FUNDS")
    cat = (categories or {}).get(primary_cat) or {}
    spread_now = _num(cat.get("spread"))
    net_now = _net(cat) if cat else None
    if spread_now is None or net_now is None or not oi_now:
        return {"sentiment": "VERI_YOK", "spread_norm": None, "net_norm": None, "yorum": "Veri Yok"}

    spread_norm = _oi_normalized(abs(spread_now), oi_now)
    net_norm = _oi_normalized(abs(net_now), oi_now)
    if spread_norm is None or net_norm is None:
        return {"sentiment": "VERI_YOK", "spread_norm": spread_norm, "net_norm": net_norm, "yorum": "Veri Yok"}

    if net_norm > spread_norm:
        sentiment, yorum = "YONLU_TAAHHUT", (
            "Net pozisyon, spread'e göre OI içinde daha büyük bir pay kaplıyor — "
            "piyasa bir yöne tam taahhüt etmiş görünüyor, trend yönüne karşı pozisyon "
            "almak daha riskli (metnin deyişiyle: yöne karşı gitmek riskli)."
        )
    elif spread_norm > net_norm:
        sentiment, yorum = "KARARSIZ", (
            "Spread, net pozisyona göre OI içinde daha büyük bir pay kaplıyor — "
            "piyasa kararsız; yönlü bahis yerine straddle/strangle gibi yönsüz "
            "stratejiler daha güvenli olabilir."
        )
    else:
        sentiment, yorum = "DENGELI", "Spread ve net pozisyon birbirine yakın — belirgin bir eğilim yok."

    return {
        "sentiment": sentiment,
        "spread_norm": round(spread_norm, 4),
        "net_norm": round(net_norm, 4),
        "yorum": yorum,
    }


# ════════════════════════════════════════════════════════════════════
# 3) SPREAD-TO-NET ORANI YORUMU (metin "Sır Dosyası" madde 1):
#      Oran yukseliyor -> zirve kararsizlik (0DTE volatilite riski)
#      Oran duesuyor   -> piyasa bir yone akmaya basliyor (trend takibi
#                          icin en guvenli pencere)
# ════════════════════════════════════════════════════════════════════
def compute_spread_to_net_trend(
    categories: Optional[Dict[str, Dict[str, Any]]],
    prev_categories: Optional[Dict[str, Dict[str, Any]]],
    report_type: str,
) -> Dict[str, Any]:
    primary_cat = PRIMARY_BY_TYPE.get(report_type.upper(), "LEVERAGED_FUNDS")
    cat_now = (categories or {}).get(primary_cat) or {}
    cat_prev = (prev_categories or {}).get(primary_cat) if prev_categories else None

    spread_now = _num(cat_now.get("spread"))
    net_now = _net(cat_now) if cat_now else None
    ratio_now = (spread_now / abs(net_now)) if (spread_now is not None and net_now) else None

    ratio_prev = None
    if cat_prev:
        spread_prev = _num(cat_prev.get("spread"))
        net_prev = _net(cat_prev)
        if spread_prev is not None and net_prev:
            ratio_prev = spread_prev / abs(net_prev)

    if ratio_now is None:
        return {"ratio": None, "trend": "VERI_YOK", "yorum": "Veri Yok (Net pozisyon sıfır veya Spread eksik)."}
    if ratio_prev is None:
        return {"ratio": round(ratio_now, 3), "trend": "VERI_YOK", "yorum": "Önceki hafta oranı yok, trend belirlenemiyor."}

    if ratio_now > ratio_prev:
        return {"ratio": round(ratio_now, 3), "trend": "ARTIYOR",
                "yorum": "Spread/Net oranı yükseliyor — kararsızlık zirveye yaklaşıyor olabilir (0DTE volatilite riski artar)."}
    if ratio_now < ratio_prev:
        return {"ratio": round(ratio_now, 3), "trend": "AZALIYOR",
                "yorum": "Spread/Net oranı düşüyor — piyasa bir yöne akmaya başlıyor olabilir (trend takibi için en güvenli pencere)."}
    return {"ratio": round(ratio_now, 3), "trend": "SABIT", "yorum": "Değişim yok."}


# ════════════════════════════════════════════════════════════════════
# 4) VADE SONU / ROLL-OVER MEVSIMSELLIGI (metin "Sır Dosyası" madde 3):
#    Mart/Haziran/Eylul/Aralik'ta spread artisi teknik roll-over olabilir;
#    bu aylar DISINDA bir artis gercek korku/beklenti sinyali olma
#    ihtimali daha yuksektir.
# ════════════════════════════════════════════════════════════════════
def compute_rollover_context(report_date: Optional[str]) -> Dict[str, Any]:
    if not report_date:
        return {"in_rollover_window": None, "yorum": "Veri Yok"}
    try:
        month = int(str(report_date)[5:7])
    except (ValueError, IndexError):
        return {"in_rollover_window": None, "yorum": "Veri Yok"}

    if month in ROLLOVER_MONTHS:
        return {
            "in_rollover_window": True,
            "yorum": ("Vade sonu dönemi (Mart/Haziran/Eylül/Aralık) — bu hafta görülen "
                      "bir spread artışı roll-over kaynaklı teknik bir zorunluluk olabilir, "
                      "otomatik olarak 'gerçek korku/beklenti' sayılmamalı."),
        }
    return {
        "in_rollover_window": False,
        "yorum": ("Vade sonu dışı dönem — spread artışı varsa teknik roll-over değil, "
                  "gerçek korku/beklenti kaynaklı olma olasılığı daha yüksek."),
    }


# ════════════════════════════════════════════════════════════════════
# 5) "WHALE STRATEGY" UYARISI (metin "Altın Kurallar" madde 3 --
#    "Number of Traders Güven Testi"): Spread pozisyonu buyurken trader
#    sayisi DUSUYORSA, hareketin arkasinda 1-2 baskin kurum olabilir.
# ════════════════════════════════════════════════════════════════════
def compute_whale_check(
    categories: Optional[Dict[str, Dict[str, Any]]],
    prev_categories: Optional[Dict[str, Dict[str, Any]]],
    report_type: str,
) -> Dict[str, Any]:
    primary_cat = PRIMARY_BY_TYPE.get(report_type.upper(), "LEVERAGED_FUNDS")
    cat_now = (categories or {}).get(primary_cat) or {}
    cat_prev = (prev_categories or {}).get(primary_cat) if prev_categories else None

    spread_now = _num(cat_now.get("spread"))
    spread_prev = _num(cat_prev.get("spread")) if cat_prev else None
    traders_now = _num(cat_now.get("traders_spread"))
    traders_prev = _num(cat_prev.get("traders_spread")) if cat_prev else None

    if None in (spread_now, spread_prev, traders_now, traders_prev):
        return {"whale_warning": False, "status": "VERI_YOK", "yorum": "Veri Yok"}

    spread_rising = spread_now > spread_prev
    traders_falling = traders_now < traders_prev

    if spread_rising and traders_falling:
        return {
            "whale_warning": True,
            "status": "TEKEL_STRATEJISI",
            "yorum": (f"Spread artıyor ({spread_prev:,.0f} → {spread_now:,.0f}) ama trader "
                     f"sayısı düşüyor ({int(traders_prev)} → {int(traders_now)}) — hareketin "
                     "arkasında çok sayıda değil, 1-2 baskın kurum olabilir; likidite "
                     "inceliyor, fiyat hareketi daha 'kaygan'/sert olabilir."),
        }
    return {"whale_warning": False, "status": "NORMAL", "yorum": "Trader sayısı ile spread aynı yönde ya da veri yetersiz derecede farklı değil."}


# ════════════════════════════════════════════════════════════════════
# 6) "SPREAD UNWINDING TUZAGI" TAM FORMULASYONU (metin "Altın Kurallar"
#    madde 2): mevcut _net_oi_scenario() SADECE Net/OI'ye bakar, spread'in
#    KENDI yonunu sart kosmaz. Metnin tam mantigi: ONCE spread azaliyor
#    mu diye bak, SONRA Net ve OI'nin hangi yone gittigine gore ayrikla.
#    MEVCUT net_oi_scenario SILINMEDI/DEGISTIRILMEDI -- bu, onun YANINDA
#    duran, metnin tam sart zincirini izleyen AYRI bir alan.
# ════════════════════════════════════════════════════════════════════
def compute_spread_unwinding_classification(
    categories: Optional[Dict[str, Dict[str, Any]]],
    prev_categories: Optional[Dict[str, Dict[str, Any]]],
    oi_now: Optional[float],
    oi_prev: Optional[float],
    report_type: str,
) -> Dict[str, Any]:
    primary_cat = PRIMARY_BY_TYPE.get(report_type.upper(), "LEVERAGED_FUNDS")
    cat_now = (categories or {}).get(primary_cat) or {}
    cat_prev = (prev_categories or {}).get(primary_cat) if prev_categories else None

    spread_now = _num(cat_now.get("spread"))
    spread_prev = _num(cat_prev.get("spread")) if cat_prev else None
    net_now = _net(cat_now) if cat_now else None
    net_prev = _net(cat_prev) if cat_prev else None

    if None in (spread_now, spread_prev, net_now, net_prev) or oi_now is None or oi_prev is None:
        return {"classification": "VERI_YOK", "yorum": "Veri Yok"}

    if spread_now >= spread_prev:
        return {"classification": "UNWIND_YOK", "yorum": "Spread azalmıyor — unwind senaryosu bu hafta geçerli değil."}

    # Spread azaliyor -- metnin iki alt-senaryosu:
    net_more_negative = net_now < net_prev
    oi_falling = oi_now < oi_prev

    if net_more_negative:
        return {
            "classification": "AGRESIF_AYI_PIYASASI",
            "yorum": ("Spread azalırken Net pozisyon daha da negatife gidiyor — dealerlar/"
                     "fonlar hedge'den çıkıp doğrudan satışa geçiyor olabilir (agresif ayı "
                     "piyasası senaryosu)."),
        }
    if oi_falling:
        return {
            "classification": "KISA_KAPATMA_PANIK",
            "yorum": ("Spread azalırken Açık Pozisyon da azalıyor — kısa kapatma/panik alım "
                     "olabilir; ralliye yakıt bu olabilir, yönün tersine pozisyon riskli."),
        }
    return {"classification": "BELIRSIZ_AZALMA", "yorum": "Spread azalıyor ama Net/OI yönü net bir senaryoya işaret etmiyor."}


# ════════════════════════════════════════════════════════════════════
# 7) 0DTE "ALTIN KURAL" STRATEJI TABLOSU (metin Bolum 6 -- "0 DTE İçin
#    Altın Kural"): Yuksek&Artan->Reversal, Hizla Azalan->Breakout/
#    Momentum, Fiyatla Uyumsuz->Short. Fiyat verisi price_loader.py'den
#    (GUNLUK degisim) gelir -- COT HAFTALIK oldugu icin olcek tam
#    ortusmuyor, bu FARK asagidaki yorumda ACIKCA belirtilir, gizlenmez.
# ════════════════════════════════════════════════════════════════════
def compute_zero_dte_strategy(
    categories: Optional[Dict[str, Dict[str, Any]]],
    prev_categories: Optional[Dict[str, Dict[str, Any]]],
    report_type: str,
    *,
    price_change_pct: Optional[float] = None,
) -> Dict[str, Any]:
    primary_cat = PRIMARY_BY_TYPE.get(report_type.upper(), "LEVERAGED_FUNDS")
    cat_now = (categories or {}).get(primary_cat) or {}
    cat_prev = (prev_categories or {}).get(primary_cat) if prev_categories else None

    spread_now = _num(cat_now.get("spread"))
    spread_prev = _num(cat_prev.get("spread")) if cat_prev else None
    if spread_now is None or spread_prev is None:
        return {"strategy": "VERI_YOK", "yorum": "Veri Yok"}

    spread_change = spread_now - spread_prev

    if spread_change > 0 and price_change_pct is not None and price_change_pct > 0:
        return {
            "strategy": "FIYATLA_UYUMSUZ",
            "piyasa_karakteri": "Sahte Hareket (Tuzak) Riski",
            "oneri": ("Fiyat yükeliyor AMA spread de artıyor — 'gönülsüz' bir ralli, "
                     "profesyoneller hâlâ hedgeli görünüyor; bu uyumsuzluk metne göre Short "
                     "arayan bir strateji düşündürür (not: fiyat GÜNLÜK, spread HAFTALIK "
                     "veridir — ölçek farkı var, teyitsiz tek başına karar vermeyin)."),
        }
    if spread_change < 0:
        return {
            "strategy": "HIZLA_AZALAN",
            "piyasa_karakteri": "Karar Verilmiş, Trend Başlıyor",
            "oneri": "Kırılım (Breakout) ve momentum yönünde kalmak metne göre makul bir yaklaşım.",
        }
    if spread_change > 0:
        return {
            "strategy": "YUKSEK_ARTAN",
            "piyasa_karakteri": "Kararsız, Yatay ama Gergin",
            "oneri": "Destek/Dirençten dönüş (Reversal) aramak metne göre makul bir yaklaşım.",
        }
    return {"strategy": "NOTR", "yorum": "Belirgin bir 0DTE sinyali yok."}


# ════════════════════════════════════════════════════════════════════
# 8) GEX + SPREAD "MAGNET EFFECT" CAKISMASI (metin Bolum 7.2):
#    GEX verisi artik baglandi (merkez_cme_gex -> sources/gex_loader.py,
#    2026-12-16). Asagidaki iki esik Reis'in ONAYLADIGI degerlerdir
#    (AskUserQuestion ile 2026-12-16'da soruldu, UYDURULMADI):
#      - YAKINLIK ESIGI: fiyatin GEX duvarina (Call/Put Wall) veya
#        Magnet/Pin Strike'a uzakligi, fiyatin %1'inden azsa "yakin".
#      - SPREAD EKSTREMITE ESIGI: zaten ekranda gosterilen "Spread
#        Yigilmasi (Pile-Up)" yuzdelik dilimi (sources/cot_extremity.py,
#        get_cot_spread_extremity -- AYNI veri, YENI bir metrik
#        UYDURULMADI) >=80 ise "yuksek", <=20 ise "dusuk".
#    Mantik: fiyat bir GEX seviyesine COK yakinken spread de kendi
#    penceresinde UC durumdaysa ("yuksek"), dealer hedge baskisinin o
#    seviyeyi "mıknatıs" gibi cekebilecegi varsayimi (metin Bolum 7.2'nin
#    tarif ettigi "magnet effect"). Spread dusukse/sonukse ayni yakinlik
#    daha zayif bir sinyal sayilir. Her iki esik de acikca kodda yazili
#    ve degistirilmek istenirse Reis'le tekrar netlestirilmeli.
# ════════════════════════════════════════════════════════════════════
GEX_PROXIMITY_PCT_THRESHOLD = 0.01   # Reis onayli (2026-12-16): %1
GEX_SPREAD_EXTREMITY_HIGH = 80.0     # Reis onayli (2026-12-16): >=80 yuksek
GEX_SPREAD_EXTREMITY_LOW = 20.0      # Reis onayli (2026-12-16): <=20 dusuk


def compute_gex_spread_confluence(
    *,
    spread_now: Optional[float] = None,
    spread_extremity_level: Optional[float] = None,
    current_price: Optional[float] = None,
    gex_call_wall: Optional[float] = None,
    gex_put_wall: Optional[float] = None,
    gex_magnet_strike: Optional[float] = None,
    proximity_pct_threshold: float = GEX_PROXIMITY_PCT_THRESHOLD,
    extremity_high_threshold: float = GEX_SPREAD_EXTREMITY_HIGH,
    extremity_low_threshold: float = GEX_SPREAD_EXTREMITY_LOW,
) -> Dict[str, Any]:
    if current_price is None or not current_price:
        return {"confluence": "VERI_YOK", "yorum": "Fiyat verisi yok (price_loader) — çakışma hesaplanamıyor."}

    levels = []
    if gex_magnet_strike is not None:
        levels.append(("Magnet/Pin Strike", gex_magnet_strike))
    if gex_call_wall is not None:
        levels.append(("Call Wall", gex_call_wall))
    if gex_put_wall is not None:
        levels.append(("Put Wall", gex_put_wall))

    nearest_label: Optional[str] = None
    nearest_level: Optional[float] = None
    nearest_dist_pct: Optional[float] = None
    for label, level in levels:
        if level is None:
            continue
        dist_pct = abs(current_price - level) / abs(current_price)
        if nearest_dist_pct is None or dist_pct < nearest_dist_pct:
            nearest_dist_pct, nearest_label, nearest_level = dist_pct, label, level

    if nearest_dist_pct is None:
        return {"confluence": "VERI_YOK", "yorum": "GEX duvar/magnet verisi yok (merkez_cme_gex bu ürünü izlemiyor olabilir)."}

    if nearest_dist_pct > proximity_pct_threshold:
        return {
            "confluence": "MIKNATIS_UZAK",
            "yakin_seviye": nearest_label,
            "yakin_seviye_deger": nearest_level,
            "yakinlik_yuzde": round(nearest_dist_pct * 100, 2),
            "yorum": (
                f"Fiyat en yakın GEX seviyesine ({nearest_label}: {nearest_level:,.2f}) "
                f"%{nearest_dist_pct * 100:.2f} uzaklıkta — %{proximity_pct_threshold * 100:.0f} "
                f"eşiğinin dışında, mıknatıs etkisi için yakınlık şartı sağlanmıyor."
            ),
        }

    if spread_extremity_level is None:
        return {
            "confluence": "YAKIN_SPREAD_VERI_YOK",
            "yakin_seviye": nearest_label,
            "yakin_seviye_deger": nearest_level,
            "yakinlik_yuzde": round(nearest_dist_pct * 100, 2),
            "yorum": (
                f"Fiyat {nearest_label} seviyesine (%{nearest_dist_pct * 100:.2f}) yakın, "
                f"ama spread ekstremite verisi yetersiz (Spread Yığılması henüz hesaplanamıyor) "
                f"— çakışma teyit edilemiyor."
            ),
        }

    if spread_extremity_level >= extremity_high_threshold:
        return {
            "confluence": "MIKNATIS_YAKIN_YUKSEK_SPREAD",
            "yakin_seviye": nearest_label,
            "yakin_seviye_deger": nearest_level,
            "yakinlik_yuzde": round(nearest_dist_pct * 100, 2),
            "spread_extremity_level": spread_extremity_level,
            "yorum": (
                f"Fiyat {nearest_label} seviyesine çok yakın (%{nearest_dist_pct * 100:.2f}) VE "
                f"spread kendi son haftalarına göre uç derecede yüksek (%{spread_extremity_level:.0f}) "
                f"— dealer hedge baskısı bu seviyeyi 'mıknatıs' gibi çekebilir (magnet effect)."
            ),
        }

    if spread_extremity_level <= extremity_low_threshold:
        return {
            "confluence": "MIKNATIS_YAKIN_DUSUK_SPREAD",
            "yakin_seviye": nearest_label,
            "yakin_seviye_deger": nearest_level,
            "yakinlik_yuzde": round(nearest_dist_pct * 100, 2),
            "spread_extremity_level": spread_extremity_level,
            "yorum": (
                f"Fiyat {nearest_label} seviyesine çok yakın (%{nearest_dist_pct * 100:.2f}) ama "
                f"spread kendi penceresinde düşük/sönük (%{spread_extremity_level:.0f}) — dealer "
                f"hedge baskısı zayıf olabilir, 'mıknatıs etkisi' güçlü değil."
            ),
        }

    return {
        "confluence": "YAKIN_NOTR_SPREAD",
        "yakin_seviye": nearest_label,
        "yakin_seviye_deger": nearest_level,
        "yakinlik_yuzde": round(nearest_dist_pct * 100, 2),
        "spread_extremity_level": spread_extremity_level,
        "yorum": (
            f"Fiyat {nearest_label} seviyesine yakın (%{nearest_dist_pct * 100:.2f}) ama spread "
            f"ekstremitesi (%{spread_extremity_level:.0f}) nötr bantta — net bir çakışma sinyali yok."
        ),
    }
