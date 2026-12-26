"""
TELEGRAM_PARCALAMA_V1 + FAIL_CLOSED_YILDIZ_V1 — birim testleri
================================================================
Reis'in 2026-12-26 ikinci-tur talebi (GÖREV: ... TELEGRAM TESLİM KÖK
NEDEN FİX, FAIL-CLOSED YILDIZ YAMASI ...) Madde 2.3 ve Madde 1 için.

Bu dosya projenin kendi test üslubuyla (plain Python + [PASS]/[FAIL]
print, pytest YOK -- repo'da pytest kurulu değil) yazıldı.

Kapsam:
  1. _karar_motoru_satirlari / _cot_raporu_satirlari: None, eksik dict,
     eksik alan (stars/cot_stars None) ve gerçek 1..5 değer senaryoları
     -- HİÇBİR durumda "☆" basılmaz, eksikte sadece "—".
  2. _telegram_parcalara_ayir: uzun bir metni TELEGRAM_PARCA_LIMIT'i
     aşan parçalara bölmez, hiçbir satırı ikiye bölmez, parçaları
     birleştirince orijinal metin birebir geri gelir.
  3. _telegram_gonder_parcali: tüm parçalar başarılıysa True, bir parça
     bile başarısızsa False döner (kanal-bazlı dedup'ın retry
     edebilmesi için) -- send_telegram() monkeypatch'lenerek test edilir.
"""
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).parent.resolve()
sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

import send_weekly_cot_report as w

sonuclar = []


def kontrol(ad, kosul):
    sonuclar.append((ad, bool(kosul)))
    print(f"[{'PASS' if kosul else 'FAIL'}] {ad}")


# ============================================================
# 1) FAIL_CLOSED_YILDIZ_V1
# ============================================================
kontrol("_karar_motoru_satirlari(None) -> ['—']", w._karar_motoru_satirlari(None) == ["—"])
kontrol("_karar_motoru_satirlari({}) -> ['—']", w._karar_motoru_satirlari({}) == ["—"])

eksik_km = {"final_score": 0.1, "km_signal": "BEKLE", "stars": None, "confidence": None}
km_satir = w._karar_motoru_satirlari(eksik_km)[0]
kontrol("Karar Motoru: stars=None -> '☆' YOK", "☆" not in km_satir)
kontrol("Karar Motoru: stars=None -> '—' VAR", "—" in km_satir)
kontrol("Karar Motoru: confidence=None -> 'Güven: Veri Yok'", "Güven: Veri Yok" in km_satir)

gercek_km = {"final_score": 0.6, "km_signal": "AL", "stars": 3, "confidence": 54}
km_satir2 = w._karar_motoru_satirlari(gercek_km)[0]
kontrol("Karar Motoru: stars=3 -> 3 adet ⭐", km_satir2.count("⭐") == 3)
kontrol("Karar Motoru: stars=3 -> '☆' YOK", "☆" not in km_satir2)
kontrol("Karar Motoru: confidence=54 -> 'Güven %54'", "Güven %54" in km_satir2)

kontrol("_cot_raporu_satirlari(None) -> ['—']", w._cot_raporu_satirlari(None) == ["—"])
kontrol("_cot_raporu_satirlari({}) -> ['—']", w._cot_raporu_satirlari({}) == ["—"])

eksik_cot = {"cot_yon": "DUSUS", "cot_stars": None}
cot_satir = w._cot_raporu_satirlari(eksik_cot)[0]
kontrol("COT Raporu: cot_stars=None -> '☆' YOK", "☆" not in cot_satir)
kontrol("COT Raporu: cot_stars=None -> '—' VAR", "—" in cot_satir)

for n in (1, 2, 3):
    gercek_cot = {"cot_yon": "YUKARI", "cot_stars": n}
    s = w._cot_raporu_satirlari(gercek_cot)[0]
    kontrol(f"COT Raporu: cot_stars={n} -> {n} adet ⭐, ☆ yok", s.count("⭐") == n and "☆" not in s)

kontrol("_konsensus_satirlari(None) -> ['—']", w._konsensus_satirlari(None) == ["—"])

# ============================================================
# 2) TELEGRAM_PARCALAMA_V1 — bölme mantığı
# ============================================================
uzun_satirlar = [f"Satır {i}: " + ("A" * 80) for i in range(300)]
uzun_metin = "\n".join(uzun_satirlar)
kontrol("Test metni TELEGRAM_PARCA_LIMIT'i açıkça aşıyor (ön koşul)", w._utf16_uzunluk(uzun_metin) > w.TELEGRAM_PARCA_LIMIT * 2)

parcalar = w._telegram_parcalara_ayir(uzun_metin)
kontrol("Birden fazla parça üretildi", len(parcalar) > 1)
kontrol("Her parça TELEGRAM_PARCA_LIMIT sınırının altında", all(w._utf16_uzunluk(p) <= w.TELEGRAM_PARCA_LIMIT for p in parcalar))
kontrol("Parçaları birleştirince orijinal metin birebir geri geliyor", "\n".join(parcalar) == uzun_metin)

tek_satir_metin = "kısa tek satır"
kontrol("Kısa metin TEK parçada kalır", w._telegram_parcalara_ayir(tek_satir_metin) == [tek_satir_metin])

# ============================================================
# 3) _telegram_gonder_parcali — hepsi basarili / biri basarisiz
# ============================================================
_cagri_sayaci = {"n": 0}


def _sahte_basarili(text):
    _cagri_sayaci["n"] += 1
    return True


def _sahte_karisik(text):
    _cagri_sayaci["n"] += 1
    return _cagri_sayaci["n"] != 2  # 2. parça başarısız


_orijinal_send_telegram = w.send_telegram

w.send_telegram = _sahte_basarili
_cagri_sayaci["n"] = 0
sonuc_hepsi_ok = w._telegram_gonder_parcali(uzun_metin)
kontrol("Tüm parçalar başarılı -> _telegram_gonder_parcali True döner", sonuc_hepsi_ok is True)
kontrol("Her parça için send_telegram çağrıldı", _cagri_sayaci["n"] == len(parcalar))

w.send_telegram = _sahte_karisik
_cagri_sayaci["n"] = 0
sonuc_kismi_basarisiz = w._telegram_gonder_parcali(uzun_metin)
kontrol("Bir parça başarısızsa -> _telegram_gonder_parcali False döner (retry'a açık kalır)", sonuc_kismi_basarisiz is False)

w.send_telegram = _orijinal_send_telegram

print("-" * 60)
basarisizlar = [ad for ad, ok in sonuclar if not ok]
print(f"SONUC: {len(sonuclar) - len(basarisizlar)} PASS, {len(basarisizlar)} FAIL")
if basarisizlar:
    print("BASARISIZ TESTLER:", basarisizlar)
    sys.exit(1)
