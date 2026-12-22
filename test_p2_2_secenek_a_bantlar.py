"""
P2_2_SECENEK_A_V1 birim testi -- kalite bant sistemi.

Reis onayi (2026-12-22): compute_confidence()'in 'kalite' bileseni tekli
esiklerden (cot>0.5, radar>0.4) 2-kademeli bantlara gecirildi, tickmill_score
icin YENI bir bant eklendi. Bu dosya:
  1. Her bandin (guclu/zayif/esik siniri) dogru puani urettigini,
  2. Pozitif/negatif simetrinin (mutlak deger disiplini) korundugunu,
  3. Esik SINIRININ KENDISINDE (ornegin tam 0.6) sadece zayif bandin
     tetiklendigini (sinir sigil degil, SIKI ">" karsilastirmasi),
  4. Agirliklarin (0.40/0.30/0.20/0.10) ve diger bilesenlerin (uyum/
     tazelik/celiski) DEGISMEDIGINI,
  5. calculate_signal("ES")'in iki kez cagrilmasinin hala AYNI sonucu
     verdigini (determinizm -- regresyon guvencesi)
dogrular. Canli AL/SAT/BEKLE esiklerine (CONFIDENCE_MIN/STRONG,
THRESHOLD_*) HICBIR DOKUNUS YOK, sadece compute_confidence()'in ic
hesaplamasi test ediliyor.
"""
import os
import sys

sys.path.insert(0, os.environ.get("CTA_ERHAN_PROJECT_ROOT", os.getcwd()))

from core.signal_engine import compute_confidence, calculate_signal  # noqa: E402

passed = 0
failed = 0


def check(name, cond):
    global passed, failed
    if cond:
        passed += 1
        print(f"[PASS] {name}")
    else:
        failed += 1
        print(f"[FAIL] {name}")


def conf(cot=0.0, radar=0.0, tickmill=0.0, conflict=False):
    """Varsayilan: tazelik=1.0 (hicbir veri bayat degil), celiski=0,
    non_rep_confirms=False, momentum=SABIT, trend_penalty=1.0 -- SADECE
    kalite/uyum bilesenlerini izole test etmek icin."""
    return compute_confidence(
        cot, radar, tickmill, conflict,
        cot_age_hours=1, radar_age_hours=1, tickmill_age_hours=1,
        non_rep_confirms=False, cot_momentum="SABIT",
        trend_divergence_penalty=1.0,
    )


# ============================================================
# 1) TEKIL BANT DOGRULUGU (tek skor nonzero, digerleri 0)
# ============================================================
# uyum = 1/3 = 0.33333 (tek nonzero skor kendi yonunde "dominant")
# conf formulu: (0.40*uyum + 0.30*kalite + 0.20*1.0 + 0.10*1.0) * 100

def beklenen_conf(kalite, uyum=1 / 3.0):
    return round((0.40 * uyum + 0.30 * kalite + 0.20 * 1.0 + 0.10 * 1.0) * 100.0, 1)


# COT guclu bant (>0.6 -> +0.20)
check("COT guclu bant (0.7 -> kalite=0.70)", conf(cot=0.7) == beklenen_conf(0.70))
# COT zayif bant (>0.3, <=0.6 -> +0.10)
check("COT zayif bant (0.4 -> kalite=0.60)", conf(cot=0.4) == beklenen_conf(0.60))
# COT bant disi (<=0.3 -> +0.0)
check("COT esik alti (0.2 -> kalite=0.50, bonus yok)", conf(cot=0.2) == beklenen_conf(0.50))

# RADAR guclu bant (>0.6 -> +0.20)
check("RADAR guclu bant (0.7 -> kalite=0.70)", conf(radar=0.7) == beklenen_conf(0.70))
# RADAR zayif bant (>0.3, <=0.6 -> +0.10)
check("RADAR zayif bant (0.4 -> kalite=0.60)", conf(radar=0.4) == beklenen_conf(0.60))

# TICKMILL guclu bant (>0.5 -> +0.10) -- YENI eklenen
check("TICKMILL guclu bant (0.6 -> kalite=0.60)", conf(tickmill=0.6) == beklenen_conf(0.60))
# TICKMILL zayif bant (>0.25, <=0.5 -> +0.05) -- YENI eklenen
check("TICKMILL zayif bant (0.3 -> kalite=0.55)", conf(tickmill=0.3) == beklenen_conf(0.55))
# TICKMILL esik alti (<=0.25 -> +0.0)
check("TICKMILL esik alti (0.2 -> kalite=0.50, bonus yok)", conf(tickmill=0.2) == beklenen_conf(0.50))

# ============================================================
# 2) ESIK SINIRININ KENDISI -- SIKI ">" karsilastirmasi (sinirda deger
#    bir ust banda GECMEMELI, sadece alt/zayif bandi alir ya da hic almaz)
# ============================================================
check("COT tam 0.6 -> SADECE zayif bant (+0.10), guclu DEGIL",
      conf(cot=0.6) == beklenen_conf(0.60))
check("COT tam 0.3 -> hic bonus yok (esik DAHIL degil)",
      conf(cot=0.3) == beklenen_conf(0.50))
check("TICKMILL tam 0.5 -> SADECE zayif bant (+0.05), guclu DEGIL",
      conf(tickmill=0.5) == beklenen_conf(0.55))
check("TICKMILL tam 0.25 -> hic bonus yok (esik DAHIL degil)",
      conf(tickmill=0.25) == beklenen_conf(0.50))

# ============================================================
# 3) POZITIF/NEGATIF SIMETRI (mutlak deger disiplini)
# ============================================================
check("COT negatif guclu (-0.7) == pozitif guclu (0.7) kalite puani",
      conf(cot=-0.7) == conf(cot=0.7))
check("RADAR negatif zayif (-0.4) == pozitif zayif (0.4) kalite puani",
      conf(radar=-0.4) == conf(radar=0.4))
check("TICKMILL negatif guclu (-0.6) == pozitif guclu (0.6) kalite puani",
      conf(tickmill=-0.6) == conf(tickmill=0.6))

# ============================================================
# 4) BIRLESIK BANT + UYUM=1.0 (uc skor da ayni yonde, farkli guc seviyeleri)
# ============================================================
# cot=0.65(guclu +0.20), radar=0.35(zayif +0.10), tickmill=0.55(guclu +0.10)
# kalite = 0.5+0.20+0.10+0.10 = 0.90, uyum=3/3=1.0
beklenen_birlesik = round((0.40 * 1.0 + 0.30 * 0.90 + 0.20 * 1.0 + 0.10 * 1.0) * 100.0, 1)
check("Birlesik bant (tum uc skor ayni yon, farkli guc) -> kalite=0.90",
      conf(cot=0.65, radar=0.35, tickmill=0.55) == beklenen_birlesik)

# ============================================================
# 5) AGIRLIKLAR VE DIGER BILESENLER DEGISMEDI (celiski/tazelik)
# ============================================================
# celiski=1 -> (1-celiski)=0, agirlik 0.10 tamamen dusmeli
with_conflict = conf(cot=0.7, conflict=True)
without_conflict = conf(cot=0.7, conflict=False)
check("celiski=1 -> guven, celiskisiz halden TAM 0.10*100=10 puan dusuk",
      round(without_conflict - with_conflict, 1) == 10.0)

# tazelik: radar_age_hours asiri bayat (RADAR_TTL_HOURS=4 ustu) -> tazelik -0.3
stale_conf = compute_confidence(
    0.7, 0.0, 0.0, False, cot_age_hours=1, radar_age_hours=100, tickmill_age_hours=1,
    non_rep_confirms=False, cot_momentum="SABIT", trend_divergence_penalty=1.0,
)
fresh_conf = conf(cot=0.7)
check("radar bayat -> guven, tazelik 0.20*0.3=6.0 puan dusuk",
      round(fresh_conf - stale_conf, 1) == 6.0)

# ============================================================
# 6) REGRESYON: calculate_signal determinizm (yeni bantlar canli kodu
#    bozmadi -- ayni urun iki kez hesaplandiginda AYNI sonucu vermeli)
# ============================================================
try:
    sig1 = calculate_signal("ES")
    sig2 = calculate_signal("ES")
    check("calculate_signal(ES) iki kez ayni confidence",
          sig1.get("confidence") == sig2.get("confidence"))
    check("calculate_signal(ES) iki kez ayni final_score",
          sig1.get("final_score") == sig2.get("final_score"))
    check("calculate_signal(ES) iki kez ayni signal",
          sig1.get("signal") == sig2.get("signal"))
    print(f"  [BILGI] ES canli guven: {sig1.get('confidence')}, sinyal: {sig1.get('signal')}")
except Exception as e:
    check(f"calculate_signal(ES) calisti (hata: {type(e).__name__}: {e})", False)

print("-" * 60)
print(f"SONUC: {passed} PASS, {failed} FAIL")
sys.exit(0 if failed == 0 else 1)
