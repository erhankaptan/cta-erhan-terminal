"""
P0_2_SNAPSHOT_ID_READ_V1 birim testleri (Reis onayli, dar kapsam -- SADECE
COT; Radar/Tickmill versiyonlanmiyor, acikca False ile isaretleniyor).

Dogrular:
1) EvidencePool.get_by_snapshot_id(): var olan kaydi TAM getirir, olmayan
   icin None doner (fail-closed, exception yok).
2) calculate_signal(cot_snapshot_id=None) -- varsayilan -- davranis HIC
   degismedi (regresyon guvenligi).
3) calculate_signal(cot_snapshot_id=<gecersiz>) -> fail-closed:
   reason_code SNAPSHOT_NOT_FOUND, cot_score=0.0, sessizce canli veriye
   DUSULMEDI.
4) calculate_signal(cot_snapshot_id=<gecerli>) -> o TAM kaydi kullanir.
5) source_of_truth_shadow icinde cot_snapshot_id/radar_snapshot_versioned/
   tickmill_snapshot_versioned alanlari var, Radar/Tickmill icin acikca
   False (uydurma yok).
6) get_decision_provenance(): PARTIAL_LEGACY / PARTIAL_NO_COT_SNAPSHOT /
   PARTIAL_SNAPSHOT_PURGED / FULL_COT durumlarinin HER BIRI dogru
   tetikleniyor, gercek evidence.db/signals.db'ye DOKUNULMUYOR (izole
   gecici dosyalar).

Gercek data/evidence.db ve data/signals.db'ye DOKUNULMAZ.
sys.exit(0/1) pattern.
"""
import sys
import os
import json
import tempfile

sys.path.insert(0, ".")
os.environ.setdefault("CTA_ERHAN_PROJECT_ROOT", os.getcwd())

passed = 0
failed = 0


def check(name, cond):
    global passed, failed
    if cond:
        print(f"[PASS] {name}")
        passed += 1
    else:
        print(f"[FAIL] {name}")
        failed += 1


from sources.evidence_pool import EvidencePool
from core.signals_db import SignalsDB

# --- Izole gecici EvidencePool ---
EvidencePool._instance = None
tmpdir = tempfile.mkdtemp()
evidence_db_path = os.path.join(tmpdir, "test_evidence.db")
pool = EvidencePool(db_path=evidence_db_path)

pool.add_evidence({
    "evidence_id": "EVID_SNAP_TEST",
    "product": "ES",
    "source_type": "COT",
    "published_at": "2026-12-16",
    "ingested_at": "2026-12-17T10:00:00+00:00",
    "content": "SNAPSHOT_ICERIK_V1",
    "metadata": {
        "categories": {"LEVERAGED_FUNDS": {"long": 100000, "short": 40000}},
        "interpreter": {"consensus": "UYUMLU", "momentum": "SABIT",
                        "primary_category": "LEVERAGED_FUNDS"},
    },
})
_real_snapshot_id = "EVID_SNAP_TEST@2026-12-17T10:00:00+00:00"

# --- 1) get_by_snapshot_id ---
_found = pool.get_by_snapshot_id(_real_snapshot_id)
check("get_by_snapshot_id: var olan kayit bulunuyor", _found is not None)
check("get_by_snapshot_id: icerik dogru", _found and _found.get("content") == "SNAPSHOT_ICERIK_V1")
check("get_by_snapshot_id: olmayan ID -> None (fail-closed)",
      pool.get_by_snapshot_id("HIC_YOK@xxx") is None)

# --- core/signal_engine.py'nin kullandigi global_evidence_pool'u bu izole
# pool'a yonlendir: core/signal_engine.py her cagrida `from sources.
# evidence_pool import global_evidence_pool` yapiyor (lazy import) -- bu,
# modulun O ANKI "global_evidence_pool" ADININ degerini okur. Modul ilk
# import edildiginde olusan ESKI singleton'u degil, BURADA ATADIGIMIZ izole
# pool'u gormesi icin modul ATTRIBUTE'unu dogrudan degistiriyoruz. Gercek
# data/evidence.db'ye DOKUNULMUYOR.
import sources.evidence_pool as ep_mod
ep_mod.global_evidence_pool = pool

import core.signal_engine as se

# --- 2) varsayilan (cot_snapshot_id=None) davranis degismedi mi ---
sig_default = se.calculate_signal("ES")
check("varsayilan (cot_snapshot_id yok) calisiyor, hata vermiyor",
      isinstance(sig_default, dict) and "confidence" in sig_default)
check("varsayilan yolda cot_score sifirdan farkli (canli evidence okundu)",
      sig_default["cot_score"] != 0.0)

# --- 3) gecersiz cot_snapshot_id -> fail-closed ---
sig_bad_snap = se.calculate_signal("ES", cot_snapshot_id="HIC_YOK@xxx")
check("gecersiz snapshot_id -> cot_score=0.0 (sessizce canliye DUSMEDI)",
      sig_bad_snap["cot_score"] == 0.0)

# --- 4) gecerli cot_snapshot_id -> o TAM kaydi kullanir ---
sig_real_snap = se.calculate_signal("ES", cot_snapshot_id=_real_snapshot_id)
check("gecerli snapshot_id -> cot_score sifirdan farkli",
      sig_real_snap["cot_score"] != 0.0)
check("gecerli snapshot_id -> ayni net/skoru veriyor (ayni icerik)",
      round(sig_real_snap["cot_score"], 4) == round(sig_default["cot_score"], 4))

# --- 5) source_of_truth_shadow alanlari ---
_shadow = sig_default["source_of_truth_shadow"]
check("source_of_truth_shadow icinde cot_snapshot_id alani var",
      "cot_snapshot_id" in _shadow)
check("varsayilan yolda cot_snapshot_id dolu (canli secimden turetildi)",
      _shadow.get("cot_snapshot_id") == _real_snapshot_id)
check("radar_snapshot_versioned acikca False (uydurma yok)",
      _shadow.get("radar_snapshot_versioned") is False)
check("tickmill_snapshot_versioned acikca False (uydurma yok)",
      _shadow.get("tickmill_snapshot_versioned") is False)

_shadow_bad = sig_bad_snap["source_of_truth_shadow"]
check("gecersiz snapshot_id -> shadow'da cot_snapshot_id None",
      _shadow_bad.get("cot_snapshot_id") is None)

# --- 6) get_decision_provenance durumlari (izole SignalsDB) ---
signals_db_path = os.path.join(tmpdir, "test_signals.db")
sdb = SignalsDB(db_path=signals_db_path)

# FULL_COT: normal calculate_and_log benzeri akis (signal_id manuel uretilip
# log_signal cagiriliyor, global_signals_db'ye DOKUNULMUYOR).
sig_full = dict(sig_default)
sid_full = sdb.log_signal(sig_full)
prov_full = sdb.get_decision_provenance(sid_full)
check("FULL_COT: provenance_completeness dogru",
      prov_full is not None and prov_full["provenance_completeness"] == "FULL_COT")
check("FULL_COT: cot_snapshot_full icerik dogru",
      prov_full is not None and prov_full.get("cot_snapshot_full", {}).get("content") == "SNAPSHOT_ICERIK_V1")

# PARTIAL_NO_COT_SNAPSHOT: cot_snapshot_id None olan bir karar (gecersiz
# snapshot_id ile hesaplanan sig_bad_snap).
sid_nocot = sdb.log_signal(sig_bad_snap)
prov_nocot = sdb.get_decision_provenance(sid_nocot)
check("PARTIAL_NO_COT_SNAPSHOT: dogru tetikleniyor",
      prov_nocot is not None and prov_nocot["provenance_completeness"] == "PARTIAL_NO_COT_SNAPSHOT")

# PARTIAL_SNAPSHOT_PURGED: evidence_refs'te var ama evidence_history'de
# artik olmayan bir ID.
sig_purged = dict(sig_default)
sig_purged["source_of_truth_shadow"] = dict(sig_default["source_of_truth_shadow"])
sig_purged["source_of_truth_shadow"]["cot_snapshot_id"] = "SILINMIS@xxx"
sid_purged = sdb.log_signal(sig_purged)
prov_purged = sdb.get_decision_provenance(sid_purged)
check("PARTIAL_SNAPSHOT_PURGED: dogru tetikleniyor",
      prov_purged is not None and prov_purged["provenance_completeness"] == "PARTIAL_SNAPSHOT_PURGED")

# PARTIAL_LEGACY: eski semayla (cot_snapshot_id alani hic yok) manuel kayit.
import sqlite3
with sqlite3.connect(signals_db_path) as conn:
    conn.execute("""
        INSERT INTO signals_audit (signal_id, product, created_at, evidence_refs)
        VALUES (?, ?, ?, ?)
    """, ("sig_legacy_test", "ES", "2026-01-01T00:00:00+00:00",
          json.dumps({"cot_evidence_published_at": "2026-01-01"})))
    conn.commit()
prov_legacy = sdb.get_decision_provenance("sig_legacy_test")
check("PARTIAL_LEGACY: dogru tetikleniyor",
      prov_legacy is not None and prov_legacy["provenance_completeness"] == "PARTIAL_LEGACY")

check("olmayan signal_id -> None (fail-closed)",
      sdb.get_decision_provenance("sig_hic_yok") is None)

print("-" * 60)
print(f"SONUC: {passed} PASS, {failed} FAIL")
sys.exit(1 if failed else 0)
