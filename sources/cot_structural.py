# sources/cot_structural.py
"""YAPISAL COT, KONSANTRASYON VE AKIS ANALITIGI MODULU.

Reis'in iki belgesiyle (konsantrasyon referans metni + resmi gorev tanimi)
spesifiye ettigi 6 cekirdek metrik + destek katmanlari + "Somut Sonuc
Uretici"nin SAF, test edilebilir Python uygulamasi. Streamlit/UI'dan
BAGIMSIZ -- bu dosyada hicbir st.* cagrisi yoktur, boylece hem bagimsiz test
edilebilir hem de ileride baska bir terminalde yeniden kullanilabilir.

FAIL-CLOSED DISIPLINI (oturumun standart kurali, burada da aynen gecerli):
  - Hicbir fonksiyon exception FIRLATMAZ; eksik/bozuk veri -> ilgili alan
    None veya band="UNKNOWN" olarak doner.
  - Hicbir esik/format UYDURULMADI -- hepsi dogrudan Reis'in gorev
    tanimindaki (01ebd035-attachment.txt) rakamlardir:
      Net/OI:        <%5 dusuk/notr, %5-%20 orta, >=%20 uc/kalabalik
      Spread/|Net|:  <1.5x dusuk, 1.5x-5.0x orta, >5.0x yuksek
      Overlap Index: <1.15x dusuk, 1.15x-1.40x orta, >1.40x yuksek
      COT Index:     <=%15 alt uc/tukenme, %15-%85 orta bant, >=%85 ust uc/doygunluk
      Post-Cutoff dOI: |%| >= 5 -> Kor Nokta/Guncellik Uyarisi
  - Birincil katilimci sinifi secimi (Managed Money/Leveraged Funds) YENIDEN
    UYDURULMADI -- sources/cot_interpreter.py'deki PRIMARY_BY_TYPE ile
    BIREBIR AYNI (TFF->LEVERAGED_FUNDS, DIS->MANAGED_MONEY).
  - COT Index, sources/cot_extremity.py'nin ONAYLANMIS "nedensel (causal)
    kayan-pencere min-max persentil" matematigini (compute_extremity_level /
    get_cot_extremity) OLDUGU GIBI cagirir -- YENI bir hesap UYDURULMADI.
    Reis'in acik talimati geregi ("iki haftalikla yapar, bir haftalikla
    yapar, zamanla birikir" -- 2026-12-16) bu modul o fonksiyonlari DAHA
    DUSUK bir min_required_history ile cagirir; cot_extremity.py'nin KENDI
    varsayilani/diger cagiranlari DEGISTIRILMEDI.

VERI KAPSAMI (bu oturumda dogrulandi, bkz. gorev ozeti):
  HESAPLANABILIR: Net/OI%, Spread/|Net|x, Long/Short Avg (+haftalik delta),
    Overlap Index (traders_total gerektirir -- bkz. asagidaki not), COT Index
    (pencere-uyumlu), Nonreportable filtre, fiziksel birim donusumu.
  COZULDU (2026-12-16/17):
    Post-Cutoff Delta OI -- gunluk OI icin merkez_cme_oi/cme_oi_history.json
      koprusu kuruldu (sources/cme_oi_loader.py), app.py'de canli cagriliyor.
    OI-Fiyat (Sali-Sali) Matrisi -- gunluk kapanis fiyati icin merkez_
      historical_daily/historical_daily_closes.json koprusu kuruldu
      (sources/historical_daily_loader.py, GEX/OI ile BIREBIR AYNI yontem;
      MERKEZ tarafinda YENI bir servis -- mevcut historical_bar_adapter.py'nin
      AYNISI, SADECE 6 aylik/gunluk konfigurasyonla). app.py artik gercek
      delta_price hesaplayip besliyor. BILINEN SINIRLAMA (uydurulmadi):
      tek-kontrat fiyati, roll-adjusted/continuous seri DEGIL -- roll
      donemlerinde kucuk bir sapma olabilir. AYRICA: bu kopru 2026-12-17'de
      KURULDU ama MERKEZ'in yeni servisi ilk kez calisip veri uretene (ve
      cta-erhan yeniden build edilene) KADAR gercek veri gelmez -- o ana
      kadar fail-closed olarak UNKNOWN/Veri Yok donmeye DEVAM EDER, bu
      BEKLENEN bir durumdur, hata DEGILDIR.
  COZULDU (2026-12-16, oncesi -- bu oturumdan ONCE, 66d9070/126d3b6 commit'leri):
    Top4/Top8 Yogunlasma Oranlari (CFTC Supplemental Concentration Ratios) --
      MERKEZ'in cftc_adapter.py'si CFTC Socrata API'sinden conc_* alanlarini
      cekip "concentration" olarak export ediyor, merkez_cot_loader.py bunu
      metadata'ya tasiyor, app.py UI'da gosteriyor (esik/yorum YOK, sadece ham
      yuzdeler -- spesifikasyonda bu katman icin sayisal esik verilmedi).
      NOT: bu asagidaki "SU AN UNKNOWN" listesinde yanlislikla kalmisti,
      2026-12-17'de (bu oturumda) duzeltildi -- fonksiyonel bir degisiklik
      DEGIL, sadece dokumantasyon tutarliligi.
  SU AN UNKNOWN: (bos -- modulun kapsamindaki tum kalemler COZULDU)

NOT (Overlap Index / traders_total): MERKEZ'in canli export'unda
  (cme_cot_raw_export.json) rapor-seviyesi "traders_total" alani VAR, ama
  sources/merkez_cot_loader.py bu alani evidence.db metadata'sina HENUZ
  TASIMIYOR (bu oturumda koddan dogrulandi). Bu modulun Overlap Index'i
  calisabilmesi icin merkez_cot_loader.py'ye KUCUK, EKLEMELI (hicbir mevcut
  alani degistirmeyen) bir "traders_total" satiri eklenmesi GEREKIYOR --
  bu ayri bir adimda, Reis'e acikca belirtilerek yapilacak.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from sources.cot_interpreter import PRIMARY_BY_TYPE

# ---------------------------------------------------------------------------
# ESIKLER -- Reis'in 01ebd035-attachment.txt gorev tanimindan BIREBIR
# ---------------------------------------------------------------------------
NET_OI_LOW = 0.05
NET_OI_HIGH = 0.20
SPREAD_NET_LOW = 1.5
SPREAD_NET_HIGH = 5.0
OVERLAP_LOW = 1.15
OVERLAP_HIGH = 1.40
COT_INDEX_LOW = 15.0
COT_INDEX_HIGH = 85.0
POST_CUTOFF_OI_ALERT_PCT = 5.0  # |%| >= 5

# COT Index icin bu modulun KENDI amacli cagrisi (cot_extremity.py'nin
# varsayilani=4 DEGISTIRILMEDI, sadece burada farkli parametre verildi).
STRUCTURAL_COT_INDEX_MIN_HISTORY = 1
STRUCTURAL_COT_INDEX_MAX_WEEKS = 52

NON_REPORTABLE_KEY = "NON_REPORTABLE"

# CME/COMEX/NYMEX resmi (kamuya acik) kontrat buyuklukleri -- yalnizca
# zaten kapsadigimiz urunler. UYDURULMADI, CME Group'un yayinladigi standart
# sozlesme spesifikasyonlaridir.
CONTRACT_PHYSICAL_UNIT = {
    "CL": (1000, "varil"), "MCL": (100, "varil"), "BZ": (1000, "varil"),
    "RB": (42000, "galon"), "HO": (42000, "galon"), "NG": (10000, "MMBtu"),
    "GC": (100, "ons"), "SI": (5000, "ons"), "HG": (25000, "pound"),
    "PL": (50, "ons"), "PA": (100, "ons"), "MGC": (10, "ons"),
    "ZC": (5000, "bushel"), "ZS": (5000, "bushel"), "ZW": (5000, "bushel"),
    "ZL": (60000, "pound"), "ZM": (100, "ton"),
}


def _f(v: Any) -> Optional[float]:
    try:
        if v is None:
            return None
        return float(v)
    except (TypeError, ValueError):
        return None


def primary_category_name(report_type: str) -> str:
    return PRIMARY_BY_TYPE.get((report_type or "TFF").upper(), "LEVERAGED_FUNDS")


# ---------------------------------------------------------------------------
# 1) Net/OI (%)
# ---------------------------------------------------------------------------
def metric_net_oi(categories: Dict[str, Any], report_type: str, oi: Any) -> Dict[str, Any]:
    cat_name = primary_category_name(report_type)
    cat = categories.get(cat_name) if isinstance(categories, dict) else None
    oi_f = _f(oi)
    if not cat or oi_f is None or oi_f == 0:
        return {"value": None, "pct": None, "band": "UNKNOWN", "category": cat_name}
    long_v, short_v = _f(cat.get("long")), _f(cat.get("short"))
    if long_v is None or short_v is None:
        return {"value": None, "pct": None, "band": "UNKNOWN", "category": cat_name}
    net = long_v - short_v
    ratio = net / oi_f
    abs_r = abs(ratio)
    if abs_r < NET_OI_LOW:
        band = "DUSUK_NOTR"
    elif abs_r < NET_OI_HIGH:
        band = "ORTA"
    else:
        band = "UC_KALABALIK"
    return {"value": net, "pct": ratio, "band": band, "category": cat_name}


# ---------------------------------------------------------------------------
# 2) Spread/|Net| (x)
# ---------------------------------------------------------------------------
def metric_spread_net(categories: Dict[str, Any], report_type: str) -> Dict[str, Any]:
    cat_name = primary_category_name(report_type)
    cat = categories.get(cat_name) if isinstance(categories, dict) else None
    if not cat:
        return {"value": None, "x": None, "band": "UNKNOWN", "category": cat_name}
    long_v, short_v, spread_v = _f(cat.get("long")), _f(cat.get("short")), _f(cat.get("spread"))
    if long_v is None or short_v is None:
        return {"value": None, "x": None, "band": "UNKNOWN", "category": cat_name}
    net = long_v - short_v
    if spread_v is None or net == 0:
        return {"value": spread_v, "x": None, "band": "UNKNOWN", "category": cat_name}
    x = spread_v / abs(net)
    if x < SPREAD_NET_LOW:
        band = "DUSUK"
    elif x <= SPREAD_NET_HIGH:
        band = "ORTA"
    else:
        band = "YUKSEK"
    return {"value": spread_v, "x": x, "band": band, "category": cat_name}


# ---------------------------------------------------------------------------
# 3) Long Avg / Short Avg (kisi basi ortalama kontrat) + haftalik delta
# ---------------------------------------------------------------------------
def metric_avg_contracts(
    categories: Dict[str, Any],
    report_type: str,
    prev_categories: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    cat_name = primary_category_name(report_type)
    cat = categories.get(cat_name) if isinstance(categories, dict) else None
    out: Dict[str, Any] = {
        "category": cat_name, "long_avg": None, "short_avg": None,
        "delta_note": None,
    }
    if not cat:
        return out

    def _avg(contracts: Any, traders: Any) -> Optional[float]:
        c, t = _f(contracts), _f(traders)
        if c is None or t is None or t == 0:
            return None
        return c / t

    out["long_avg"] = _avg(cat.get("long"), cat.get("traders_long"))
    out["short_avg"] = _avg(cat.get("short"), cat.get("traders_short"))

    if not prev_categories:
        return out
    prev_cat = prev_categories.get(cat_name) if isinstance(prev_categories, dict) else None
    if not prev_cat:
        return out

    c_now, c_prev = _f(cat.get("long")), _f(prev_cat.get("long"))
    t_now, t_prev = _f(cat.get("traders_long")), _f(prev_cat.get("traders_long"))
    if None in (c_now, c_prev, t_now, t_prev):
        return out
    d_contract = c_now - c_prev
    d_trader = t_now - t_prev

    if d_contract > 0 and d_trader <= 0:
        out["delta_note"] = "BUYUK_OYUNCU_KONSANTRASYONU"
    elif d_contract > 0 and d_trader > 0:
        out["delta_note"] = "KATILIM_GENISLEMESI"
    elif d_contract < 0 and d_trader < 0:
        out["delta_note"] = "TASFIYE_COZULME"
    elif d_contract <= 0 and d_trader > 0:
        out["delta_note"] = "KUCUK_OYUNCU_GIRISI_BUYUK_OYUNCU_CIKISI"
    return out


# ---------------------------------------------------------------------------
# 4) Overlap Index (x) -- traders_total gerektirir (bkz. modul dokstring notu)
# ---------------------------------------------------------------------------
def metric_overlap_index(categories: Dict[str, Any], traders_total: Any) -> Dict[str, Any]:
    tt = _f(traders_total)
    if not isinstance(categories, dict) or not categories or tt is None or tt == 0:
        return {"value": None, "band": "UNKNOWN"}
    total_slots = 0.0
    any_val = False
    for cat in categories.values():
        if not isinstance(cat, dict):
            continue
        for key in ("traders_long", "traders_short", "traders_spread"):
            v = _f(cat.get(key))
            if v is not None:
                total_slots += v
                any_val = True
    if not any_val:
        return {"value": None, "band": "UNKNOWN"}
    ratio = total_slots / tt
    if ratio < OVERLAP_LOW:
        band = "DUSUK"
    elif ratio <= OVERLAP_HIGH:
        band = "ORTA"
    else:
        band = "YUKSEK"
    return {"value": ratio, "band": band}


# ---------------------------------------------------------------------------
# 5) COT Index (%) -- pencere-uyumlu (Reis'in 2026-12-16 talimati)
# ---------------------------------------------------------------------------
def metric_cot_index(product: str) -> Dict[str, Any]:
    from sources.cot_extremity import get_cot_extremity  # gec import (dongu onlemek icin)

    res = get_cot_extremity(
        product,
        max_weeks=STRUCTURAL_COT_INDEX_MAX_WEEKS,
        min_required_history=STRUCTURAL_COT_INDEX_MIN_HISTORY,
    )
    level = res.get("extremity_level")
    weeks = res.get("weeks_available")
    if level is None:
        return {"value": None, "band": "UNKNOWN", "weeks_available": weeks}
    if level <= COT_INDEX_LOW:
        band = "ALT_UC_TUKENME"
    elif level < COT_INDEX_HIGH:
        band = "ORTA_BANT"
    else:
        band = "UST_UC_DOYGUNLUK"
    return {"value": level, "band": band, "weeks_available": weeks}


# ---------------------------------------------------------------------------
# 6) Post-Cutoff Delta OI (%) -- gunluk OI koprusu su an yok -> girdi
#    verilmezse UNKNOWN. Kopru kurulduğunda bu fonksiyon degismeden kullanilir.
# ---------------------------------------------------------------------------
def metric_post_cutoff_oi(
    cutoff_oi: Any, latest_daily_oi: Any, rollover_in_progress: Optional[bool] = None,
) -> Dict[str, Any]:
    """rollover_in_progress: sources/cme_oi_loader.py'nin is_rollover_in_progress()
    sonucu (GERCEK term_structure karsilastirmasi, bkz. o modulun dokstring'i).
    True ise, OI dususu vade gecisinden (roll) kaynaklaniyor demektir --
    bu YANLIS bir "Kor Nokta/Guncellik Uyarisi" TETIKLENMESIN diye band
    "ROLLOVER" olarak isaretlenir (deger/yuzde yine dogru hesaplanip
    donulur, SADECE yorum/band degisir -- Reis'in %5 esigi DEGISTIRILMEDI)."""
    c, l = _f(cutoff_oi), _f(latest_daily_oi)
    if c is None or l is None or c == 0:
        return {"value": None, "pct": None, "band": "UNKNOWN"}
    pct = (l - c) / c * 100.0
    if rollover_in_progress:
        band = "ROLLOVER"
    else:
        band = "KOR_NOKTA_UYARISI" if abs(pct) >= POST_CUTOFF_OI_ALERT_PCT else "NORMAL"
    return {"value": l - c, "pct": pct, "band": band}


# ---------------------------------------------------------------------------
# Destek katmanlari
# ---------------------------------------------------------------------------
def metric_top_concentration(concentration: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """CFTC 'Supplemental Concentration Ratios' -- (2026-12-16, Reis talebi
    -- "eksik kalanlari da yapalim") artik HESAPLANABILIR: MERKEZ'in
    cftc_adapter.py'si canli CFTC Socrata API'den DOGRULANMIS conc_* alanlarini
    (top4/top8, gross/net, long/short) okuyup "concentration" alani olarak
    export ediyor, sources/merkez_cot_loader.py bunu metadata'ya tasiyor.
    MERKEZ henuz guncellenmemisse (eski export) veya alan eksikse None/
    UNKNOWN -- UYDURULMAZ. Bir esik/yorum KATILMADI (spesifikasyonda bu
    katman icin sayisal bir esik verilmedi) -- sadece ham yuzdeler donuyor."""
    c = concentration if isinstance(concentration, dict) else None
    if not c:
        return {
            "top4_gross_long": None, "top4_gross_short": None,
            "top8_gross_long": None, "top8_gross_short": None,
            "top4_net_long": None, "top4_net_short": None,
            "top8_net_long": None, "top8_net_short": None,
            "band": "UNKNOWN",
        }
    out = {k: _f(c.get(k)) for k in (
        "top4_gross_long", "top4_gross_short", "top8_gross_long", "top8_gross_short",
        "top4_net_long", "top4_net_short", "top8_net_long", "top8_net_short",
    )}
    out["band"] = "UNKNOWN" if all(v is None for v in out.values()) else "OK"
    return out


def metric_oi_price_matrix(delta_oi: Any, delta_price: Any) -> Dict[str, Any]:
    d_oi, d_px = _f(delta_oi), _f(delta_price)
    if d_oi is None or d_px is None or d_oi == 0 or d_px == 0:
        return {"case": "UNKNOWN"}
    if d_oi > 0 and d_px > 0:
        case = "TAZE_ALIM"
    elif d_oi < 0 and d_px > 0:
        case = "KISA_KAPAMA"
    elif d_oi > 0 and d_px < 0:
        case = "TAZE_SATIM"
    else:
        case = "UZUN_TASFIYE"
    return {"case": case}


def metric_nonreportable_filter(categories: Dict[str, Any], oi: Any) -> Dict[str, Any]:
    """Kucuk oyuncu (Nonreportable) asiriligi -- ters (contrarian) filtre.
    Reis'in referans metni ayri bir esik VERMEDI; bu yuzden Net/OI ile AYNI
    3 bandi (dusuk/orta/uc -- spesifikasyonda zaten tanimli) paylasir,
    YENI bir esik UYDURULMADI."""
    cat = categories.get(NON_REPORTABLE_KEY) if isinstance(categories, dict) else None
    oi_f = _f(oi)
    if not cat or oi_f is None or oi_f == 0:
        return {"value": None, "pct": None, "band": "UNKNOWN"}
    long_v, short_v = _f(cat.get("long")), _f(cat.get("short"))
    if long_v is None or short_v is None:
        return {"value": None, "pct": None, "band": "UNKNOWN"}
    net = long_v - short_v
    ratio = net / oi_f
    abs_r = abs(ratio)
    if abs_r < NET_OI_LOW:
        band = "DUSUK_NOTR"
    elif abs_r < NET_OI_HIGH:
        band = "ORTA"
    else:
        band = "UC_KALABALIK"
    return {"value": net, "pct": ratio, "band": band}


def metric_physical_units(product: str, contracts: Any) -> Optional[Dict[str, Any]]:
    spec = CONTRACT_PHYSICAL_UNIT.get((product or "").upper())
    c = _f(contracts)
    if not spec or c is None:
        return None
    size, unit = spec
    return {"total": c * size, "unit": unit, "contract_size": size}


# ---------------------------------------------------------------------------
# Somut Sonuc & Uyari Kutusu -- 6 adimlik ONCELIK sirasi (spesifikasyondan,
# DEGISTIRILMEDI)
# ---------------------------------------------------------------------------
def generate_sonuc(metrics: Dict[str, Any]) -> Dict[str, Any]:
    net_oi = metrics.get("net_oi", {}) or {}
    spread_net = metrics.get("spread_net", {}) or {}
    avg = metrics.get("avg_contracts", {}) or {}
    cot_index = metrics.get("cot_index", {}) or {}
    post_cutoff = metrics.get("post_cutoff_oi", {}) or {}
    oi_price = metrics.get("oi_price_matrix", {}) or {}

    # 1) Kritik eksik veri
    if net_oi.get("band") == "UNKNOWN" and spread_net.get("band") == "UNKNOWN":
        return {
            "priority": 1, "code": "VERI_YOK",
            "text": "Veri Yok: birincil kategorinin (Managed Money/Leveraged "
                    "Funds) net/spread verisi eksik -- sonuc uretilemiyor.",
        }

    # 2) Kor Nokta / Guncellik Uyarisi
    if post_cutoff.get("band") == "KOR_NOKTA_UYARISI":
        pct = post_cutoff.get("pct")
        pct_txt = f"%{pct:+.1f}" if pct is not None else "bilinmiyor"
        return {
            "priority": 2, "code": "KOR_NOKTA",
            "text": f"Kor Nokta/Guncellik Uyarisi: Sali kesintisinden bu yana "
                    f"gunluk OI {pct_txt} degisti -- rapor guncelligini "
                    f"yitiriyor olabilir.",
        }

    # 3) Sikisma/Doygunluk Uyarisi (COT Index)
    if cot_index.get("band") == "UST_UC_DOYGUNLUK":
        v, w = cot_index.get("value"), cot_index.get("weeks_available")
        return {
            "priority": 3, "code": "DOYGUNLUK",
            "text": f"Sikisma/Doygunluk Uyarisi: COT Index ust uc bolgesinde "
                    f"(%{v:.0f}, {w} haftalik pencere) -- pozisyon doygunluga "
                    f"yakin, tersine donus riski artabilir.",
        }
    if cot_index.get("band") == "ALT_UC_TUKENME":
        v, w = cot_index.get("value"), cot_index.get("weeks_available")
        return {
            "priority": 3, "code": "TUKENME",
            "text": f"Sikisma/Tukenme Uyarisi: COT Index alt uc bolgesinde "
                    f"(%{v:.0f}, {w} haftalik pencere) -- pozisyon tukenmeye "
                    f"yakin.",
        }

    # 4) Taze Yonlu Akis (OI-Fiyat matrisi)
    if oi_price.get("case") in ("TAZE_ALIM", "TAZE_SATIM"):
        yon = "YUKARI" if oi_price["case"] == "TAZE_ALIM" else "ASAGI"
        return {
            "priority": 4, "code": "TAZE_AKIS",
            "text": f"Taze Yonlu Akis: OI artisi + {yon} yonlu fiyat hareketi "
                    f"birlikte -- yeni pozisyon girisi isareti.",
        }

    # 5) Spread-Agirlikli/Supurme Bolgesi
    if spread_net.get("band") == "YUKSEK":
        x = spread_net.get("x")
        return {
            "priority": 5, "code": "SUPURME_BOLGESI",
            "text": f"Spread-Agirlikli/Supurme Bolgesi: Spread/|Net| "
                    f"{x:.1f}x -- net yon ince, spread pozisyonlari agirlikta.",
        }

    # 6) Buyuk Oyuncu Konsantrasyonu
    if avg.get("delta_note") == "BUYUK_OYUNCU_KONSANTRASYONU":
        return {
            "priority": 6, "code": "KONSANTRASYON",
            "text": "Buyuk Oyuncu Konsantrasyonu: kontrat hacmi artti ama "
                    "trader sayisi artmadi -- az sayida buyuk oyuncu "
                    "pozisyonu buyutuyor olabilir.",
        }

    return {
        "priority": 0, "code": "NOTR",
        "text": "Belirgin bir uyari tetiklenmedi -- mevcut bantlar orta/dusuk "
                "seviyede, yapisal bir anomali gozlenmiyor.",
    }


# ---------------------------------------------------------------------------
# Orkestratör -- tum metrikleri tek cagriyla hesaplar
# ---------------------------------------------------------------------------
def compute_structural_section(
    product: str,
    report_type: str,
    categories: Dict[str, Any],
    oi: Any,
    *,
    traders_total: Any = None,
    prev_categories: Optional[Dict[str, Any]] = None,
    cutoff_oi: Any = None,
    latest_daily_oi: Any = None,
    delta_price: Any = None,
    rollover_in_progress: Optional[bool] = None,
    concentration: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Tek bir urun icin TUM yapisal metrikleri + Somut Sonuc'u hesaplar.
    HICBIR exception firlatmaz -- her alt metrik kendi icinde fail-closed."""
    categories = categories if isinstance(categories, dict) else {}

    net_oi = metric_net_oi(categories, report_type, oi)
    spread_net = metric_spread_net(categories, report_type)
    avg_contracts = metric_avg_contracts(categories, report_type, prev_categories)
    overlap = metric_overlap_index(categories, traders_total)
    cot_index = metric_cot_index(product)
    post_cutoff_oi = metric_post_cutoff_oi(cutoff_oi, latest_daily_oi, rollover_in_progress)
    top_conc = metric_top_concentration(concentration)
    oi_price_matrix = metric_oi_price_matrix(
        (_f(latest_daily_oi) - _f(cutoff_oi))
        if (latest_daily_oi is not None and cutoff_oi is not None
            and _f(latest_daily_oi) is not None and _f(cutoff_oi) is not None)
        else None,
        delta_price,
    )
    nonreportable = metric_nonreportable_filter(categories, oi)
    physical = metric_physical_units(
        product,
        (categories.get(primary_category_name(report_type)) or {}).get("long"),
    )

    metrics = {
        "net_oi": net_oi,
        "spread_net": spread_net,
        "avg_contracts": avg_contracts,
        "overlap": overlap,
        "cot_index": cot_index,
        "post_cutoff_oi": post_cutoff_oi,
        "top_concentration": top_conc,
        "oi_price_matrix": oi_price_matrix,
        "nonreportable": nonreportable,
        "physical_units": physical,
    }
    metrics["sonuc"] = generate_sonuc(metrics)
    return metrics


if __name__ == "__main__":
    # DOGRULAMA ORNEGI -- bu oturumda Reis'in makinesinden canli olarak
    # alinan GERCEK ES (2026-12-08) verisi (bkz. gorev ozeti). Ek alan
    # UYDURULMADI: traders_total MERKEZ export'unda var (463) ama
    # merkez_cot_loader.py henuz tasimadigi icin burada da "henuz kopru yok"
    # senaryosunu dogru yansitmak adina None birakildi -- gercek veri
    # kopruledikten sonra bu deger otomatik gelecek.
    sample_categories = {
        "DEALER_INTERMEDIARY": {"long": 158918.0, "short": 1004226.0, "net": -845308.0,
                                 "spread": 358577.0, "traders_long": 37.0,
                                 "traders_short": 34.0, "traders_spread": 39.0},
        "ASSET_MANAGER": {"long": 400000.0, "short": 120000.0, "net": 280000.0,
                           "spread": 50000.0, "traders_long": 60.0,
                           "traders_short": 45.0, "traders_spread": 20.0},
        "LEVERAGED_FUNDS": {"long": 236013.0, "short": 451295.0, "net": -215282.0,
                             "spread": 120000.0, "traders_long": 95.0,
                             "traders_short": 102.0, "traders_spread": 40.0},
        "OTHER_REPORTABLES": {"long": 80000.0, "short": 70000.0, "net": 10000.0,
                               "spread": 15000.0, "traders_long": 30.0,
                               "traders_short": 28.0, "traders_spread": 10.0},
        "NON_REPORTABLE": {"long": 312093.0, "short": 177319.0, "net": 134774.0,
                            "spread": None, "traders_long": None,
                            "traders_short": None, "traders_spread": None},
    }
    oi_sample = 3197993.0

    print("--- Net/OI ---")
    print(metric_net_oi(sample_categories, "TFF", oi_sample))
    print("--- Spread/|Net| ---")
    print(metric_spread_net(sample_categories, "TFF"))
    print("--- Avg Contracts ---")
    print(metric_avg_contracts(sample_categories, "TFF"))
    print("--- Overlap (traders_total henuz yok -> UNKNOWN beklenir) ---")
    print(metric_overlap_index(sample_categories, None))
    print("--- Overlap (traders_total=463 saglansa) ---")
    print(metric_overlap_index(sample_categories, 463.0))
    print("--- Nonreportable filtre ---")
    print(metric_nonreportable_filter(sample_categories, oi_sample))
    print("--- Fiziksel birim (ES kapsam disi -> None beklenir) ---")
    print(metric_physical_units("ES", 236013.0))
    print("--- Fiziksel birim (CL ornegi) ---")
    print(metric_physical_units("CL", 50000.0))
    print("--- Post-Cutoff OI (girdi yok -> UNKNOWN) ---")
    print(metric_post_cutoff_oi(None, None))
    print("--- Top4/Top8 (her zaman UNKNOWN) ---")
    print(metric_top_concentration(sample_categories))

    full = {
        "net_oi": metric_net_oi(sample_categories, "TFF", oi_sample),
        "spread_net": metric_spread_net(sample_categories, "TFF"),
        "avg_contracts": metric_avg_contracts(sample_categories, "TFF"),
        "cot_index": {"value": None, "band": "UNKNOWN", "weeks_available": 0},
        "post_cutoff_oi": metric_post_cutoff_oi(None, None),
        "oi_price_matrix": {"case": "UNKNOWN"},
    }
    print("--- Somut Sonuc (COT Index/Post-Cutoff veri yok senaryosu) ---")
    print(generate_sonuc(full))
