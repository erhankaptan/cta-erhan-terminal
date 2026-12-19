"""
CTA_ERHAN_DX_ALIAS_V1 + P0_MIKRO_PROXY_PARENT_V1 birim testleri:
1) merkez_cot_loader.py EXPORT_CODE_ALIAS: DXY -> DX
2) core/signal_engine.py PROXY_PARENT_MAP: MES/MNQ/MCL/MGC -> ES/NQ/CL/GC,
   ana kontratin fail-closed kilitleri (STALE_COT, HARD_LOCK_VARIANT) proxy
   uzerinden AYNEN miras aliniyor mu, parent_symbol/proxy_source dogru mu.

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


# =========================================================
# 1) DX -> DXY ALIAS (sources/merkez_cot_loader.py)
# =========================================================
from sources.merkez_cot_loader import EXPORT_CODE_ALIAS
check("EXPORT_CODE_ALIAS: DXY -> DX", EXPORT_CODE_ALIAS.get("DXY") == "DX")
check("EXPORT_CODE_ALIAS: bilinmeyen kod degismez", EXPORT_CODE_ALIAS.get("ES", "ES") == "ES")

# =========================================================
# 2) MIKRO PROXY PARENT (core/signal_engine.py)
# =========================================================
from core.signal_engine import _get_cot_data, PROXY_PARENT_MAP, calculate_signal

check("PROXY_PARENT_MAP eslemesi dogru",
      PROXY_PARENT_MAP == {"MES": "ES", "MNQ": "NQ", "MCL": "CL", "MGC": "GC"})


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

# --- MES: kendi kaydi yok (KAYIT_YOK) -> ES'den proxy almali ---
with patch("sources.evidence_pool.global_evidence_pool", FakePool({"ES": [good_es_record]})):
    out = _get_cot_data("MES")
    check("MES: ES'in skorunu proxy olarak aliyor", out.get("score") == 0.42)
    check("MES: parent_symbol=ES", out.get("parent_symbol") == "ES")
    check("MES: proxy_source=PROXY_PARENT", out.get("proxy_source") == "PROXY_PARENT")
    check("MES: reason_code=OK (ES'den gecerli veri geldi)", out.get("reason_code") == "OK")
    check("MES: published_at ES ile ayni (kilitler icin)", out.get("published_at") == "2026-12-16")

# --- MES: ES'in de kaydi yoksa (KAYIT_YOK) -> proxy da KAYIT_YOK donmeli, uydurma veri OLMAMALI ---
with patch("sources.evidence_pool.global_evidence_pool", FakePool({})):
    out = _get_cot_data("MNQ")
    check("MNQ: NQ'nun da verisi yoksa reason_code=KAYIT_YOK", out.get("reason_code") == "KAYIT_YOK")
    check("MNQ: parent_symbol yine de izlenebilir (NQ)", out.get("parent_symbol") == "NQ")
    check("MNQ: score uydurulmadi (0.0 fail-closed)", out.get("score") == 0.0)

# --- ES'in kendisi proxy TETIKLEMEMELI (parent kodu degil) ---
with patch("sources.evidence_pool.global_evidence_pool", FakePool({"ES": [good_es_record]})):
    out = _get_cot_data("ES")
    check("ES: kendi verisiyle calisir, proxy etiketi YOK", out.get("proxy_source") is None)

# --- HARD_LOCK_VARIANT proxy uzerinden miras aliniyor mu? ---
conflict_record = dict(good_es_record)
conflict_record["metadata"] = dict(good_es_record["metadata"])
conflict_record["metadata"]["variant_conflict"] = True
with patch("sources.evidence_pool.global_evidence_pool", FakePool({"CL": [conflict_record]})):
    out = _get_cot_data("MCL")
    check("MCL: CL'nin variant_conflict=True'si proxy'ye yansiyor",
          out.get("variant_conflict") is True)

# --- calculate_signal() final return dict'inde pass-through alanlar ---
with patch("sources.evidence_pool.global_evidence_pool", FakePool({"GC": [good_es_record]})):
    sig = calculate_signal("MGC")
    check("calculate_signal(MGC): cot_parent_symbol=GC", sig.get("cot_parent_symbol") == "GC")
    check("calculate_signal(MGC): cot_proxy_source=PROXY_PARENT",
          sig.get("cot_proxy_source") == "PROXY_PARENT")

with patch("sources.evidence_pool.global_evidence_pool", FakePool({"GC": [good_es_record]})):
    sig = calculate_signal("GC")
    check("calculate_signal(GC): proxy alanlari None (kendi verisi)",
          sig.get("cot_parent_symbol") is None and sig.get("cot_proxy_source") is None)

print("-" * 60)
if failed == 0:
    print(f"SONUC: Tum {passed} DX-alias/mikro-proxy birim testi gecti.")
    sys.exit(0)
else:
    print(f"SONUC: {failed} test basarisiz, {passed} basarili.")
    sys.exit(1)
