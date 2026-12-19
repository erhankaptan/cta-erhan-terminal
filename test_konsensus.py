"""
KONSENSUS BIRIM TESTLERI (ADIM 4, Reis'in CTA ERHAN capraz denetimi)

Amac: sources/cot_interpreter.py::interpret() icindeki 3-kategori
konsensus siniflandirmasini (UYUMLU / KARISIK / CELISKILI) sabit/bilinen
girdilerle REGRESYON olarak dondurmek. YENI bir esik/formul ICAT
EDILMEDI -- mevcut "ayni yonde kac kategori" sayimi (len(set(directions)))
dogrulaniyor. P0 Madde 3'teki ("14/21 sapma") canli veri sorusunu COZMEZ
-- sadece fonksiyonun KENDI ic mantiginin dogru calistigini garanti eder.

Kullanim: python test_konsensus.py
Cikis kodu 0 = hepsi gecti, 1 = en az bir basarisizlik var.
"""

import sys

from sources.cot_interpreter import interpret

FAILS = []


def _check(name, condition, detail=""):
    status = "PASS" if condition else "FAIL"
    print(f"[{status}] {name}" + (f" -- {detail}" if detail and not condition else ""))
    if not condition:
        FAILS.append(name)


def test_tff_uyumlu():
    """TFF trio'su (Dealer/Asset Manager/Leveraged Funds) UCU DE ayni yonde -> UYUMLU."""
    cats = {
        "DEALER_INTERMEDIARY": {"long": 100, "short": 10},
        "ASSET_MANAGER": {"long": 200, "short": 20},
        "LEVERAGED_FUNDS": {"long": 300, "short": 30},
    }
    r = interpret(cats, report_type="TFF")
    _check("TFF: ucu de LONG -> UYUMLU", r["consensus"] == "UYUMLU", r["consensus"])


def test_tff_karisik():
    """TFF trio'sunda 2 ayni yon + 1 ters yon -> KARISIK."""
    cats = {
        "DEALER_INTERMEDIARY": {"long": 100, "short": 10},   # L
        "ASSET_MANAGER": {"long": 200, "short": 20},          # L
        "LEVERAGED_FUNDS": {"long": 10, "short": 300},        # S
    }
    r = interpret(cats, report_type="TFF")
    _check("TFF: 2 LONG + 1 SHORT -> KARISIK", r["consensus"] == "KARISIK", r["consensus"])


def test_tff_celiskili():
    """TFF trio'sunda uc kategori de FARKLI yon (L, S, FLAT) -> CELISKILI."""
    cats = {
        "DEALER_INTERMEDIARY": {"long": 100, "short": 10},   # L
        "ASSET_MANAGER": {"long": 10, "short": 300},          # S
        "LEVERAGED_FUNDS": {"long": 50, "short": 50},         # F (net=0)
    }
    r = interpret(cats, report_type="TFF")
    _check("TFF: L+S+FLAT -> CELISKILI", r["consensus"] == "CELISKILI", r["consensus"])


def test_disagg_uyumlu():
    """DISAGG trio'su (Producer/Swap Dealer/Managed Money) ucu de ayni yonde -> UYUMLU."""
    cats = {
        "PRODUCER_MERCHANT": {"long": 100, "short": 10},
        "SWAP_DEALER": {"long": 200, "short": 20},
        "MANAGED_MONEY": {"long": 300, "short": 30},
    }
    r = interpret(cats, report_type="DISAGG")
    _check("DISAGG: ucu de LONG -> UYUMLU", r["consensus"] == "UYUMLU", r["consensus"])


def main():
    test_tff_uyumlu()
    test_tff_karisik()
    test_tff_celiskili()
    test_disagg_uyumlu()
    print("-" * 60)
    if FAILS:
        print(f"SONUC: {len(FAILS)} test basarisiz: {FAILS}")
        sys.exit(1)
    print("SONUC: Tum Konsensus birim testleri gecti.")
    sys.exit(0)


if __name__ == "__main__":
    main()
