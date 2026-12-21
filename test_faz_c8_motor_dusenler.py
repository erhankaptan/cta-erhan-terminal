"""
FAZ_C_8_PROXY_DUSENLER_V1 -- Reis onayli, Faz C madde 8.

scripts/send_report.py::_motor_tabanli_state() artik motor_kullanildi_mi
False oldugunda bir "dusme_sebebi" de donduruyor (HATA / SKOR_YOK /
MOTOR_KULLANILAMIYOR / COT_YOK), build_message()'daki "X/Y uretildi"
sayacinin (Y-X)'ini olusturan kodlarin fail-closed tek satirlik ozetini
beslemek icin. Bu testler SADECE bu pure fonksiyonun dogru sebep etiketini
dondurdugunu dogrular -- uydurma yok, yeni bir esik/kategori eklenmedi,
var olan fallback dallarina birer isim verildi.
"""
import os
import sys
import unittest
from unittest.mock import patch

os.environ.setdefault("CTA_ERHAN_PROJECT_ROOT", "/tmp/cta_erhan_test_root")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from scripts import send_report  # noqa: E402


class TestFazC8MotorDusenler(unittest.TestCase):
    def test_hata_exception_firlarsa(self):
        """_karar_motoru_hesapla() exception firlatirsa -> dusme_sebebi='HATA'."""
        with patch.object(send_report, "KARAR_MOTORU_AVAILABLE", True), \
             patch.object(send_report, "_karar_motoru_hesapla", side_effect=RuntimeError("boom")):
            state, score, kullanildi, sebep = send_report._motor_tabanli_state(
                "SI", 0.3, 5, 0.6, 0.1, {"SI"}
            )
        self.assertFalse(kullanildi)
        self.assertEqual(sebep, "HATA")

    def test_skor_yok_final_score_none(self):
        """Motor calisir ama final_score None donerse -> dusme_sebebi='SKOR_YOK'."""
        with patch.object(send_report, "KARAR_MOTORU_AVAILABLE", True), \
             patch.object(send_report, "_karar_motoru_hesapla", return_value={"final_score": None}):
            state, score, kullanildi, sebep = send_report._motor_tabanli_state(
                "GC", 0.3, 5, 0.6, 0.1, {"GC"}
            )
        self.assertFalse(kullanildi)
        self.assertEqual(sebep, "SKOR_YOK")

    def test_motor_kullanilamiyor_global_devre_disi(self):
        """KARAR_MOTORU_AVAILABLE=False (import basarisiz) -> dusme_sebebi='MOTOR_KULLANILAMIYOR'."""
        with patch.object(send_report, "KARAR_MOTORU_AVAILABLE", False):
            state, score, kullanildi, sebep = send_report._motor_tabanli_state(
                "ES", 0.3, 5, 0.6, 0.1, {"ES"}
            )
        self.assertFalse(kullanildi)
        self.assertEqual(sebep, "MOTOR_KULLANILAMIYOR")

    def test_cot_yok_kod_cot_available_disinda(self):
        """code cot_available_codes icinde degilse -> dusme_sebebi='COT_YOK'."""
        with patch.object(send_report, "KARAR_MOTORU_AVAILABLE", True):
            state, score, kullanildi, sebep = send_report._motor_tabanli_state(
                "ZW", 0.3, 5, 0.6, 0.1, {"GC", "SI"}
            )
        self.assertFalse(kullanildi)
        self.assertEqual(sebep, "COT_YOK")

    def test_basarili_motor_cagrisi_sebep_none(self):
        """Motor basariyla calisirsa -> motor_kullanildi=True VE dusme_sebebi=None."""
        with patch.object(send_report, "KARAR_MOTORU_AVAILABLE", True), \
             patch.object(send_report, "_karar_motoru_hesapla",
                          return_value={"final_score": 0.5, "is_conflict": False}):
            state, score, kullanildi, sebep = send_report._motor_tabanli_state(
                "NQ", 0.3, 5, 0.6, 0.1, {"NQ"}
            )
        self.assertTrue(kullanildi)
        self.assertIsNone(sebep)
        self.assertEqual(state, "BULLISH")

    def test_insufficient_evidence_sebep_none(self):
        """Evidence yoksa (INSUFFICIENT) zaten sayaca girmeyen bir dal -- sebep None kalmali."""
        state, score, kullanildi, sebep = send_report._motor_tabanli_state(
            "6J", 0.0, 0, 0.0, 0.0, {"6J"}
        )
        self.assertEqual(state, "INSUFFICIENT")
        self.assertFalse(kullanildi)
        self.assertIsNone(sebep)


if __name__ == "__main__":
    unittest.main(verbosity=2)
