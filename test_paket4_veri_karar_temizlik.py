# test_paket4_veri_karar_temizlik.py
"""PAKET_4_VERI_KARAR_TEMIZLIK_V1 testleri (Reis onayi -- 2026-12-31,
"Paket 4": Reis'in 4-bolumlu/~17 maddelik detayli prompt'u).

Bu dosya, Paket 4 kapsaminda scripts/send_weekly_cot_report.py'ye
eklenen/degistirilen asagidaki davranislari dogrular (hepsi SAF/yan
etkisiz fonksiyon testi, gercek ag/dosya erisimi gerektirmez --
_write_gross_ls_archive haric, o da gecici bir klasorde calisir):

  Madde 1.1 - Kaynak Yasi satirina CFTC kesim tarihi + gun farki
  Madde 1.2 - Kilit cumlesi birlestirme (GÜVEN KİLİDİ / METİN KİLİDİ)
  Madde 1.3 - Tatil/yil sonu likidite rejimi bayragi
  Madde 2.1 - Cekirdek-7 "Dikkat" ozet satiri (kilitli/stale ayrimi)
  Madde 2.2 - [ZAYIF_SKOR] icin THRESHOLD_NORMAL=0.25 netlestirmesi
  Madde 2.3 - Brut Long/Short + metodoloji arsivi (data/ altinda, ayri)
  Madde 3.2 - [DUSUK_GUVEN]/[ZAYIF_SKOR]/KİLİTLİ ortak dipnota tasima
"""
import json
import shutil
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

import re

from scripts.send_weekly_cot_report import (
    _build_changes_box,
    _build_core_legs_status_lines,
    _build_footer_lines,
    _build_one_cikanlar_lines,
    _build_tatil_rejim_notu_lines,
    _format_product_lines,
    _karar_motoru_satirlari,
    _urun_degisti_mi,
    _urun_karti_html,
    _weekly_telegram_icin_temizle,
    _write_gross_ls_archive,
    build_weekly_message,
    CEKIRDEK_7_BACAK,
)


def _urun(**overrides):
    base = {
        "root": "ES", "code": "ES", "name_tr": "S&P 500 E-mini",
        "asset_class": "Hisse Endeksi",
        "report_date": "2026-12-16", "report_type": "TFF",
        "cta_long": 100.0, "cta_short": 200.0,
        "net": -100.0, "change_net": None,
        "oi": 1000.0, "oi_prev": 900.0, "oi_change": 100.0,
        "cot_yon": "DUSUS", "consensus": "KARISIK", "trend": "KARARSIZ",
        "stars": 3, "confidence": 54.3, "stars_raw": 3, "confidence_raw": 54.3,
        "locked_penalty_applied": False, "final_score": 0.01,
        "km_signal": "BEKLE", "km_status_tags": [],
        "real_ages": {"radar_age_hours": 1.0, "tickmill_age_hours": 1.0},
        "cot_stars": 2, "price": None,
        "spread_now": 100.0, "spread_prev": 90.0, "spread_change": 10.0,
        "traders_spread_prev": None, "traders_spread_change": None,
        "used_metric": "DEGISIM", "net_oi_scenario": None,
        "taze_giris_gated": False, "taze_giris_gate_reason": None,
        "micros": [],
    }
    base.update(overrides)
    return base


class TestMadde11CftcKesimYasi(unittest.TestCase):
    def test_gun_farki_dogru_hesaplaniyor(self):
        p = _urun(report_date="2026-12-16")
        now = datetime(2026, 12, 31, 9, 0, tzinfo=timezone.utc)
        lines = _format_product_lines(p, now_utc=now)
        joined = "\n".join(lines)
        self.assertIn("CFTC: 2026-12-16 / 15 gün", joined)

    def test_report_date_yoksa_cftc_eki_sessizce_atlanir(self):
        p = _urun(report_date=None)
        now = datetime(2026, 12, 31, 9, 0, tzinfo=timezone.utc)
        lines = _format_product_lines(p, now_utc=now)
        joined = "\n".join(lines)
        # Radar/Tickmill yasi hala gorunur, ama CFTC eki UYDURULMAZ.
        self.assertIn("Kaynak Yaşı:", joined)
        self.assertNotIn("CFTC:", joined)

    def test_bozuk_tarih_formati_fail_closed(self):
        p = _urun(report_date="not-a-date")
        now = datetime(2026, 12, 31, 9, 0, tzinfo=timezone.utc)
        # Hata firlatmamali, sessizce CFTC ekini atlamali.
        lines = _format_product_lines(p, now_utc=now)
        joined = "\n".join(lines)
        self.assertNotIn("CFTC:", joined)


class TestMadde12KilitCumlesiBirlestirme(unittest.TestCase):
    def test_guven_kilidi_etiketi_dogru(self):
        p = _urun(locked_penalty_applied=True, confidence_raw=54.3)
        lines = _format_product_lines(p)
        joined = "\n".join(lines)
        self.assertIn("GÜVEN KİLİDİ: rapor güveni -15p düşürüldü", joined)
        # Eski celiskili "ceza YOK" ifadesi artik HICBIR YERDE olmamali.
        self.assertNotIn("ceza YOK", joined)

    def test_karar_motoru_satirlari_da_guven_kilidi_diyor(self):
        d = _urun(locked_penalty_applied=True, confidence_raw=70.0)
        out = _karar_motoru_satirlari(d)
        joined = "\n".join(out)
        self.assertIn("GÜVEN KİLİDİ: rapor güveni -15p düşürüldü", joined)

    def test_metin_kilidi_senaryo_satiri_guven_kilidine_yonlendiriyor(self):
        p = _urun(
            taze_giris_gated=True,
            net_oi_scenario="TAZE_GIRIS",
            taze_giris_gate_reason="SPREAD_NET_ORANI_SISIYOR",
            locked_penalty_applied=True,
            confidence_raw=60.0,
        )
        lines = _format_product_lines(p)
        joined = "\n".join(lines)
        self.assertIn("METİN KİLİDİ", joined)
        self.assertIn("GÜVEN KİLİDİ", joined)
        # Artik iki celisik iddia (ayni olay icin "ceza YOK" + "-15p
        # dusuruldu") AYNI anda gorunmuyor.
        self.assertNotIn("ceza YOK", joined)


class TestMadde22ZayifSkorEsik(unittest.TestCase):
    def test_zayif_skor_ham_esik_dipnotta_gosteriliyor(self):
        # Madde 3.2 geregi tam aciklama artik urun kartinda degil,
        # ortak footer dipnotunda (bkz. TestMadde32OrtakDipnot) -- urun
        # kartinda SADECE kompakt etiket kalir.
        current = {"ES": _urun(km_status_tags=["ZAYIF_SKOR"])}
        lines = _build_footer_lines(current)
        joined = "\n".join(lines)
        # BUGFIX_V1 (2026-12-31): ham "<" artik HTML entity'si "&lt;" ile
        # kaciyor (bkz. TestMadde32OrtakDipnot.
        # test_zayif_skor_dipnotu_ham_kucuktur_isareti_kacmaz) -- esik
        # DEGISMEDI, sadece Telegram'in SIKI HTML parse'ini KIRMAYACAK
        # sekilde yaziliyor.
        self.assertIn("|final_score| &lt; 0.25", joined)
        self.assertIn("AYNI ölçek DEĞİLDİR", joined)

    def test_dusuk_guven_satiri_artik_kartta_tekrarlanmiyor(self):
        # Madde 3.2: aciklama cumlesi tek urun kartindan KALDIRILDI,
        # sadece kompakt etiket kaldi -- tam cumle artik footer'da.
        p = _urun(km_status_tags=["DUSUK_GUVEN"])
        lines = _format_product_lines(p)
        joined = "\n".join(lines)
        self.assertIn("[DUSUK_GUVEN]", joined)
        self.assertNotIn("eşiğin (%55) altında", joined)


class TestMadde32OrtakDipnot(unittest.TestCase):
    def test_hicbir_urun_etiket_tasimiyorsa_dipnot_gosterilmez(self):
        current = {"ES": _urun(km_status_tags=[], locked_penalty_applied=False)}
        lines = _build_footer_lines(current)
        joined = "\n".join(lines)
        self.assertNotIn("Etiket Sözlüğü", joined)

    def test_dusuk_guven_varsa_dipnotta_tek_sefer_gorunur(self):
        current = {
            "ES": _urun(code="ES", km_status_tags=["DUSUK_GUVEN"]),
            "NQ": _urun(code="NQ", km_status_tags=["DUSUK_GUVEN"]),
        }
        lines = _build_footer_lines(current)
        joined = "\n".join(lines)
        self.assertEqual(joined.count("Genel güven puanı eşiğin (%55) altında"), 1)

    def test_guven_kilidi_varsa_dipnotta_gorunur(self):
        current = {"ES": _urun(locked_penalty_applied=True)}
        lines = _build_footer_lines(current)
        joined = "\n".join(lines)
        self.assertIn("GÜVEN KİLİDİ:", joined)

    def test_zayif_skor_dipnotu_ham_kucuktur_isareti_kacmaz(self):
        """BUGFIX_V1 (2026-12-31 canli calistirma bulgusu): [ZAYIF_SKOR]
        dipnotundaki ham "<" karakteri Telegram'in SIKI HTML parse_mode'unda
        'Unsupported start tag' HTTP 400'une yol aciyordu (parca 8/9
        BASARISIZ oluyordu, canli ilk denemede gorulup duzeltildi). "<"
        artik HTML entity'si "&lt;" ile kaciyor olmali, ham "< 0.25"
        GERI GELMEMELI."""
        current = {"ES": _urun(km_status_tags=["ZAYIF_SKOR"])}
        lines = _build_footer_lines(current)
        joined = "\n".join(lines)
        self.assertIn("&lt; 0.25", joined)
        self.assertNotIn("| < 0.25", joined)


class TestMadde13TatilRejimNotu(unittest.TestCase):
    def test_noel_haftasi_bayragi_tetikler(self):
        current = {"ES": _urun(report_date="2026-12-16")}
        now = datetime(2026, 12, 31, 9, 0, tzinfo=timezone.utc)
        lines = _build_tatil_rejim_notu_lines(current, now)
        joined = "\n".join(lines)
        self.assertIn("TATİL / YIL SONU LİKİDİTE REJİMİ", joined)
        self.assertIn("roll/likidite ayrıca teyit edilmeli", joined)

    def test_normal_hafta_bos_doner(self):
        current = {"ES": _urun(report_date="2026-06-10")}
        now = datetime(2026, 6, 10, 9, 0, tzinfo=timezone.utc)
        lines = _build_tatil_rejim_notu_lines(current, now)
        self.assertEqual(lines, [])


class TestMadde21Cekirdek7Dikkat(unittest.TestCase):
    def test_kilitli_ve_stale_bacaklar_dikkat_satirinda_ayrisiyor(self):
        current = {}
        for code in CEKIRDEK_7_BACAK:
            current[code] = _urun(code=code, report_date="2026-12-28")
        current["NG"]["locked_penalty_applied"] = True
        current["GC"]["km_status_tags"] = ["STALE_COT"]
        lines = _build_core_legs_status_lines(current)
        joined = "\n".join(lines)
        self.assertIn("Dikkat", joined)
        self.assertIn("Kilitli (GÜVEN KİLİDİ)=NG", joined)
        self.assertIn("Eski Kesim (STALE/KARMA)=GC", joined)

    def test_hicbir_sey_yoksa_dikkat_satiri_gosterilmez(self):
        current = {}
        for code in CEKIRDEK_7_BACAK:
            current[code] = _urun(code=code, report_date="2026-12-28")
        lines = _build_core_legs_status_lines(current)
        joined = "\n".join(lines)
        self.assertNotIn("Dikkat", joined)


class TestMadde23GrossLsArsiv(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self._tmpdir, ignore_errors=True)

    def test_arsiv_dosyasi_eposta_govdesine_girmeyen_ayri_alan_tasir(self):
        import scripts.send_weekly_cot_report as mod
        eski_dir = mod.GROSS_LS_ARSIV_DIR
        mod.GROSS_LS_ARSIV_DIR = Path(self._tmpdir)
        try:
            current = {"ES": _urun(code="ES", cta_long=111.0, cta_short=222.0, report_type="TFF")}
            yol = mod._write_gross_ls_archive(current, "deadbeef1234")
            self.assertIsNotNone(yol)
            self.assertTrue(yol.exists())
            payload = json.loads(yol.read_text(encoding="utf-8"))
            self.assertEqual(payload["urunler"]["ES"]["cta_long"], 111.0)
            self.assertEqual(payload["urunler"]["ES"]["cta_short"], 222.0)
            self.assertEqual(payload["urunler"]["ES"]["report_type"], "TFF")
        finally:
            mod.GROSS_LS_ARSIV_DIR = eski_dir

    def test_bos_current_veya_snapshot_id_yoksa_yazilmaz(self):
        self.assertIsNone(_write_gross_ls_archive({}, "x"))
        self.assertIsNone(_write_gross_ls_archive({"ES": _urun()}, None))


class TestMadde14StaleKarantinaOneCikanlar(unittest.TestCase):
    def test_karma_kesim_urun_one_cikanlardan_haric_tutulur(self):
        # Guncel kesim 2026-12-28, ama bu urun 2026-12-16'da kalmis
        # (KARMA KESİM) -- buyuk OI Δ ve Uyumlu konsensus olsa bile
        # artik "Öne Çıkan" olarak GOSTERILMEMELI.
        current = {
            "ES": _urun(code="ES", report_date="2026-12-16", consensus="UYUMLU"),
            "NQ": _urun(code="NQ", report_date="2026-12-28", consensus="UYUMLU"),
        }
        lines = _build_one_cikanlar_lines(current)
        joined = "\n".join(lines)
        self.assertNotIn("ES:", joined)
        self.assertIn("NQ:", joined)
        self.assertIn("KARMA KESİM", joined)

    def test_hepsi_karma_kesimse_aday_yok_notu_verir(self):
        current = {
            "ES": _urun(code="ES", report_date="2026-12-16", consensus="UYUMLU"),
            # Raporun genel en guncel kesimini 2026-12-28 yapmak icin
            # (ES'i GORELI olarak KARMA KESİM kilan) -- bu urun Konsensus
            # UYUMLU DEGIL, o yuzden kendisi hic aday olamaz.
            "NQ": _urun(code="NQ", report_date="2026-12-28", consensus="KARISIK"),
        }
        lines = _build_one_cikanlar_lines(current)
        joined = "\n".join(lines)
        self.assertIn("uygun aday yok", joined)
        self.assertIn("KARMA KESİM", joined)


class TestMadde31OncekiYeniBudama(unittest.TestCase):
    def test_degisen_kart_tam_tabloyu_korur(self):
        p = _urun(code="ES", report_date="2026-12-28", stars=4, km_signal="AL")
        prev = _urun(code="ES", report_date="2026-12-28", stars=2, km_signal="BEKLE")
        html = _urun_karti_html(p, prev, report_overall_max_cutoff="2026-12-28")
        self.assertNotIn("kısaltıldı", html)
        self.assertIn("ÖNCEKİ", html)

    def test_degismeyen_kart_kisaltilir(self):
        p = _urun(code="ES", report_date="2026-12-28", stars=4, km_signal="AL")
        html = _urun_karti_html(p, dict(p), report_overall_max_cutoff="2026-12-28")
        self.assertIn("kısaltıldı", html)
        self.assertIn("Değişmedi", html)

    def test_stale_kart_kisaltilir(self):
        p = _urun(code="ES", report_date="2026-12-16", stars=4, km_signal="AL")
        html = _urun_karti_html(p, dict(p), report_overall_max_cutoff="2026-12-28")
        self.assertIn("kısaltıldı", html)
        self.assertIn("STALE", html)

    def test_ilk_rapor_prev_yoksa_kisaltilmaz(self):
        p = _urun(code="ES", report_date="2026-12-28")
        html = _urun_karti_html(p, None, report_overall_max_cutoff="2026-12-28")
        self.assertNotIn("kısaltıldı", html)

    def test_urun_degisti_mi_ssot_tanimiyla_tutarli(self):
        old = _urun(stars=3, trend="KARARSIZ", cot_yon="DUSUS", consensus="KARISIK",
                     km_signal="BEKLE", locked_penalty_applied=False, km_status_tags=[])
        ayni = dict(old)
        self.assertFalse(_urun_degisti_mi(old, ayni))
        degisen = dict(old, stars=4)
        self.assertTrue(_urun_degisti_mi(old, degisen))
        self.assertTrue(_urun_degisti_mi(None, old))


class TestMadde34KilitRejimTaksonomiAyrimi(unittest.TestCase):
    """Madde 3.4: "🔒 Kilit / Rejim Değişimleri" grubu REGIME_LOCK
    sınıflandırmasını/önceliğini (Paket 1'de sabitlenmiş, test_faz1_*
    dosyalarında pinlenmiş) DEĞİŞTİRMEDEN, satırın kendisine GÜVEN
    KİLİDİ (locked_penalty_applied) ile STALE_COT (veri tazeliği)
    nedenlerini ayırt eden açık bir etiket ekler."""

    def test_sadece_stale_cot_ile_giren_urunde_veri_tazeligi_notu_var(self):
        old = _urun(code="GC", locked_penalty_applied=False, km_status_tags=[])
        new = _urun(code="GC", locked_penalty_applied=False, km_status_tags=["STALE_COT"])
        prev_state = {"generated_at": "2026-12-24T00:00", "products": {"GC": old}}
        lines = _build_changes_box(prev_state, {"GC": new}, "now", now_utc=datetime(2026, 12, 31, tzinfo=timezone.utc))
        joined = "\n".join(lines)
        self.assertIn("Kilit / Rejim Değişimleri", joined)
        self.assertIn("VERİ TAZELİĞİ (STALE_COT", joined)
        self.assertNotIn("⚠️ KİLİTLİ (", joined)

    def test_guven_kilidi_ile_giren_urunde_veri_tazeligi_notu_yok(self):
        old = _urun(code="PA", locked_penalty_applied=False, km_status_tags=[])
        new = _urun(code="PA", locked_penalty_applied=True, km_status_tags=[])
        prev_state = {"generated_at": "2026-12-24T00:00", "products": {"PA": old}}
        lines = _build_changes_box(prev_state, {"PA": new}, "now", now_utc=datetime(2026, 12, 31, tzinfo=timezone.utc))
        joined = "\n".join(lines)
        self.assertIn("Kilit / Rejim Değişimleri", joined)
        self.assertNotIn("VERİ TAZELİĞİ (STALE_COT", joined)


class TestTelegramHtmlGuvenligi(unittest.TestCase):
    """BUGFIX_V1 (2026-12-31 canli calistirma bulgusu): tam rapor metninde
    Telegram'a giden temizlenmis metinde <b>/</b> DISINDA hicbir '<...'
    (basliyor gibi gorunen) dizisi KALMAMALI -- Telegram'in SIKI HTML
    parse_mode'u bunu 'Unsupported start tag' HTTP 400'u ile reddediyor
    ve kanal sessizce BASARISIZ oluyor. Bu, ZAYIF_SKOR dipnotundaki ham
    "<" karakterinin (bu tur duzeltildi) BIR DAHA geri gelmemesi icin
    uctan uca bir koruma testi -- yeni bir metin/alan icat EDILMEDI."""

    def test_tam_rapor_metninde_yabanci_html_tag_yok(self):
        current = {
            "ES": _urun(code="ES", km_status_tags=["ZAYIF_SKOR", "DUSUK_GUVEN"], locked_penalty_applied=True),
            "NQ": _urun(code="NQ", root="NQ"),
        }
        msg = build_weekly_message(current)
        clean = _weekly_telegram_icin_temizle(msg)
        yabanci_tagler = [
            m.group(0) for m in re.finditer(r"<[^>]{0,40}", clean)
            if not re.match(r"^</?b$", m.group(0))
        ]
        self.assertEqual(yabanci_tagler, [])


if __name__ == "__main__":
    unittest.main()
