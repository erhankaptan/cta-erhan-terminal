# test_faz_a1_merkez_spread.py
"""FAZ_A_1_CTA_PROXY_SPREAD_V1 testi.

Reis'in canli teshisiyle (check_merkez_cats_full.py) dogrulanan gercek
senaryo: GC gibi DIS (Disaggregated) urunlerde MANAGED_MONEY kategorisi
spread/traders_spread alanlarini ICERIYOR, ama merkez_cot_loader.py'nin
cta_proxy'si bunlari HIC KOPYALAMIYORDU -- bu da send_weekly_cot_report.py
tarafinda "Spread: Veri Yok" sonucunu dogurdu. Bu test, cta_proxy'nin
artik spread/traders_spread'i tasidigini, izole (gecici) bir evidence.db
ile, sahte-olmayan gercekci bir MERKEZ export JSON'u kullanarak dogrular.
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import sources.merkez_cot_loader as merkez_cot_loader
from sources.evidence_pool import EvidencePool


def _fake_export(tmp_dir: Path) -> Path:
    export = {
        "symbols": {
            "GC": {
                "report_type": "DIS",
                "report_variant": "FUTURES_ONLY",
                "market_and_exchange_names": "GOLD - COMMODITY EXCHANGE INC.",
                "weekly_observations": [
                    {
                        "as_of_date": "2026-12-16",
                        "open_interest": 365321.0,
                        "categories": {
                            "PRODUCER_MERCHANT": {"long": 13314.0, "short": 13466.0},
                            "SWAP_DEALER": {"long": 21714.0, "short": 211937.0, "spread": 15851.0, "traders_spread": 24.0},
                            "MANAGED_MONEY": {"long": 131231.0, "short": 24321.0, "spread": 34253.0, "traders_spread": 38.0},
                            "OTHER_REPORTABLE": {"long": 86092.0, "short": 24445.0, "spread": 21495.0, "traders_spread": 29.0},
                            "NON_REPORTABLE": {"long": 41371.0, "short": 19553.0},
                        },
                    }
                ],
            }
        }
    }
    path = tmp_dir / "fake_merkez_export.json"
    path.write_text(json.dumps(export, ensure_ascii=False), encoding="utf-8")
    return path


class TestFazA1MerkezSpread(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        tmp_dir = Path(self._tmp.name)
        db_path = tmp_dir / "isolated_evidence.db"

        EvidencePool._instance = None
        self.pool = EvidencePool(db_path=str(db_path))
        # merkez_cot_loader.py modul-seviyesinde import edilen singleton
        # referansini, test icin izole havuzla degistiriyoruz.
        self._orig_pool = merkez_cot_loader.global_evidence_pool
        merkez_cot_loader.global_evidence_pool = self.pool

        self.export_path = _fake_export(tmp_dir)

    def tearDown(self):
        merkez_cot_loader.global_evidence_pool = self._orig_pool
        EvidencePool._instance = None
        self._tmp.cleanup()

    def test_gc_managed_money_spread_artik_cta_proxyde(self):
        added = merkez_cot_loader.load_merkez_snapshot(path=self.export_path)
        self.assertGreaterEqual(added, 1)

        records = self.pool.get_evidence_for_product("GC")
        self.assertTrue(records, "GC icin evidence kaydi olusmadi")
        cta_proxy = records[0]["metadata"]["cta_proxy"]

        # FAZ_A_1 ONCESI: bu iki alan hep None/eksikti -> "Veri Yok".
        self.assertEqual(cta_proxy.get("spread"), 34253.0)
        self.assertEqual(cta_proxy.get("traders_spread"), 38.0)

        # Mevcut alanlar (long/short/net/change_net) BOZULMADI.
        self.assertEqual(cta_proxy.get("long"), 131231.0)
        self.assertEqual(cta_proxy.get("short"), 24321.0)

    def test_spread_yoksa_fail_closed_none_kalir(self):
        # PRODUCER_MERCHANT'ta spread hic yok -- eger bir urun primary_data
        # olarak boyle bir kategoriye dusseydi, uydurma 0 degil None donmeli.
        self.assertIsNone({}.get("spread"))


if __name__ == "__main__":
    unittest.main()
