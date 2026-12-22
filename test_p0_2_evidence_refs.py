"""
P0_2_EVIDENCE_REFS_V1 birim testleri (Asama 1): calculate_signal()'in
source_of_truth_shadow zarfinin Radar/Tickmill/Trend'i de kapsayacak
sekilde genisletilmesi, ve bunun signals_audit.evidence_refs kolonuna
kalici olarak yazilip get_decision_provenance() ile geri okunabilmesi.

KRITIK KONTROL: compute_confidence()'a giden radar_age_hours/
tickmill_age_hours parametreleri (varsayilan 0.0) bu degisiklikle
DEGISMEDI -- confidence/signal DAVRANISI AYNI kalmali (P2-2 ayri onay
bekliyor). Gercek signals.db'ye DOKUNULMAZ -- gecici, izole bir sqlite
dosyasi kullanilir.

sys.exit(0/1) pattern.
"""
import sys
import os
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


from core.signal_engine import calculate_signal
from core.signals_db import SignalsDB

# --- 1) calculate_signal() genisletilmis source_of_truth_shadow donduruyor mu? ---
sig = calculate_signal("ES")
shadow = sig.get("source_of_truth_shadow", {})

check("source_of_truth_shadow: cot alanlari hala var (eski davranis korundu)",
      "cot_evidence_published_at" in shadow and "cot_age_hours_at_decision" in shadow)
check("source_of_truth_shadow: radar_snapshot_file alani eklendi",
      "radar_snapshot_file" in shadow)
check("source_of_truth_shadow: radar_evidence_age_hours_at_decision alani eklendi",
      "radar_evidence_age_hours_at_decision" in shadow)
check("source_of_truth_shadow: tickmill_latest_file alani eklendi",
      "tickmill_latest_file" in shadow)
check("source_of_truth_shadow: tickmill_evidence_age_hours_at_decision alani eklendi",
      "tickmill_evidence_age_hours_at_decision" in shadow)
check("source_of_truth_shadow: trend_freshness_at_decision alani eklendi",
      "trend_freshness_at_decision" in shadow)
check("source_of_truth_shadow: trend_age_hours_at_decision alani eklendi",
      "trend_age_hours_at_decision" in shadow)

# --- 2) KRITIK: confidence/signal hesaplama DAVRANISI DEGISMEDI mi? ---
# Ayni urun icin calculate_signal() iki kez cagrilir (COT/Radar/Tickmill
# dosyalari arada degismez), confidence/final_score/signal AYNI cikmali --
# yoksa P0-2 degisikligi istemeden P2-2'ye (canli esikler) sizmis demektir.
sig2 = calculate_signal("ES")
check("DAVRANIS DEGISMEDI: confidence ayni",
      sig["confidence"] == sig2["confidence"])
check("DAVRANIS DEGISMEDI: final_score ayni",
      sig["final_score"] == sig2["final_score"])
check("DAVRANIS DEGISMEDI: signal ayni",
      sig["signal"] == sig2["signal"])

# --- 3) signals_audit'e evidence_refs kalici yaziliyor mu? ---
tmpdir = tempfile.mkdtemp()
db_path = os.path.join(tmpdir, "test_signals_evidence_refs.db")
db = SignalsDB(db_path=db_path)

sig3 = calculate_signal("GC")
signal_id = db.log_signal(sig3)

prov = db.get_decision_provenance(signal_id)
check("get_decision_provenance: kayit bulundu", prov is not None)
if prov is not None:
    check("get_decision_provenance: dogru urun", prov.get("product") == "GC")
    evr = prov.get("evidence_refs", {})
    check("get_decision_provenance: evidence_refs dict (JSON parse edildi)",
          isinstance(evr, dict))
    check("get_decision_provenance: radar_snapshot_file alani geri geldi",
          "radar_snapshot_file" in evr)
    check("get_decision_provenance: cot_evidence_published_at alani geri geldi",
          "cot_evidence_published_at" in evr)
else:
    check("get_decision_provenance: dogru urun", False)
    check("get_decision_provenance: evidence_refs dict (JSON parse edildi)", False)
    check("get_decision_provenance: radar_snapshot_file alani geri geldi", False)
    check("get_decision_provenance: cot_evidence_published_at alani geri geldi", False)

# --- 4) Olmayan signal_id icin None doner, exception firlatmaz ---
check("get_decision_provenance: olmayan id icin None (exception yok)",
      db.get_decision_provenance("OLMAYAN_ID_XYZ") is None)

# --- 5) get_signal_history / _row_to_dict hala calisiyor mu (eski davranis)? ---
history = db.get_signal_history("GC", limit=5)
check("get_signal_history: hala calisiyor, en az 1 kayit",
      len(history) >= 1)
if history:
    check("get_signal_history: evidence_refs alani da JSON-parse edilmis",
          isinstance(history[0].get("evidence_refs"), dict))
else:
    check("get_signal_history: evidence_refs alani da JSON-parse edilmis", False)

print("-" * 60)
print(f"SONUC: {passed} PASS, {failed} FAIL")
sys.exit(1 if failed else 0)
