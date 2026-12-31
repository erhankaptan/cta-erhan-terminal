# test_paket2_cekirdek7_durum.py
"""PAKET_2_CEKIRDEK_7_DURUM_V1 testleri (Reis onayi -- 2026-12-31,
Paket 2 / Secenek A: "mail uzun olabilir, yeter ki faydali olsun").

scripts/send_weekly_cot_report.py::_build_core_legs_status_lines() --
Reis'in kendi belirledigi 7 "cekirdek bacak" (ES, NQ, CL, NG, GC, SI,
DX) icin tek satirlik hizli-bakis durum tablosu. SAF (yan etkisiz)
fonksiyon, gercek dosya/ag erisimi gerektirmiyor.

Bu bolum MEVCUT tam urun kartlarinin YERINE GECMEZ (kayipsiz budama) --
build_weekly_message()/_build_top_lines() zaten degismeden calismaya
devam eder, bu testler SADECE yeni eklenen bolumu dogrular.
"""
import unittest

from scripts.send_weekly_cot_report import (
    CEKIRDEK_7_BACAK,
    _build_core_legs_status_lines,
)


def _urun(**overrides):
    base = {
        "stars": 3,
        "trend": "ARTIYOR",
        "cot_yon": "YUKSELIS",
        "consensus": "UYUMLU",
        "report_date": "2026-12-28",
        "km_signal": "AL",
        "locked_penalty_applied": False,
        "km_status_tags": [],
    }
    base.update(overrides)
    return base


class TestCekirdek7Liste(unittest.TestCase):
    def test_liste_reisin_verdigi_7_bacak(self):
        # Reis'in kendi 2026-12-31 talimatindaki liste BIREBIR -- yeni
        # bir secim UYDURULMADI.
        self.assertEqual(CEKIRDEK_7_BACAK, ["ES", "NQ", "CL", "NG", "GC", "SI", "DX"])


class TestCekirdek7DurumSatirlari(unittest.TestCase):
    def test_bos_current_hepsi_veri_yok(self):
        lines = _build_core_legs_status_lines({})
        joined = "\n".join(lines)
        for code in CEKIRDEK_7_BACAK:
            self.assertIn(f"{code}</b>: Veri Yok", joined)

    def test_baslik_satiri_var(self):
        lines = _build_core_legs_status_lines({})
        self.assertIn("ÇEKİRDEK-7 DURUMU", lines[0])

    def test_tum_7_bacak_mevcutsa_veri_yok_cikmaz(self):
        # NOT: satirlar _buyuk() sentinel karakterleriyle sarilir (bkz.
        # _format_product_lines'daki ayni desen) -- bu yuzden "<b>{kod}</b>"
        # BIREBIR aranmaz, kodun satirda GECTIGI ve o satirin "Veri Yok"
        # OLMADIGI kontrol edilir.
        current = {code: _urun() for code in CEKIRDEK_7_BACAK}
        lines = _build_core_legs_status_lines(current)
        for code in CEKIRDEK_7_BACAK:
            satir = next(l for l in lines[1:] if code in l)
            self.assertNotIn("Veri Yok", satir)

    def test_kilitli_urun_kilit_rozetiyle_gorunur(self):
        current = {"ES": _urun(locked_penalty_applied=True, km_status_tags=["TREND_CELISKI_HARD"])}
        lines = _build_core_legs_status_lines(current)
        # lines[0] baslik satiri (orada da "ES" geciyor, baslik 7
        # bacagin adini sayiyor) -- veri satirlari lines[1:] icinde.
        es_satiri = next(l for l in lines[1:] if "ES" in l)
        self.assertIn("🔒 KİLİTLİ", es_satiri)

    def test_stale_cot_bayragi_gorunur(self):
        current = {"GC": _urun(km_status_tags=["STALE_COT"])}
        joined = "\n".join(_build_core_legs_status_lines(current))
        self.assertIn("GC", joined)
        self.assertIn("STALE_COT", joined)

    def test_eksik_bacak_sadece_kendisi_icin_veri_yok_gosterir(self):
        # Sadece ES mevcut, geri kalan 6 bacak icin "Veri Yok" -- fail-
        # closed: eksik bacaklar sessizce atlanmiyor.
        current = {"ES": _urun()}
        lines = _build_core_legs_status_lines(current)
        es_satiri = next(l for l in lines[1:] if "ES" in l)
        self.assertNotIn("Veri Yok", es_satiri)
        for code in ["NQ", "CL", "NG", "GC", "SI", "DX"]:
            satir = next(l for l in lines[1:] if code in l)
            self.assertIn("Veri Yok", satir)

    def test_cekirdek_disindaki_urunler_listeye_girmez(self):
        # RTY cekirdek-7'de degil -- current'ta olsa bile durum
        # tablosunda GORUNMEMELI (sadece 7 bacak, baska urun UYDURULMADI).
        current = {"ES": _urun(), "RTY": _urun()}
        joined = "\n".join(_build_core_legs_status_lines(current))
        self.assertNotIn("RTY", joined)


if __name__ == "__main__":
    unittest.main()
