# -*- coding: utf-8 -*-
"""
cot_unwind/test_phase2_redteam.py
====================================
COT Unwind Motoru Faz 2 -- calendar_resolver / symbol_mapper /
tolerance_loader / audit_writer icin red-team pytest matrisi.
"""

import ast
import json
import math
import os
import tempfile
from datetime import date, datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

import audit_writer as aw
import calendar_resolver as cr
import symbol_mapper as sm
import tolerance_loader as tl
from contracts import ContractValidationError, UnwindReasonCode


HERE = Path(__file__).parent
SCHEDULE_PATH = str(HERE / "config" / "schedule_cftc.json")
SYMBOL_MAP_PATH = str(HERE / "config" / "symbol_map.json")
TOLERANCE_PATH = str(HERE / "config" / "reconciliation_tolerance.json")


# ============================================================================
# 1) Tatil kaymasi / HOLIDAY_SHIFT_UNCONFIRMED
# ============================================================================

class TestHolidayShift:
    def test_normal_hafta_sorunsuz_cozulur(self):
        sched = cr.load_schedule(SCHEDULE_PATH)
        res = cr.resolve_cot_timestamps("2026-12-16", sched)
        assert res.as_of_ts is not None
        assert res.reason_codes == ()

    def test_bagimsizlik_gunu_haftasi_unconfirmed_doner(self):
        # 2026-07-04 (Independence Day, Cumartesi) -- o haftanin bir
        # gunu (2026-06-29, Pazartesi) verildiginde tatil haftasi tespit
        # edilmeli ve confirmed olmadigi icin reddedilmeli.
        sched = cr.load_schedule(SCHEDULE_PATH)
        res = cr.resolve_cot_timestamps("2026-06-30", sched)
        assert res.as_of_ts is None
        assert res.cutoff_ts is None
        assert res.published_ts is None
        assert UnwindReasonCode.HOLIDAY_SHIFT_UNCONFIRMED in res.reason_codes

    def test_confirmed_shift_kaydi_ile_tatil_haftasi_cozulur(self):
        # Ayni tatil haftasi, ama schedule_cftc.json'a bu tarih icin
        # confirmed=true bir holiday_shifts kaydi eklenirse artik
        # cozulmelidir.
        raw = json.loads(Path(SCHEDULE_PATH).read_text(encoding="utf-8"))
        raw["holiday_shifts"] = [
            {"shift_date": "2026-06-30", "reason": "Bagimsizlik Gunu haftasi (test)", "confirmed": True}
        ]
        raw["schedule_confirmed"] = True
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
            json.dump(raw, f)
            tmp_path = f.name
        try:
            sched = cr.load_schedule(tmp_path)
            res = cr.resolve_cot_timestamps("2026-06-30", sched)
            assert res.as_of_ts is not None
            assert res.reason_codes == ()
        finally:
            os.unlink(tmp_path)

    def test_schedule_confirmed_false_iken_tatile_yakin_tarih_de_flaglenir(self):
        # schedule_confirmed=false (varsayilan dosyamizdaki durum) VE
        # tatile <=3 gun -- haftasi tam tatile denk gelmese bile
        # ihtiyaten flaglenmeli. 2026-01-01 (Yeni Yil, Persembe) --
        # 2026-01-02 (Cuma) tatile 1 gun uzaklikta.
        sched = cr.load_schedule(SCHEDULE_PATH)
        assert sched.schedule_confirmed is False
        res = cr.resolve_cot_timestamps("2026-01-02", sched)
        assert res.as_of_ts is None
        assert UnwindReasonCode.HOLIDAY_SHIFT_UNCONFIRMED in res.reason_codes

    def test_us_federal_holidays_bilinen_tarihleri_icerir_2026(self):
        holidays = cr.us_federal_holidays(2026)
        assert date(2026, 1, 1) in holidays       # New Year's Day
        assert date(2026, 7, 3) in holidays        # Independence Day (observed, 4 Tem Cumartesi)
        assert date(2026, 12, 25) in holidays      # Christmas


# ============================================================================
# 2) Ciplak tarih -> UTC-aware donusum ve DST gecis/belirsizlik reddi
# ============================================================================

class TestBareDateToUtcAware:
    def test_uretilen_ts_utc_aware(self):
        sched = cr.load_schedule(SCHEDULE_PATH)
        res = cr.resolve_cot_timestamps("2026-12-16", sched)
        assert res.cutoff_ts.tzinfo is not None
        assert res.cutoff_ts.utcoffset() is not None
        assert res.published_ts.tzinfo is not None

    def test_cutoff_sali_published_cuma_sonrasidir(self):
        sched = cr.load_schedule(SCHEDULE_PATH)
        res = cr.resolve_cot_timestamps("2026-12-16", sched)
        assert res.published_ts > res.cutoff_ts

    def test_gecersiz_tarih_string_reddedilir(self):
        sched = cr.load_schedule(SCHEDULE_PATH)
        with pytest.raises(ContractValidationError):
            cr.resolve_cot_timestamps("16-12-2026", sched)
        with pytest.raises(ContractValidationError):
            cr.resolve_cot_timestamps("not-a-date", sched)

    def test_america_new_york_dst_fallback_belirsizligi_reddedilir(self):
        # 2026 ABD DST bitisi: 1 Kasim 2026 (ilk Pazar), 01:00-02:00
        # yerel saat araligi iki kez yasanir (belirsiz). cutoff_weekday'i
        # SUN yaparak bu tarihi dogrudan hedefliyoruz; bu hafta hicbir
        # ABD federal tatiline yakin degildir (Baslarin Gunu/Sukran Gunu'ne
        # >=10 gun uzaklikta), bu yuzden tatil kontrolu devreye girmez ve
        # SADECE DST mantigi test edilir.
        sched = cr.CftcSchedule(
            schema_version="1.0", schedule_version="test", schedule_confirmed=True,
            timezone="America/New_York", cutoff_weekday="SUN", cutoff_time_local="01:30:00",
            published_weekday="SUN", published_time_local="01:30:00", holiday_shifts=(),
        )
        with pytest.raises(ContractValidationError):
            cr.resolve_cot_timestamps("2026-11-01", sched)

    def test_europe_paris_dst_fallback_belirsizligi_reddedilir(self):
        # 2026 AB DST bitisi: 25 Ekim 2026 (son Pazar), 02:00-03:00 yerel
        # saat araligi iki kez yasanir.
        sched = cr.CftcSchedule(
            schema_version="1.0", schedule_version="test", schedule_confirmed=True,
            timezone="Europe/Paris", cutoff_weekday="SUN", cutoff_time_local="02:30:00",
            published_weekday="SUN", published_time_local="02:30:00", holiday_shifts=(),
        )
        with pytest.raises(ContractValidationError):
            cr.resolve_cot_timestamps("2026-10-25", sched)

    def test_dst_disi_sincronize_saat_sorunsuz_cozulur(self):
        sched = cr.CftcSchedule(
            schema_version="1.0", schedule_version="test", schedule_confirmed=True,
            timezone="America/New_York", cutoff_weekday="SUN", cutoff_time_local="01:30:00",
            published_weekday="SUN", published_time_local="01:30:00", holiday_shifts=(),
        )
        # Ayni saat, DST gecisinden UZAK bir Pazar (belirsizlik yok).
        res = cr.resolve_cot_timestamps("2026-11-08", sched)
        assert res.cutoff_ts is not None

    def test_load_schedule_bozuk_dosyayi_reddeder(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
            f.write("{not valid json")
            tmp_path = f.name
        try:
            with pytest.raises(cr.ScheduleConfigError):
                cr.load_schedule(tmp_path)
        finally:
            os.unlink(tmp_path)

    def test_load_schedule_eksik_alan_reddedilir(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
            json.dump({"schema_version": "1.0"}, f)
            tmp_path = f.name
        try:
            with pytest.raises(cr.ScheduleConfigError):
                cr.load_schedule(tmp_path)
        finally:
            os.unlink(tmp_path)


# ============================================================================
# 3) ReportFamily eslemesi ve belirsiz aile reddi
# ============================================================================

class TestReportFamilyMapping:
    def test_tff_disagg_dogru_cozulur(self):
        assert sm.resolve_report_type("TFF") == "TFF"
        assert sm.resolve_report_type("disagg") == "DISAGG"

    def test_bilinmeyen_report_type_unknown_doner(self):
        assert sm.resolve_report_type("LEGACY") == "UNKNOWN"
        assert sm.resolve_report_type(None) == "UNKNOWN"

    def test_combined_futures_only_ayri_eksende_cozulur(self):
        assert sm.resolve_position_count_family("Combined") == "COMBINED"
        assert sm.resolve_position_count_family("Futures Only") == "FUTURES_ONLY"
        assert sm.resolve_position_count_family(None) == "UNKNOWN"

    def test_report_type_alanina_combined_verilirse_reddedilir(self):
        # Faz 1'in duzeltilen hatasinin TEKRARINI engelleyen kritik test:
        # "Combined" bir report_type DEGIL, bir position_count_family'dir.
        with pytest.raises(sm.AmbiguousReportFamilyAxisError):
            sm.verify_report_family_mapping("Combined", None)
        with pytest.raises(sm.AmbiguousReportFamilyAxisError):
            sm.verify_report_family_mapping("Futures Only", None)

    def test_position_count_alanina_tff_verilirse_reddedilir(self):
        with pytest.raises(sm.AmbiguousReportFamilyAxisError):
            sm.verify_report_family_mapping(None, "TFF")
        with pytest.raises(sm.AmbiguousReportFamilyAxisError):
            sm.verify_report_family_mapping(None, "DISAGG")

    def test_her_iki_eksen_de_gecerliyse_normal_sekilde_cozulur(self):
        report_type, position_count, note = sm.verify_report_family_mapping("TFF", "Combined")
        assert report_type == "TFF"
        assert position_count == "COMBINED"
        assert note is None

    def test_resolve_contracts_report_family_dogrudan_esler(self):
        from contracts import ReportFamily
        assert sm.resolve_contracts_report_family("TFF") is ReportFamily.TFF
        assert sm.resolve_contracts_report_family("DISAGG") is ReportFamily.DISAGG
        assert sm.resolve_contracts_report_family("UNKNOWN") is ReportFamily.UNKNOWN

    def test_symbol_map_dosyasindaki_degerler_cftc_cot_py_ile_tutarli(self):
        smap = sm.load_symbol_map(SYMBOL_MAP_PATH)
        # Tarama ile dogrulanmis birkac ornek (sources/adapters/cftc_cot.py)
        assert smap.mappings["ES"].report_type == "TFF"
        assert smap.mappings["GC"].report_type == "DISAGG"
        assert smap.mappings["PA"].report_type == "DISAGG"
        assert smap.mappings["DX"].report_type == "TFF"
        # position_count_family CTA Erhan'da hic tutulmuyor -- hepsi UNKNOWN
        assert all(m.position_count_family == "UNKNOWN" for m in smap.mappings.values())

    def test_symbol_map_bozuk_report_type_reddedilir(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
            json.dump({"schema_version": "1.0", "symbols": {
                "XX": {"cot_market_code": "TEST", "report_type": "LEGACY"}
            }}, f)
            tmp_path = f.name
        try:
            with pytest.raises(sm.SymbolMapConfigError):
                sm.load_symbol_map(tmp_path)
        finally:
            os.unlink(tmp_path)


# ============================================================================
# 4) tolerance yokken UNRESOLVED, sapmada COT_MISMATCH
# ============================================================================

class TestToleranceLoader:
    def test_config_default_tolerance_null_ise_unresolved(self):
        cfg = tl.load_tolerance_config(TOLERANCE_PATH)
        assert cfg.default_tolerance is None
        status = tl.reconcile(cfg, "GC", 20.0, 50.0, 20.0, 90.0)
        assert status == "UNRESOLVED"

    def test_per_symbol_override_ile_tutarli_veri_ok_doner(self):
        raw = json.loads(Path(TOLERANCE_PATH).read_text(encoding="utf-8"))
        raw["per_symbol_overrides"] = {"GC": 1.0}
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
            json.dump(raw, f)
            tmp_path = f.name
        try:
            cfg = tl.load_tolerance_config(tmp_path)
            assert tl.resolve_tolerance(cfg, "GC") == 1.0
            assert tl.resolve_tolerance(cfg, "SI") is None  # override yok, default de null
            status = tl.reconcile(cfg, "GC", 20.0, 50.0, 20.0, 90.5)
            assert status == "OK"
        finally:
            os.unlink(tmp_path)

    def test_sapma_tolerans_disi_ise_mismatch(self):
        raw = json.loads(Path(TOLERANCE_PATH).read_text(encoding="utf-8"))
        raw["default_tolerance"] = 0.5
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
            json.dump(raw, f)
            tmp_path = f.name
        try:
            cfg = tl.load_tolerance_config(tmp_path)
            status = tl.reconcile(cfg, "ANY", 20.0, 50.0, 20.0, 200.0)
            assert status == "COT_MISMATCH"
        finally:
            os.unlink(tmp_path)

    def test_negatif_tolerance_config_reddedilir(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
            json.dump({"schema_version": "1.0", "default_tolerance": -1.0}, f)
            tmp_path = f.name
        try:
            with pytest.raises(tl.ToleranceConfigError):
                tl.load_tolerance_config(tmp_path)
        finally:
            os.unlink(tmp_path)

    def test_calibration_report_bos_ornek_hicbir_sayi_uretmez(self):
        report = tl.calibration_report([])
        assert report.sample_size == 0
        assert report.suggested_tolerance_p99 is None

    def test_calibration_report_kucuk_ornek_uyari_icerir(self):
        report = tl.calibration_report([1.0, 2.0, 3.0])
        assert report.sample_size == 3
        assert "kucuk" in report.note.lower() or "küçük" in report.note.lower()
        assert report.suggested_tolerance_p99 is not None

    def test_calibration_report_nan_ornek_reddedilir(self):
        with pytest.raises(ContractValidationError):
            tl.calibration_report([1.0, math.nan, 3.0])


# ============================================================================
# 5) symbol_map kapsama orani ve bilinmeyen sembol
# ============================================================================

class TestCoverage:
    def test_tam_kapsama(self):
        smap = sm.load_symbol_map(SYMBOL_MAP_PATH)
        result = sm.check_coverage(smap, ("ES", "GC", "PA"), min_coverage_ratio=1.0)
        assert result.coverage_ratio == 1.0
        assert result.unmapped_symbols == ()
        assert result.is_blocking is False

    def test_bilinmeyen_sembol_unmapped_listesine_duser(self):
        smap = sm.load_symbol_map(SYMBOL_MAP_PATH)
        result = sm.check_coverage(smap, ("ES", "ZZZZ_BILINMEYEN"), min_coverage_ratio=0.0)
        assert "ZZZZ_BILINMEYEN" in result.unmapped_symbols
        assert "ES" in result.mapped_symbols
        assert result.coverage_ratio == 0.5

    def test_min_coverage_altinda_blocking_true(self):
        smap = sm.load_symbol_map(SYMBOL_MAP_PATH)
        result = sm.check_coverage(smap, ("ES", "ZZZZ_BILINMEYEN"), min_coverage_ratio=0.9)
        assert result.is_blocking is True

    def test_bos_aktif_sembol_listesi_sifir_orana_duser_hata_vermez(self):
        smap = sm.load_symbol_map(SYMBOL_MAP_PATH)
        result = sm.check_coverage(smap, (), min_coverage_ratio=0.5)
        assert result.coverage_ratio == 0.0

    def test_active_symbols_liste_verilirse_reddedilir(self):
        smap = sm.load_symbol_map(SYMBOL_MAP_PATH)
        with pytest.raises(ContractValidationError):
            sm.check_coverage(smap, ["ES"], min_coverage_ratio=0.0)  # type: ignore[arg-type]


# ============================================================================
# 6) audit_writer: fsync / zincir butunlugu / manipulasyon tespiti
# ============================================================================

class TestAuditWriter:
    def test_tek_kayit_zincir_genesis_ile_baslar(self, tmp_path):
        audit_path = str(tmp_path / "audit.jsonl")
        rec = aw.append_record(audit_path, {"symbol": "GC", "score": 1.0})
        assert rec["seq"] == 0
        assert rec["chain_prev_hash"] == "GENESIS"
        result = aw.verify_audit_chain(audit_path)
        assert result.ok is True
        assert result.total_records == 1

    def test_ardisik_kayitlar_zincirlenir(self, tmp_path):
        audit_path = str(tmp_path / "audit.jsonl")
        r1 = aw.append_record(audit_path, {"symbol": "GC", "score": 1.0})
        r2 = aw.append_record(audit_path, {"symbol": "GC", "score": 2.0})
        assert r2["chain_prev_hash"] == r1["chain_hash"]
        result = aw.verify_audit_chain(audit_path)
        assert result.ok is True
        assert result.total_records == 2

    def test_eski_satir_degismez_yenisi_eklenir(self, tmp_path):
        audit_path = str(tmp_path / "audit.jsonl")
        aw.append_record(audit_path, {"symbol": "GC", "score": 1.0})
        with open(audit_path, "r", encoding="utf-8") as f:
            ilk_icerik = f.read()
        aw.append_record(audit_path, {"symbol": "GC", "score": 2.0})
        with open(audit_path, "r", encoding="utf-8") as f:
            yeni_icerik = f.read()
        assert yeni_icerik.startswith(ilk_icerik)

    def test_payload_manipulasyonu_tespit_edilir(self, tmp_path):
        audit_path = str(tmp_path / "audit.jsonl")
        aw.append_record(audit_path, {"symbol": "GC", "score": 1.0})
        aw.append_record(audit_path, {"symbol": "GC", "score": 2.0})

        lines = Path(audit_path).read_text(encoding="utf-8").splitlines()
        rec0 = json.loads(lines[0])
        rec0["payload"]["score"] = 999.0  # payload'u sessizce degistir
        lines[0] = json.dumps(rec0, sort_keys=True)
        Path(audit_path).write_text("\n".join(lines) + "\n", encoding="utf-8")

        result = aw.verify_audit_chain(audit_path)
        assert result.ok is False
        assert result.broken_at_seq == 0
        assert "payload" in result.reason.lower() or "degistir" in result.reason.lower()

    def test_chain_hash_manipulasyonu_tespit_edilir(self, tmp_path):
        audit_path = str(tmp_path / "audit.jsonl")
        aw.append_record(audit_path, {"symbol": "GC", "score": 1.0})
        aw.append_record(audit_path, {"symbol": "GC", "score": 2.0})

        lines = Path(audit_path).read_text(encoding="utf-8").splitlines()
        rec1 = json.loads(lines[1])
        rec1["chain_hash"] = "a" * 64  # dogrudan chain_hash'i sahteleştir
        lines[1] = json.dumps(rec1, sort_keys=True)
        Path(audit_path).write_text("\n".join(lines) + "\n", encoding="utf-8")

        result = aw.verify_audit_chain(audit_path)
        assert result.ok is False
        assert result.broken_at_seq == 1

    def test_satir_silinmesi_tespit_edilir(self, tmp_path):
        audit_path = str(tmp_path / "audit.jsonl")
        aw.append_record(audit_path, {"symbol": "GC", "score": 1.0})
        aw.append_record(audit_path, {"symbol": "GC", "score": 2.0})
        aw.append_record(audit_path, {"symbol": "GC", "score": 3.0})

        lines = Path(audit_path).read_text(encoding="utf-8").splitlines()
        # Ortadaki satiri (seq=1) sil -- zincir seq=0 -> seq=2 olarak kopar.
        del lines[1]
        Path(audit_path).write_text("\n".join(lines) + "\n", encoding="utf-8")

        result = aw.verify_audit_chain(audit_path)
        assert result.ok is False
        assert "silinmis" in result.reason.lower() or "eslesmiyor" in result.reason.lower()

    def test_bos_dosya_gecerli_sayilir(self, tmp_path):
        audit_path = str(tmp_path / "bos.jsonl")
        result = aw.verify_audit_chain(audit_path)
        assert result.ok is True
        assert result.total_records == 0

    def test_fsync_sonrasi_veri_diskte_okunabilir(self, tmp_path):
        audit_path = str(tmp_path / "audit.jsonl")
        aw.append_record(audit_path, {"symbol": "GC", "score": 1.0})
        # Dosyayi yeniden ac ve oku -- fsync'in gercekten calistigini
        # (en azindan hata vermeden tamamlandigini) dolayli dogrular.
        with open(audit_path, "r", encoding="utf-8") as f:
            content = f.read()
        assert "GC" in content

    def test_kilit_dosyasi_islem_sonunda_temizlenir(self, tmp_path):
        audit_path = str(tmp_path / "audit.jsonl")
        aw.append_record(audit_path, {"symbol": "GC", "score": 1.0})
        assert not os.path.exists(audit_path + ".lock")

    def test_mevcut_kilit_varken_zaman_asimi_ile_reddedilir(self, tmp_path):
        audit_path = str(tmp_path / "audit.jsonl")
        lock_path = audit_path + ".lock"
        fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.close(fd)
        try:
            with pytest.raises(aw.AuditWriteError):
                with aw._FileLock(lock_path, timeout_seconds=0.2, poll_interval=0.05):
                    pass
        finally:
            os.remove(lock_path)

    def test_datetime_utc_olmayan_payload_hashlenirken_reddedilir(self, tmp_path):
        audit_path = str(tmp_path / "audit.jsonl")
        with pytest.raises(ContractValidationError):
            aw.append_record(audit_path, {"ts": datetime(2026, 12, 19)})  # tz-naive


# ============================================================================
# 7) AST izolasyon kontrolu (Tulpar modullerine sifir import) -- tum Faz 2
# ============================================================================

class TestTulparIsolation:
    PHASE2_MODULES = ("calendar_resolver.py", "symbol_mapper.py",
                       "tolerance_loader.py", "audit_writer.py")
    YASAKLI_KOK_MODULLER = {
        "accounts", "execution", "risk", "safety", "governance",
        "audit_logging", "tulpar",
    }

    @pytest.mark.parametrize("modul_adi", PHASE2_MODULES)
    def test_modul_tulpar_import_etmiyor(self, modul_adi):
        src = (HERE / modul_adi).read_text(encoding="utf-8")
        tree = ast.parse(src)
        bulunan = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    kok = alias.name.split(".")[0]
                    if kok in self.YASAKLI_KOK_MODULLER:
                        bulunan.append(alias.name)
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    kok = node.module.split(".")[0]
                    if kok in self.YASAKLI_KOK_MODULLER:
                        bulunan.append(node.module)
        assert not bulunan, f"{modul_adi} Tulpar'a ait modul(ler) import ediyor: {bulunan}"

    def test_hicbir_faz2_modulu_cta_cot_cme_adapter_veya_cta_data_quality_import_etmiyor(self):
        yasakli_dosya_adlari = {"cta_cot_cme_adapter", "cta_data_quality"}
        for modul_adi in self.PHASE2_MODULES:
            src = (HERE / modul_adi).read_text(encoding="utf-8")
            tree = ast.parse(src)
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom) and node.module:
                    assert node.module.split(".")[0] not in yasakli_dosya_adlari, (
                        f"{modul_adi} dokunulmamasi gereken bir dosyayi import ediyor: {node.module}"
                    )

    def test_hicbir_faz2_modulu_cot_interpreter_net_aritmetik_celiski_mantigini_degistirmiyor(self):
        # Faz 2 modulleri sources/cot_interpreter.py'yi HIC import etmemeli
        # (NET_ARITMETIK_CELISKI'ye dokunmamak icin en guvenli yol onu hic
        # import etmemektir -- bu motor CTA Erhan'in kendi ic sinyal
        # motorundan tamamen BAGIMSIZ calisir).
        for modul_adi in self.PHASE2_MODULES:
            src = (HERE / modul_adi).read_text(encoding="utf-8")
            tree = ast.parse(src)
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom) and node.module:
                    assert "cot_interpreter" not in node.module, (
                        f"{modul_adi} cot_interpreter'i import ediyor -- bu beklenmiyor."
                    )
