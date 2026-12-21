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

print("-" * 60)
print(f"SONUC: {passed} PASS, {failed} FAIL")
sys.exit(1 if failed else 0)
