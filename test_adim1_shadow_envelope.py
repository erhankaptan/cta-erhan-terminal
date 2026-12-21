"""
ADIM1_SHADOW_ENVELOPE_V1 birim testleri: calculate_signal()'in donus
sozlugune eklenen "source_of_truth_shadow" alani -- salt-gozlem/denetim
amacli, hicbir skoru/sinyali ETKILEMEMELI, sadece zaten hesaplanmis
degerleri (published_at, cot_age_hours, proxy bilgisi) dogru yansitmali.

sys.exit(0/1) pattern.
"""
import sys
from unittest.mock import patch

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


from core.signal_engine import calculate_signal


class FakePool:
    def __init__(self, evidences_by_product):
        self._by_product = evidences_by_product

    def get_evidence_for_product(self, product):
        return self._by_product.get(product.upper().strip(), [])


good_es_record = {
    "source_type": "COT",
    "published_at": "2026-12-16",
    "metadata": {
        "categories": {"LEVERAGED_FUNDS": {"long": 1000, "short": 500}},
        "interpreter": {"momentum": "GUCLENIYOR", "consensus": "UYUMLU", "non_reportable": "YOK"},
        "spread_interpreter": {"used_metric": "DEGISIM", "spread_score": 0.42},
        "open_interest": 100000,
        "variant_conflict": False,
    },
}

# --- 1) Normal urun (ES): shadow envelope zaten var olan alanlari yansitiyor ---
with patch("sources.evidence_pool.global_evidence_pool", FakePool({"ES": [good_es_record]})):
    sig = calculate_signal("ES")
    shadow = sig.get("source_of_truth_shadow")
    check("source_of_truth_shadow var", shadow is not None)
    check("shadow.cot_evidence_published_at == 2026-12-16",
          shadow["cot_evidence_published_at"] == "2026-12-16")
    check("shadow.cot_proxy_source None (kendi verisi)", shadow["cot_proxy_source"] is None)
    check("shadow.decision_created_at dolu", bool(shadow["decision_created_at"]))
    check("shadow HICBIR skoru DEGISTIRMEDI (final_score hala sayisal)",
          isinstance(sig.get("final_score"), float))

# --- 2) Mikro proxy (MGC -> GC): shadow uzerinden proxy izlenebilir mi ---
with patch("sources.evidence_pool.global_evidence_pool", FakePool({"GC": [good_es_record]})):
    sig = calculate_signal("MGC")
    shadow = sig.get("source_of_truth_shadow")
    check("MGC shadow.cot_proxy_source == PROXY_PARENT", shadow["cot_proxy_source"] == "PROXY_PARENT")
    check("MGC shadow.cot_parent_symbol == GC", shadow["cot_parent_symbol"] == "GC")
    check("MGC shadow.cot_evidence_published_at == GC'nin tarihi (odunc)",
          shadow["cot_evidence_published_at"] == "2026-12-16")

# --- 3) Veri yok (MNQ, parent NQ de yok): shadow fail-closed None'lari dogru yansitir ---
with patch("sources.evidence_pool.global_evidence_pool", FakePool({})):
    sig = calculate_signal("MNQ")
    shadow = sig.get("source_of_truth_shadow")
    check("MNQ shadow.cot_evidence_published_at None (veri yok)",
          shadow["cot_evidence_published_at"] is None)
    check("MNQ shadow.cot_parent_symbol yine de NQ (izlenebilirlik)",
          shadow["cot_parent_symbol"] == "NQ")

print("-" * 60)
print(f"SONUC: {passed} PASS, {failed} FAIL")
sys.exit(1 if failed else 0)
