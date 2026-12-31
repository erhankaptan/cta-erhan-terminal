# test_faz_a4_stale_data_banner.py
"""FAZ_A_4_STALE_DATA_BANNER_V1 testi.

scripts/send_weekly_cot_report.py::_build_stale_data_banner_lines() --
rapor basligina CFTC kesim tarihi + STALE_COT uyarisini ekleyen SAF
(yan etkisiz) fonksiyon. Yeni bir esik UYDURULMADI -- COT_FRESH_HOURS=48
zaten core/signal_engine.py'de tanimli, burada sadece ZATEN hesaplanmis
olan STALE_COT etiketi (km_status_tags) ve report_date alanlari okunuyor.
"""
import unittest

from scripts.send_weekly_cot_report import _build_stale_data_banner_lines


class TestFazA4StaleDataBanner(unittest.TestCase):
    def test_tek_report_date_stale_yok(self):
        current = {
            "ES": {"report_date": "2026-12-16", "km_status_tags": []},
            "GC": {"report_date": "2026-12-16", "km_status_tags": ["PARTIAL:EWMA"]},
        }
        lines = _build_stale_data_banner_lines(current)
        self.assertEqual(len(lines), 1)
        self.assertIn("2026-12-16", lines[0])
        self.assertIn("CFTC Kesim Tarihi", lines[0])

    def test_farkli_report_date_araligi_gosterilir(self):
        current = {
            "ES": {"report_date": "2026-12-16", "km_status_tags": []},
            "GC": {"report_date": "2026-12-09", "km_status_tags": []},
        }
        lines = _build_stale_data_banner_lines(current)
        # FAZ_1_KARMA_KESIM_OZET_V1 (Reis onayi, 2026-12-31 -- Madde 2):
        # farkli report_date araligi artik ayrica bir KARMA KESIM ozet
        # satiri da uretiyor (GC eski kesimde kaliyor) -- 1 degil 2 satir.
        self.assertEqual(len(lines), 2)
        self.assertIn("2026-12-09", lines[0])
        self.assertIn("2026-12-16", lines[0])
        self.assertIn("KARMA KESİM", lines[1])
        self.assertIn("GC", lines[1])

    def test_karma_kesim_ozet_satiri_eklendi(self):
        # FAZ_1_KARMA_KESIM_OZET_V1 (Reis onayi, 2026-12-31 -- Madde 2):
        # report_date'i raporun GENEL en guncel kesiminden (max) geride
        # kalan urunler artik ayrica N/toplam + liste olarak ozetleniyor
        # -- STALE_COT bayragi hic gerekmiyor, sadece report_date farki.
        current = {
            "ES": {"report_date": "2026-12-16", "km_status_tags": []},
            "NQ": {"report_date": "2026-12-16", "km_status_tags": []},
            "CL": {"report_date": "2026-12-16", "km_status_tags": []},
            "GC": {"report_date": "2026-12-16", "km_status_tags": []},
            "RTY": {"report_date": "2026-12-28", "km_status_tags": []},
        }
        lines = _build_stale_data_banner_lines(current)
        self.assertEqual(len(lines), 2)
        self.assertIn("KARMA KESİM", lines[1])
        self.assertIn("4/5", lines[1])
        for kod in ("ES", "NQ", "CL", "GC"):
            self.assertIn(kod, lines[1])
        self.assertNotIn("RTY", lines[1])

    def test_karma_kesim_ozeti_tum_urunler_ayni_kesimdeyse_cikmaz(self):
        current = {
            "ES": {"report_date": "2026-12-16", "km_status_tags": []},
            "GC": {"report_date": "2026-12-16", "km_status_tags": ["PARTIAL:EWMA"]},
        }
        lines = _build_stale_data_banner_lines(current)
        self.assertEqual(len(lines), 1)

    def test_stale_cot_urunu_banner_a_dusuyor(self):
        current = {
            "ES": {"report_date": "2026-12-16", "km_status_tags": []},
            "MCL": {"report_date": "2026-12-16", "km_status_tags": ["STALE_COT"]},
        }
        lines = _build_stale_data_banner_lines(current)
        self.assertEqual(len(lines), 2)
        self.assertIn("STALE_DATA", lines[1])
        self.assertIn("MCL", lines[1])
        self.assertNotIn("ES,", lines[1])
        self.assertNotIn(": ES", lines[1])

    def test_report_date_hic_yoksa_veri_yok(self):
        current = {"ES": {"report_date": None, "km_status_tags": []}}
        lines = _build_stale_data_banner_lines(current)
        self.assertEqual(lines, ["\U0001F4C5 CFTC Kesim Tarihi: Veri Yok"])

    def test_bos_current_cokmez(self):
        lines = _build_stale_data_banner_lines({})
        self.assertEqual(len(lines), 1)
        self.assertIn("Veri Yok", lines[0])


if __name__ == "__main__":
    unittest.main()
