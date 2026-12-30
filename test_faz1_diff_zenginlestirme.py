# test_faz1_diff_zenginlestirme.py
"""FAZ_1_DIFF_ZENGINLESTIRME_V1 testleri (Reis onayi -- 2026-12-30).

scripts/send_weekly_cot_report.py::_build_changes_box() ve yeni yardimci
fonksiyonlari (_price_pct_change, _classify_cutoff, _product_direction_info,
_classify_change_type) -- hepsi SAF (yan etkisiz) fonksiyonlar, gercek
dosya/ag erisimi gerektirmiyor.
"""
import unittest
from datetime import datetime, timezone

from scripts.send_weekly_cot_report import (
    _build_changes_box,
    _classify_change_type,
    _classify_cutoff,
    _price_pct_change,
    _product_direction_info,
)


class TestPricePctChange(unittest.TestCase):
    def test_normal_artis(self):
        pct = _price_pct_change({"price": 110.0}, {"price": 100.0})
        self.assertAlmostEqual(pct, 10.0)

    def test_normal_azalis(self):
        pct = _price_pct_change({"price": 90.0}, {"price": 100.0})
        self.assertAlmostEqual(pct, -10.0)

    def test_onceki_yok_none_doner(self):
        self.assertIsNone(_price_pct_change({"price": 100.0}, None))
        self.assertIsNone(_price_pct_change({"price": 100.0}, {}))

    def test_simdiki_yok_none_doner(self):
        self.assertIsNone(_price_pct_change(None, {"price": 100.0}))

    def test_onceki_sifir_sifira_bolme_yok(self):
        self.assertIsNone(_price_pct_change({"price": 100.0}, {"price": 0.0}))

    def test_sayi_olmayan_deger_none_doner(self):
        self.assertIsNone(_price_pct_change({"price": None}, {"price": 100.0}))


class TestClassifyCutoff(unittest.TestCase):
    def test_ilk_rapor_prev_yok(self):
        info = _classify_cutoff({}, {"ES": {"report_date": "2026-12-21"}}, datetime(2026, 12, 21, tzinfo=timezone.utc))
        self.assertIsNone(info["cutoff_relation"])
        self.assertFalse(info["cutoff_match"])

    def test_yeni_kesim(self):
        prev_state = {
            "generated_at": "2026-12-18T09:00",
            "products": {"ES": {"report_date": "2026-12-16"}},
        }
        current = {"ES": {"report_date": "2026-12-18"}}
        now = datetime(2026, 12, 20, 9, 0, tzinfo=timezone.utc)
        info = _classify_cutoff(prev_state, current, now)
        self.assertEqual(info["cutoff_relation"], "NEW_CUTOFF")
        self.assertFalse(info["cutoff_match"])
        self.assertEqual(info["snapshot_gap_minutes"], 2 * 24 * 60)

    def test_ayni_kesim_normal_araliK(self):
        prev_state = {
            "generated_at": "2026-12-20T08:00",
            "products": {"ES": {"report_date": "2026-12-18"}},
        }
        current = {"ES": {"report_date": "2026-12-18"}}
        now = datetime(2026, 12, 20, 10, 0, tzinfo=timezone.utc)
        info = _classify_cutoff(prev_state, current, now)
        self.assertEqual(info["cutoff_relation"], "SAME_CUTOFF")
        self.assertTrue(info["cutoff_match"])
        self.assertEqual(info["snapshot_gap_minutes"], 120)

    def test_gun_ici_tekrar(self):
        prev_state = {
            "generated_at": "2026-12-20T09:00",
            "products": {"ES": {"report_date": "2026-12-18"}},
        }
        current = {"ES": {"report_date": "2026-12-18"}}
        now = datetime(2026, 12, 20, 9, 17, tzinfo=timezone.utc)
        info = _classify_cutoff(prev_state, current, now)
        self.assertEqual(info["cutoff_relation"], "INTRA_DAY_NOISE")
        self.assertEqual(info["snapshot_gap_minutes"], 17)


class TestProductDirectionInfo(unittest.TestCase):
    def test_yukselis(self):
        d, reason, ctx = _product_direction_info({"cot_yon": "YUKSELIS"})
        self.assertEqual(d, "UP")
        self.assertIsNone(reason)

    def test_dusus(self):
        d, reason, ctx = _product_direction_info({"cot_yon": "DUSUS"})
        self.assertEqual(d, "DOWN")

    def test_notr(self):
        d, reason, ctx = _product_direction_info({"cot_yon": "NOTR"})
        self.assertEqual(d, "NEUTRAL")

    def test_kilitli(self):
        d, reason, ctx = _product_direction_info({
            "cot_yon": "DUSUS",
            "locked_penalty_applied": True,
            "taze_giris_gate_reason": "SPREAD_NET_ORANI_SISIYOR",
        })
        self.assertEqual(d, "LOCKED")
        self.assertEqual(reason, "SPREAD_NET_ORANI_SISIYOR")
        self.assertIn("güvenilmez", ctx)


class TestClassifyChangeType(unittest.TestCase):
    def test_regime_lock_stale_cot_yeni(self):
        old = {"km_status_tags": [], "locked_penalty_applied": False, "cot_yon": "DUSUS", "stars": 2, "trend": "AZALIYOR", "consensus": "UYUMLU"}
        new = {"km_status_tags": ["STALE_COT"], "locked_penalty_applied": False, "cot_yon": "DUSUS", "stars": 2, "trend": "AZALIYOR", "consensus": "UYUMLU"}
        self.assertEqual(_classify_change_type(old, new), "REGIME_LOCK")

    def test_regime_lock_kilitli_oldu(self):
        old = {"km_status_tags": [], "locked_penalty_applied": False, "cot_yon": "DUSUS", "stars": 2, "trend": "AZALIYOR", "consensus": "UYUMLU"}
        new = {"km_status_tags": [], "locked_penalty_applied": True, "cot_yon": "DUSUS", "stars": 2, "trend": "AZALIYOR", "consensus": "UYUMLU"}
        self.assertEqual(_classify_change_type(old, new), "REGIME_LOCK")

    def test_direction_flip(self):
        old = {"km_status_tags": [], "locked_penalty_applied": False, "cot_yon": "YUKSELIS", "stars": 3, "trend": "ARTIYOR", "consensus": "UYUMLU"}
        new = {"km_status_tags": [], "locked_penalty_applied": False, "cot_yon": "DUSUS", "stars": 3, "trend": "ARTIYOR", "consensus": "UYUMLU"}
        self.assertEqual(_classify_change_type(old, new), "DIRECTION_FLIP")

    def test_confidence_change(self):
        old = {"km_status_tags": [], "locked_penalty_applied": False, "cot_yon": "DUSUS", "stars": 2, "trend": "AZALIYOR", "consensus": "UYUMLU"}
        new = {"km_status_tags": [], "locked_penalty_applied": False, "cot_yon": "DUSUS", "stars": 4, "trend": "AZALIYOR", "consensus": "UYUMLU"}
        self.assertEqual(_classify_change_type(old, new), "CONFIDENCE_CHANGE")

    def test_consensus_only(self):
        old = {"km_status_tags": [], "locked_penalty_applied": False, "cot_yon": "DUSUS", "stars": 2, "trend": "AZALIYOR", "consensus": "UYUMLU"}
        new = {"km_status_tags": [], "locked_penalty_applied": False, "cot_yon": "DUSUS", "stars": 2, "trend": "AZALIYOR", "consensus": "KARISIK"}
        self.assertEqual(_classify_change_type(old, new), "CONSENSUS_ONLY")

    def test_regime_lock_onceligi_direction_flipten_ustun(self):
        # Hem yon degisti hem STALE_COT dustu -- REGIME_LOCK kazanmali (oncelik sirasi).
        old = {"km_status_tags": [], "locked_penalty_applied": False, "cot_yon": "YUKSELIS", "stars": 3, "trend": "ARTIYOR", "consensus": "UYUMLU"}
        new = {"km_status_tags": ["STALE_COT"], "locked_penalty_applied": False, "cot_yon": "DUSUS", "stars": 3, "trend": "ARTIYOR", "consensus": "UYUMLU"}
        self.assertEqual(_classify_change_type(old, new), "REGIME_LOCK")


class TestBuildChangesBoxIntegration(unittest.TestCase):
    """_build_changes_box() -- grup basliklari, yonetici ozeti, fiyat %,
    MISSING/DROPPED ayrimi uctan uca (gercek _canonical_products() kullanir,
    ASSET_CATALOG'daki gercek kok sembollerle calisiyoruz)."""

    def test_degisiklik_yoksa_da_ozet_satiri_gorunur(self):
        # Reis'in 2026-12-30 ikinci tur geri bildirimi: "Degisiklik yok"
        # dalinda bile Ozet satiri ARTIK gosterilmeli (eskiden erken
        # return ile atlaniyordu).
        prev_state = {
            "generated_at": "2026-12-18T09:00",
            "products": {"ES": {"stars": 3, "trend": "ARTIYOR", "cot_yon": "YUKSELIS", "consensus": "UYUMLU", "report_date": "2026-12-16", "price": {"price": 6000.0}}},
        }
        current = {"ES": {"code": "ES", "stars": 3, "trend": "ARTIYOR", "cot_yon": "YUKSELIS", "consensus": "UYUMLU", "report_date": "2026-12-16", "price": {"price": 6000.0}, "km_status_tags": [], "locked_penalty_applied": False}}
        lines = _build_changes_box(prev_state, current, "2026-12-20T09:00", datetime(2026, 12, 20, 9, 0, tzinfo=timezone.utc))
        joined = "\n".join(lines)
        self.assertIn("📌 Özet:", joined)
        self.assertIn("0 yön dönüşü", joined)
        self.assertIn("Değişiklik yok", joined)

    def test_degisiklik_yoksa_sabit_mesaj(self):
        prev_state = {
            "generated_at": "2026-12-18T09:00",
            "products": {"ES": {"stars": 3, "trend": "ARTIYOR", "cot_yon": "YUKSELIS", "consensus": "UYUMLU", "report_date": "2026-12-16", "price": {"price": 6000.0}}},
        }
        current = {"ES": {"code": "ES", "stars": 3, "trend": "ARTIYOR", "cot_yon": "YUKSELIS", "consensus": "UYUMLU", "report_date": "2026-12-16", "price": {"price": 6000.0}, "km_status_tags": [], "locked_penalty_applied": False}}
        lines = _build_changes_box(prev_state, current, "2026-12-20T09:00", datetime(2026, 12, 20, 9, 0, tzinfo=timezone.utc))
        joined = "\n".join(lines)
        self.assertIn("Değişiklik yok", joined)

    def test_yon_degisimi_fiyat_yuzdesiyle_birlikte_gorunur(self):
        prev_state = {
            "generated_at": "2026-12-18T09:00",
            "products": {"ES": {"stars": 3, "trend": "ARTIYOR", "cot_yon": "YUKSELIS", "consensus": "UYUMLU", "report_date": "2026-12-16", "price": {"price": 6000.0}}},
        }
        current = {
            "ES": {
                "code": "ES", "name_tr": "E-mini S&P", "stars": 2, "trend": "ARTIYOR",
                "cot_yon": "DUSUS", "consensus": "UYUMLU", "report_date": "2026-12-18",
                "price": {"price": 6120.0}, "km_status_tags": [], "locked_penalty_applied": False,
            }
        }
        lines = _build_changes_box(prev_state, current, "2026-12-20T09:00", datetime(2026, 12, 20, 9, 0, tzinfo=timezone.utc))
        joined = "\n".join(lines)
        self.assertIn("Yön Tersine Dönenler", joined)
        self.assertIn("Fiyat:", joined)
        self.assertIn("%+2.0", joined)
        self.assertIn("[YENİ KESİM]", joined)
        self.assertIn("📌 Özet:", joined)
        self.assertIn("1 yön dönüşü", joined)

    def test_dropped_urun_katalogda_yoksa_ayri_basliga_duser(self):
        prev_state = {
            "generated_at": "2026-12-18T09:00",
            "products": {
                "ES": {"stars": 3, "trend": "ARTIYOR", "cot_yon": "YUKSELIS", "consensus": "UYUMLU", "report_date": "2026-12-16", "code": "ES"},
                "__HAYALI_KOK__": {"stars": 1, "trend": "KARARSIZ", "cot_yon": "NOTR", "consensus": "KARISIK", "report_date": "2026-12-16", "code": "HAYALI"},
            },
        }
        current = {
            "ES": {"code": "ES", "stars": 3, "trend": "ARTIYOR", "cot_yon": "YUKSELIS", "consensus": "UYUMLU", "report_date": "2026-12-18", "price": None, "km_status_tags": [], "locked_penalty_applied": False},
        }
        lines = _build_changes_box(prev_state, current, "2026-12-20T09:00", datetime(2026, 12, 20, 9, 0, tzinfo=timezone.utc))
        joined = "\n".join(lines)
        # "__HAYALI_KOK__" gercek ASSET_CATALOG'da olamayacagi icin DROPPED sayilmali.
        self.assertIn("KALDIRILAN ÜRÜNLER (DROPPED)", joined)
        self.assertIn("HAYALI", joined)
        self.assertNotIn("VERİ GELMEYEN ÜRÜNLER (MISSING)", joined)


class TestFaz1Bugfix20261230(unittest.TestCase):
    """Reis'in 2026-12-30 gercek e-posta incelemesinde bulunan 5 bug
    (STALE_HEADER, kilitli ok sondurme, fiyat Veri Yok + satir bazli
    kesim etiketi, kart seviyesi STALE_DATA/KARMA_KESIM, %format
    tutarliligi) icin dogrulama testleri."""

    def test_bug2_kilitli_urunde_cot_yon_oku_sonduruluyor(self):
        prev_state = {
            "generated_at": "2026-12-26T20:51",
            "products": {"BZ": {"stars": 2, "trend": "AZALIYOR", "cot_yon": "DUSUS", "consensus": "Karışık", "report_date": "2026-12-16", "price": {"price": 75.0}}},
        }
        current = {
            "BZ": {
                "code": "BZ", "stars": 2, "trend": "AZALIYOR", "cot_yon": "YUKSELIS",
                "consensus": "Karışık", "report_date": "2026-12-16", "price": {"price": 76.0},
                "km_status_tags": [], "locked_penalty_applied": True,
                "taze_giris_gate_reason": "SPREAD_NET_ORANI_SISIYOR",
            }
        }
        lines = _build_changes_box(prev_state, current, "2026-12-30T13:53", datetime(2026, 12, 30, 13, 53, tzinfo=timezone.utc))
        joined = "\n".join(lines)
        self.assertIn("🔒", joined)
        self.assertIn("⚠️ KİLİTLİ", joined)
        # Ham cot_yon'un (YUKSELIS) ucgeni artik BASILMIYOR (celiskili gorunumu
        # onlemek icin) -- kilit rozeti dogrudan yildizlardan ONCE gelmeli,
        # arada ham yon oku OLMAMALI (fiyat degisim ucgeni ayri bir yerde,
        # bu kontrolu etkilemez).
        self.assertIn("🔒 ⭐⭐", joined)

    def test_bug3_fiyat_veri_yoksa_veri_yok_yazar(self):
        prev_state = {
            "generated_at": "2026-12-26T20:51",
            "products": {"RB": {"stars": 2, "trend": "KARARSIZ", "cot_yon": "NOTR", "consensus": "Karışık", "report_date": "2026-12-16", "price": None}},
        }
        current = {
            "RB": {
                "code": "RB", "stars": 3, "trend": "ARTIYOR", "cot_yon": "YUKSELIS",
                "consensus": "Karışık", "report_date": "2026-12-16", "price": None,
                "km_status_tags": [], "locked_penalty_applied": False,
            }
        }
        lines = _build_changes_box(prev_state, current, "2026-12-30T13:53", datetime(2026, 12, 30, 13, 53, tzinfo=timezone.utc))
        joined = "\n".join(lines)
        self.assertIn("Fiyat: Veri Yok", joined)

    def test_bug3_satir_bazli_kesim_etiketi_gorunur(self):
        prev_state = {
            "generated_at": "2026-12-26T20:51",
            "products": {"HO": {"stars": 2, "trend": "KARARSIZ", "cot_yon": "NOTR", "consensus": "Karışık", "report_date": "2026-12-16", "price": {"price": 2.5}}},
        }
        current = {
            "HO": {
                "code": "HO", "stars": 3, "trend": "ARTIYOR", "cot_yon": "YUKSELIS",
                "consensus": "Karışık", "report_date": "2026-12-21", "price": {"price": 2.6},
                "km_status_tags": [], "locked_penalty_applied": False,
            }
        }
        lines = _build_changes_box(prev_state, current, "2026-12-30T13:53", datetime(2026, 12, 30, 13, 53, tzinfo=timezone.utc))
        joined = "\n".join(lines)
        self.assertIn("YENİ KESİM", joined)

    def test_bug5_yuzde_formati_projenin_standardina_uyuyor(self):
        # Proje standardi: %{deger} (yuzde ONCE), {deger}% DEGIL.
        prev_state = {
            "generated_at": "2026-12-26T20:51",
            "products": {"PA": {"stars": 2, "trend": "KARARSIZ", "cot_yon": "DUSUS", "consensus": "Karışık", "report_date": "2026-12-16", "price": {"price": 1000.0}}},
        }
        current = {
            "PA": {
                "code": "PA", "stars": 3, "trend": "AZALIYOR", "cot_yon": "DUSUS",
                "consensus": "Karışık", "report_date": "2026-12-16", "price": {"price": 950.0},
                "km_status_tags": [], "locked_penalty_applied": False,
            }
        }
        lines = _build_changes_box(prev_state, current, "2026-12-30T13:53", datetime(2026, 12, 30, 13, 53, tzinfo=timezone.utc))
        joined = "\n".join(lines)
        self.assertIn("%-5.0", joined)
        self.assertNotIn("-5.0%", joined)


class TestBug1StaleHeader(unittest.TestCase):
    def test_baskin_kesim_en_guncelden_geriyse_stale_header_basar(self):
        from scripts.send_weekly_cot_report import _build_top_lines
        # 3 urun 2026-12-21 (en sik/mod), 1 urun 2026-12-23 (en guncel/max)
        # -- baslik moda gore 23+2=25 Aralik degil, 21+2=23 Aralik olarak
        # hesaplanacak, bu da en guncelden (23 Aralik - 2 = 21'den zaten
        # az farkli ama kasitli ayri bir tarih secelim) GERIDE kalacak.
        current = {
            "A": {"report_date": "2026-12-16"},
            "B": {"report_date": "2026-12-16"},
            "C": {"report_date": "2026-12-16"},
            "D": {"report_date": "2026-12-21"},
        }
        prev_state = {"generated_at": "2026-12-26T20:51", "products": {}}
        now_utc = datetime(2026, 12, 30, 13, 53, tzinfo=timezone.utc)
        lines = _build_top_lines(current, prev_state, "2026-12-30T13:53", "30 Ara 2026, 13:53 UTC", now_utc)
        joined = "\n".join(lines)
        self.assertIn("STALE_HEADER", joined)
        self.assertIn("2026-12-21", joined)

    def test_ayni_kesim_ve_taze_ise_stale_header_basmaz(self):
        from scripts.send_weekly_cot_report import _build_top_lines
        # Kesim 2026-12-21 -> yayin tarihi (kesim+2) 2026-12-23. now_utc bu
        # tarihten SADECE birkac saat sonra (48 saatin ALTINDA) -- taze.
        current = {
            "A": {"report_date": "2026-12-21"},
            "B": {"report_date": "2026-12-21"},
        }
        prev_state = {"generated_at": "2026-12-20T09:00", "products": {}}
        now_utc = datetime(2026, 12, 23, 10, 0, tzinfo=timezone.utc)
        lines = _build_top_lines(current, prev_state, "2026-12-23T10:00", "23 Ara 2026, 10:00 UTC", now_utc)
        joined = "\n".join(lines)
        self.assertNotIn("STALE_HEADER", joined)

    def test_mod_esit_max_ama_simdiden_cok_geride_ise_stale_header_basar(self):
        from scripts.send_weekly_cot_report import _build_top_lines
        # Reis'in gercek senaryosu (2026-12-30, force_resend): TUM urunler
        # AYNI kesimde (mod == max, kutu ic tutarli) ama bu kesimin yayin
        # tarihi "simdi"den COT_FRESH_HOURS'tan (48 saat) cok daha eski --
        # eski kod bunu SESSIZCE geciyordu, artik STALE_HEADER basilmali.
        current = {
            "A": {"report_date": "2026-12-21"},
            "B": {"report_date": "2026-12-21"},
        }
        prev_state = {"generated_at": "2026-12-26T20:51", "products": {}}
        now_utc = datetime(2026, 12, 30, 13, 53, tzinfo=timezone.utc)
        lines = _build_top_lines(current, prev_state, "2026-12-30T13:53", "30 Ara 2026, 13:53 UTC", now_utc)
        joined = "\n".join(lines)
        self.assertIn("STALE_HEADER", joined)


class TestBug4CardLevelStaleData(unittest.TestCase):
    def test_kart_genelden_geriyse_stale_data_karma_kesim_basar(self):
        from scripts.send_weekly_cot_report import _format_product_lines
        p = {
            "code": "ES", "name_tr": "E-mini S&P 500", "report_date": "2026-12-16",
            "stars": 3, "cot_stars": 3, "cot_yon": "DUSUS", "trend": "KARARSIZ",
            "confidence": 54.0, "confidence_raw": 54.0, "final_score": -0.1,
            "km_signal": "BEKLE", "km_status_tags": [], "locked_penalty_applied": False,
            "micros": [], "spread_change": None, "spread_prev": None,
            "traders_spread_change": None, "traders_spread_prev": None,
            "used_metric": "DEGISIM", "spread_now": None, "oi_change": None,
            "oi_prev": None, "oi": None, "price": {"price": 7490.25}, "real_ages": {},
            "consensus": "Karışık", "net_oi_scenario": None, "taze_giris_gated": False,
        }
        lines = _format_product_lines(p, prev=None, report_overall_max_cutoff="2026-12-21")
        joined = "\n".join(lines)
        self.assertIn("STALE_DATA", joined)
        self.assertIn("KARMA KESİM", joined)
        self.assertIn("2026-12-21", joined)

    def test_kart_en_guncelse_stale_data_basmaz(self):
        from scripts.send_weekly_cot_report import _format_product_lines
        p = {
            "code": "ES", "name_tr": "E-mini S&P 500", "report_date": "2026-12-21",
            "stars": 3, "cot_stars": 3, "cot_yon": "DUSUS", "trend": "KARARSIZ",
            "confidence": 54.0, "confidence_raw": 54.0, "final_score": -0.1,
            "km_signal": "BEKLE", "km_status_tags": [], "locked_penalty_applied": False,
            "micros": [], "spread_change": None, "spread_prev": None,
            "traders_spread_change": None, "traders_spread_prev": None,
            "used_metric": "DEGISIM", "spread_now": None, "oi_change": None,
            "oi_prev": None, "oi": None, "price": {"price": 7490.25}, "real_ages": {},
            "consensus": "Karışık", "net_oi_scenario": None, "taze_giris_gated": False,
        }
        lines = _format_product_lines(p, prev=None, report_overall_max_cutoff="2026-12-21")
        joined = "\n".join(lines)
        self.assertNotIn("STALE_DATA", joined)


class TestFaz2FxMacroCluster(unittest.TestCase):
    """FAZ_2_FX_MACRO_CLUSTER_V1 (Reis onayi -- 2026-12-30): 6E/6J/6B/
    6A/6S/6C grubu, >=4/6 ayni yon -> ACTIVE, DX anchor ayri izlenir."""

    def test_4_den_fazla_ayni_yon_active(self):
        from scripts.send_weekly_cot_report import _fx_macro_cluster_info
        current = {
            "6E": {"cot_yon": "YUKSELIS"}, "6J": {"cot_yon": "YUKSELIS"},
            "6B": {"cot_yon": "YUKSELIS"}, "6A": {"cot_yon": "YUKSELIS"},
            "6S": {"cot_yon": "DUSUS"}, "6C": {"cot_yon": "DUSUS"},
            "DX": {"cot_yon": "DUSUS"},
        }
        info = _fx_macro_cluster_info(current)
        self.assertEqual(info["fx_cluster_state"], "ACTIVE")
        self.assertEqual(info["fx_anchor_status"], "OK")
        self.assertEqual(info["up_count"], 4)
        self.assertEqual(info["down_count"], 2)

    def test_3_e_3_mixed(self):
        from scripts.send_weekly_cot_report import _fx_macro_cluster_info
        current = {
            "6E": {"cot_yon": "YUKSELIS"}, "6J": {"cot_yon": "YUKSELIS"},
            "6B": {"cot_yon": "YUKSELIS"}, "6A": {"cot_yon": "DUSUS"},
            "6S": {"cot_yon": "DUSUS"}, "6C": {"cot_yon": "DUSUS"},
        }
        info = _fx_macro_cluster_info(current)
        self.assertEqual(info["fx_cluster_state"], "MIXED")

    def test_hic_veri_yoksa_insufficient_data(self):
        from scripts.send_weekly_cot_report import _fx_macro_cluster_info
        info = _fx_macro_cluster_info({})
        self.assertEqual(info["fx_cluster_state"], "INSUFFICIENT_DATA")
        self.assertEqual(info["fx_anchor_status"], "NO_ANCHOR")

    def test_veri_yok_pariteler_ayni_yon_sayilmaz(self):
        from scripts.send_weekly_cot_report import _fx_macro_cluster_info
        # 3 pariteden veri var (hepsi YUKSELIS), 3'u VERI YOK -- 3/6 ile
        # ACTIVE esigine (4) ulasilamaz, MIXED'e duser (veri eksikligi
        # "ayni yon" olarak sayilmiyor).
        current = {
            "6E": {"cot_yon": "YUKSELIS"}, "6J": {"cot_yon": "YUKSELIS"},
            "6B": {"cot_yon": "YUKSELIS"},
        }
        info = _fx_macro_cluster_info(current)
        self.assertEqual(info["fx_cluster_state"], "MIXED")
        self.assertEqual(info["available_count"], 3)

    def test_anchor_veri_yoksa_no_anchor_ama_cluster_etkilenmez(self):
        from scripts.send_weekly_cot_report import _fx_macro_cluster_info
        current = {
            "6E": {"cot_yon": "YUKSELIS"}, "6J": {"cot_yon": "YUKSELIS"},
            "6B": {"cot_yon": "YUKSELIS"}, "6A": {"cot_yon": "YUKSELIS"},
        }
        info = _fx_macro_cluster_info(current)
        self.assertEqual(info["fx_cluster_state"], "ACTIVE")
        self.assertEqual(info["fx_anchor_status"], "NO_ANCHOR")

    def test_build_fx_cluster_lines_metinde_gorunur(self):
        from scripts.send_weekly_cot_report import _build_fx_cluster_lines
        current = {
            "6E": {"cot_yon": "YUKSELIS"}, "6J": {"cot_yon": "YUKSELIS"},
            "6B": {"cot_yon": "YUKSELIS"}, "6A": {"cot_yon": "YUKSELIS"},
            "DX": {"cot_yon": "DUSUS"},
        }
        joined = "\n".join(_build_fx_cluster_lines(current))
        self.assertIn("FX_MACRO_CLUSTER", joined)
        self.assertIn("ACTIVE", joined)
        self.assertIn("Anchor (DX)", joined)


class TestFaz2OneCikanlarKilitFiltresi(unittest.TestCase):
    def test_kilitli_urun_one_cikanlardan_cikarilir(self):
        from scripts.send_weekly_cot_report import _build_one_cikanlar_lines
        current = {
            "PL": {
                "code": "PL", "consensus": "UYUMLU", "oi_change": 2000,
                "oi_prev": 10000, "locked_penalty_applied": True,
            },
        }
        out = _build_one_cikanlar_lines(current)
        joined = "\n".join(out)
        self.assertNotIn("PL:", joined)
        self.assertIn("KİLİTLİ", joined)

    def test_kilitli_olmayan_hala_listelenir(self):
        from scripts.send_weekly_cot_report import _build_one_cikanlar_lines
        current = {
            "PL": {
                "code": "PL", "consensus": "UYUMLU", "oi_change": 2000,
                "oi_prev": 10000, "locked_penalty_applied": True,
            },
            "GC": {
                "code": "GC", "consensus": "UYUMLU", "oi_change": 1500,
                "oi_prev": 10000, "locked_penalty_applied": False,
            },
        }
        out = _build_one_cikanlar_lines(current)
        joined = "\n".join(out)
        self.assertIn("GC:", joined)
        self.assertNotIn("PL:", joined)
        self.assertIn("1 ürün", joined)


class TestFaz2FxClusterTelemetry(unittest.TestCase):
    """FAZ_2_FX_MACRO_CLUSTER_TELEMETRY_V1 (Reis onayi -- 2026-12-30):
    esik sabit kalir, ama her calistirmada kume durumu KALICI bir
    JSONL log'a ekleniyor (ileride manuel kalibrasyon icin)."""

    def test_telemetri_satiri_dogru_alanlarla_yazilir(self):
        import json
        import tempfile
        from pathlib import Path
        from datetime import datetime, timezone
        import scripts.send_weekly_cot_report as mod

        current = {
            "6E": {"cot_yon": "YUKSELIS"}, "6J": {"cot_yon": "YUKSELIS"},
            "6B": {"cot_yon": "YUKSELIS"}, "6A": {"cot_yon": "YUKSELIS"},
            "6S": {"cot_yon": "DUSUS"}, "6C": {"cot_yon": "DUSUS"},
            "DX": {"cot_yon": "DUSUS"},
        }
        with tempfile.TemporaryDirectory() as tmp:
            eski_dosya = mod.FX_CLUSTER_TELEMETRY_FILE
            mod.FX_CLUSTER_TELEMETRY_FILE = Path(tmp) / "fx_cluster_telemetry.jsonl"
            try:
                mod._append_fx_cluster_telemetry(
                    current, datetime(2026, 12, 30, 15, 0, tzinfo=timezone.utc)
                )
                satirlar = mod.FX_CLUSTER_TELEMETRY_FILE.read_text(
                    encoding="utf-8"
                ).strip().splitlines()
                self.assertEqual(len(satirlar), 1)
                kayit = json.loads(satirlar[0])
                self.assertEqual(kayit["fx_cluster_state"], "ACTIVE")
                self.assertEqual(kayit["valid_fx_count"], 6)
                self.assertEqual(kayit["missing_fx_count"], 0)
                self.assertEqual(kayit["anchor_status"], "OK")
                self.assertEqual(kayit["ts_utc"], "2026-12-30T15:00:00Z")
            finally:
                mod.FX_CLUSTER_TELEMETRY_FILE = eski_dosya

    def test_birden_fazla_calistirma_birikir_ustune_yazilmaz(self):
        import tempfile
        from pathlib import Path
        from datetime import datetime, timezone
        import scripts.send_weekly_cot_report as mod

        with tempfile.TemporaryDirectory() as tmp:
            eski_dosya = mod.FX_CLUSTER_TELEMETRY_FILE
            mod.FX_CLUSTER_TELEMETRY_FILE = Path(tmp) / "fx_cluster_telemetry.jsonl"
            try:
                for _ in range(3):
                    mod._append_fx_cluster_telemetry(
                        {}, datetime(2026, 12, 30, 15, 0, tzinfo=timezone.utc)
                    )
                satirlar = mod.FX_CLUSTER_TELEMETRY_FILE.read_text(
                    encoding="utf-8"
                ).strip().splitlines()
                self.assertEqual(len(satirlar), 3)
            finally:
                mod.FX_CLUSTER_TELEMETRY_FILE = eski_dosya

    def test_yazma_hatasi_sessizce_yutulur_raporu_engellemez(self):
        from datetime import datetime, timezone
        import scripts.send_weekly_cot_report as mod
        from pathlib import Path

        eski_dosya = mod.FX_CLUSTER_TELEMETRY_FILE
        # Var olmayan bir sürücü/yol -- yazma hatasi UYDURULUYOR.
        mod.FX_CLUSTER_TELEMETRY_FILE = Path(
            "/nonexistent_root_only_for_test/x/fx_cluster_telemetry.jsonl"
        )
        try:
            # Exception firlatmamali (fail-closed: telemetri kaybı
            # raporun gonderimini ENGELLEMEMELI).
            mod._append_fx_cluster_telemetry(
                {}, datetime(2026, 12, 30, 15, 0, tzinfo=timezone.utc)
            )
        finally:
            mod.FX_CLUSTER_TELEMETRY_FILE = eski_dosya


class TestFaz2IsDataStaleYardimcisi(unittest.TestCase):
    """FAZ_2_STALE_YARDIMCI_BIRLESTIRME_V1 (Reis onayi -- 2026-12-30,
    Secenek A): core/signal_engine.py::is_data_stale() SAF mekanik
    karsilastirma -- esikler BIRLESTIRILMEDI, sadece "age > threshold"
    deseni tek yerde. Hem signal_engine'in kendi UC esigini (48h/168h/
    TTL'ler) hem de raporun gorsel STALE_HEADER kontrolunu dogru
    sekilde kullandigini dogrular."""

    def test_esik_altinda_stale_degil(self):
        from core.signal_engine import is_data_stale
        self.assertFalse(is_data_stale(47.9, 48))

    def test_esik_ustunde_stale(self):
        from core.signal_engine import is_data_stale
        self.assertTrue(is_data_stale(48.1, 48))

    def test_esige_tam_esitse_stale_degil_sinir_davranisi_degismedi(self):
        # Mevcut kod HER YERDE ">" kullaniyordu (">=" degil) -- bu sinir
        # davranisi AYNEN korunmali (pure refactor, davranis degisikligi
        # YOK).
        from core.signal_engine import is_data_stale
        self.assertFalse(is_data_stale(48.0, 48))

    def test_168_saatlik_sert_kilit_esigi_de_calisir(self):
        # COT_MAX_DAYS*24 = 168 -- ayni fonksiyon, FARKLI esik, BIRLESTIRME
        # yok.
        from core.signal_engine import is_data_stale
        self.assertFalse(is_data_stale(167.9, 168))
        self.assertTrue(is_data_stale(168.1, 168))

    def test_rapor_stale_header_ayni_yardimciyi_kullanir(self):
        # scripts/send_weekly_cot_report.py artik core.signal_engine.
        # is_data_stale'i kullaniyor -- import zincirini ve esik
        # DEGISMEDIGINI (hala _COT_FRESH_HOURS=48h, 168h DEGIL) dogrula.
        import scripts.send_weekly_cot_report as mod
        self.assertEqual(mod._COT_FRESH_HOURS, 48)
        self.assertTrue(mod._is_data_stale(48.1, mod._COT_FRESH_HOURS))
        self.assertFalse(mod._is_data_stale(47.9, mod._COT_FRESH_HOURS))


class TestFaz2DataHealthOverrideTuretimi(unittest.TestCase):
    """FAZ_2_DATA_HEALTH_OVERRIDE_DISPLAY_V1 (Reis onayi -- 2026-12-30):
    core/signal_engine.py::derive_data_health/derive_override_applied --
    status_tags'tan SAF turetim, YENI esik/skor YOK. locked_penalty_
    applied (rapor-ozel KILITLI) BILEREK bu turetimin DISINDA -- 2026-
    12-22 A2 izolasyonu korunuyor."""

    def test_bos_status_tags_ok(self):
        from core.signal_engine import derive_data_health, derive_override_applied
        self.assertEqual(derive_data_health([]), "OK")
        self.assertEqual(derive_override_applied([]), [])

    def test_stale_cot_stale_ve_override(self):
        from core.signal_engine import derive_data_health, derive_override_applied
        tags = ["STALE_COT"]
        self.assertEqual(derive_data_health(tags), "STALE")
        self.assertEqual(derive_override_applied(tags), ["STALE_COT"])

    def test_hard_lock_tff_combined_mismatch(self):
        from core.signal_engine import derive_data_health, derive_override_applied
        tags = ["HARD_LOCK:TFF_COMBINED"]
        self.assertEqual(derive_data_health(tags), "MISMATCH")
        self.assertEqual(derive_override_applied(tags), ["HARD_LOCK:TFF_COMBINED"])

    def test_net_aritmetik_celiski_mismatch(self):
        from core.signal_engine import derive_data_health
        self.assertEqual(derive_data_health(["NET_ARITMETIK_CELISKI"]), "MISMATCH")

    def test_mismatch_stale_dan_oncelikli(self):
        # Oncelik: MISMATCH > STALE (Reis onayli sozlesme sirasi).
        from core.signal_engine import derive_data_health
        tags = ["STALE_COT", "NET_ARITMETIK_CELISKI"]
        self.assertEqual(derive_data_health(tags), "MISMATCH")

    def test_partial_kismi(self):
        from core.signal_engine import derive_data_health, derive_override_applied
        tags = ["PARTIAL:EWMA"]
        self.assertEqual(derive_data_health(tags), "KISMI")
        self.assertEqual(derive_override_applied(tags), [])  # PARTIAL bir override DEGIL

    def test_dusuk_guven_zayif_skor_override_sayilmaz(self):
        # DUSUK_GUVEN/ZAYIF_SKOR tanisal etiketler -- sinyali ZORLAMAZ,
        # override_applied'a GIRMEMELI.
        from core.signal_engine import derive_data_health, derive_override_applied
        tags = ["DUSUK_GUVEN"]
        self.assertEqual(derive_override_applied(tags), [])
        self.assertEqual(derive_data_health(tags), "OK")

    def test_kor_nokta_ve_trend_celiski_hard_override(self):
        from core.signal_engine import derive_override_applied
        self.assertEqual(derive_override_applied(["KOR_NOKTA"]), ["KOR_NOKTA"])
        self.assertEqual(
            derive_override_applied(["TREND_CELISKI_HARD"]), ["TREND_CELISKI_HARD"]
        )

    def test_locked_penalty_applied_turetimde_yok_izolasyon_korunuyor(self):
        # 2026-12-22 A2 karari: locked_penalty_applied raporA OZEL kalir,
        # bu SAF turetim fonksiyonlarinin ADI/KAPSAMINDA hic gecmez.
        import core.signal_engine as mod
        import inspect
        kaynak = inspect.getsource(mod.derive_data_health) + inspect.getsource(
            mod.derive_override_applied
        )
        self.assertNotIn("locked_penalty_applied", kaynak)


if __name__ == "__main__":
    unittest.main()
