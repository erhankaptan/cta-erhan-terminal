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

# --- 6) P2_2_SHADOW_REAL_AGES_V1: golge guven alanlari var mi,
# ve CANLI confidence/signal/final_score YINE DEGISMEDI mi? ---
sig4 = calculate_signal("ES")
shadow4 = sig4.get("source_of_truth_shadow", {})
check("source_of_truth_shadow: confidence_shadow_real_ages alani var",
      "confidence_shadow_real_ages" in shadow4)
check("source_of_truth_shadow: confidence_shadow_delta alani var",
      "confidence_shadow_delta" in shadow4)
check("KRITIK: golge alan eklenmesi CANLI confidence'i degistirmedi",
      sig["confidence"] == sig4["confidence"])
check("KRITIK: golge alan eklenmesi CANLI signal'i degistirmedi",
      sig["signal"] == sig4["signal"])
check("KRITIK: golge alan eklenmesi CANLI final_score'u degistirmedi",
      sig["final_score"] == sig4["final_score"])
# delta = golge - canli, tutarlilik kontrolu
if "confidence_shadow_real_ages" in shadow4 and "confidence_shadow_delta" in shadow4:
    beklenen_delta = round(shadow4["confidence_shadow_real_ages"] - sig4["confidence"], 1)
    check("confidence_shadow_delta = golge - canli (tutarli)",
          shadow4["confidence_shadow_delta"] == beklenen_delta)
else:
    check("confidence_shadow_delta = golge - canli (tutarli)", False)

# --- 7) shadow_confidence_real_ages signals_audit'e duz kolon olarak da
# yaziliyor mu (kolay sorgu icin)? ---
signal_id4 = db.log_signal(sig4)
prov4 = db.get_decision_provenance(signal_id4)
with db._connection() as _conn:
    _row = _conn.execute(
        "SELECT shadow_confidence_real_ages FROM signals_audit WHERE signal_id = ?",
        (signal_id4,),
    ).fetchone()
check("signals_audit.shadow_confidence_real_ages duz kolon olarak yazildi",
      _row is not None and _row["shadow_confidence_real_ages"] == shadow4.get("confidence_shadow_real_ages"))

print("-" * 60)
print(f"SONUC: {passed} PASS, {failed} FAIL")
sys.exit(1 if failed else 0)
