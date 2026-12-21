# sources/cot_interpreter.py
"""COT yorumlama motoru (5 kategori -> yon, momentum, konsensus, non-reportable)."""
from __future__ import annotations
from typing import Any, Dict, Optional

PRIMARY_BY_TYPE = {
    "TFF": "LEVERAGED_FUNDS",
    "DIS": "MANAGED_MONEY",
}

TFF_CATEGORIES = [
    "DEALER_INTERMEDIARY",
    "ASSET_MANAGER",
    "LEVERAGED_FUNDS",
    "OTHER_REPORTABLES",
    "NON_REPORTABLE",
]
DIS_CATEGORIES = [
    "PRODUCER_MERCHANT",
    "SWAP_DEALER",
    "MANAGED_MONEY",
    "OTHER_REPORTABLE",
    "NON_REPORTABLE",
]


def _net(cat: Optional[Dict[str, Any]]) -> int:
    if not cat:
        return 0
    net = cat.get("net")
    if net is not None:
        try:
            return int(net)
        except (TypeError, ValueError):
            pass
    long_v = cat.get("long") or 0
    short_v = cat.get("short") or 0
    try:
        return int(long_v) - int(short_v)
    except (TypeError, ValueError):
        return 0


def interpret(
    categories: Dict[str, Dict[str, Any]],
    *,
    report_type: str = "TFF",
    prev_categories: Optional[Dict[str, Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    primary_cat = PRIMARY_BY_TYPE.get(report_type.upper(), "LEVERAGED_FUNDS")
    primary_net = _net(categories.get(primary_cat))

    if primary_net > 0:
        cot_yon = "YUKSELIS"
    elif primary_net < 0:
        cot_yon = "DUSUS"
    else:
        cot_yon = "NOTR"

    change_by_category: Dict[str, int] = {}
    # EKLENDI (2026-12-08, Reis talebi -- kategori tablosunda brut
    # Long/Short degisimi): ESKIDEN sadece Net degisimi hesaplaniyordu.
    # AYNI prev_categories karsilastirma yontemiyle (yeni bir kural/esik
    # UYDURULMADI), Long ve Short icin de simetrik olarak ekleniyor.
    # Veri eksikse (long/short None) o kategori icin deger yazilmaz
    # (fail-closed, 0 ile doldurulmaz).
    long_change_by_category: Dict[str, int] = {}
    short_change_by_category: Dict[str, int] = {}
    if prev_categories:
        for cat_name in categories.keys():
            new_net = _net(categories.get(cat_name))
            old_net = _net(prev_categories.get(cat_name))
            change_by_category[cat_name] = new_net - old_net

            new_cat = categories.get(cat_name) or {}
            old_cat = prev_categories.get(cat_name) or {}
            new_long = new_cat.get("long")
            old_long = old_cat.get("long")
            if new_long is not None and old_long is not None:
                long_change_by_category[cat_name] = new_long - old_long
            new_short = new_cat.get("short")
            old_short = old_cat.get("short")
            if new_short is not None and old_short is not None:
                short_change_by_category[cat_name] = new_short - old_short

    primary_change = change_by_category.get(primary_cat, 0)

    # FAZ_B_5_NET_ARITMETIK_CELISKI_V1 (Reis talebi, Faz B madde 5 -- "Metin-veri
    # tutarliligi": alt ozet cumleleri ham ΔL/ΔS/ΔNet ISARETLERIYLE
    # celismeyecek; SI/Silver'da daha once gorulen somut senaryo: _net()
    # ONCELIKLE kaynagin kendi raporladigi "net" alanini kullanir (satir
    # ~30), bu alan herhangi bir nedenle Long-Short'tan SAPARSA, ΔNet
    # (change_by_category, "net" alanindan) ile ham ΔLong-ΔShort farkli
    # ISARET verebilir -- ekrandaki/rapordaki "yon/momentum" metni o zaman
    # ham L/S degisimiyle CELISIR. YENI bir esik UYDURULMADI -- zaten
    # hesaplanmis long_change_by_category/short_change_by_category ile
    # SADECE ISARET karsilastirmasi yapiliyor (kucuk yuvarlama farklarini
    # degil, GERCEK yon celiskisini yakalamak icin).
    net_change_raw = None
    net_arithmetic_conflict = False
    if primary_cat in long_change_by_category and primary_cat in short_change_by_category:
        net_change_raw = long_change_by_category[primary_cat] - short_change_by_category[primary_cat]
        if primary_change != 0 and net_change_raw != 0:
            if (primary_change > 0) != (net_change_raw > 0):
                net_arithmetic_conflict = True

    if primary_net > 0 and primary_change > 0:
        momentum = "GUCLENIYOR"
    elif primary_net < 0 and primary_change < 0:
        momentum = "GUCLENIYOR"
    elif primary_change != 0:
        momentum = "ZAYIFLIYOR"
    else:
        momentum = "SABIT"

    if report_type.upper() == "TFF":
        trio = ["DEALER_INTERMEDIARY", "ASSET_MANAGER", "LEVERAGED_FUNDS"]
    else:
        trio = ["PRODUCER_MERCHANT", "SWAP_DEALER", "MANAGED_MONEY"]

    directions = []
    for c in trio:
        n = _net(categories.get(c))
        if n > 0:
            directions.append("L")
        elif n < 0:
            directions.append("S")
        else:
            directions.append("F")

    if len(set(directions)) == 1:
        consensus = "UYUMLU"
    elif len(set(directions)) == 2:
        consensus = "KARISIK"
    else:
        consensus = "CELISKILI"

    nr_net = _net(categories.get("NON_REPORTABLE"))
    nr_change = change_by_category.get("NON_REPORTABLE", 0)

    if abs(nr_net) < 1000 and nr_change == 0:
        non_reportable = "YOK"
    elif nr_net > 0 and nr_change > 0:
        non_reportable = "TERS_INDIKATOR_UYARI_ASIRI_IYIMSER"
    elif nr_net < 0 and nr_change < 0:
        non_reportable = "TERS_INDIKATOR_UYARI_ASIRI_KOTUMSER"
    elif nr_net > 0:
        non_reportable = "TERS_INDIKATOR_UYARI_POZITIF"
    elif nr_net < 0:
        non_reportable = "TERS_INDIKATOR_UYARI_NEGATIF"
    else:
        non_reportable = "NOTR"

    if primary_net > 0 and momentum == "GUCLENIYOR":
        primary_signal = "BULLISH"
    elif primary_net < 0 and momentum == "GUCLENIYOR":
        primary_signal = "BEARISH"
    elif primary_net > 0:
        primary_signal = "WEAK_BULLISH"
    elif primary_net < 0:
        primary_signal = "WEAK_BEARISH"
    else:
        primary_signal = "NEUTRAL"

    net_by_category = {c: _net(categories.get(c)) for c in categories.keys()}

    return {
        "cot_yon": cot_yon,
        "momentum": momentum,
        "consensus": consensus,
        "non_reportable": non_reportable,
        "primary_signal": primary_signal,
        "primary_category": primary_cat,
        "net_by_category": net_by_category,
        "change_by_category": change_by_category,
        "long_change_by_category": long_change_by_category,
        "short_change_by_category": short_change_by_category,
        "net_change_raw": net_change_raw,
        "net_arithmetic_conflict": net_arithmetic_conflict,
    }


def all_category_names(report_type: str) -> list:
    if report_type.upper() == "TFF":
        return list(TFF_CATEGORIES)
    return list(DIS_CATEGORIES)


# EKLENDI (2026-12-08, Reis talebi -- "kurumsal ayrisma ozeti"):
# Reis'in ornek verdigi iki esleme (TFF: Asset Manager vs Leveraged
# Funds; DIS: Managed Money vs Producer/Merchant+Swap Dealer -- ikisi
# birlikte "ticari/hedger" tarafi sayilir) birebir kullanilir, yeni bir
# esik/format UYDURULMAZ -- sadece net yonlerin (L/S/F) karsilastirilmasi.
def interpret_institutional_divergence(
    categories: Dict[str, Dict[str, Any]],
    *,
    report_type: str = "TFF",
) -> Dict[str, Any]:
    def _dir(n: int) -> str:
        if n > 0:
            return "L"
        if n < 0:
            return "S"
        return "F"

    if report_type.upper() == "TFF":
        group_a_name = "Asset Manager"
        group_b_name = "Leveraged Funds"
        net_a = _net(categories.get("ASSET_MANAGER"))
        net_b = _net(categories.get("LEVERAGED_FUNDS"))
    else:
        group_a_name = "Managed Money"
        group_b_name = "Producer/Merchant + Swap Dealer"
        net_a = _net(categories.get("MANAGED_MONEY"))
        net_b = _net(categories.get("PRODUCER_MERCHANT")) + _net(categories.get("SWAP_DEALER"))

    dir_a, dir_b = _dir(net_a), _dir(net_b)

    if dir_a == "F" or dir_b == "F":
        status = "NOTR"
    elif dir_a == dir_b:
        status = "UYUMLU"
    else:
        status = "ZITLASMA"

    return {
        "group_a_name": group_a_name,
        "group_b_name": group_b_name,
        "net_a": net_a,
        "net_b": net_b,
        "dir_a": dir_a,
        "dir_b": dir_b,
        "status": status,
    }