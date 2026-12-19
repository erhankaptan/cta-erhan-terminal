"""
P0_3_REASON_CODE_V1 birim testleri: core/signal_engine.py::_get_cot_data()'nin
yeni "reason_code" alani 4 senaryoyu dogru ayirt ediyor mu?
- KAYIT_YOK: source_type=COT kaydi hic yok
- KATEGORI_YOK: COT kaydi var ama metadata.categories dolu degil
- PINNED_UYUMSUZ: pinned_published_at verildi ama eslesen kayit yok
- OK: gecerli bir aday bulundu

sys.exit(0/1) pattern, test_karar_motoru_parity.py ile ayni stil.
"""
import sys
from unittest.mock import patch

sys.path.insert(0, ".")
from core.signal_engine import _get_cot_data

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


class FakePool:
    def __init__(self, evidences):
        self._evidences = evidences

    def get_evidence_for_product(self, product):
        return self._evidences


# --- Senaryo 1: KAYIT_YOK (hic COT kaydi yok) ---
with patch("sources.evidence_pool.global_evidence_pool", FakePool([])):
    out = _get_cot_data("ES")
    check("KAYIT_YOK: evs bos -> reason_code=KAYIT_YOK", out.get("reason_code") == "KAYIT_YOK")
    check("KAYIT_YOK: score 0.0", out.get("score") == 0.0)

# --- Senaryo 2: KATEGORI_YOK (COT kaydi var, categories yok -- cftc_cot.py duz sema) ---
flat_schema_record = {
    "source_type": "COT",
    "published_at": "2026-12-16",
    "metadata": {
        "cta_proxy": {"long": 1000, "short": 500, "net": 500},
        "consensus": "UYUMLU",  # duz semada ust seviyede, interpreter altinda DEGIL
    },
}
with patch("sources.evidence_pool.global_evidence_pool", FakePool([flat_schema_record])):
    out = _get_cot_data("CL")
    check("KATEGORI_YOK: categories yok -> reason_code=KATEGORI_YOK", out.get("reason_code") == "KATEGORI_YOK")
    check("KATEGORI_YOK: published_at hala None (fail-closed)", out.get("published_at") is None)

# --- Senaryo 3: PINNED_UYUMSUZ (categories var ama istenen published_at'e eslesen yok) ---
good_record = {
    "source_type": "COT",
    "published_at": "2026-12-16",
    "metadata": {
        "categories": {"LEVERAGED_FUNDS": {"long": 1000, "short": 500}},
        "interpreter": {"momentum": "SABIT", "consensus": "UYUMLU", "non_reportable": "YOK"},
        "spread_interpreter": {},
        "open_interest": 100000,
    },
}
with patch("sources.evidence_pool.global_evidence_pool", FakePool([good_record])):
    out = _get_cot_data("GC", pinned_published_at="2099-01-01")
    check("PINNED_UYUMSUZ: eslesen tarih yok -> reason_code=PINNED_UYUMSUZ",
          out.get("reason_code") == "PINNED_UYUMSUZ")

# --- Senaryo 4: OK (gecerli aday bulundu) ---
with patch("sources.evidence_pool.global_evidence_pool", FakePool([good_record])):
    out = _get_cot_data("GC")
    check("OK: gecerli aday -> reason_code=OK", out.get("reason_code") == "OK")
    check("OK: published_at dolu", out.get("published_at") == "2026-12-16")

print("-" * 60)
if failed == 0:
    print(f"SONUC: Tum {passed} reason_code birim testi gecti.")
    sys.exit(0)
else:
    print(f"SONUC: {failed} test basarisiz, {passed} basarili.")
    sys.exit(1)
