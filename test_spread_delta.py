"""
SPREAD DELTA BIRIM TESTLERI (ADIM 4, Reis'in CTA ERHAN capraz denetimi)

Amac: sources/cot_spread_interpreter.py::compute_spread_signal() icindeki
oncelik zincirini (DEGISIM -> TRADER_SAYISI -> OI_YUZDESI -> VERI_YOK)
sabit/bilinen girdilerle REGRESYON olarak dondurmek. YENI bir esik/formul
ICAT EDILMEDI -- sadece mevcut, zaten calisan mantigin beklenen ciktisi
sabitleniyor, boylece ileride biri bu zinciri kazayla degistirirse test
kirilir.

Kullanim: python test_spread_delta.py
Cikis kodu 0 = hepsi gecti, 1 = en az bir basarisizlik var.
"""

import sys

from sources.cot_spread_interpreter import compute_spread_signal

FAILS = []


def _check(name, condition, detail=""):
    status = "PASS" if condition else "FAIL"
    print(f"[{status}] {name}" + (f" -- {detail}" if detail and not condition else ""))
    if not condition:
        FAILS.append(name)


def test_degisim_oncelikli():
    """spread + spread_prev varsa -> DEGISIM, fark doğru hesaplanmalı."""
    now = {"LEVERAGED_FUNDS": {"long": 100, "short": 50, "spread": 500, "traders_spread": 10}}
    prev = {"LEVERAGED_FUNDS": {"long": 90, "short": 55, "spread": 400, "traders_spread": 9}}
    r = compute_spread_signal(now, report_type="TFF", prev_categories=prev)
    _check("DEGISIM secilmeli (spread+spread_prev mevcut)", r["used_metric"] == "DEGISIM", r["used_metric"])
    _check("spread_change = 500-400 = 100", r["spread_change"] == 100, r["spread_change"])


def test_trader_sayisi_fallback():
    """spread/spread_prev yoksa ama traders_spread cifti varsa -> TRADER_SAYISI."""
    now = {"LEVERAGED_FUNDS": {"long": 100, "short": 50, "traders_spread": 12}}
    prev = {"LEVERAGED_FUNDS": {"long": 90, "short": 55, "traders_spread": 9}}
    r = compute_spread_signal(now, report_type="TFF", prev_categories=prev)
    _check("TRADER_SAYISI'na dusmeli (spread yok, traders_spread var)", r["used_metric"] == "TRADER_SAYISI", r["used_metric"])
    _check("traders_spread_change = 12-9 = 3", r["traders_spread_change"] == 3, r["traders_spread_change"])


def test_oi_yuzdesi_fallback():
    """spread/traders_spread degisimi yoksa ama spread_now+oi_now varsa -> OI_YUZDESI."""
    now = {"LEVERAGED_FUNDS": {"long": 100, "short": 50, "spread": 500}}
    r = compute_spread_signal(now, report_type="TFF", prev_categories=None, oi_now=10000)
    _check("OI_YUZDESI'ne dusmeli (prev yok ama oi_now var)", r["used_metric"] == "OI_YUZDESI", r["used_metric"])


def test_veri_yok_fail_closed():
    """Hicbir onceki/oi verisi yoksa -> VERI_YOK (fail-closed, uydurma deger yok)."""
    now = {"LEVERAGED_FUNDS": {"long": 100, "short": 50, "spread": 500}}
    r = compute_spread_signal(now, report_type="TFF", prev_categories=None, oi_now=None)
    _check("VERI_YOK donmeli (prev/oi hicbiri yok)", r["used_metric"] == "VERI_YOK", r["used_metric"])
    _check("spread_change None olmali", r["spread_change"] is None, r["spread_change"])


def main():
    test_degisim_oncelikli()
    test_trader_sayisi_fallback()
    test_oi_yuzdesi_fallback()
    test_veri_yok_fail_closed()
    print("-" * 60)
    if FAILS:
        print(f"SONUC: {len(FAILS)} test basarisiz: {FAILS}")
        sys.exit(1)
    print("SONUC: Tum Spread Delta birim testleri gecti.")
    sys.exit(0)


if __name__ == "__main__":
    main()
