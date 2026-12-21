"""
P0_2_EVIDENCE_HISTORY_V1 birim testleri: sources/evidence_pool.py'ye eklenen
append-only "evidence_history" tablosu -- ayni evidence_id iki kez farkli
icerikle add_evidence() ile yazildiginda (ikinci yazim birinciyi "evidence"
tablosunda REPLACE eder), eski versiyon evidence_history'de KORUNUYOR mu?
Ayrica mevcut "evidence" tablosunun okuma davranisi (get_evidence_for_product,
get_by_evidence_id) HICBIR SEKILDE DEGISMEDI mi?

Gercek evidence.db'ye DOKUNULMAZ -- gecici, izole bir sqlite dosyasi kullanilir.

sys.exit(0/1) pattern.
"""
import sys
import os
import tempfile

sys.path.insert(0, ".")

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

# Singleton'u bu test icin sifirla (gecici db ile tekrar kurulsun).
EvidencePool._instance = None

tmpdir = tempfile.mkdtemp()
db_path = os.path.join(tmpdir, "test_evidence_history.db")
pool = EvidencePool(db_path=db_path)

# --- 1) Ayni evidence_id, ESKI icerik ---
pool.add_evidence({
    "evidence_id": "EVID_TEST_1",
    "product": "ES",
    "source_type": "COT",
    "published_at": "2026-12-01",
    "ingested_at": "2026-12-01T10:00:00+00:00",
    "content": "ESKI_ICERIK",
    "metadata": {"categories": {"A": 1}},
})

# --- 2) AYNI evidence_id, YENI (duzeltilmis) icerik -- "evidence" tablosunda
# eskisinin yerini alir (INSERT OR REPLACE, degismedi) ---
pool.add_evidence({
    "evidence_id": "EVID_TEST_1",
    "product": "ES",
    "source_type": "COT",
    "published_at": "2026-12-01",
    "ingested_at": "2026-12-08T10:00:00+00:00",
    "content": "YENI_DUZELTILMIS_ICERIK",
    "metadata": {"categories": {"A": 2}},
})

# --- 3) "evidence" tablosu (okuma yolu) -- sadece EN SON hali var, bu ZATEN
# eski ve beklenen davranis, DEGISTIRILMEDI ---
current = pool.get_by_evidence_id("EVID_TEST_1")
check("evidence tablosu: sadece en son icerik var (eski davranis korundu)",
      current is not None and current["content"] == "YENI_DUZELTILMIS_ICERIK")

# --- 4) evidence_history -- HER IKI versiyon da KAYBOLMADAN duruyor mu? ---
with pool._connection() as conn:
    import sqlite3
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT * FROM evidence_history WHERE evidence_id = ? ORDER BY recorded_at ASC",
        ("EVID_TEST_1",),
    ).fetchall()

check("evidence_history: tam 2 kayit var (hicbiri kaybolmadi)", len(rows) == 2)
if len(rows) == 2:
    check("evidence_history[0]: ESKI_ICERIK korunmus", rows[0]["content"] == "ESKI_ICERIK")
    check("evidence_history[1]: YENI_DUZELTILMIS_ICERIK korunmus",
          rows[1]["content"] == "YENI_DUZELTILMIS_ICERIK")
    check("evidence_history: snapshot_id'ler farkli (her yazim benzersiz)",
          rows[0]["snapshot_id"] != rows[1]["snapshot_id"])
else:
    check("evidence_history[0]: ESKI_ICERIK korunmus", False)
    check("evidence_history[1]: YENI_DUZELTILMIS_ICERIK korunmus", False)
    check("evidence_history: snapshot_id'ler farkli (her yazim benzersiz)", False)

# --- 5) get_evidence_for_product de ETKILENMEDI mi? ---
prod_rows = pool.get_evidence_for_product("ES")
check("get_evidence_for_product: hala sadece 1 ES kaydi gorunuyor (eski davranis)",
      len(prod_rows) == 1 and prod_rows[0]["content"] == "YENI_DUZELTILMIS_ICERIK")

print("-" * 60)
print(f"SONUC: {passed} PASS, {failed} FAIL")
sys.exit(1 if failed else 0)
