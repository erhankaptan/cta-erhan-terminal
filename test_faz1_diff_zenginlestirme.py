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
        self.assertIn("Fiyat: +2.0%", joined)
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


if __name__ == "__main__":
    unittest.main()
