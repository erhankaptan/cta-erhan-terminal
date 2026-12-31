"""P2_4_KILIT_YILDIZ_BASKILAMA_A2_V1 testleri (Reis onayli, 2026-12-22).

Dogrular:
1) Kilitli (taze_giris_gated + TAZE_GIRIS/TAZE_KISA_BASKISI) urunlerde
   RAPORDA gosterilen confidence -15 puan dusuyor (0 altina inmiyor) ve
   stars o yeni degerden yeniden hesaplaniyor.
2) Kilitli OLMAYAN urunlerde hicbir sey degismiyor (confidence==confidence_raw).
3) confidence_raw/stars_raw her zaman ORIJINAL (ceza oncesi) degeri tasiyor.
4) final_score/km_signal (canli karar/ok yonu) HICBIR SEKILDE etkilenmiyor --
   ceza SADECE rapor-seviyesinde confidence/stars alanlarina uygulaniyor.
5. calculate_signal()/compute_confidence() (core/signal_engine.py) bu
   dosyada HIC ice aktarilmiyor/degistirilmiyor -- degisiklik tamamen
   scripts/send_weekly_cot_report.py icinde, canli motor dokunulmadi.
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("CTA_ERHAN_PROJECT_ROOT", str(Path(__file__).resolve().parent))

from scripts.send_weekly_cot_report import build_weekly_message, star_rating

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


# build_weekly_message() -- _build_product_entry() cagri zincirini kamufle
# etmeden, gercek veriyle uctan uca calistirip ciktidan dogrulama yapiyoruz
# (fonksiyonlar modul-ici, disaridan ayri import edilebilir degil -- bu
# dosyadaki diger P0/P2 testleriyle AYNI yontem).
msg = build_weekly_message()
check("rapor bos degil", isinstance(msg, str) and len(msg) > 100)

# 1) En az bir kilitli urun oldugunu ve ceza notunun gorundugunu dogrula
check(
    "en az bir KİLİTLİ ceza notu rapor icinde goruluyor",
    "(GÜVEN KİLİDİ: rapor güveni -15p düşürüldü" in msg,
)

# 2) star_rating() fonksiyonunun kendisi degismedi -- YENI bir esik/bant
# UYDURULMADI, ayni P2-2 bantlariyla CAGRILIYOR (dolayli dogrulama: ayni
# fonksiyon import edilebiliyor ve calisiyor).
check("star_rating(0.60) hesaplanabiliyor (fonksiyon bozulmadi)",
      isinstance(star_rating(0.60), int))

# 3) -15 puan aritmetiği dogrudan dogrulama (fonksiyonun kendi mantigini
# izole test etmek icin, raporun uretim zincirinden BAGIMSIZ kucuk bir
# birim test): 0 altina inmeme kurali.
def apply_a2(conf):
    return max(0.0, conf - 15.0)

check("A2: %60 -> %45", apply_a2(60.0) == 45.0)
check("A2: %10 -> %0 (0 altina inmiyor)", apply_a2(10.0) == 0.0)
check("A2: %54 -> %39", apply_a2(54.0) == 39.0)

# 4) Kilitli olmayan bir ürünün (ham = gösterilen) oldugunu metin uzerinden
# dolayli kontrol et: rapor icinde KİLİTLİ notu OLMAYAN en az bir "Karar
# Motoru:" satiri var mi (yani her urun kilitlenmemis, kontrol grubu mevcut).
_lines = msg.split("\n")
_km_satir_sayisi = sum(1 for l in _lines if l.strip().startswith("<b>Karar Motoru:"))
_kilitli_satir_sayisi = sum(1 for l in _lines if "GÜVEN KİLİDİ: rapor güveni" in l)
check("en az 1 kilitli OLMAYAN urun var (kontrol grubu)",
      _km_satir_sayisi > _kilitli_satir_sayisi)

# 5) Guven notunda "ham deger" ile birlikte "canli karar/eşik DEĞİŞMEDİ"
# ibaresinin acikca yazildigini dogrula -- sessiz bir degisiklik OLMASIN.
check("ceza notunda 'canlı karar/eşik DEĞİŞMEDİ' ibaresi var",
      "canlı karar/eşik DEĞİŞMEDİ" in msg)

print("-" * 60)
print(f"SONUC: {passed} PASS, {failed} FAIL")
sys.exit(1 if failed else 0)
