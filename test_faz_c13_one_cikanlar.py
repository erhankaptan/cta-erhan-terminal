"""
FAZ_C_13_ONE_CIKANLAR_V1 birim testi.

Reis'in Faz C madde 13 talebi: "Öne Çıkanlar" üst özeti -- Konsensüs
Uyumlu + |OI Δ| >= %10 olan ürünler. scripts/send_weekly_cot_report.py
icindeki _oi_delta_pct / _build_one_cikanlar_lines fonksiyonlarini test
eder.
"""
import unittest
import sys

sys.path.insert(0, ".")

from scripts.send_weekly_cot_report import _oi_delta_pct, _build_one_cikanlar_lines


def _p(code, consensus, oi_change, oi_prev):
    return {"code": code, "consensus": consensus, "oi_change": oi_change, "oi_prev": oi_prev}


class TestFazC13OneCikanlar(unittest.TestCase):
    def test_oi_delta_pct_hesabi(self):
        self.assertAlmostEqual(_oi_delta_pct(_p("ES", "UYUMLU", 1000, 10000)), 10.0)
        self.assertIsNone(_oi_delta_pct(_p("ES", "UYUMLU", None, 10000)))
        self.assertIsNone(_oi_delta_pct(_p("ES", "UYUMLU", 1000, 0)))

    def test_esik_altinda_filtrelenir(self):
        current = {"ES": _p("ES", "UYUMLU", 500, 10000)}  # %5
        self.assertEqual(_build_one_cikanlar_lines(current), [])

    def test_uyumlu_degilse_filtrelenir(self):
        current = {"GC": _p("GC", "KARISIK", 2000, 10000)}  # %20 ama uyumlu degil
        self.assertEqual(_build_one_cikanlar_lines(current), [])

    def test_kosullari_saglayan_listelenir(self):
        current = {
            "RTY": _p("RTY", "UYUMLU", 1500, 10000),   # %15
            "CL": _p("CL", "UYUMLU", -3000, 10000),    # %-30
            "NG": _p("NG", "UYUMLU", 200, 10000),       # %2, esik alti
        }
        out = _build_one_cikanlar_lines(current)
        self.assertTrue(any("CL" in line for line in out))
        self.assertTrue(any("RTY" in line for line in out))
        self.assertFalse(any("NG" in line for line in out))
        # Buyukten kucuge siralanmali: CL (%30) RTY'den (%15) once gelmeli.
        cl_idx = next(i for i, l in enumerate(out) if "CL" in l)
        rty_idx = next(i for i, l in enumerate(out) if "RTY" in l)
        self.assertLess(cl_idx, rty_idx)

    def test_hic_aday_yoksa_bos_liste(self):
        self.assertEqual(_build_one_cikanlar_lines({}), [])


if __name__ == "__main__":
    unittest.main()
