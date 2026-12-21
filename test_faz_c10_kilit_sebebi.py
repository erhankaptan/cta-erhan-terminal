"""
FAZ_C_10_KILIT_SEBEBI_V1 birim testleri.

Reis'in Faz C madde 10 talebi: "▬" (BEKLE) iken hangi kuraldan
kilitlendigi (reason_code) tek satirda gorunecek. classify_signal()'in
KENDI ZATEN VAR OLAN uc temel BEKLE kosulu (dusuk guven / HARD trend
celiskisi / zayif skor) icin status_tags'e bir tani etiketi eklendi --
AYNI ADIM0/FAZ_A_3 cot_based zorlama deseni kullanilmiyor burada, cunku
bu kosullar signal_type'tan BAGIMSIZ (herhangi bir sinyal turunde
calisir).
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
    def get_evidence_for_product(self, product):
        return []  # COT verisi yok -> radar/trend agirlikli sinyal


# --- 1) Dusuk guven -> BEKLE + DUSUK_GUVEN ---
with patch("sources.evidence_pool.global_evidence_pool", FakePool()), \
     patch("core.signal_engine.get_radar_score", return_value=0.05), \
     patch("core.signal_engine.get_tickmill_score", return_value=0.05), \
     patch("core.signal_engine.get_trend_data", return_value={
         "score": 0.0, "direction": "NOTR", "persistence": 0,
         "freshness": "UNAVAILABLE", "age_hours": 999}):
    sig = calculate_signal("ES")
    check("dusuk guven -> signal BEKLE", sig["signal"] == "BEKLE")
    check("dusuk guven -> status_tags DUSUK_GUVEN veya ZAYIF_SKOR icerir (en az biri)",
          ("DUSUK_GUVEN" in sig["status_tags"]) or ("ZAYIF_SKOR" in sig["status_tags"]))

# --- 2) CONFLICT_VETO_VS_DUSUK_GUVEN_AYRIMI_V1: HARD trend celiskisi ---
# confidence'i trend_penalty=0.0 ile sifirlasa bile (confidence < CONFIDENCE_MIN
# de AYRICA dogru olsa bile), status_tags asil sebebi (TREND_CELISKI_HARD)
# tasimali, bunu genel "DUSUK_GUVEN" etiketinin arkasina gizlememeli.
with patch("sources.evidence_pool.global_evidence_pool", FakePool()), \
     patch("core.signal_engine.get_radar_score", return_value=0.6), \
     patch("core.signal_engine.get_tickmill_score", return_value=0.6), \
     patch("core.signal_engine.get_trend_data", return_value={
         "score": -0.7, "direction": -1, "strength": 0.8, "persistence": 5,
         "freshness": "OK", "age_hours": 1}):
    sig = calculate_signal("ES")
    check("HARD trend celiskisi -> signal BEKLE", sig["signal"] == "BEKLE")
    check("HARD trend celiskisi -> confidence sifirlandi (trend_penalty=0.0)",
          sig["confidence"] == 0.0)
    check("HARD trend celiskisi -> status_tags TREND_CELISKI_HARD icerir",
          "TREND_CELISKI_HARD" in sig["status_tags"])
    check("HARD trend celiskisi -> status_tags DUSUK_GUVEN ICERMEMELI (CONFLICT_VETO_VS_DUSUK_GUVEN_AYRIMI_V1)",
          "DUSUK_GUVEN" not in sig["status_tags"])

print("-" * 60)
print(f"SONUC: {passed} PASS, {failed} FAIL")
sys.exit(1 if failed else 0)
