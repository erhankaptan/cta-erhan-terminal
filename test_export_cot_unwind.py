# test_export_cot_unwind.py
"""FAZ_COT_UNWIND_EXPORT_KOPRUSU_V1 testleri (Reis onayi -- 2026-12-30).

scripts/export_cot_unwind.py -- "cot_unwind -> data/ -> GitHub Actions
kalici koprusu" entegrasyon testleri. Gercek dosya sistemi kullanir
(tempfile ile izole edilmis bir data/ klasoru), cot_unwind_runner'i
GERCEKTEN cagirir (mock YOK) -- boylece uctan uca (weekly_history ->
runner -> export JSON + audit-chain + marker) dogrulanir.
"""
import importlib
import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

_REPO_ROOT = Path(__file__).resolve().parent
_SCRIPTS_DIR = _REPO_ROOT / "scripts"
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

import export_cot_unwind  # noqa: E402  (scripts/ icindeki bare-name import)


def _wh_payload(report_date="2026-12-23"):
    return {
        "ES": [
            {
                "report_date": report_date,
                "report_type": "TFF",
                "open_interest": 2000.0,
                "cta_proxy": {"long": 300.0, "short": 100.0, "net": 200.0},
            }
        ]
    }


class _IzoleEdilmisDataKlasoru(unittest.TestCase):
    """Her test KENDI gecici data/ klasorunu kullanir -- gercek repo'nun
    data/cot_unwind_export.json / marker / audit dosyalarina DOKUNULMAZ."""

    def setUp(self):
        self._tmp = TemporaryDirectory()
        self.data_dir = Path(self._tmp.name)
        self._orig = (
            export_cot_unwind.DATA_DIR,
            export_cot_unwind.WEEKLY_HISTORY_PATH,
            export_cot_unwind.EXPORT_OUT_PATH,
            export_cot_unwind.AUDIT_PATH,
            export_cot_unwind.MARKER_PATH,
        )
        export_cot_unwind.DATA_DIR = self.data_dir
        export_cot_unwind.WEEKLY_HISTORY_PATH = self.data_dir / "cot_weekly_history.json"
        export_cot_unwind.EXPORT_OUT_PATH = self.data_dir / "cot_unwind_export.json"
        export_cot_unwind.AUDIT_PATH = self.data_dir / "cot_unwind_audit_chain.jsonl"
        export_cot_unwind.MARKER_PATH = self.data_dir / "cot_unwind_export_marker.json"

    def tearDown(self):
        (
            export_cot_unwind.DATA_DIR,
            export_cot_unwind.WEEKLY_HISTORY_PATH,
            export_cot_unwind.EXPORT_OUT_PATH,
            export_cot_unwind.AUDIT_PATH,
            export_cot_unwind.MARKER_PATH,
        ) = self._orig
        self._tmp.cleanup()

    def _write_weekly_history(self, payload):
        export_cot_unwind.WEEKLY_HISTORY_PATH.parent.mkdir(parents=True, exist_ok=True)
        export_cot_unwind.WEEKLY_HISTORY_PATH.write_text(
            json.dumps(payload), encoding="utf-8"
        )


class TestExportCotUnwindUctanUca(_IzoleEdilmisDataKlasoru):
    def test_ilk_calistirma_export_audit_marker_uretir(self):
        self._write_weekly_history(_wh_payload("2026-12-23"))
        rc = export_cot_unwind.main()
        self.assertEqual(rc, 0)
        self.assertTrue(export_cot_unwind.EXPORT_OUT_PATH.exists())
        self.assertTrue(export_cot_unwind.AUDIT_PATH.exists())
        self.assertTrue(export_cot_unwind.MARKER_PATH.exists())

        payload = json.loads(export_cot_unwind.EXPORT_OUT_PATH.read_text(encoding="utf-8"))
        self.assertIn("ES", payload["symbols"])

        marker = json.loads(export_cot_unwind.MARKER_PATH.read_text(encoding="utf-8"))
        self.assertEqual(marker["last_exported_report_date"], "2026-12-23")

    def test_report_date_degismezse_ikinci_calistirma_atlar_gereksiz_diff_yok(self):
        self._write_weekly_history(_wh_payload("2026-12-23"))
        export_cot_unwind.main()
        audit_satir_sayisi_once = len(
            export_cot_unwind.AUDIT_PATH.read_text(encoding="utf-8").splitlines()
        )
        export_ilk_icerik = export_cot_unwind.EXPORT_OUT_PATH.read_text(encoding="utf-8")

        # AYNI report_date ile IKINCI calistirma -- runner HIC cagrilmamali,
        # audit-chain'e YENI SATIR eklenmemeli, export dosyasi DEGISMEMELI.
        rc = export_cot_unwind.main()
        self.assertEqual(rc, 0)
        audit_satir_sayisi_sonra = len(
            export_cot_unwind.AUDIT_PATH.read_text(encoding="utf-8").splitlines()
        )
        self.assertEqual(audit_satir_sayisi_once, audit_satir_sayisi_sonra)
        self.assertEqual(
            export_ilk_icerik,
            export_cot_unwind.EXPORT_OUT_PATH.read_text(encoding="utf-8"),
        )

    def test_report_date_degisirse_yeniden_calisir_ve_marker_guncellenir(self):
        self._write_weekly_history(_wh_payload("2026-12-23"))
        export_cot_unwind.main()
        audit_satir_sayisi_ilk = len(
            export_cot_unwind.AUDIT_PATH.read_text(encoding="utf-8").splitlines()
        )
        self.assertGreater(audit_satir_sayisi_ilk, 0)

        self._write_weekly_history(_wh_payload("2026-12-30"))
        rc = export_cot_unwind.main()
        self.assertEqual(rc, 0)
        marker = json.loads(export_cot_unwind.MARKER_PATH.read_text(encoding="utf-8"))
        self.assertEqual(marker["last_exported_report_date"], "2026-12-30")
        audit_satir_sayisi_sonra = len(
            export_cot_unwind.AUDIT_PATH.read_text(encoding="utf-8").splitlines()
        )
        # IKINCI (farkli report_date'li) calistirma, audit-chain'e YENI
        # satirlar EKLEMELI (append-only -- tam sayisi, varsayilan symbol_
        # map'teki proxy/micro-kontrat eslesmelerine (orn. MES->ES) bagli
        # oldugundan, kesin sayi yerine "arti" oldugu dogrulanir).
        self.assertGreater(audit_satir_sayisi_sonra, audit_satir_sayisi_ilk)

    def test_weekly_history_bos_ise_fail_closed_calistirmaz_crash_etmez(self):
        # cot_weekly_history.json HIC YOK -- fail-closed: export atlanir,
        # pipeline CRASH ETMEZ, return code 0 kalir.
        rc = export_cot_unwind.main()
        self.assertEqual(rc, 0)
        self.assertFalse(export_cot_unwind.EXPORT_OUT_PATH.exists())
        self.assertFalse(export_cot_unwind.MARKER_PATH.exists())

    def test_kapsam_izolasyonu_unwind_thresholds_ve_kapsam_raporu_dokunulmaz(self):
        """Reis'in acik kosulu: unwind_thresholds.json null alanlari,
        kapsam_raporu.json, CHURN_WATCH -- bu koprunun dokunmadigi
        dosyalar. export_cot_unwind.py kaynak kodu bu dosya adlarini
        HICBIR SEKILDE yazmaya/degistirmeye calismamali."""
        import ast
        import inspect

        # Modul docstring'i (aciklayici yorum) bu dosya adlarindan BAHSEDER
        # -- bu BEKLENEN ve ZARARSIZDIR (dokumantasyon). Asil kosul, bu
        # dosya adlarinin FONKSIYONEL KODDA (yol/sabit olarak) hic
        # GECMEMESI -- bu yuzden AST ile docstring'ler cikarilip sadece
        # geri kalan kaynak kontrol edilir.
        tree = ast.parse(inspect.getsource(export_cot_unwind))
        module_docstring = ast.get_docstring(tree) or ""
        full_source = inspect.getsource(export_cot_unwind)
        kaynak_docstring_haric = full_source.replace(module_docstring, "", 1)
        self.assertNotIn("unwind_thresholds.json", kaynak_docstring_haric)
        self.assertNotIn("kapsam_raporu.json", kaynak_docstring_haric)
        self.assertNotIn("CHURN_WATCH", kaynak_docstring_haric)


if __name__ == "__main__":
    unittest.main()
