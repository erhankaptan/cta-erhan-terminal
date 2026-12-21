"""FAZ_B_3_TAZE_GIRIS_GATE_V1 birim testi.

Reis'in Faz B madde 3 talebi: "Taze Giris kapisi" -- zorunlu kosullar
saglanmadan (MM spread'i cozulurken veya spread/net orani siserken)
"Taze Giris" basilmayacak. Bu testler sources/cot_spread_interpreter.py'deki
compute_spread_signal()'in yeni taze_giris_gated/taze_giris_gate_reason
alanlarini dogrudan test eder -- yeni bir esik UYDURULMADI, sadece zaten var
olan compute_spread_unwinding_classification / compute_spread_to_net_trend
kategorik sonuclari kapi kosulu olarak kullanildi.
"""
import unittest

from sources.cot_spread_interpreter import compute_spread_signal


def _cat(long_, short_, spread, traders_spread=10):
    return {
        "long": long_, "short": short_, "spread": spread,
        "traders_spread": traders_spread,
    }


class TestFazB3TazeGirisGate(unittest.TestCase):
    def test_taze_giris_temiz_kapi_tetiklenmez(self):
        # Net artiyor + OI artiyor (TAZE_GIRIS) + spread ARTMIYOR (unwind yok)
        # + spread/net orani SABIT -- kapi tetiklenmemeli.
        now = {"LEVERAGED_FUNDS": _cat(1000, 200, 500)}   # net=800
        prev = {"LEVERAGED_FUNDS": _cat(900, 200, 500)}   # net=700, spread sabit
        out = compute_spread_signal(
            now, report_type="TFF", prev_categories=prev,
            oi_now=10000, oi_prev=9000,
        )
        self.assertEqual(out["net_oi_scenario"], "TAZE_GIRIS")
        self.assertFalse(out["taze_giris_gated"])
        self.assertIsNone(out["taze_giris_gate_reason"])

    def test_taze_giris_mm_cozulurken_kapi_tetiklenir(self):
        # Net artiyor + OI artiyor (TAZE_GIRIS matrisi) ama spread AZALIYOR
        # ve net DAHA NEGATIFE gidiyor -> unwinding_classification =
        # AGRESIF_AYI_PIYASASI -- kapi tetiklenmeli.
        now = {"LEVERAGED_FUNDS": _cat(100, 900, 300)}    # net=-800, spread=300
        prev = {"LEVERAGED_FUNDS": _cat(100, 800, 500)}   # net=-700, spread=500
        # NOT: _net_oi_scenario net_delta = -800 - (-700) = -100 (negatif) ->
        # bu TAZE_KISA_BASKISI veya KALDIRAC_AZALTMA matrisine dusebilir;
        # unwinding kosulunu ayri test ediyoruz, asagida net ARTAN bir
        # senaryo kurguluyoruz.
        now2 = {"LEVERAGED_FUNDS": _cat(900, 100, 300)}   # net=800, spread=300
        prev2 = {"LEVERAGED_FUNDS": _cat(900, 200, 500)}  # net=700, spread=500
        out = compute_spread_signal(
            now2, report_type="TFF", prev_categories=prev2,
            oi_now=10000, oi_prev=9000,
        )
        self.assertEqual(out["net_oi_scenario"], "TAZE_GIRIS")
        self.assertTrue(out["taze_giris_gated"])
        self.assertIn("MM_SPREAD_COZULUYOR", out["taze_giris_gate_reason"])

    def test_taze_giris_spread_net_orani_siserken_kapi_tetiklenir(self):
        # Net artiyor + OI artiyor (TAZE_GIRIS) + spread/net orani ARTIYOR
        # (spread_to_net trend=ARTIYOR) -- unwind yok ama spread sisiyor.
        # ratio_now = spread_now/|net_now|, ratio_prev = spread_prev/|net_prev|
        now = {"LEVERAGED_FUNDS": _cat(900, 100, 900)}    # net=800, spread=900 -> ratio=1.125
        prev = {"LEVERAGED_FUNDS": _cat(900, 200, 350)}   # net=700, spread=350 -> ratio=0.5
        out = compute_spread_signal(
            now, report_type="TFF", prev_categories=prev,
            oi_now=10000, oi_prev=9000,
        )
        self.assertEqual(out["net_oi_scenario"], "TAZE_GIRIS")
        self.assertTrue(out["taze_giris_gated"])
        self.assertEqual(out["taze_giris_gate_reason"], "SPREAD_NET_ORANI_SISIYOR")

    def test_diger_senaryolar_kapidan_etkilenmez(self):
        # KISA_KAPATMA senaryosu -- kapi mantigi SADECE TAZE_GIRIS/
        # TAZE_KISA_BASKISI icin calisir, digerlerinde hep False/None olmali.
        now = {"LEVERAGED_FUNDS": _cat(900, 100, 900)}    # net=800
        prev = {"LEVERAGED_FUNDS": _cat(700, 100, 350)}   # net=600
        out = compute_spread_signal(
            now, report_type="TFF", prev_categories=prev,
            oi_now=8000, oi_prev=9000,  # OI azaliyor -> KISA_KAPATMA
        )
        self.assertEqual(out["net_oi_scenario"], "KISA_KAPATMA")
        self.assertFalse(out["taze_giris_gated"])
        self.assertIsNone(out["taze_giris_gate_reason"])

    def test_veri_eksikse_fail_closed(self):
        out = compute_spread_signal({}, report_type="TFF", prev_categories=None)
        self.assertEqual(out["net_oi_scenario"], "VERI_YOK")
        self.assertFalse(out["taze_giris_gated"])
        self.assertIsNone(out["taze_giris_gate_reason"])


if __name__ == "__main__":
    unittest.main()
