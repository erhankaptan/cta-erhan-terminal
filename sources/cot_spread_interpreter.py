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
"""
from __future__ import annotations
from typing import Any, Dict, Optional

from sources.cot_interpreter import PRIMARY_BY_TYPE, _net


def _num(v) -> Optional[float]:
    if v is None:
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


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
) -> Dict[str, Any]:
    """Birincil sinif (Leveraged Funds / Managed Money) icin spread + Net/OI
    yorumu uretir. Donen 'spread_score' KARAR MOTORU'na beslenecek sayidir."""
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

    # Net/OI senaryosuna gore conviction'i ayarla:
    #  - IKI_YONLU_SIKISMA: Reis'in dokumanlarinda "henuz yonsuz, kirilim
    #    oncesi" olarak tanimli -- conviction'i BASKILA (yanlis guven verme).
    #  - TAZE_GIRIS / TAZE_KISA_BASKISI: taze yonlu para -- conviction'i artir.
    #  - KISA_KAPATMA / KALDIRAC_AZALTMA: yon ayni ama "taze" degil -- hafif azalt.
    if scenario == "IKI_YONLU_SIKISMA":
        conviction *= 0.3
    elif scenario in ("TAZE_GIRIS", "TAZE_KISA_BASKISI"):
        conviction = min(0.5, conviction * 1.3)
    elif scenario in ("KISA_KAPATMA", "KALDIRAC_AZALTMA"):
        conviction *= 0.7

    # Son skor: mevcut net/OI yonune conviction carpani uygulanir --
    # spread kendisi yonsuzdur (dokumanlarda acikca boyle), yonu net/OI verir.
    base_dir_score = _oi_normalized(net_now, oi_now) if (net_now is not None and oi_now) else None
    spread_score: Optional[float] = None
    if base_dir_score is not None:
        spread_score = max(-1.0, min(1.0, base_dir_score * (1.0 + conviction)))

    return {
        "primary_category": primary_cat,
        "spread_now": spread_now,
        "spread_change": spread_change,
        # EKLENEN (2026-12-13, haftalık COT raporu -- Reis'in talimatı: ham
        # Δ rakamı yerine YÜZDESEL değişim gösterilsin). spread_prev zaten
        # yukarıda HESAPLANMIŞ bir ara değer -- yeni bir hesap değil, sadece
        # dışarıya (rapor katmanına) da açılıyor, böylece % = change/prev
        # oranı invente edilmeden buradan türetilebiliyor.
        "spread_prev": spread_prev,
        "traders_spread_now": traders_spread_now,
        "traders_spread_prev": traders_spread_prev,
        "traders_spread_change": traders_spread_change,
        "pct_of_oi": pct_of_oi,
        "used_metric": used_metric,
        "conviction": round(conviction, 4) if conviction else conviction,
        "net_oi_scenario": scenario,
        "spread_score": round(spread_score, 4) if spread_score is not None else None,
    }
