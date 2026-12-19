"""
BASELINE PARITY TESTI (Reis'in CTA ERHAN capraz denetimi, 2026-12-19)

Amac: Rapor ureticisinin (scripts/send_weekly_cot_report.py) ve canli
terminalin (app.py) AYNI calculate_signal() ciktisini (ozellikle "signal"
alanini) GORSEL olarak AYNI YONE cevirip cevirmedigini kontrol etmek.

Bu, P0 Madde 1'in ("Karar Motoru yon ters") tam olarak nasil olustugunu
tekrar etmesini engelleyen bir REGRESYON testidir: calculate_signal()
confidence/esik/trend_divergence yuzunden "signal"i BEKLE'ye cekse bile,
rapor ESKIDEN final_score'un isaretine bakip yonlu ok basiyordu, terminal
ise "signal" alanini okuyup BEKLE/gri gosteriyordu -- iki taraf AYNI veriden
FARKLI gorsel sonuc uretiyordu.

YENI BIR ESIK/FORMUL ICAT EDILMEDI: bu test sadece iki tarafin ayni
calculate_signal() ciktisini (signal, final_score) ayni YON KOVASINA
(YUKARI / ASAGI / YOK) koyup koymadigini karsilastirir. Gercek esikler
(THRESHOLD_STRONG, THRESHOLD_NORMAL, CONFIDENCE_MIN, CONFIDENCE_STRONG)
core/signal_engine.py'de zaten var, burada tekrar tanimlanmiyor.

Kullanim: python test_karar_motoru_parity.py
Cikis kodu 0 = hepsi birebir eslesti, 1 = en az bir uyumsuzluk var.
"""

import sys

from scripts.send_weekly_cot_report import _karar_motoru_arrow


def _terminal_yon_kovasi(signal: str) -> str:
    """app.py satir ~1227-1232'deki RENK/YON mantiginin BIREBIR kopyasi.
    (app.py kendi icinde bir fonksiyon degil, bu yuzden burada ayni
    mantigi tekrar yaziyoruz -- gercek kod degisirse bu test de
    guncellenmeli, boylece iki tarafin SENKRON kalmasi zorlanir.)
    """
    if "GÜÇLÜ AL" in signal or signal == "AL":
        return "YUKARI"
    elif "GÜÇLÜ SAT" in signal or signal == "SAT":
        return "ASAGI"
    else:
        return "YOK"  # BEKLE dahil her sey gri/YOK kovasina duser


def _rapor_yon_kovasi(final_score, signal: str) -> str:
    """scripts/send_weekly_cot_report.py::_karar_motoru_arrow() ciktisini
    ayni YUKARI/ASAGI/YOK kovasina cevirir. Gercek donus degeri HAM "▲"/"▼"
    degil -- _tri_up()/_tri_down() oku _yesil()/_kirmizi()/_ucgen_buyuk()
    ile HTML renk+boyut isaretlemesine sariyor (e-posta/rapor goruntusu
    icin), bu yuzden "==" degil "in" ile kontrol ediyoruz -- ▲ ve ▼ asla
    AYNI anda bulunmaz (fonksiyonun kendi mantigi geregi), o yuzden "in"
    kontrolu guvenli ve rapor tarafinin ic bicimlendirme detaylarina
    bagimli degil."""
    arrow = _karar_motoru_arrow(final_score, signal)
    if "▲" in arrow:
        return "YUKARI"
    elif "▼" in arrow:
        return "ASAGI"
    else:
        return "YOK"


# calculate_signal()'in gercekte URETEBILECEGI (signal, final_score) ciftleri
# (core/signal_engine.py::classify_signal, THRESHOLD_STRONG=0.60,
# THRESHOLD_NORMAL=0.25'e gore): AL/GUCLU AL skoru HER ZAMAN pozitiftir,
# SAT/GUCLU SAT HER ZAMAN negatiftir -- bu yuzden "ters isaretli" ciftler
# (ornegin signal=AL, final_score=-0.3) gercek sistemde HICBIR ZAMAN
# olusmaz ve test matrisine konursa sahte "uyumsuzluk" uretir. BEKLE ise
# confidence<CONFIDENCE_MIN veya trend_divergence=="HARD" yuzunden HER
# final_score degeriyle (pozitif/negatif/sifir/None) olusabilir -- asil
# P0 Madde 1 bug'i tam olarak buydu, o yuzden BEKLE icin TUM degerleri
# test ediyoruz.
senaryolar = [
    ("GÜÇLÜ AL", 0.73), ("GÜÇLÜ AL", 0.60),
    ("AL", 0.59), ("AL", 0.30), ("AL", 0.25),
    ("SAT", -0.25), ("SAT", -0.30), ("SAT", -0.59),
    ("GÜÇLÜ SAT", -0.60), ("GÜÇLÜ SAT", -0.73),
]
for fs in [0.73, 0.30, 0.05, 0.0, -0.05, -0.30, -0.73, None]:
    senaryolar.append(("BEKLE", fs))

basarisiz = []
print(f"{'SIGNAL':12s} | {'final_score':>11s} | {'RAPOR':>7s} | {'TERMINAL':>8s} | SONUC")
print("-" * 60)
for sig, fs in senaryolar:
    rapor_yon = _rapor_yon_kovasi(fs, sig)
    terminal_yon = _terminal_yon_kovasi(sig)
    eslesti = rapor_yon == terminal_yon
    sonuc = "OK" if eslesti else "UYUMSUZ!!"
    fs_str = "None" if fs is None else f"{fs:+.2f}"
    print(f"{sig:12s} | {fs_str:>11s} | {rapor_yon:>7s} | {terminal_yon:>8s} | {sonuc}")
    if not eslesti:
        basarisiz.append((sig, fs, rapor_yon, terminal_yon))

print("-" * 60)
if basarisiz:
    print(f"\nSONUC: {len(basarisiz)} UYUMSUZLUK BULUNDU:")
    for sig, fs, r, t in basarisiz:
        print(f"  signal={sig!r} final_score={fs} -> rapor={r} terminal={t}")
    sys.exit(1)
else:
    print(f"\nSONUC: Tum {len(senaryolar)} senaryo birebir eslesti. Rapor <-> Terminal yon parity OK.")
    sys.exit(0)
