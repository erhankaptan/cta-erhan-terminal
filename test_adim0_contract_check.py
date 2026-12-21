"""
ADIM0_CONTRACT_CHECK_V1 birim testleri: calculate_signal()'in donus
sozlugune eklenen "contract_check" alani, zaten var olan 5 teshis
alanini (reason_code, status_tags, variant_conflict, proxy_source,
parent_symbol) dogru birlestiriyor mu -- YENI bir hesap YOK, sadece
mevcut duz alanlarla "contract_check" iceriginin BIREBIR ayni olmasi
test ediliyor.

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

conflict_record = {
    "source_type": "COT",
    "published_at": "2026-12-16",
    "metadata": {
        "categories": {"LEVERAGED_FUNDS": {"long": 1000, "short": 500}},
        "interpreter": {"momentum": "GUCLENIYOR", "consensus": "UYUMLU", "non_reportable": "YOK"},
        "spread_interpreter": {"used_metric": "DEGISIM", "spread_score": 0.42},
        "open_interest": 100000,
        "variant_conflict": True,
    },
}

# --- 1) Normal urun (ES): contract_check mevcut duz alanlarla birebir ayni ---
with patch("sources.evidence_pool.global_evidence_pool", FakePool({"ES": [good_es_record]})):
    sig = calculate_signal("ES")
    cc = sig.get("contract_check")
    check("contract_check var", cc is not None)
    check("contract_check.status_tags == status_tags", cc["status_tags"] == sig["status_tags"])
    check("contract_check.parent_symbol == cot_parent_symbol",
          cc["parent_symbol"] == sig.get("cot_parent_symbol"))
    check("contract_check.proxy_source == cot_proxy_source",
          cc["proxy_source"] == sig.get("cot_proxy_source"))
    check("ES icin proxy alanlari None", cc["proxy_source"] is None and cc["parent_symbol"] is None)

# --- 2) Mikro proxy (MGC -> GC): contract_check uzerinden proxy izlenebilir mi ---
with patch("sources.evidence_pool.global_evidence_pool", FakePool({"GC": [good_es_record]})):
    sig = calculate_signal("MGC")
    cc = sig.get("contract_check")
    check("MGC contract_check.parent_symbol == GC", cc["parent_symbol"] == "GC")
    check("MGC contract_check.proxy_source == PROXY_PARENT", cc["proxy_source"] == "PROXY_PARENT")
    check("MGC contract_check.reason_code == OK (GC'den odunc)", cc["reason_code"] == "OK")

# --- 3) HARD_LOCK_VARIANT miras (CL conflict -> MCL proxy): contract_check.variant_conflict True ---
# NOT: signal_type=="cot_based" olmasi icin (a) COT taze olmali (<=48s,
# COT_FRESH_HOURS) VE (b) trend_freshness != "OK" olmali (bkz.
# classify_signal_type/WEIGHTS_NO_TREND_COT_FRESH) -- bu yuzden radar/
# tickmill/trend BURADA ACIKCA sabitlendi (deterministik test, canli
# radar/trend verisine bagimli KALINMADI). published_at DINAMIK (simdiden
# 1 saat once) -- sabit bir tarih zamanla 48s esigini asip testi
# KENDILIGINDEN bozardi (ayni hata ONCEKI calistirmada buradan CIKTI).
from datetime import datetime, timezone, timedelta
fresh_conflict_record = dict(conflict_record)
fresh_conflict_record["metadata"] = dict(conflict_record["metadata"])
fresh_conflict_record["published_at"] = (
    datetime.now(timezone.utc) - timedelta(hours=1)
).strftime("%Y-%m-%d")

with patch("sources.evidence_pool.global_evidence_pool", FakePool({"CL": [fresh_conflict_record]})), \
     patch("core.signal_engine.get_radar_score", return_value=0.0), \
     patch("core.signal_engine.get_tickmill_score", return_value=0.0), \
     patch("core.signal_engine.get_trend_data", return_value={
         "score": 0.0, "direction": "NOTR", "persistence": 0,
         "freshness": "UNAVAILABLE", "age_hours": 999}):
    sig = calculate_signal("MCL")
    cc = sig.get("contract_check")
    check("MCL contract_check.variant_conflict True (CL'den miras)", cc["variant_conflict"] is True)
    check("MCL contract_check.status_tags HARD_LOCK iceriyor",
          any("HARD_LOCK" in t for t in cc["status_tags"]))

# --- 4) Kendi kaydi da parenti de yoksa (KAYIT_YOK): contract_check.reason_code == KAYIT_YOK ---
with patch("sources.evidence_pool.global_evidence_pool", FakePool({})):
    sig = calculate_signal("MNQ")
    cc = sig.get("contract_check")
    check("MNQ (hic veri yok) contract_check.reason_code == KAYIT_YOK", cc["reason_code"] == "KAYIT_YOK")
    check("MNQ contract_check.parent_symbol yine de NQ (izlenebilirlik)", cc["parent_symbol"] == "NQ")

print("-" * 60)
print(f"SONUC: {passed} PASS, {failed} FAIL")
sys.exit(1 if failed else 0)
