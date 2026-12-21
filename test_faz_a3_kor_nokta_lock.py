"""
FAZ_A_3_KOR_NOKTA_LOCK_V1 birim testleri.

core/signal_engine.py::calculate_signal() artik sources/cot_structural.py'nin
ZATEN VAR OLAN Post-Cutoff Delta OI metrigini (POST_CUTOFF_OI_ALERT_PCT=%5,
Reis'in daha once onayladigi esik -- burada YENI bir yuzde UYDURULMADI)
sources/cme_oi_loader.py'nin gunluk OI koprusuyle karsilastiriyor; esik
asilirsa (ve rollover degilse) confidence'dan bagimsiz BEKLE'ye kilitliyor
ve status_tags'e "KOR_NOKTA" ekliyor -- STALE_COT/HARD_LOCK_VARIANT ile
AYNI disiplin.

sys.exit(0/1) pattern.
"""
import sys
from datetime import datetime, timezone, timedelta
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


def _fresh_record(open_interest):
    return {
        "source_type": "COT",
        "published_at": (datetime.now(timezone.utc) - timedelta(hours=1)).strftime("%Y-%m-%d"),
        "metadata": {
            "categories": {"LEVERAGED_FUNDS": {"long": 1000, "short": 500}},
            "interpreter": {"momentum": "SABIT", "consensus": "UYUMLU", "non_reportable": "YOK"},
            "spread_interpreter": {"used_metric": "DEGISIM", "spread_score": 0.42},
            "open_interest": open_interest,
            "variant_conflict": False,
        },
    }


# cot_based siniflandirmasini zorlamak icin AYNI ADIM0 deseni: radar/
# tickmill/trend acikca sabitleniyor (deterministik, canliya bagimli degil).
_COT_BASED_MOCKS = dict(
    radar=patch("core.signal_engine.get_radar_score", return_value=0.0),
    tickmill=patch("core.signal_engine.get_tickmill_score", return_value=0.0),
    trend=patch("core.signal_engine.get_trend_data", return_value={
        "score": 0.0, "direction": "NOTR", "persistence": 0,
        "freshness": "UNAVAILABLE", "age_hours": 999}),
)


def _with_cot_based(fn):
    with _COT_BASED_MOCKS["radar"], _COT_BASED_MOCKS["tickmill"], _COT_BASED_MOCKS["trend"]:
        return fn()


# --- 1) Esik asildi (cutoff OI=100000, gunluk OI=120000 -> %+20, rollover yok) -> BEKLE + KOR_NOKTA
with patch("sources.evidence_pool.global_evidence_pool", FakePool({"ES": [_fresh_record(100000)]})), \
     patch("sources.cme_oi_loader.get_latest_oi", return_value={"date": "2026-12-20", "oi": 120000.0}), \
     patch("sources.cme_oi_loader.is_rollover_in_progress", return_value=False):
    sig = _with_cot_based(lambda: calculate_signal("ES"))
    check("esik asildi -> signal BEKLE", sig["signal"] == "BEKLE")
    check("esik asildi -> status_tags KOR_NOKTA icerir", "KOR_NOKTA" in sig["status_tags"])
    check("esik asildi -> contract_check.status_tags da KOR_NOKTA icerir",
          "KOR_NOKTA" in sig["contract_check"]["status_tags"])

# --- 2) Esigin altinda (cutoff=100000, gunluk=102000 -> %+2) -> degisiklik yok ---
with patch("sources.evidence_pool.global_evidence_pool", FakePool({"ES": [_fresh_record(100000)]})), \
     patch("sources.cme_oi_loader.get_latest_oi", return_value={"date": "2026-12-20", "oi": 102000.0}), \
     patch("sources.cme_oi_loader.is_rollover_in_progress", return_value=False):
    sig = _with_cot_based(lambda: calculate_signal("ES"))
    check("esigin altinda -> KOR_NOKTA YOK", "KOR_NOKTA" not in sig["status_tags"])

# --- 3) Esik asildi AMA rollover devam ediyor -> KOR_NOKTA tetiklenmez (band=ROLLOVER) ---
with patch("sources.evidence_pool.global_evidence_pool", FakePool({"ES": [_fresh_record(100000)]})), \
     patch("sources.cme_oi_loader.get_latest_oi", return_value={"date": "2026-12-20", "oi": 120000.0}), \
     patch("sources.cme_oi_loader.is_rollover_in_progress", return_value=True):
    sig = _with_cot_based(lambda: calculate_signal("ES"))
    check("rollover sirasinda -> KOR_NOKTA YOK (yanlis alarm bastirildi)",
          "KOR_NOKTA" not in sig["status_tags"])

# --- 4) Gunluk OI koprusu bu urun icin veri vermiyor (UNKNOWN) -> sessiz gecis, fail-closed ---
with patch("sources.evidence_pool.global_evidence_pool", FakePool({"ES": [_fresh_record(100000)]})), \
     patch("sources.cme_oi_loader.get_latest_oi", return_value=None), \
     patch("sources.cme_oi_loader.is_rollover_in_progress", return_value=None):
    sig = _with_cot_based(lambda: calculate_signal("ES"))
    check("gunluk OI yok -> KOR_NOKTA YOK (uydurma degil, fail-closed)",
          "KOR_NOKTA" not in sig["status_tags"])

# --- 5) Mikro proxy (MGC -> GC): gunluk OI koprusu PARENT sembolden (GC) okunmali ---
with patch("sources.evidence_pool.global_evidence_pool", FakePool({"GC": [_fresh_record(50000)]})), \
     patch("sources.cme_oi_loader.get_latest_oi") as mock_get_latest_oi, \
     patch("sources.cme_oi_loader.is_rollover_in_progress", return_value=False):
    mock_get_latest_oi.return_value = {"date": "2026-12-20", "oi": 60000.0}  # %+20
    sig = _with_cot_based(lambda: calculate_signal("MGC"))
    check("MGC icin gunluk OI koprusu GC ile cagrildi",
          mock_get_latest_oi.call_args[0][0] == "GC")
    check("MGC (parent GC uzerinden) esik asildi -> KOR_NOKTA", "KOR_NOKTA" in sig["status_tags"])

print("-" * 60)
print(f"SONUC: {passed} PASS, {failed} FAIL")
sys.exit(1 if failed else 0)
