"""
FAZ_B_5_NET_ARITMETIK_CELISKI_V1 birim testleri.

Reis'in Faz B madde 5 talebi ("Metin-veri tutarliligi"): alt ozet
cumleleri (yon/momentum) ham DeltaL/DeltaS/DeltaNet isaretleriyle
celismeyecek; celiskide uyar/kilitle. Somut senaryo SI (Silver) idi:
sources/cot_interpreter.py::_net() ONCELIKLE kaynagin "net" alanini
kullanir (Long-Short'u degil), bu alan herhangi bir nedenle sapabilir.

Bu dosya iki katmani test eder:
  A) sources/cot_interpreter.py::interpret() -- isaret celiskisi tespiti
     dogrudan categories sozlugu uzerinden.
  B) core/signal_engine.py::calculate_signal() -- celiski tetiklendiginde
     STALE_COT/HARD_LOCK_VARIANT/KOR_NOKTA ile AYNI disiplinde BEKLE'ye
     kilitlenmesi (ayni ADIM0 cot_based zorlama deseni).

sys.exit(0/1) pattern (diger Faz testleriyle tutarli degil ama bu
dosyada A katmani icin unittest, B katmani icin eski sys.exit deseni
karisik kullaniliyor -- iki ayri TestCase/blok olarak).
"""
import sys
import unittest
from datetime import datetime, timezone, timedelta
from unittest.mock import patch

sys.path.insert(0, ".")

from sources.cot_interpreter import interpret
from core.signal_engine import calculate_signal


def _cat(long_, short_, net=None):
    c = {"long": long_, "short": short_}
    if net is not None:
        c["net"] = net
    return c


class TestInterpretNetArithmeticConflict(unittest.TestCase):
    def test_tutarli_veri_celiski_yok(self):
        # net alani Long-Short ile BIREBIR tutarli -- celiski olmamali.
        now = {"LEVERAGED_FUNDS": _cat(1000, 500, net=500)}
        prev = {"LEVERAGED_FUNDS": _cat(900, 500, net=400)}
        out = interpret(now, report_type="TFF", prev_categories=prev)
        self.assertEqual(out["net_change_raw"], 100)  # (1000-900)-(500-500)
        self.assertFalse(out["net_arithmetic_conflict"])

    def test_si_senaryosu_net_alani_sapmis_celiski_tetiklenir(self):
        # Ham Long/Short DUSUYOR (short daha az dusuyor, net negatife
        # gitmeli) ama kaynagin raporladigi "net" alani YANLISLIKLA
        # POZITIF artiyor goruniyor -- isaret celiskisi.
        now = {"LEVERAGED_FUNDS": _cat(800, 700, net=50)}    # ham: 800-700=100, ama "net" alani 50
        prev = {"LEVERAGED_FUNDS": _cat(900, 750, net=-20)}  # ham: 900-750=150, "net" alani -20
        # change_by_category (net alanindan): 50 - (-20) = +70 (pozitif)
        # net_change_raw (ham L-S): (800-900) - (700-750) = -100 - (-50) = -50 (negatif)
        out = interpret(now, report_type="TFF", prev_categories=prev)
        self.assertEqual(out["net_change_raw"], -50)
        self.assertTrue(out["net_arithmetic_conflict"])

    def test_veri_eksikse_fail_closed(self):
        out = interpret({"LEVERAGED_FUNDS": _cat(1000, 500)}, report_type="TFF", prev_categories=None)
        self.assertIsNone(out["net_change_raw"])
        self.assertFalse(out["net_arithmetic_conflict"])


# ════════════════════════════════════════════════════════════════════
# B) signal_engine.py kilit entegrasyonu -- ADIM0/FAZ_A_3 ile ayni
#    FakePool + cot_based zorlama deseni.
# ════════════════════════════════════════════════════════════════════

passed = 0
failed = 0


def check(name, cond):
    global passed, failed
    if cond:
        print(f"[PASS] {name}")
        passed += 1
    else:
        print(f"[FAIL] {name}")
        failed += 1


class FakePool:
    def __init__(self, evidences_by_product):
        self._by_product = evidences_by_product

    def get_evidence_for_product(self, product):
        return self._by_product.get(product.upper().strip(), [])


def _fresh_record(net_arithmetic_conflict):
    return {
        "source_type": "COT",
        "published_at": (datetime.now(timezone.utc) - timedelta(hours=1)).strftime("%Y-%m-%d"),
        "metadata": {
            "categories": {"LEVERAGED_FUNDS": {"long": 1000, "short": 500}},
            "interpreter": {
                "momentum": "SABIT", "consensus": "UYUMLU", "non_reportable": "YOK",
                "net_arithmetic_conflict": net_arithmetic_conflict,
            },
            "spread_interpreter": {"used_metric": "DEGISIM", "spread_score": 0.42},
            "open_interest": 100000,
            "variant_conflict": False,
        },
    }


_COT_BASED_MOCKS = dict(
    radar=patch("core.signal_engine.get_radar_score", return_value=0.0),
    tickmill=patch("core.signal_engine.get_tickmill_score", return_value=0.0),
    trend=patch("core.signal_engine.get_trend_data", return_value={
        "score": 0.0, "direction": "NOTR", "persistence": 0,
        "freshness": "UNAVAILABLE", "age_hours": 999}),
)


def _with_cot_based(fn):
    with _COT_BASED_MOCKS["radar"], _COT_BASED_MOCKS["tickmill"], _COT_BASED_MOCKS["trend"]:
        return fn()


with patch("sources.evidence_pool.global_evidence_pool", FakePool({"SI": [_fresh_record(True)]})), \
     patch("sources.cme_oi_loader.get_latest_oi", return_value=None), \
     patch("sources.cme_oi_loader.is_rollover_in_progress", return_value=None):
    sig = _with_cot_based(lambda: calculate_signal("SI"))
    check("celiski tetiklendi -> signal BEKLE", sig["signal"] == "BEKLE")
    check("celiski tetiklendi -> status_tags NET_ARITMETIK_CELISKI icerir",
          "NET_ARITMETIK_CELISKI" in sig["status_tags"])
    check("celiski tetiklendi -> contract_check.status_tags da icerir",
          "NET_ARITMETIK_CELISKI" in sig["contract_check"]["status_tags"])

with patch("sources.evidence_pool.global_evidence_pool", FakePool({"SI": [_fresh_record(False)]})), \
     patch("sources.cme_oi_loader.get_latest_oi", return_value=None), \
     patch("sources.cme_oi_loader.is_rollover_in_progress", return_value=None):
    sig = _with_cot_based(lambda: calculate_signal("SI"))
    check("celiski yok -> NET_ARITMETIK_CELISKI YOK", "NET_ARITMETIK_CELISKI" not in sig["status_tags"])


if __name__ == "__main__":
    print("-" * 60)
    _runner_result = unittest.main(exit=False, verbosity=0)
    unit_failed = not _runner_result.result.wasSuccessful()
    print(f"SONUC (B blogu): {passed} PASS, {failed} FAIL")
    sys.exit(1 if (failed or unit_failed) else 0)
