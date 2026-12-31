# scripts/send_weekly_cot_report.py
"""
CTA ERHAN TERMİNALİ — Haftalık COT Raporu
=============================================================
Reis'in talimatı (2026-12-13): hafta içi birkaç kez gelen mevcut
CTA ERHAN raporuna (scripts/send_report.py) HİÇ DOKUNULMUYOR, o aynen
devam ediyor. Bu, TAMAMEN AYRI, haftada BİR (Cumartesi ~10:00 Paris)
giden bağımsız bir rapor -- listedeki TÜM ürünlerin COT'unun
"yorumlanmış" hali, son kapanış fiyatı ve 5 yıldızlı değerlendirme.

TASARIM (Reis ile konuşularak netleştirildi, bkz. sohbet):
  - Mikro kontratlar (MES/MNQ/MCL/MGC) ana ürünle AYNI CFTC piyasasını
    paylaştığı için TEK satırda gösterilir, tekrar edilmez.
  - 6 varlık sınıfına göre gruplanır (asset_catalog.py'deki asset_class).
  - Her ürün için: 5 yıldız (Karar Motoru'nun güven % skorundan, AYNI
    onaylı star_rating() bantlarıyla) + ana yön (Leveraged Funds/cta_proxy
    net'inden) + son 4 rapora göre trend + Konsensüs (Dealer/Asset
    Manager/Leveraged Funds uyumu) + Spread değişimi + OI haftalık
    değişimi + son kapanış fiyatı (Yahoo, fetch_weekly_prices.py).
  - Non-Reportable KULLANILMAZ (Reis'in açık talimatı: "onu baz alamayız").
  - Rapor başında, bir önceki HAFTALIK rapora göre yıldız/trend/yön
    değişen ürünler öncelikli listelenir (mevcut günlük raporun
    "DEĞİŞENLER" kutusuyla AYNI felsefe, build_changes_box'tan ayrı
    ve bağımsız bir state dosyasıyla).

FAIL-CLOSED: COT verisi olmayan/gecikmiş ürün sessizce "Veri Yok"
gösterir, rapor hiçbir zaman kilitlenmez/engellenmez. Hiçbir eşik/
format burada İCAT EDİLMEDİ -- star_rating() (Reis'in onayladığı %20/
40/60/80 bantları), cot_interpreter.py'nin consensus'u, cot_spread_
interpreter.py'nin spread/Net-OI senaryosu hep PROJENİN KENDİ var olan,
onaylı kodu.

GÜNCELLEME (2026-12-13, Reis'in gerçek e-posta çıktısına bakarak
verdiği 9 maddelik geri bildirim):
  1. Kategori başlığına ürün sayısı eklendi.
  2. Ürün ismi (name_tr) artık her satırda KALIN.
  3. "Yetersiz Geçmiş" yazısı KALDIRILDI -- trend karşılaştıracak
     ikinci rapor yoksa o satır TAMAMEN atlanır (fail-silent).
  4. Mikro kontratlar artık ana ürünün altına küçük bir satırla
     (sembol+isim+not) ekleniyor, sessizce yutulmuyor.
  5. Spread/OI için DEĞİŞİM (Δ) yoksa (ilk hafta) HAM değer gösterilir,
     "Veri Yok" yerine.
  6. ⚠️ ve karışık 🟢⬆️/🔴⬇️ ikonları kaldırıldı, HER yönde/işarette
     (COT yönü, Spread Δ, OI Δ, trend) TEK bir renkli üçgen seti
     kullanılıyor: yeşil ▲ / kırmızı ▼.
  7-8. Enerji (Brent, RBOB, Isıtma Yağı) ve Kıymetli Metal (Paladyum)
     genişletildi, Dolar Endeksi (DX) eklendi -- bkz. asset_catalog.py.
  9. Tek yatay "yorum cümlesi" yerine kalın-ilk-satır + alt alta
     istiflenmiş bilgi satırları.

GÜNCELLEME 2 (2026-12-13, aynı gün ikinci tur geri bildirim):
  a. Spread/OI/Son Fiyat satırları da KALIN.
  b. Mikro kontrat satırı (örn. MES) artık ES gibi KALIN, açıklama
     cümlesi tamamen kaldırıldı -- sadece sembol+isim, alt alta.
  c. "(bu hafta — Δ için ikinci rapor gerekli)" notları kaldırıldı.
  d. Konsensüs "Uyumlu" yazısı artık YÖNE göre renkleniyor (yukarı
     yönlüyse yeşil, aşağı yönlüyse kırmızı); "Karışık"/"Çelişkili"
     nötr/siyah kalıyor (Reis'in açık talimatı).
  e. "Güven %XX" yazısı kalın VE e-postada daha büyük punto (Telegram
     boyut desteklemediği için orada sadece kalın kalıyor -- platform
     sınırlaması, bkz. _buyuk()).
  f. Yön/değişim üçgenleri (▲/▼) e-postada 2 katı büyüklükte.
  g. İKİ AYRI, net etiketli sistem: "Karar Motoru" (confidence'a dayalı
     yön + 0-5 yıldız) ve "COT Raporu Yönü" (saf COT yönü + YENİ bir
     3 yıldızlı sistem). COT'un 3 yıldızı YENİ bir eşik İCAT ETMİYOR --
     zaten var olan "consensus" alanının (Dealer/Asset Manager/
     Leveraged Funds'tan kaçının ana yönle aynı olduğu) DOĞRUDAN sayıya
     çevrilmiş hali: Uyumlu(3/3)=3 yıldız, Karışık(2/3)=2 yıldız,
     Çelişkili(1/3)=1 yıldız. Karar Motoru'nun kendi yönü (yeşil/kırmızı
     ok) calculate_signal()'ın zaten hesapladığı final_score'un
     işaretinden geliyor -- bu da yeni bir hesap değil, var olanı
     okumak.
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).parent.parent.resolve()
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

DATA_DIR = PROJECT_ROOT / "data"
# DUZELTME (2026-12-13, Reis'in bulgusu): evidence.db .gitignore'da,
# calistirmalar arasi KALICI DEGIL -- gecmis artik fetch.yml'deki yeni
# "Accumulate COT weekly history" adimiyla (scripts/accumulate_cot_
# weekly_history.py) biriken, KALICI (gitignore'da olmayan, git'e
# commit'lenen) bu dosyadan okunuyor.
COT_HISTORY_FILE = DATA_DIR / "cot_weekly_history.json"
WEEKLY_PRICES_FILE = DATA_DIR / "weekly_prices.json"
LAST_WEEKLY_REPORTED_FILE = DATA_DIR / "last_weekly_cot_reported.json"
# FAZ_2_FX_MACRO_CLUSTER_TELEMETRY_V1 (Reis onayi -- 2026-12-30): esik
# OTOMATIK AYARLANMAZ (fail-closed -- sessiz rejim kaymasi istenmiyor),
# esik SABIT kalir (0/6 INSUFFICIENT_DATA, >=4/6 ACTIVE, arasi MIXED).
# Buna KARSILIK her rapor calistirmasinda valid_fx_count/missing_fx_
# count/anchor_status/fx_cluster_state KALICI bir log'a (JSONL, append-
# only) yaziliyor -- ileride Reis'in MANUEL kalibrasyon yapabilmesi
# icin. Bu sadece GOZLEM/TELEMETRI -- hicbir skor/esigi KENDI BASINA
# degistirmez.
FX_CLUSTER_TELEMETRY_FILE = DATA_DIR / "fx_cluster_telemetry.jsonl"

from master_source.asset_catalog import ASSET_CATALOG  # noqa: E402
from sources.cot_spread_interpreter import compute_spread_signal  # noqa: E402

# Mevcut, onaylı günlük rapor altyapısını AYNEN kullanıyoruz -- yeni bir
# gönderim/renklendirme mekanizması icat etmiyoruz.
from scripts.send_report import (  # noqa: E402
    star_rating,
    send_telegram,
    send_email,
    _vurgu2,
    _yesil,
    _kirmizi,
    _telegram_icin_temizle,
    _VURGU2_BASLA,
    _VURGU2_BITIR,
    _YESIL_BASLA,
    _YESIL_BITIR,
    _KIRMIZI_BASLA,
    _KIRMIZI_BITIR,
)

try:
    from core.signal_engine import calculate_signal as _karar_motoru_hesapla
    KARAR_MOTORU_AVAILABLE = True
except Exception:
    KARAR_MOTORU_AVAILABLE = False

try:
    from core.signal_engine import COT_FRESH_HOURS as _COT_FRESH_HOURS
except Exception:
    # Fallback -- bu dosyanin HER YERINDE zaten literal olarak atif
    # yapilan AYNI onayli deger (bkz. _build_stale_data_banner_lines
    # yorumu), YENI bir esik UYDURULMUYOR.
    _COT_FRESH_HOURS = 48

try:
    # FAZ_2_STALE_YARDIMCI_BIRLESTIRME_V1 (Reis onayi -- 2026-12-30,
    # Secenek A): core/signal_engine.py'deki UC farkli STALE esigiyle
    # (48h/168h/TTL'ler) bu dosyanin rapor-seviyesi gorsel STALE_HEADER
    # uyarisi AYNI SAF karsilastirma fonksiyonunu kullanir -- esikler
    # BIRLESTIRILMEDI (bu dosya KENDI _COT_FRESH_HOURS'unu kullanmaya
    # devam eder), sadece "age > threshold" deseni tek yerde yasiyor.
    from core.signal_engine import is_data_stale as _is_data_stale
except Exception:
    # Fallback -- import basarisiz olursa davranis AYNEN (eski inline
    # karsilastirma) korunur, YENI bir mantik UYDURULMAZ.
    def _is_data_stale(age_hours, threshold_hours):
        return age_hours > threshold_hours


# ============================================================
# "BÜYÜK PUNTO" SENTINEL'LERİ — Reis'in talimatı (2026-12-13, 2. tur):
# "Güven %XX" yazısı KALIN + BİRAZ daha büyük, yön üçgenleri (▲/▼) ise
# İKİ KATI büyük olsun -- ikisi FARKLI büyüklük istediği için 2 AYRI
# sentinel çifti. send_report.py'nin PAYLAŞILAN 6 sentinel'ine
# (vurgu2/yeşil/kırmızı) DOKUNMUYORUZ -- bu dosyaya ÖZEL, 2 yeni çift
# ekliyoruz. Telegram boyut DESTEKLEMEDİĞİ için (platformun kendi
# sınırı, icat değil), bu sentinel'ler Telegram'a giderken KENDİ
# temizleyicimizle (bkz. _weekly_telegram_icin_temizle) silinir --
# send_report.py'nin _telegram_icin_temizle'ı bu yeni karakterleri
# TANIMAZ, bu yüzden önce biz temizleriz.
# ============================================================
_BUYUK_BASLA = "\x07"       # Güven yazısı -- "biraz daha büyük"
_BUYUK_BITIR = "\x08"
_UCGEN_BUYUK_BASLA = "\x0B"  # yön üçgenleri (▲/▼) -- "iki katına çıkar"
_UCGEN_BUYUK_BITIR = "\x0E"


def _buyuk(s: str) -> str:
    return f"{_BUYUK_BASLA}{s}{_BUYUK_BITIR}"


def _ucgen_buyuk(s: str) -> str:
    return f"{_UCGEN_BUYUK_BASLA}{s}{_UCGEN_BUYUK_BITIR}"


# ============================================================
# MAVİ VURGU + KUTU — Reis'in talimatı (2026-12-13, 3. tur ekran
# görüntüsüne göre): kategori başlıkları ve ürün isimleri birbirinden
# ve gövde metninden ayırt edilmiyor. Kırmızı/yeşil YÖN anlamına
# geldiği için (yukarı/aşağı), karıştırılmasın diye NÖTR bir üçüncü
# renk (mavi) kullanılıyor -- sadece KİMLİK/ayrıştırma için, yön
# anlamı YOK. Kutu (border) sadece e-postada mümkün -- Telegram
# kutu/border DESTEKLEMİYOR (platform sınırı), orada sessizce kalın
# metne düşer.
# ============================================================
_MAVI_BASLA = "\x0F"     # kategori başlıkları -- mavi metin
_MAVI_BITIR = "\x10"
_KUTU_BASLA = "\x11"     # ürün isimleri -- mavi çerçeveli kutu
_KUTU_BITIR = "\x12"


def _mavi(s: str) -> str:
    return f"{_MAVI_BASLA}{s}{_MAVI_BITIR}"


def _kutu(s: str) -> str:
    return f"{_KUTU_BASLA}{s}{_KUTU_BITIR}"


# ============================================================
# BAŞLIK (RAPOR TİTLE) SENTINEL'İ — Reis'in talimatı (2026-12-13,
# 4. tur): rapor başlığı büyütülsün VE kırmızı olsun. Ayrı bir
# sentinel -- ne _buyuk() (sadece büyüklük) ne _kirmizi() (sadece
# renk, boyut yok) tek başına yeterli; ikisini birleştiren TEK bir
# span kullanmak, iç içe <b> ile boyut çakışmasını (bkz. yukarıdaki
# not) de önlüyor.
# ============================================================
_BASLIK_BASLA = "\x13"
_BASLIK_BITIR = "\x14"


def _baslik(s: str) -> str:
    return f"{_BASLIK_BASLA}{s}{_BASLIK_BITIR}"


def _weekly_telegram_icin_temizle(s: str) -> str:
    for ch in (
        _BUYUK_BASLA, _BUYUK_BITIR, _UCGEN_BUYUK_BASLA, _UCGEN_BUYUK_BITIR,
        _MAVI_BASLA, _MAVI_BITIR, _KUTU_BASLA, _KUTU_BITIR,
        _BASLIK_BASLA, _BASLIK_BITIR,
    ):
        s = s.replace(ch, "")
    return _telegram_icin_temizle(s)


# ============================================================
# TELEGRAM_PARCALAMA_V1 (Reis'in 2026-12-26 canlı bulgusu — kök neden
# analizi): send_telegram() (send_report.py, PAYLAŞILAN/kilitli değil
# ama başka betikler de kullanıyor, DEĞİŞTİRİLMEDİ) tek bir HTTP
# isteğinde TÜM metni gönderiyor. Telegram'ın sendMessage API'si sert
# bir 4096 UTF-16-birimlik sınır koyar (bkz. Telegram Bot API resmi
# dokümantasyonu) — bu haftalık COT raporu metni (26 ürün, "Sol Detay/
# Sağ Pano" karşılaştırma bloklarıyla) bunun ÇOK üzerinde (ilk canlı
# denemede ~25.000 karakter). Sonuç: Telegram HTTP 400 ("message is
# too long") ile REDDEDİYORDU, send_telegram() bunu False döndürüp
# sadece stdout'a (GitHub Actions log'u, Reis'e hiç ULAŞMIYOR) yazıyordu
# — "sessiz" bir kanal arızası. YENİ bir mesaj/veri İCAT EDİLMEDİ,
# sadece AYNI metin, hiçbir <b>...</b> çiftini SATIR ORTASINDA kesmeden
# (her satır kendi içinde kapalı tag'lara sahip -- bkz.
# build_weekly_message/_format_product_lines), güvenli parçalara
# bölünüp HER PARÇA ayrı bir send_telegram() çağrısıyla gönderiliyor.
# TELEGRAM_PARCA_LIMIT, Telegram'ın kendi 4096 sınırının altında
# kasıtlı bir pay -- yeni bir iş kuralı/eşik değil, sadece güvenlik
# marjı.
# ============================================================
TELEGRAM_PARCA_LIMIT = 3500


def _utf16_uzunluk(s: str) -> int:
    """Telegram'ın sert sınırı UTF-16 KOD BİRİMİ cinsindendir -- ⭐/▲/▼
    gibi surrogate-çifti karakterler Python'un len()'ine göre 1 ama
    UTF-16'da 2 birim sayılır. Gerçek sınırı asla yanlışlıkla aşmamak
    için len() yerine bu ölçülüyor."""
    return len(s.encode("utf-16-le")) // 2


def _telegram_parcalara_ayir(tam_metin: str) -> list:
    """Metni SATIR SINIRLARINDAN bölüp TELEGRAM_PARCA_LIMIT'i aşmayan
    parçalara ayırır. Hiçbir satır ikiye bölünmez (bir <b>...</b> veya
    sentinel çifti asla parça arasında kesilmez)."""
    satirlar = tam_metin.split("\n")
    parcalar = []
    mevcut = []
    mevcut_uzunluk = 0
    for satir in satirlar:
        satir_uzunluk = _utf16_uzunluk(satir) + 1  # +1: eklenecek "\n"
        if mevcut and mevcut_uzunluk + satir_uzunluk > TELEGRAM_PARCA_LIMIT:
            parcalar.append("\n".join(mevcut))
            mevcut = []
            mevcut_uzunluk = 0
        mevcut.append(satir)
        mevcut_uzunluk += satir_uzunluk
    if mevcut:
        parcalar.append("\n".join(mevcut))
    return parcalar


def _telegram_gonder_parcali(tam_metin: str) -> bool:
    """send_telegram()'ın tek-çağrı sert 4096-birim sınırını sessizce
    aşıp kanalın HİÇ ÇALIŞMAMASINI önlemek için mesajı güvenli
    parçalara bölüp HER PARÇAYI ayrı gönderir ve SONUCU AÇIKÇA loglar
    (sessiz 'pass' yasağı -- Reis'in açık talebi). TÜM parçalar
    başarılıysa True döner; herhangi biri başarısızsa kanal bu
    çalıştırmada BAŞARISIZ sayılır (kanal-bazlı dedup state'i
    ilerletmez, bir SONRAKİ çalıştırmada/force-resend'de TEKRAR
    denenir — main()'deki KANAL_BAZLI_DEDUP_V1 mantığı değişmedi)."""
    parcalar = _telegram_parcalara_ayir(tam_metin)
    toplam = len(parcalar)
    if toplam > 1:
        parcalar = [f"({i}/{toplam})\n{parca}" for i, parca in enumerate(parcalar, start=1)]
    basarili_sayisi = 0
    for i, parca in enumerate(parcalar, start=1):
        basarili = send_telegram(parca)
        if basarili:
            basarili_sayisi += 1
        else:
            print(
                f"[WEEKLY-TELEGRAM] Parça {i}/{toplam} BAŞARISIZ "
                f"(uzunluk={_utf16_uzunluk(parca)} UTF-16 birimi)"
            )
    tum_basarili = basarili_sayisi == toplam
    print(
        f"[WEEKLY-TELEGRAM] {basarili_sayisi}/{toplam} parça başarıyla gönderildi"
        + ("" if tum_basarili else " -- EN AZ BİR PARÇA BAŞARISIZ, kanal bu çalıştırmada başarısız sayılacak")
    )
    return tum_basarili


ASSET_CLASS_ORDER = [
    "Hisse Endeksi", "Enerji", "Kıymetli Metal", "Baz Metal", "Döviz", "Tarım",
]

# NOT (Reis'in 3. maddesi): "YETERSIZ_GECMIS" burada KASITLI OLARAK yok --
# trend karşılaştıracak ikinci rapor olmadığında hiçbir metin basılmaz,
# o satır sessizce atlanır (bkz. _trend_display / _yorum_parcalari).
TREND_ETIKET = {
    "ARTIYOR": "Pozisyon Yükseliş Yönlü",
    "AZALIYOR": "Pozisyon Düşüş Yönlü",
    "KARARSIZ": "Kararsız",
}

KONSENSUS_ETIKET = {
    "UYUMLU": "Uyumlu",
    "KARISIK": "Karışık",
    "CELISKILI": "Çelişkili",
}

SENARYO_ETIKET = {
    "TAZE_GIRIS": "Taze Giriş (yeni yönlü para)",
    "KISA_KAPATMA": "Kısa Kapatma (short covering)",
    # SENARYO_ETIKET_HIZALAMA_V1: terminaldeki (app.py SENARYO_TR) ayni senaryonun
    # aciklamasiyla ("yeni sort baskisi") hizalandi -- diger 4 senaryo
    # zaten parantez-ici aciklamaya sahipti, bu tek basina kalmisti.
    "TAZE_KISA_BASKISI": "Taze Kısa Baskısı (yeni şort baskısı)",
    "KALDIRAC_AZALTMA": "Kaldıraç Azaltma (de-leveraging)",
    "IKI_YONLU_SIKISMA": "İki Yönlü Sıkışma (kırılım öncesi)",
    "NOTR": "Nötr",
    "VERI_YOK": None,  # rapora hiç yazılmaz
}


# ============================================================
# ÜRÜN LİSTESİ — MİKRO KONTRATLARI ANA ÜRÜNLE BİRLEŞTİR
# ============================================================

def _canonical_products() -> dict:
    """root_symbol -> (canonical_code, name_tr, asset_class, micros).
    Mikro/ana aynı kök sembolü paylaşıyorsa (ör. ES/MES) ANA kontrat
    (code == root_symbol olan) tercih edilir. Mikrolar artık SESSİZCE
    YUTULMUYOR (Reis'in 4. maddesi) -- `micros` listesinde (kod, isim)
    olarak saklanıp ana ürünün altına küçük bir not satırı olarak
    ekleniyor (bkz. _format_product_lines)."""
    by_root = {}
    micros_by_root: dict = {}
    for code, a in ASSET_CATALOG.items():
        root = a.get("root_symbol", code)
        if code == root:
            by_root[root] = (code, a.get("name_tr", code), a.get("asset_class", "Diğer"))
        else:
            micros_by_root.setdefault(root, []).append((code, a.get("name_tr", code)))

    # Ana kontratı (code == root) olmayan ama root_symbol'ü farklı bir
    # koda işaret eden bir kayıt yoksa (kataloğun kendi tutarlılığı
    # gereği olmamalı) fail-closed: o kökte gördüğümüz ilk kaydı kullan.
    for code, a in ASSET_CATALOG.items():
        root = a.get("root_symbol", code)
        if root not in by_root:
            by_root[root] = (code, a.get("name_tr", code), a.get("asset_class", "Diğer"))

    result = {}
    for root, (code, name_tr, asset_class) in by_root.items():
        result[root] = (code, name_tr, asset_class, micros_by_root.get(root, []))
    return result


# ============================================================
# KALICI GEÇMİŞ DOSYASI — SON N RAPORU OKU
# ============================================================

def _load_all_history() -> dict:
    """data/cot_weekly_history.json'ı okur (yoksa boş). FAIL-CLOSED."""
    if not COT_HISTORY_FILE.exists():
        return {}
    try:
        data = json.loads(COT_HISTORY_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _read_cot_history(all_history: dict, code: str, limit: int = 4) -> list:
    """Bir ürünün en yeniden en eskiye doğru son `limit` kaydını döner."""
    records = all_history.get(code) or []
    return records[:limit]


# ============================================================
# TREND (Reis'in talimatı, 2026-12-13: "raporları tutmaya başlayalım,
# 2 hafta sonra 2 rapor olur ona göre trend belirlenir, 3 hafta sonra
# 3 rapor..." -- yani SABİT 4 BEKLENMİYOR, elde ne kadar hafta varsa
# onunla, aşamalı olarak daha kesin bir okuma üretilir)
# ============================================================

def _trend_label(history: list) -> str:
    """Elde kaç rapor varsa (2, 3 veya 4) o kadar ardışık haftalık
    değişime bakar -- HEPSİ aynı yöndeyse Artıyor/Azalıyor, karışıksa
    Kararsız. Tek rapor varsa (karşılaştıracak ikinci nokta yok)
    "Yetersiz Geçmiş" -- zorla bir etiket ÜRETİLMEZ, fail-closed."""
    nets = [(h.get("cta_proxy") or {}).get("net") for h in history]
    nets = [n for n in nets if n is not None]

    if len(nets) < 2:
        return "YETERSIZ_GECMIS"

    nets_chrono = list(reversed(nets))  # en eskiden en yeniye
    deltas = [nets_chrono[i + 1] - nets_chrono[i] for i in range(len(nets_chrono) - 1)]
    signs = [1 if d > 0 else (-1 if d < 0 else 0) for d in deltas]

    if all(s > 0 for s in signs):
        return "ARTIYOR"
    if all(s < 0 for s in signs):
        return "AZALIYOR"
    return "KARARSIZ"


# ============================================================
# TEK TİP RENKLİ ÜÇGEN SETİ (Reis'in 6. maddesi: ⚠️ ve karışık ikonlar
# kaldırıldı -- COT yönü, Spread Δ, OI Δ, trend HEPSİ AYNI işareti
# kullanır: yeşil ▲ / kırmızı ▼ / nötr ▬)
# ============================================================

def _tri_up() -> str:
    # 2026-12-13, 2. tur: e-postada 2 katı büyüklük (bkz. _ucgen_buyuk()).
    return _ucgen_buyuk(_yesil("▲"))


def _tri_down() -> str:
    return _ucgen_buyuk(_kirmizi("▼"))


def _sign_triangle(value):
    """Pozitifse yeşil ▲, negatifse kırmızı ▼, sıfırsa nötr ▬.
    None girilirse None döner (çağıran taraf "Veri Yok" yazar)."""
    if value is None:
        return None
    if value > 0:
        return _tri_up()
    if value < 0:
        return _tri_down()
    return "▬"


# ============================================================
# YÜZDESEL DEĞİŞİM — Reis'in talimatı (2026-12-13, 5. tur): Spread Δ
# ve OI Δ HAM rakam olarak yazılması "hiçbir işe yaramaz" -- bunun
# yerine ÖNCEKİ HAFTAYA göre YÜZDESEL değişim, yön rengine (yeşil/
# kırmızı) uygun ok ve renkli yazıyla gösterilsin. prev değeri 0 veya
# yoksa (bölme hatası/yanıltıcı % olmasın diye) fail-closed HAM Δ'ya
# düşülür -- yeni bir eşik/format İCAT EDİLMİYOR, sadece gösterim
# rakamdan yüzdeye çevriliyor.
# ============================================================
def _yuzde_degisim_str(change, prev, ondalik: int = 1) -> Optional[str]:
    if change is None or prev is None or prev == 0:
        return None
    pct = (change / abs(prev)) * 100.0
    tri = _sign_triangle(change)
    metin = f"%{pct:+.{ondalik}f}"
    if change > 0:
        metin = _yesil(metin)
    elif change < 0:
        metin = _kirmizi(metin)
    return f"{tri} {metin}"


def _direction_arrow(cot_yon: str) -> str:
    if cot_yon == "YUKSELIS":
        return _tri_up()
    if cot_yon == "DUSUS":
        return _tri_down()
    return "▬"


def _trend_display(trend: str):
    """Trend için üçgen+etiket döner; karşılaştıracak ikinci rapor
    yoksa (YETERSIZ_GECMIS) None döner -- çağıran taraf satırı
    TAMAMEN ATLAR, "Veri Yok" gibi bir metin BASILMAZ (Reis'in 3.
    maddesi)."""
    if trend not in TREND_ETIKET:
        return None
    icon = {"ARTIYOR": _tri_up(), "AZALIYOR": _tri_down(), "KARARSIZ": "▬"}[trend]
    return f"{icon} {TREND_ETIKET[trend]}"


def _karar_motoru_arrow(final_score, signal=None) -> str:
    """Karar Motoru'nun KENDİ yönü -- calculate_signal()'ın zaten
    hesapladığı final_score'un işaretinden (yeni bir hesap değil).
    # BEKLE_SIGNAL_FIX_V1 (2026-12-19, Reis'in CTA ERHAN capraz denetimi): calculate_signal()
    confidence < CONFIDENCE_MIN veya skor zayifsa "signal" alanini zaten
    BEKLE'ye cekiyordu, ama bu fonksiyon o alani hic okumuyordu -- sadece
    final_score'un isaretine bakip terminal BEKLE derken bile yonlu ok
    basiyordu. Artik signal=="BEKLE" ise (veya final_score yoksa) duz
    cizgi basiyoruz, yeni bir esik ICAT ETMEDIK -- zaten var olan
    classify_signal() sonucunu okuyoruz."""
    if signal == "BEKLE":
        return "▬"
    if not isinstance(final_score, (int, float)):
        return "▬"
    if final_score > 0:
        return _tri_up()
    if final_score < 0:
        return _tri_down()
    return "▬"


# ============================================================
# COT'UN KENDİ 3 YILDIZI (Reis'in talimatı, 2026-12-13 2. tur:
# "her yıldız bir sınıfı temsil ediyor" -- Dealer/Asset Manager/
# Leveraged Funds'tan kaçı ana yönle AYNI, o kadar yıldız). YENİ bir
# eşik İCAT EDİLMEDİ -- zaten var olan "consensus" alanı (cot_
# interpreter.py / cftc_cot.py'nin aynı 3-kategori karşılaştırması)
# DOĞRUDAN sayıya çevriliyor: Uyumlu(3/3)=3, Karışık(2/3)=2,
# Çelişkili(1/3)=1.
# ============================================================
COT_YILDIZ_SAYISI = {"UYUMLU": 3, "KARISIK": 2, "CELISKILI": 1}


def _cot_star_count(consensus) -> int:
    return COT_YILDIZ_SAYISI.get(consensus, 0)


# ============================================================
# KARAR MOTORU GÜVEN % → YILDIZ (Reis'in onayladığı A şıkkı)
# ============================================================

def _confidence_stars(code: str):
    """Dönüş: (yıldız 0-5, güven% veya None, final_score veya None,
    signal veya None -- AL/SAT/BEKLE, calculate_signal()'ın classify_
    signal() ile zaten verdiği karar, source_ages). Motor kullanılamıyorsa/
    patlarsa fail-closed: hepsi None/0 (uydurma yok). final_score ve signal,
    Karar Motoru'nun KENDİ yön okunu (_karar_motoru_arrow) çizmek için
    -- ayrı bir hesap değil, aynı calculate_signal() çağrısının zaten
    döndürdüğü alanlar.
    # P2_3_SOURCE_AGES_DISPLAY_V1 (2026-12-22, Reis onayli, "gosterim
    # amacli, hesap/formul degismeyecek"): calculate_signal() zaten
    # source_ages={"COT":..,"Radar":..,"Tickmill":..,"Trend":..} dondu-
    # ruyordu (core/signal_engine.py satir ~1110), rapor bunu hic OKUMU-
    # YORDU. YENI bir hesap YOK -- sadece zaten var olan alan tasiniyor."""
    if not KARAR_MOTORU_AVAILABLE:
        return 0, None, None, None, [], {}
    try:
        sig = _karar_motoru_hesapla(code)
        conf = sig.get("confidence")
        final_score = sig.get("final_score")
        signal = sig.get("signal")
        # MADDE23_REPORT_PARTIAL_BADGE_V1: calculate_signal()'in zaten
        # dondurdugu status_tags (STALE_COT / PARTIAL:<alan>) -- YENI bir
        # hesap degil, sadece tasiniyor.
        status_tags = sig.get("status_tags") or []
        # DUZELTME: "source_ages" alani KULLANILMAYAN varsayilan parametreleri
        # (radar_age_hours/tickmill_age_hours=0.0) tasir -- rapor'a verirsek
        # HER URUNDE "0.0 saat" (sahte taze) gosterir, bu FABRIKASYON olurdu.
        # GERCEK olculen yaslar source_of_truth_shadow.*_evidence_age_hours_
        # at_decision alanlarinda (P0_2_EVIDENCE_REFS_V1) -- onlar kullanilir.
        _sotc = sig.get("source_of_truth_shadow") or {}
        real_ages = {
            "radar_age_hours": _sotc.get("radar_evidence_age_hours_at_decision"),
            "tickmill_age_hours": _sotc.get("tickmill_evidence_age_hours_at_decision"),
        }
        if conf is None:
            return 0, None, final_score, signal, status_tags, real_ages
        # Reis'in onayladığı %20/40/60/80 bantları -- YENİ bir eşik DEĞİL,
        # aynı star_rating() güven%/100 girdisiyle çağrılıyor.
        return star_rating(conf / 100.0), conf, final_score, signal, status_tags, real_ages
    except Exception:
        return 0, None, None, None, [], {}


# P3_REPORT_PROXY_BADGE_V1 (Reis onayli): ekrandaki (app.py, P2_PROXY_BADGE_V1)
# ile AYNI bilgiyi raporda da acikca goster -- mikro kontrat kendi COT kaydi
# olmadigi icin ana kontratin GERCEK verisini (fail-closed kilitleriyle
# birlikte) odunc aldiginda rapor satirinda "(PROXY: ES)" gibi belirsin.
# calculate_signal()'in zaten donduragu cot_proxy_source/cot_parent_symbol
# alanlari OKUNUYOR -- YENI bir hesap/skor YOK. Motor kullanilamiyorsa/
# patlarsa fail-closed: bos string (uydurma yok, etiket basitce gosterilmez).
def _micro_proxy_badge(micro_code: str) -> str:
    if not KARAR_MOTORU_AVAILABLE:
        return ""
    try:
        sig = _karar_motoru_hesapla(micro_code)
        if sig.get("cot_proxy_source") == "PROXY_PARENT" and sig.get("cot_parent_symbol"):
            return f" (PROXY: {sig['cot_parent_symbol']})"
    except Exception:
        pass
    return ""


# ============================================================
# BİR ÜRÜNÜN TÜM RAPOR VERİSİNİ TOPLA
# ============================================================

def _build_product_entry(root: str, code: str, name_tr: str, asset_class: str, prices: dict, all_history: dict):
    history = _read_cot_history(all_history, code, limit=4)
    if not history:
        return None  # bu ürün için hiç COT verisi yok -- rapor dışı, fabrikasyon yok

    latest = history[0]
    cta_now = latest.get("cta_proxy") or {}
    cta_prev = (history[1].get("cta_proxy") or {}) if len(history) > 1 else None

    oi_now = latest.get("open_interest")
    oi_prev = history[1].get("open_interest") if len(history) > 1 else None
    oi_change = None
    if isinstance(oi_now, (int, float)) and isinstance(oi_prev, (int, float)):
        oi_change = oi_now - oi_prev

    spread_sig = compute_spread_signal(
        {"LEVERAGED_FUNDS": cta_now},
        report_type="TFF",
        prev_categories={"LEVERAGED_FUNDS": cta_prev} if cta_prev else None,
        oi_now=oi_now if isinstance(oi_now, (int, float)) else None,
        oi_prev=oi_prev if isinstance(oi_prev, (int, float)) else None,
    )

    trend = _trend_label(history)
    stars, confidence, final_score, km_signal, km_status_tags, real_ages = _confidence_stars(code)
    consensus = latest.get("consensus")
    price_info = prices.get(root)

    # P2_4_KILIT_YILDIZ_BASKILAMA_A2_V1 (2026-12-22, Reis onayli, SECENEK A2):
    # "Taze Giris"/"Taze Kisa Baskisi" senaryosu KILITLENDIYSE (FAZ_B_3_
    # TAZE_GIRIS_GATE_V1, yukarida spread_sig), rapor-SEVIYESINDE gosterilen
    # guven% sabit -15 puan dusurulur (0'in altina inmez) ve yildiz o YENI
    # degerden yeniden hesaplanir. SADECE bu raporun GOSTERDIGI deger --
    # core/signal_engine.py'deki compute_confidence()/calculate_signal()'a,
    # dolayisiyla canli AL/SAT/BEKLE kararina veya terminaldeki (app.py)
    # goruntuye HICBIR SEKILDE dokunulmaz; final_score/km_signal (ok yonu
    # ve AL/SAT/BEKLE etiketi) de DEGISMEDEN, motorun kendi karariyla kalir.
    # confidence_raw/stars_raw, orijinal (ceza oncesi) degerleri korur --
    # testler ve gelecekteki denetim icin.
    _gated_display = bool(
        spread_sig.get("taze_giris_gated")
        and spread_sig.get("net_oi_scenario") in ("TAZE_GIRIS", "TAZE_KISA_BASKISI")
    )
    confidence_raw, stars_raw = confidence, stars
    if _gated_display and confidence is not None:
        confidence = max(0.0, confidence - 15.0)
        stars = star_rating(confidence / 100.0)

    return {
        "root": root,
        "code": code,
        "name_tr": name_tr,
        "asset_class": asset_class,
        "report_date": latest.get("report_date"),
        # PAKET4_MADDE_2_3_BRUT_LS_ARSIV_V1 (Reis onayi -- 2026-12-31,
        # Paket 4/Madde 2.3): data/cot_weekly_history.json'da ZATEN var
        # olan "report_type" (TFF/DISAGG) ve "cta_proxy.long/short" ham
        # alanlari -- YENI bir hesap/alan UYDURULMADI, sadece e-posta/
        # Telegram govdesine hic girmeyen ayri bir haftalik JSON arsivi
        # (bkz. _write_gross_ls_archive) icin burada tasiniyor. NOT:
        # "report_variant" (COMBINED/FUTURES_ONLY) bu kayit katmaninda
        # HIC YOK (Paket 3 bulgusuyla tutarli -- merkez_cot_loader.py bu
        # alani baska bir kayitta uretir, cot_weekly_history.json'a
        # gecmez); bu yuzden arsivde SADECE report_type tasiniyor,
        # olmayan bir "variant" degeri UYDURULMUYOR.
        "report_type": latest.get("report_type"),
        "cta_long": cta_now.get("long"),
        "cta_short": cta_now.get("short"),
        "net": cta_now.get("net"),
        "change_net": cta_now.get("change_net"),
        "oi": oi_now,
        "oi_prev": oi_prev,
        "oi_change": oi_change,
        "cot_yon": latest.get("cot_yon", "NOTR"),
        "consensus": consensus,
        "trend": trend,
        "stars": stars,
        "confidence": confidence,
        "stars_raw": stars_raw,
        "confidence_raw": confidence_raw,
        "locked_penalty_applied": _gated_display,
        "final_score": final_score,
        "km_signal": km_signal,
        "km_status_tags": km_status_tags,
        "real_ages": real_ages,
        "cot_stars": _cot_star_count(consensus),
        "price": price_info,
        "spread_now": spread_sig.get("spread_now"),
        "spread_prev": spread_sig.get("spread_prev"),
        "spread_change": spread_sig.get("spread_change"),
        "traders_spread_prev": spread_sig.get("traders_spread_prev"),
        "traders_spread_change": spread_sig.get("traders_spread_change"),
        "used_metric": spread_sig.get("used_metric"),
        "net_oi_scenario": spread_sig.get("net_oi_scenario"),
        # FAZ_B_3_TAZE_GIRIS_GATE_V1 (Reis talebi, Faz B madde 3): spread_sig'in kendisi
        # zaten hesapladi (sources/cot_spread_interpreter.py), burada sadece
        # tasiniyor -- yeni bir hesap UYDURULMUYOR.
        "taze_giris_gated": spread_sig.get("taze_giris_gated", False),
        "taze_giris_gate_reason": spread_sig.get("taze_giris_gate_reason"),
        "micros": [],  # build_weekly_message doldurur
    }


# ============================================================
# YORUM PARÇALARI (Reis'in 9. maddesi: tek yatay paragraf YERİNE,
# hangi bilgi önce geliyorsa o KALIN, altında alt alta devam eder)
# ============================================================

# P2_3_KILIT_SEBEBI_ACIKLAMA_V1 (2026-12-22, Reis onayli, gosterim
# amacli): FAZ_B_3_TAZE_GIRIS_GATE_V1'in urettigi ham sebep kodlarinin
# (sources/cot_spread_interpreter.py) TAM listesi -- 4 olasi deger
# ("SPREAD_NET_ORANI_SISIYOR" ve "MM_SPREAD_COZULUYOR:" + 3 siniftan
# biri: AGRESIF_AYI_PIYASASI / KISA_KAPATMA_PANIK / BELIRSIZ_AZALMA).
# Her biri icin kisa Turkce aciklama + "ceza mi blokaj mi" notu --
# YENI bir kural/esik UYDURULMADI, sadece zaten var olan ham kodun
# okunabilir karsiligi. Not: Bu kilit SADECE METIN etiketini
# ("Taze Giris" -> "KILITLI") degistirir; confidence/yildiz puanina
# HICBIR SEKILDE dokunmaz (madde 1, ayri onay bekliyor).
KILIT_SEBEBI_ACIKLAMA = {
    "SPREAD_NET_ORANI_SISIYOR": (
        "spread/net oranı yükseliyor — \"taze yönlü para\" iddiası "
        "güvenilmez sayıldı"
    ),
    "MM_SPREAD_COZULUYOR:AGRESIF_AYI_PIYASASI": (
        "Money Manager spread'i agresif ayı piyasasında çözülüyor — "
        "\"taze\" iddiası muhtemelen panik kapanış"
    ),
    "MM_SPREAD_COZULUYOR:KISA_KAPATMA_PANIK": (
        "Money Manager spread'i panik kısa kapatmayla çözülüyor — "
        "\"taze\" iddiası muhtemelen pozisyon tasfiyesi"
    ),
    "MM_SPREAD_COZULUYOR:BELIRSIZ_AZALMA": (
        "Money Manager spread'i azalıyor ama net/OI yönü net değil — "
        "\"taze\" iddiası belirsiz"
    ),
}
# PAKET4_MADDE_1_2_KILIT_CUMLESI_BIRLESTIRME_V1 (Reis onayi --
# 2026-12-31, Paket 4/Madde 1.2): KOK NEDEN BULGUSU (kod okunarak
# dogrulandi, varsayim DEGIL) -- bu sabit, FAZ_B_3_TAZE_GIRIS_GATE_V1
# ("taze_giris_gated" + net_oi_scenario TAZE_GIRIS/TAZE_KISA_BASKISI)
# olayinin "sadece metin baskilanir, ceza YOK" dedigi 2026-12-22 tarihli
# ESKI bir aciklamaydi. AYNI GUN, P2_4_KILIT_YILDIZ_BASKILAMA_A2_V1
# (_build_product_entry icindeki _gated_display) BIREBIR AYNI kosulu
# kullanarak rapora -15p guven cezasi EKLEDI -- ama bu eski "ceza YOK"
# cumlesi GUNCELLENMEDI. Sonuc: AYNI olay icin ayni kartta iki celisik
# cumle ("ceza YOK" ve "-15p dusuruldu") yan yana goruluyordu (Reis'in
# tespit ettigi tam budur). Iki AYRI mekanizma degil, TEK mekanizma --
# YENI bir kural UYDURULMADI, sadece ESKI/YANLIS hale gelmis metin
# duzeltildi ve tek bir tutarli isimlendirmeye (GÜVEN KİLİDİ = -15p
# cezasi / METİN KİLİDİ = senaryo etiketinin baskilanmasi) baglandi.
KILIT_ETKI_NOTU = "METİN KİLİDİ: senaryo etiketi baskılanır — etkisi için yukarıdaki GÜVEN KİLİDİ notuna bakın"


def _konsensus_satiri(consensus, cot_yon):
    """Konsensüs etiketini (renklendirilmiş) döner, tanınmıyorsa None.
    _yorum_parcalari()'nden ÇIKARILDI (SOL_DETAY_SAG_PANO_V1, Reis onayi
    2026-12-26 ikinci tur) -- Konsensüs artik SAG PANO'nun kendi satiri,
    bu yuzden hem sol-detay metninde (eski davranis) hem de sag panoda
    (ONCEKI/YENI) AYNI fonksiyonla, AYNI renklendirme kurallariyla
    uretiliyor -- iki ayri kod yolu/kural UYDURULMADI."""
    etiket = KONSENSUS_ETIKET.get(consensus)
    if not etiket:
        return None
    if consensus == "UYUMLU" and cot_yon == "YUKSELIS":
        return _yesil(etiket)
    if consensus == "UYUMLU" and cot_yon == "DUSUS":
        return _kirmizi(etiket)
    return etiket


# ============================================================
# SOL_DETAY_SAG_PANO_V1 (Reis onayi -- 2026-12-26, ikinci tur): "ÖNCEKİ /
# YENİ" sağ panosunun 3 sabit satırı (Karar Motoru / COT Raporu /
# Konsensüs) için TEK bir kod yolu -- hem GÜNCEL (current ürün sözlüğü)
# hem ÖNCEKİ (state dosyasından okunan, aşağıda genişletilen alanlarla)
# AYNI fonksiyonlarla render edilir, böylece iki rapor arasında format
# farkı OLMAZ. Eksik/ilk-snapshot durumunda ["—"] döner -- Reis'in açık
# talebi: "0 veya boş bırakma". Hiçbir YENİ hesap/eşik İCAT EDİLMEDİ --
# hepsi _format_product_lines()'da zaten var olan mantığın (satır
# 699-744 civarı) AYNEN tasinmis hali.
# ============================================================

def _karar_motoru_satirlari(d) -> list:
    if not d:
        return ["—"]
    km_arrow = _karar_motoru_arrow(d.get("final_score"), d.get("km_signal"))
    # FAIL_CLOSED_YILDIZ_V1 (Reis tespiti -- 2026-12-26, canlı e-posta
    # incelemesi): eski "d.get('stars') or 0" kalıbı, eksik veriyi
    # (None, state'te hiç kaydedilmemiş) GERÇEK 0 yıldızla aynı
    # muamele edip ikisini de "☆" (boş yıldız) basıyordu -- bu,
    # projenin "eksik veri asla 0/boş gibi gösterilmez" kuralının
    # doğrudan ihlaliydi. star_rating() zaten hiçbir zaman 0 üretmez
    # (1-5 bandı, bkz. send_report.py), yani gerçek bir 0 durumu hiç
    # YOK -- tek olası durum "veri hiç kaydedilmemiş" (None). Artık
    # None ise dürüstçe "—" basılıyor, YENİ bir eşik/bant İCAT EDİLMEDİ.
    stars = d.get("stars")
    km_star_str = "⭐" * stars if stars is not None else "—"
    confidence = d.get("confidence")
    conf_str = (
        _buyuk(f"Güven %{confidence:.0f}") if confidence is not None else "Güven: Veri Yok"
    )
    out = [f"{km_arrow} {km_star_str}  ({conf_str})"]
    if d.get("locked_penalty_applied") and d.get("confidence_raw") is not None:
        out.append(
            f"(GÜVEN KİLİDİ: rapor güveni -15p düşürüldü, ham değer "
            f"%{d['confidence_raw']:.0f} idi)"
        )
    km_tags = d.get("km_status_tags") or []
    if km_tags:
        tag_parts = [
            (f"[PARTIAL: {t.split(':', 1)[1]}]" if t.startswith("PARTIAL:") else f"[{t}]")
            for t in km_tags
        ]
        out.append(" ".join(tag_parts))
    return out


def _cot_raporu_satirlari(d) -> list:
    if not d:
        return ["—"]
    arrow = _direction_arrow(d.get("cot_yon", "NOTR"))
    # FAIL_CLOSED_YILDIZ_V1 -- bkz. _karar_motoru_satirlari() üstündeki
    # not: cot_stars de (consensus'tan türetilen 1-3 bandı) asla 0
    # üretmez -- None ise state'te hiç kaydedilmemiş demektir, "—".
    cot_stars = d.get("cot_stars")
    star_str = "⭐" * cot_stars if cot_stars is not None else "—"
    return [f"{arrow} {star_str}"]


def _konsensus_satirlari(d) -> list:
    if not d:
        return ["—"]
    etiket = _konsensus_satiri(d.get("consensus"), d.get("cot_yon"))
    return [etiket] if etiket else ["—"]


def _yorum_parcalari(p: dict, konsensus_dahil: bool = True) -> list:
    """Mevcut bilgileri (trend, konsensüs, net/OI senaryosu) öncelik
    sırasıyla liste olarak döner. Hiçbiri yoksa fail-closed tek satır.
    İlk eleman çağıran tarafta KALIN basılır.

    2. tur (Reis'in d. maddesi): "Konsensüs: Uyumlu" yazısı artık
    YÖNE göre renkleniyor (yukarı=yeşil, aşağı=kırmızı); "Karışık"/
    "Çelişkili" renklenmiyor, nötr/siyah kalıyor -- Reis'in açık
    talimatı budur, yeni bir kural İCAT EDİLMEDİ."""
    parcalar = []

    # P2_3_POZISYON_TREND_BASLIK_V1 (2026-12-22, Reis onayli, gosterim
    # amacli): bu satir Karar Motoru yonu VE COT Raporu Yonu'ndan FARKLI
    # bir sey olcuyor (son 2-4 haftalik ARDISIK net pozisyon egilimi,
    # bkz. _trend_label) ama baslik etiketi yoktu -- ucu de birbirine
    # karisiyordu (Reis'in tespiti). YENI bir hesap YOK, sadece baslik
    # eklendi.
    trend_disp = _trend_display(p["trend"])
    if trend_disp:
        parcalar.append(f"Pozisyon Trendi: {trend_disp}")

    if konsensus_dahil:
        konsensus_satiri = _konsensus_satiri(p["consensus"], p["cot_yon"])
        if konsensus_satiri:
            parcalar.append(konsensus_satiri)

    senaryo_etiket = SENARYO_ETIKET.get(p["net_oi_scenario"])
    if senaryo_etiket:
        # FAZ_B_3_TAZE_GIRIS_GATE_V1 (Reis talebi, Faz B madde 3): kapi tetiklenmisse
        # "Taze Giris"/"Taze Kisa Baskisi" temiz etiketi YERINE uyari + sebep
        # basiliyor -- yeni bir metin/esik UYDURULMUYOR, sebep zaten
        # sources/cot_spread_interpreter.py'de hesaplandi.
        if p.get("taze_giris_gated") and p["net_oi_scenario"] in ("TAZE_GIRIS", "TAZE_KISA_BASKISI"):
            _ham_kod = p.get("taze_giris_gate_reason")
            _aciklama = KILIT_SEBEBI_ACIKLAMA.get(_ham_kod)
            if _aciklama:
                parcalar.append(
                    f"⚠️ {senaryo_etiket} — {KILIT_ETKI_NOTU} (sebep: {_aciklama})"
                )
            else:
                # Bilinmeyen/yeni bir ham kod -- fail-closed, haritada
                # olmayani UYDURMADAN ham haliyle goster.
                parcalar.append(
                    f"⚠️ {senaryo_etiket} — {KILIT_ETKI_NOTU} "
                    f"(sebep: {_ham_kod}, taze iddiası baskılandı)"
                )
        else:
            parcalar.append(senaryo_etiket)

    if not parcalar:
        parcalar.append("Yorum için yeterli veri yok.")
    return parcalar


# ============================================================
# TEK ÜRÜN SATIRI (Telegram + email ortak, sentinel'li)
# ============================================================

def _format_product_lines(
    p: dict, prev: dict = None, karsilastirma_bloku: bool = True, konsensus_dahil: bool = True,
    report_overall_max_cutoff=None, now_utc=None,
) -> list:
    # PAKET4_MADDE_1_1_CFTC_KESIM_YASI_V1 (Reis onayi -- 2026-12-31,
    # Paket 4/Madde 1.1): "Kaynak Yaşı" satırına CFTC kesim tarihi +
    # gün farkını eklemek için test edilebilirlik amaçlı now_utc
    # parametresi -- ZATEN var olan _build_changes_box(..., now_utc=None)
    # deseniyle BİREBİR aynı, yeni bir kural UYDURULMADI.
    if now_utc is None:
        now_utc = datetime.now(timezone.utc)
    # SOL_DETAY_SAG_PANO_V1 (Reis onayi -- 2026-12-26 ikinci tur):
    # karsilastirma_bloku/konsensus_dahil -- e-postanın SAĞ PANO'su
    # (Karar Motoru/COT Raporu/Konsensüs ÖNCEKİ|YENİ tablosu, bkz.
    # _urun_karti_html) bu bilgiyi ZATEN gerçek bir tabloda gösterdiği
    # için, e-posta sol detay metninde TEKRAR basılmaz (False geçilir).
    # Telegram'da (tablo yok, platform sınırı) ikisi de VARSAYILAN True
    # kalır -- eski davranış AYNEN korunur, hiçbir bilgi Telegram'dan
    # EKSİLTİLMEZ.
    # 1) Başlık satırı -- kod ARTIK isimle BİRLİKTE aynı mavi kutunun
    # içinde (Reis'in 4. tur talimatı: "ürün kodlarını da o mavi
    # çerçeve içine alalım").
    lines = [
        f"  {_kutu('<b>' + p['code'] + ' — ' + p['name_tr'] + '</b>')}",
    ]

    # 2) Mikro kontratlar -- KALIN, açıklama cümlesi YOK (Reis'in 2. tur
    # talimatı). 4. tur talimatı: ana ürünle AYNI hizadan ("2 boşluk")
    # başlasın, "↳" oku ve fazladan girinti kaldırıldı -- ES/MES vb.
    # tam alt alta, aynı sütundan.
    for micro_code, micro_name in p.get("micros", []):
        _proxy_badge = _micro_proxy_badge(micro_code)
        lines.append(f"  <b>{micro_code}</b> — <b>{micro_name}</b>{_proxy_badge}")

    # 3) İKİ AYRI SİSTEM (Reis'in 2. tur talimatı, g. maddesi):
    #    - Karar Motoru: confidence'a dayalı yön + 0-5 yıldız
    #    - COT Raporu Yönü: saf COT yönü + 3 yıldızlı konsensüs sayısı
    km_arrow = _karar_motoru_arrow(p.get("final_score"), p.get("km_signal"))
    km_star_str = "⭐" * p["stars"] if p["stars"] else "☆"
    # NOT: <b> yerine DOĞRUDAN _buyuk() kullanılıyor -- iç içe <b> ile
    # çakışmasın diye (<b> email'de 16px/900'e dönüyor, _buyuk() kendi
    # font-size+weight'ini veriyor, nested olursa ic span disardakini
    # ezer ve "biraz daha büyük" etkisi kaybolurdu).
    conf_str = (
        _buyuk(f"Güven %{p['confidence']:.0f}")
        if p["confidence"] is not None else "Güven: Veri Yok"
    )
    lines.append(f"    <b>Karar Motoru:</b> {km_arrow} {km_star_str}  ({conf_str})")
    # P2_4_KILIT_YILDIZ_BASKILAMA_A2_V1: yukarida -15 puan/yildiz yeniden
    # hesabi uygulandiysa (_build_product_entry), burada acikca belirtiliyor
    # -- sessiz bir degisiklik OLMASIN, orijinal (ceza oncesi) deger de
    # gorunsun.
    if p.get("locked_penalty_applied") and p.get("confidence_raw") is not None:
        lines.append(
            f"    (GÜVEN KİLİDİ: rapor güveni -15p düşürüldü, ham değer "
            f"%{p['confidence_raw']:.0f} idi — canlı karar/eşik DEĞİŞMEDİ)"
        )
    # MADDE23_REPORT_PARTIAL_BADGE_V1: STALE_COT / PARTIAL:<alan> rozeti --
    # terminaldeki ayni rozetin rapor karsiligi, YENI bir hesap degil.
    _km_tags = p.get("km_status_tags") or []
    if _km_tags:
        _tag_parts = [
            (f"[PARTIAL: {t.split(':', 1)[1]}]" if t.startswith("PARTIAL:") else f"[{t}]")
            for t in _km_tags
        ]
        # PAKET4_MADDE_3_2_ORTAK_DIPNOT_V1 (Reis onayi -- 2026-12-31,
        # Paket 4/Madde 3.2): "Tekrarlayan [DUSUK_GUVEN]/[ZAYIF_SKOR]/
        # KİLİTLİ açıklamalarını ortak dipnota taşı." Eskiden bu iki
        # aciklama HER urun karti icin TEKRAR basiliyordu (26 urun =
        # potansiyel 26 tekrar) -- simdi SADECE kompakt etiket ([DUSUK_
        # GUVEN]/[ZAYIF_SKOR]) burada kalir, tam aciklama cumlesi TEK
        # SEFER _build_footer_lines()'daki ortak dipnotta gosterilir
        # (bkz. asagisi). Anlam/esik DEGISMEDI, sadece TEKRAR kaldirildi.
        lines.append(f"    {' '.join(_tag_parts)}")

    cot_arrow = _direction_arrow(p["cot_yon"])
    cot_star_str = "⭐" * p["cot_stars"] if p["cot_stars"] else "☆"
    lines.append(f"    <b>COT Raporu Yönü:</b> {cot_arrow} {cot_star_str}")

    # SOL_DETAY_SAG_PANO_V1 (Reis onayi -- 2026-12-26, ikinci tur): e-posta
    # bu 3 metriği (Karar Motoru/COT Raporu/Konsensüs) gerçek bir ÖNCEKİ|
    # YENİ tablosunda (SAĞ PANO) gösterir (bkz. main()'deki _urun_karti_
    # html). Telegram TABLO DESTEKLEMEDİĞİ için (platform sınırı), burada
    # AYNI 3 metrik -- kırpmasız, "—" ile eksiksiz -- sıralı metin olarak
    # tekrarlanır, böylece iki kanal da AYNI bilgiyi taşır.
    if karsilastirma_bloku:
        lines.append("    ┌─ ÖNCEKİ RAPOR → YENİ RAPOR " + "─" * 10)
        for etiket, fonk in (
            ("Karar Motoru", _karar_motoru_satirlari),
            ("COT Raporu", _cot_raporu_satirlari),
            ("Konsensüs", _konsensus_satirlari),
        ):
            onceki_satirlar = fonk(prev)
            guncel_satirlar = fonk(p)
            lines.append(f"    │ {etiket} — ÖNCEKİ: {' / '.join(onceki_satirlar)}")
            lines.append(f"    │ {etiket} — YENİ:   {' / '.join(guncel_satirlar)}")
        lines.append("    └" + "─" * 36)

    # P2_3_CUTOFF_TIME_LABEL_V1 (Reis onayli): rapor URETIM zamani (bu
    # fonksiyon disinda, now_label/generated_at) ile bu urunun COT
    # verisinin GERCEKTE hangi CFTC haftasina ait oldugu (report_date,
    # veri "kesilimi") ayri kavramlar -- rapor eskiden ikincisini hic
    # GOSTERMIYORDU. YENI bir hesap degil, zaten _build_product_entry()
    # tarafindan toplanan "report_date" alani gorunur kilindi.
    if p.get("report_date"):
        lines.append(f"    Veri Kesilimi (CFTC): {p['report_date']}")
        # FAZ_1_BUGFIX_V1 (Reis'in 2026-12-30 gercek e-posta incelemesi,
        # madde 4): bu URUNUN KENDI kesimi, raporun GENELINDEKI en guncel
        # kesimden GERIDE ise acikca STALE_DATA rozeti basiliyor -- eskiden
        # sadece ustteki genel "CFTC Kesim Tarihi: X -> Y" banner'i vardi,
        # HANGI urunun geride oldugu kartta gorunmuyordu. YENI bir esik
        # UYDURULMADI -- zaten var olan STALE_DATA terimi (bkz.
        # _build_stale_data_banner_lines) ayni anlamda, urun bazinda tekrar
        # kullanildi.
        if report_overall_max_cutoff and p["report_date"] != report_overall_max_cutoff:
            lines.append(
                f"    ⚠️ <b>STALE_DATA</b> (KARMA KESİM): bu ürünün kesimi"
                f" raporun en güncel kesiminden ({report_overall_max_cutoff})"
                f" geride — aşağıdaki ÖNCEKİ/YENİ karşılaştırması bu yüzden"
                f" değişmemiş görünebilir."
            )

    # P2_3_SOURCE_AGES_DISPLAY_V1 (2026-12-22, Reis onayli, gosterim amacli):
    # Radar/Tickmill kanitinin GERCEK yasini (saat) goster -- hicbir karari/
    # formulu ETKILEMEZ, sadece zaten source_of_truth_shadow'da olculmus
    # degerin raporda GORUNUR kilinmasi. Ikisi de yoksa (olculemediyse)
    # satir TAMAMEN ATLANIR -- "0 saat" gibi sahte bir taze deger UYDURULMAZ.
    _ra = (p.get("real_ages") or {}).get("radar_age_hours")
    _ta = (p.get("real_ages") or {}).get("tickmill_age_hours")
    if _ra is not None or _ta is not None:
        _ra_str = f"Radar {_ra:.1f}sa" if _ra is not None else "Radar: Veri Yok"
        _ta_str = f"Tickmill {_ta:.1f}sa" if _ta is not None else "Tickmill: Veri Yok"
        # PAKET4_MADDE_1_1_CFTC_KESIM_YASI_V1 (Reis onayi -- 2026-12-31):
        # Radar/Tickmill "ne kadar taze" bilgisinin yanina, CFTC'nin
        # KENDI kesim tarihini ve bugune gore kac gun geride oldugunu
        # ekliyoruz -- Radar/Tickmill saatlik bir gercek-zamanli kaynak,
        # CFTC ise HAFTALIK/GECIKMELI bir kaynak; ikisi KARISTIRILMADAN
        # ayri ayri gosteriliyor. report_date parse edilemezse (format
        # bozuksa/yoksa) satir SESSIZCE atlanir -- sahte bir gun farkı
        # UYDURULMAZ (fail-closed).
        _cftc_ek = ""
        _rd_ham = p.get("report_date")
        if _rd_ham:
            try:
                _rd = datetime.strptime(_rd_ham, "%Y-%m-%d").date()
                _gun_farki = (now_utc.date() - _rd).days
                _cftc_ek = f" | CFTC: {_rd_ham} / {_gun_farki} gün"
            except (ValueError, TypeError):
                _cftc_ek = ""
        lines.append(f"    Kaynak Yaşı: {_ra_str} / {_ta_str}{_cftc_ek}")

    # 4) Yorum parçaları -- ilki KALIN, altı alt alta (Reis'in 9. maddesi)
    for i, parca in enumerate(_yorum_parcalari(p, konsensus_dahil=konsensus_dahil)):
        lines.append(f"    <b>{parca}</b>" if i == 0 else f"    {parca}")

    # 5) Spread -- 5. tur talimatı: HAM Δ yerine ÖNCEKİ HAFTAYA göre
    # YÜZDESEL değişim, yön rengine uygun ok+renkle. Δ/prev yoksa (ilk
    # hafta) HAM değer gösterilir (Reis'in 5. maddesi, fail-closed).
    spread_pct = _yuzde_degisim_str(p["spread_change"], p.get("spread_prev"))
    traders_spread_pct = _yuzde_degisim_str(p["traders_spread_change"], p.get("traders_spread_prev"))
    if p["used_metric"] == "DEGISIM" and p["spread_change"] is not None:
        if spread_pct is not None:
            lines.append(f"    <b>Spread Δ: {spread_pct}</b>")
        else:
            tri = _sign_triangle(p["spread_change"])
            lines.append(f"    <b>Spread Δ: {tri} {p['spread_change']:+.0f}</b>")
    elif p["used_metric"] == "TRADER_SAYISI" and p["traders_spread_change"] is not None:
        if traders_spread_pct is not None:
            lines.append(f"    <b>Spread Δ (trader sayısı): {traders_spread_pct}</b>")
        else:
            tri = _sign_triangle(p["traders_spread_change"])
            lines.append(f"    <b>Spread Δ (trader sayısı): {tri} {p['traders_spread_change']:+.0f}</b>")
    elif p.get("spread_now") is not None:
        lines.append(f"    <b>Spread: {p['spread_now']:.0f}</b>")
    else:
        lines.append("    <b>Spread: Veri Yok</b>")

    # 6) OI -- aynı mantık (yüzdesel)
    oi_pct = _yuzde_degisim_str(p["oi_change"], p.get("oi_prev"))
    if p["oi_change"] is not None:
        if oi_pct is not None:
    # OI_DELTA_HAFTALIK_ETIKET_V1: terminaldeki 'Post-Cutoff Δ OI' (Sali->en
    # son gunluk, sources/cot_structural.py) ile karismasin diye bu
    # haftalik (Sali->Sali) karsilastirmanin etiketi netlestirildi --
    # hesap DEGISMEDI.
            lines.append(f"    <b>OI Δ (Haftalık): {oi_pct}</b>")
        else:
            tri = _sign_triangle(p["oi_change"])
            lines.append(f"    <b>OI Δ (Haftalık): {tri} {p['oi_change']:+.0f}</b>")
    elif p.get("oi") is not None:
        lines.append(f"    <b>OI: {p['oi']:.0f}</b>")
    else:
        lines.append("    <b>OI: Veri Yok</b>")

    # 7) Son fiyat -- her urunde ayri tarih/saat tekrar etmiyor, rapor
    # basligindaki genel tarih zaten yeterli (Reis'in talebi, 2026-12-13).
    if p["price"]:
        _fiyat = p['price']['price']
        # P2_1_DECIMAL_PRECISION_V1 (Reis onayli): app.py'deki (satir ~516)
        # ZATEN VAR OLAN ayni esik/mantik (>=10 -> .2f, degilse -> .4f)
        # BIREBIR buraya tasindi -- YENI bir esik UYDURULMADI. Amac: 6J
        # (Japon Yeni) gibi 10'un cok altindaki fiyatlarin .2f ile
        # "0.01"a yuvarlanip tum hassasiyetini kaybetmesini onlemek.
        _fiyat_str = f"{_fiyat:.2f}" if abs(_fiyat) >= 10 else f"{_fiyat:.4f}"
        lines.append(f"    <b>Son Fiyat: {_fiyat_str}</b>")
    else:
        lines.append("    <b>Son Fiyat: Veri Yok</b>")

    return lines


# ============================================================
# BİR ÖNCEKİ HAFTALIK RAPORA GÖRE DEĞİŞENLER
# ============================================================

def _load_last_weekly_state() -> dict:
    if not LAST_WEEKLY_REPORTED_FILE.exists():
        return {}
    try:
        data = json.loads(LAST_WEEKLY_REPORTED_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _save_weekly_state(
    products: dict,
    generated_at: str,
    snapshot_id: str = None,
    email_sent_snapshot_id: str = None,
    telegram_sent_snapshot_id: str = None,
) -> None:
    # EKLENDI (Reis onayi -- IDEMPOTENCY_SNAPSHOT_GATE_V1): snapshot_id
    # alani opsiyonel (None ise eski davranis AYNEN korunur) -- sadece
    # main()'in idempotency kapisi icin eklendi, mevcut "products"/
    # "generated_at" alanlarina (DEĞİŞENLER kutusu bunlari okur) DOKUNMADI.
    #
    # KANAL_BAZLI_DEDUP_V1 (Reis onayi -- 2026-12-26, ikinci tur):
    # email_sent_snapshot_id / telegram_sent_snapshot_id AYRI tutulur --
    # bir kanal (orn. Telegram API gecici hata) basarisiz olursa, state
    # SADECE basarili olan kanal icin kilitlenir, diger kanal bir
    # SONRAKI calistirmada hala gonderime ACIK kalir (main()'deki kapi
    # mantigi bu iki alani ayri ayri okur). Eski tek-alanli "snapshot_id"
    # GERIYE DONUK UYUMLULUK icin KORUNUYOR (eski state dosyalarini okuyan
    # kod/denetim bozulmasin), ama main()'in kendi karari artik bu iki
    # YENI alana dayanir.
    LAST_WEEKLY_REPORTED_FILE.parent.mkdir(parents=True, exist_ok=True)
    payload = {"generated_at": generated_at, "products": products}
    if snapshot_id is not None:
        payload["snapshot_id"] = snapshot_id
    if email_sent_snapshot_id is not None:
        payload["email_sent_snapshot_id"] = email_sent_snapshot_id
    if telegram_sent_snapshot_id is not None:
        payload["telegram_sent_snapshot_id"] = telegram_sent_snapshot_id
    LAST_WEEKLY_REPORTED_FILE.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


# ============================================================
# FAZ_1_DIFF_ZENGINLESTIRME_V1 (Reis onayi -- 2026-12-30, "İKİ RAPOR
# ARASINDAKİ FARK" kutusunun zenginlestirilmesi talebi): fiyat %
# degisimi, SAME_CUTOFF/NEW_CUTOFF/INTRA_DAY_NOISE siniflandirmasi,
# degisim TIPINE gore gruplama (REGIME_LOCK > DIRECTION_FLIP >
# CONFIDENCE_CHANGE > CONSENSUS_ONLY -- Reis'in verdigi oncelik sirasi),
# yonetici ozeti ve DROPPED/MISSING ayrimi. YENI bir is esigi/yorum
# kurali UYDURULMADI -- hepsi zaten var olan alanlarin (price,
# report_date, cot_yon, km_status_tags, locked_penalty_applied, stars,
# consensus) birlikte okunmasi. SOURCE_MISMATCH ve "Short Covering/
# UNWIND_RISK" celiski tespiti BILEREK bu faza DAHIL EDILMEDI -- ilki
# ayri bir veri-hatti incelemesi gerektiriyor (bu script'in kullandigi
# data/cot_weekly_history.json ile sources/merkez_cot_loader.py'nin
# ayri evidence hatti arasinda rapor_tipi karsilastirmasi), ikincisi
# cot_unwind koprusunu (Faz 3, Reis onayi bekliyor) gerektiriyor --
# ikisi de erken/dogrulanmamis sekilde uydurulmadi.
# ============================================================

def _price_pct_change(price_now, price_prev):
    """İki rapor arasındaki fiyat yüzdesel değişimi. Biri yoksa/0 ise
    None döner (sahte deger veya sifira bolme YOK)."""
    if not price_now or not price_prev:
        return None
    now_val = price_now.get("price")
    prev_val = price_prev.get("price")
    if not isinstance(now_val, (int, float)) or not isinstance(prev_val, (int, float)):
        return None
    if prev_val == 0:
        return None
    return (now_val - prev_val) / abs(prev_val) * 100.0


def _classify_cutoff(prev_state: dict, current: dict, now_utc) -> dict:
    """meta.cutoff_match / cutoff_relation / snapshot_gap_minutes.
    INTRA_DAY_NOISE esigi (60 dakika) is/veri-tazeligi esigi DEGIL --
    saf muhendislik/gurultu-ayirma sabiti (Reis'in kendi promptundaki
    "ör. 17 dk" ornegiyle uyumlu), rule #3'un "pure engineering
    constant" istisnasina girer, ayrica onay gerektirmez."""
    INTRA_DAY_NOISE_MINUTES = 60

    current_dates = sorted({p.get("report_date") for p in current.values() if p.get("report_date")})
    current_cutoff = current_dates[-1] if current_dates else None

    prev_products = prev_state.get("products", {}) if prev_state else {}
    prev_dates = sorted({v.get("report_date") for v in prev_products.values() if v.get("report_date")})
    prev_cutoff = prev_dates[-1] if prev_dates else None

    snapshot_gap_minutes = None
    prev_generated_at = prev_state.get("generated_at") if prev_state else None
    if prev_generated_at:
        try:
            prev_dt = datetime.strptime(prev_generated_at, "%Y-%m-%dT%H:%M").replace(tzinfo=timezone.utc)
            snapshot_gap_minutes = int((now_utc - prev_dt).total_seconds() // 60)
        except ValueError:
            snapshot_gap_minutes = None

    if prev_cutoff is None:
        cutoff_relation = None
        cutoff_match = False
    else:
        cutoff_match = bool(current_cutoff and current_cutoff == prev_cutoff)
        if cutoff_match and snapshot_gap_minutes is not None and snapshot_gap_minutes < INTRA_DAY_NOISE_MINUTES:
            cutoff_relation = "INTRA_DAY_NOISE"
        elif cutoff_match:
            cutoff_relation = "SAME_CUTOFF"
        else:
            cutoff_relation = "NEW_CUTOFF"

    return {
        "cutoff_match": cutoff_match,
        "cutoff_relation": cutoff_relation,
        "snapshot_gap_minutes": snapshot_gap_minutes,
    }


def _product_direction_info(p: dict):
    """direction (UP/DOWN/NEUTRAL/LOCKED) + lock_reason + bias_context.
    LOCKED SADECE zaten var olan P2_4_KILIT_YILDIZ_BASKILAMA_A2_V1
    mekanizmasi (locked_penalty_applied) devredeyken donuyor -- YENI bir
    kilit turu UYDURULMADI."""
    if p.get("locked_penalty_applied"):
        reason = p.get("taze_giris_gate_reason")
        bias_context = KILIT_SEBEBI_ACIKLAMA.get(reason, reason)
        return "LOCKED", reason, bias_context
    cot_yon = p.get("cot_yon")
    if cot_yon == "YUKSELIS":
        return "UP", None, None
    if cot_yon == "DUSUS":
        return "DOWN", None, None
    return "NEUTRAL", None, None


def _report_overall_max_cutoff(current: dict):
    """Rapordaki tum urunler arasindaki EN GUNCEL (max) report_date --
    YENI bir veri degil, zaten var olan report_date alaninin max'i
    (FAZ_1_BUGFIX_V1, Reis'in 2026-12-30 gercek e-posta incelemesi,
    madde 1 ve 4)."""
    dates = [p.get("report_date") for p in current.values() if p.get("report_date")]
    return max(dates) if dates else None


def _product_cutoff_tag(report_date, prev_report_date, overall_max_cutoff):
    """Tek bir urunun KENDI report_date'ini (a) bir onceki raporda AYNI
    urunun report_date'iyle ve (b) bu raporun GENELINDEKI en guncel
    kesimle kiyaslar. YENI bir esik/kural UYDURULMADI -- sadece string
    esitligi/siralamasi, zaten onayli SAME_CUTOFF/NEW_CUTOFF sozlugunun
    urun bazinda uygulanmasi (FAZ_1_BUGFIX_V1, madde 3 ve 4)."""
    if not report_date:
        return []
    etiketler = []
    if prev_report_date:
        if report_date == prev_report_date:
            etiketler.append("AYNI KESİM — yeni veri yok")
        else:
            etiketler.append("YENİ KESİM")
    if overall_max_cutoff and report_date != overall_max_cutoff:
        etiketler.append(f"KARMA KESİM: raporun güncel kesiminden ({overall_max_cutoff}) geride")
    return etiketler


def _classify_change_type(old: dict, p: dict) -> str:
    """REGIME_LOCK > DIRECTION_FLIP > CONFIDENCE_CHANGE > CONSENSUS_ONLY
    (Reis'in verdigi oncelik sirasi). REGIME_LOCK SADECE zaten var olan
    STALE_COT bayragina veya KİLİTLİ (locked_penalty_applied) durumuna
    bakar -- Short Covering/UNWIND_RISK celiski tespiti BILEREK DAHIL
    EDILMEDI (Faz 3/cot_unwind koprusu isi, ayri onay bekliyor)."""
    old_tags = set(old.get("km_status_tags") or [])
    new_tags = set(p.get("km_status_tags") or [])
    regime_lock_now = bool(p.get("locked_penalty_applied")) or ("STALE_COT" in new_tags)
    regime_lock_before = bool(old.get("locked_penalty_applied")) or ("STALE_COT" in old_tags)
    if regime_lock_now != regime_lock_before or (regime_lock_now and old_tags != new_tags):
        return "REGIME_LOCK"
    if (
        old.get("cot_yon") != p.get("cot_yon")
        and old.get("cot_yon") in ("YUKSELIS", "DUSUS")
        and p.get("cot_yon") in ("YUKSELIS", "DUSUS")
    ):
        return "DIRECTION_FLIP"
    if old.get("stars") != p.get("stars") or old.get("trend") != p.get("trend"):
        return "CONFIDENCE_CHANGE"
    if old.get("consensus") != p.get("consensus"):
        return "CONSENSUS_ONLY"
    return "DIGER"  # fail-closed: kategorize edilemese bile satir GIZLENMEZ


def _urun_degisti_mi(old: dict, p: dict) -> bool:
    """SSOT UYELIK TESTI -- TEK YER (Reis onayi -- 2026-12-31, Paket
    4/Madde 3.1). Eskiden bu 7-alanli karsilastirma SADECE _build_
    changes_box() icinde, inline olarak vardi -- simdi AYRI bir
    fonksiyona CIKARILDI ki _urun_karti_html() de (e-posta ÖNCEKİ/YENİ
    tablosunu kisaltma karari icin) AYNI tanimi kullansin. Bu, Paket
    1'in FAZ_1_UYELIK_TESTI_GENISLETME_V1 ile cozdugu PA/DX turunden
    "iki yerde ayri ayri tanimlanmis ayni kontrol zamanla birbirinden
    sapar" sorununun bir DAHA olusmamasini garanti eder. Alan listesi
    DEGISMEDI, sadece TEK fonksiyona tasindi."""
    if old is None:
        return True  # eslesen onceki yok -- "degisti" sayilir (ilk rapor)
    return not (
        old.get("stars") == p.get("stars")
        and old.get("trend") == p.get("trend")
        and old.get("cot_yon") == p.get("cot_yon")
        and old.get("consensus") == p.get("consensus")
        and old.get("km_signal") == p.get("km_signal")
        and bool(old.get("locked_penalty_applied")) == bool(p.get("locked_penalty_applied"))
        and set(old.get("km_status_tags") or []) == set(p.get("km_status_tags") or [])
    )


def _build_changes_box(prev_state: dict, current: dict, now_label: str, now_utc=None) -> list:
    # ISIMLENDIRME_V2 + UST_OZET_V1 (Reis onayi -- 2026-12-26, ikinci tur):
    # COT artik haftada 2 yayinlaniyor (Car/Cum) -- "SON HAFTALIK RAPORA
    # GÖRE" baslikli kutu, ARTIK "İKİ RAPOR ARASINDAKİ FARK" olarak
    # adlandirildi ve HER ZAMAN (degisiklik olsa da olmasa da) iki
    # raporun ZAMAN DAMGALARINI gosterir -- eskiden degisiklik yoksa
    # SESSIZCE [] donuyordu, bu da Reis'in Madde 5 talebiyle (iki
    # raporun zaman damgalarini HER ZAMAN goster) celisiyordu.
    if now_utc is None:
        now_utc = datetime.now(timezone.utc)

    prev_products = prev_state.get("products", {}) if prev_state else {}
    prev_label = (prev_state.get("generated_at") or "—")[:16] if prev_state else None

    if not prev_products:
        return [
            "📊 <b>İKİ RAPOR ARASINDAKİ FARK</b>",
            "  İlk rapor -- kıyaslanacak önceki rapor yok.",
            "",
        ]

    cutoff_info = _classify_cutoff(prev_state, current, now_utc)

    # KARMA_KESIM_NOTU_V1 (Reis onayi, Madde 2): raporun kendi icindeki
    # urunler arasi CFTC kesim tarihi farki ZATEN _build_stale_data_
    # banner_lines()'da gosteriliyor -- burada AYRICA bu kutunun KENDISININ
    # "ham diff/kayit verisi" oldugu, canli icra onayi GIBI SUNULMADIGI
    # acikca belirtiliyor (Reis'in acik talebi).
    report_dates = sorted({p["report_date"] for p in current.values() if p.get("report_date")})
    karma_kesim_notu = (
        " ⚠️ (Bu kesimler arasinda tarih farki var -- asagidaki fark HAM "
        "diff/kayit verisidir, canli icra onayi DEGILDIR.)"
        if len(report_dates) > 1 else ""
    )
    cutoff_relation_etiket = {
        "SAME_CUTOFF": " [AYNI KESİM]",
        "NEW_CUTOFF": " [YENİ KESİM]",
        "INTRA_DAY_NOISE": " [GÜN İÇİ TEKRAR — yeni CFTC verisi yok]",
    }.get(cutoff_info["cutoff_relation"], "")
    gap_str = (
        f", {cutoff_info['snapshot_gap_minutes']} dk önce"
        if cutoff_info["snapshot_gap_minutes"] is not None else ""
    )

    GROUP_SIRASI = ["REGIME_LOCK", "DIRECTION_FLIP", "CONFIDENCE_CHANGE", "CONSENSUS_ONLY", "DIGER"]
    groups = {k: [] for k in GROUP_SIRASI}
    exec_counts = {"direction_flips": 0, "regime_lock_changes": 0, "confidence_changes": 0, "consensus_only_changes": 0}
    EXEC_KEY_BY_TYPE = {
        "REGIME_LOCK": "regime_lock_changes",
        "DIRECTION_FLIP": "direction_flips",
        "CONFIDENCE_CHANGE": "confidence_changes",
        "CONSENSUS_ONLY": "consensus_only_changes",
    }

    _overall_max_cutoff = _report_overall_max_cutoff(current)
    for root, p in current.items():
        old = prev_products.get(root)
        if old is None:
            continue
        # SOL_DETAY_SAG_PANO_V1 (Reis onayi): Konsensüs degisimi de ARTIK
        # degisiklik sayiliyor -- eskiden sadece stars/trend/cot_yon
        # bakiliyordu, Reis'in Madde 5 talebi "ozellikle Karar Motoru/
        # COT Raporu/Konsensüs degisiklikleri" diyor, Konsensüs eksikti.
        # FAZ_1_UYELIK_TESTI_GENISLETME_V1 (Reis onayi, 2026-12-31 --
        # PA/YM/DX gercek-veri incelemesi): uyelik testi SADECE stars/
        # trend/cot_yon/consensus'a bakiyordu -- PA ornegi bunun en
        # kritik alani (km_signal: BEKLE->SAT, yani ASIL AL/SAT/BEKLE
        # KARARININ KENDISI) hic KONTROL ETMEDIGINI gosterdi; ayni
        # sekilde locked_penalty_applied (REGIME_LOCK, PA'da False->
        # True) ve km_status_tags (DX'te DUSUK_GUVEN->ZAYIF_SKOR, yani
        # %55 esigini gecis) da sessizce atlaniyordu. YENI bir esik/
        # kural UYDURULMADI -- bu 3 alan zaten _classify_change_type()
        # icinde REGIME_LOCK/CONFIDENCE_CHANGE siniflandirmasinda
        # kullaniliyor, sadece uyelik testi o fonksiyonun baktigi
        # alanlarla hizalandi.
        if not _urun_degisti_mi(old, p):
            continue

        change_type = _classify_change_type(old, p)
        exec_key = EXEC_KEY_BY_TYPE.get(change_type)
        if exec_key:
            exec_counts[exec_key] += 1

        arrow = _direction_arrow(p["cot_yon"])
        trend_disp = _trend_display(p["trend"]) or "Trend: Veri Yok"
        konsensus_satiri = _konsensus_satiri(p.get("consensus"), p["cot_yon"]) or "Konsensüs: Veri Yok"

        # EKLENDI (Faz 1): fiyat % degisimi -- onceki raporun ARTIK
        # kaydedilen "price" alanindan (bkz. main()'deki _state_to_save),
        # yeni bir fiyat kaynagi UYDURULMADI, zaten fetch_weekly_prices.py
        # ile cekilen deger kullaniliyor.
        # FAZ_1_BUGFIX_V1 (Reis'in 2026-12-30 gercek e-posta incelemesi,
        # madde 5): yuzde formati projenin KENDI var olan standardina
        # (bkz. satir ~879, ~1479: "%{deger}") uyacak sekilde duzeltildi
        # -- eskiden "{deger}%"di, TEK dosyada iki farkli format vardi.
        # Madde 3: fiyat verisi yoksa satir SESSIZCE atlanmiyor, "Veri
        # Yok" ile ACIKCA gosteriliyor (fail-closed, yeni bir deger
        # UYDURULMADI).
        # FAZ_1_BUGFIX_V2 (Reis'in "% formatini son bir temizlikle
        # halledelim" talebi): fiyat degisimi artik Spread Delta/OI
        # Delta ile AYNI, zaten var olan _yuzde_degisim_str() ile
        # (ucgen + yesil/kirmizi renk + %deger) gosteriliyor -- YENI
        # bir format UYDURULMADI, dosyadaki TEK standart kullanildi.
        _fiyat_now = (p.get("price") or {}).get("price")
        _fiyat_prev = ((old or {}).get("price") or {}).get("price")
        _fiyat_degisim_str = None
        if isinstance(_fiyat_now, (int, float)) and isinstance(_fiyat_prev, (int, float)) and _fiyat_prev != 0:
            _fiyat_degisim_str = _yuzde_degisim_str(_fiyat_now - _fiyat_prev, _fiyat_prev)
        price_str = f" | Fiyat: {_fiyat_degisim_str}" if _fiyat_degisim_str is not None else " | Fiyat: Veri Yok"

        direction, _lock_reason, bias_context = _product_direction_info(p)
        kilit_notu = f" ⚠️ KİLİTLİ ({bias_context})" if direction == "LOCKED" and bias_context else ""
        # FAZ_1_BUGFIX_V1 (madde 2): urun KILITLI ise ham cot_yon okunu
        # (arrow) ARTIK basmiyoruz -- o ok, trend_disp'in KENDI oku ile
        # (ayri bir eksen -- trend vs. yon) celisip "▼ ... ▲" gibi
        # kendi icinde celiskili gorunuyordu, ustune bir de KILITLI
        # notuyla birlesince yaniltici oluyordu. Yerine kilit rozetini
        # (🔒) koyuyoruz -- YENI bir yon/karar UYDURULMADI, sadece zaten
        # var olan locked_penalty_applied durumunun GORUNUMU netlestirildi.
        gosterilen_ok = "🔒" if direction == "LOCKED" else arrow
        # FAZ_1_BUGFIX_V1 (madde 3): satir bazli kesim etiketi -- bu
        # URUNUN KENDI report_date'i onceki/genel kesimle farkli mi,
        # ayri ayri her satirda gorunur (eskiden sadece kutu basliginda
        # TEK bir genel etiket vardi).
        cutoff_tags = _product_cutoff_tag(
            p.get("report_date"), (old or {}).get("report_date"), _overall_max_cutoff,
        )
        cutoff_tag_str = f" [{', '.join(cutoff_tags)}]" if cutoff_tags else ""

        # PAKET4_MADDE_3_4_KILIT_REJIM_TAKSONOMI_AYRIMI_V1 (Reis onayi --
        # 2026-12-31, Paket 4/Madde 3.4): "🔒 Kilit / Rejim Değişimleri"
        # grubu, _classify_change_type()'in KENDI (Paket 1'de test edilip
        # sabitlenmiş) REGIME_LOCK önceliği/sınıflandırması DEĞİŞTİRİLMEDEN
        # iki FARKLI kök nedeni (GÜVEN KİLİDİ -- bir karar/senaryo kilidi
        # VE STALE_COT -- sadece veri tazeliği sorunu) TEK başlık altında
        # gösteriyordu; satırın kendisi bu ikisini AYIRT ETMİYORDU (bir
        # ürün SADECE STALE_COT'a düştüğü için bu grupta görünüyorsa,
        # kilit_notu BOŞ kalıyor, okuyucu "neden burada?" diyebiliyordu).
        # YENİ bir sınıflandırma/eşik UYDURULMADI -- grup/öncelik/testler
        # AYNEN kaldı, sadece satırın kendisine zaten var olan STALE_COT
        # bilgisinden turetilen AÇIK bir etiket eklendi.
        _veri_tazeligi_notu = ""
        if change_type == "REGIME_LOCK" and not kilit_notu and "STALE_COT" in (p.get("km_status_tags") or []):
            _veri_tazeligi_notu = " 📅 VERİ TAZELİĞİ (STALE_COT — karar/senaryo kilidi DEĞİL)"

        # GORSEL_KIMLIK_V2 (Reis talebi, Madde 4): üst fark listesinde
        # ürün kodu artık <b> (Telegram'da zaten BOZULMADAN kalan gerçek
        # kalın) + _buyuk() (e-postada 17px/900) ile büyük+kalın -- kolay
        # seçilsin diye. Yeni bir renk/boyut İCAT EDİLMEDİ, var olan
        # _buyuk()/<b> ikilisi kullanıldı.
        satir = (
            f"  • <b>{_buyuk(p['code'])}</b>: {trend_disp} {gosterilen_ok} "
            f"{'⭐' * p['stars'] if p['stars'] else '☆'} — {konsensus_satiri}"
            f"{price_str}{cutoff_tag_str}{kilit_notu}{_veri_tazeligi_notu}"
        )
        groups[change_type].append((p["stars"], satir))

    # MADDE9_MISSING_PRODUCT_WARNING_V1 (2026-12-19, Reis onayli) + FAZ 1
    # DROPPED/MISSING AYRIMI (Reis'in talebi -- 2026-12-30): onceki
    # raporda olup bu raporda gorunmeyen urunler artik ikiye ayriliyor --
    # hala takip kataloğunda (_canonical_products(), master_source/
    # asset_catalog.py'den) olup bu donem COT verisi gelmeyenler MISSING
    # (veri hatti sorunu), kataloğun kendisinden cikarilmis olanlar
    # DROPPED (kasitli/konfigurasyon degisikligi) -- YENI bir veri
    # UYDURULMADI, zaten var olan katalog listesiyle karsilastirma.
    canonical_roots = set(_canonical_products().keys())
    missing_roots_all = [root for root in prev_products if root not in current]
    missing_only = sorted(r for r in missing_roots_all if r in canonical_roots)
    dropped_only = sorted(r for r in missing_roots_all if r not in canonical_roots)

    missing_lines = []
    if missing_only:
        labels = [prev_products.get(r, {}).get("code") or r for r in missing_only]
        missing_lines.append("⚠️ <b>VERİ GELMEYEN ÜRÜNLER (MISSING)</b> (katalogda var, bu dönem COT verisi yok):")
        missing_lines.append(f"  {', '.join(labels)}")
        missing_lines.append("")
    if dropped_only:
        labels = [prev_products.get(r, {}).get("code") or r for r in dropped_only]
        missing_lines.append("ℹ️ <b>KALDIRILAN ÜRÜNLER (DROPPED)</b> (artık takip kataloğunda değil):")
        missing_lines.append(f"  {', '.join(labels)}")
        missing_lines.append("")

    # FAZ_C_6_TAM_DIFF_V1 (Reis talebi, Faz C madde 6): kirpma YOK, tum
    # satirlar gosterilir -- Faz 1'de bu kurala DOKUNULMADI, sadece
    # gruplama eklendi (her grup kendi icinde yildiz sayisina gore azalan
    # sirali, AYNI eski siralama mantigi).
    GRUP_BASLIKLARI = {
        "REGIME_LOCK": "🔒 Kilit / Rejim Değişimleri",
        "DIRECTION_FLIP": "🔄 Yön Tersine Dönenler",
        "CONFIDENCE_CHANGE": "⭐ Güven / Yıldız Değişenler",
        "CONSENSUS_ONLY": "🤝 Sadece Konsensüs Değişenler",
        "DIGER": "• Diğer Değişimler",
    }
    detail_lines = []
    for key in GROUP_SIRASI:
        rows = groups[key]
        if not rows:
            continue
        rows.sort(key=lambda x: x[0], reverse=True)
        detail_lines.append(f"  {GRUP_BASLIKLARI[key]} ({len(rows)}):")
        detail_lines.extend(line for _, line in rows)

    toplam_degisim = sum(len(v) for v in groups.values())
    ozet_satiri = (
        f"📌 Özet: {exec_counts['direction_flips']} yön dönüşü, "
        f"{exec_counts['regime_lock_changes']} kilit/rejim değişimi, "
        f"{exec_counts['confidence_changes']} güven/yıldız değişimi, "
        f"{exec_counts['consensus_only_changes']} sadece konsensüs, "
        f"{len(missing_only)} veri eksik (MISSING), {len(dropped_only)} kaldırılmış (DROPPED)."
    )

    box = [
        f"📊 <b>İKİ RAPOR ARASINDAKİ FARK</b> ({prev_label} → {now_label})"
        f"{cutoff_relation_etiket}{gap_str}{karma_kesim_notu}"
    ]
    # FAZ_1_BUGFIX_V2 (Reis'in 2026-12-30 ikinci tur geri bildirimi):
    # ozet satiri ARTIK degisiklik olsun olmasin HER ZAMAN basiliyor --
    # eskiden "Degisiklik yok" dalinda erken return ile ozet
    # ATLANIYORDU, bu da MISSING/DROPPED sayilarinin bile gorunmemesine
    # yol aciyordu (hepsi 0 olsa da tutarlilik icin gosterilmeli).
    box.append(ozet_satiri)
    box.append("")
    if toplam_degisim == 0 and not missing_lines:
        box.append("  Değişiklik yok -- iki rapor arasında Karar Motoru/COT Raporu/Konsensüs farkı tespit edilmedi.")
        box.append("")
        return box
    box.extend(missing_lines)
    box.extend(detail_lines)
    box.append("")
    return box


# ============================================================
# ANA MESAJ İNŞASI
# ============================================================

# FAZ_A_4_STALE_DATA_BANNER_V1 (Reis onayli, Faz A madde 4): rapor basligina
# CFTC kesim penceresini (mevcut urunlerin report_date araligi) gorunur kilar;
# herhangi bir urun zaten var olan STALE_COT (core/signal_engine.py,
# COT_FRESH_HOURS=48) bayragini tasiyorsa bunu da listeler. YENI bir esik/
# format UYDURULMADI -- sadece zaten hesaplanan report_date ve
# km_status_tags alanlari surfaces ediliyor. Test edilebilirlik icin ayri
# bir fonksiyon (build_weekly_message()'in kendisi disaridan cagrilamaz).
# ============================================================
# P2_4_NASIL_OKUNUR_REHBERI_V1 (2026-12-22, Reis onayli, "finansal
# okuryazarligi olmayan biri de anlasin" talimatiyla): her raporun EN
# SONUNA, mevcut 3 kisa ℹ️ notunun YANINA (onlari SILMEDEN) eklenen sade
# aciklama bolumu. YENI bir kural/esik ACIKLANMIYOR -- sadece zaten
# raporda kullanilan terimlerin (Karar Motoru/Guven%/Yildiz, COT Raporu
# Yonu, Pozisyon Trendi, Spread Delta, OI Delta, Konsensus, KILITLI,
# DUSUK_GUVEN/ZAYIF_SKOR, Radar/Tickmill yas damgasi) sade Turkce
# karsiligi. Metinler sabit (veriye gore degismez), fail-closed riski yok.
# ============================================================
def _build_nasil_okunur_lines() -> list:
    return [
        "📖 <b>Bu Rapor Nasıl Okunur?</b>",
        "",
        "• <b>Karar Motoru (ok + yıldız + Güven %):</b> Üç ayrı kaynağı"
        " (COT, Radar, Tickmill) birlikte değerlendiren asıl karar"
        " mekanizmasıdır. Yıldız arttıkça motor kendi kararından (AL/SAT/"
        "BEKLE) daha emin demektir. Bir ürün KİLİTLİ ise (aşağıya bakın),"
        " rapordaki Güven % ve yıldız sayısı -15 puan düşürülerek"
        " gösterilir — bu sadece RAPORUN görünümünü yumuşatır, motorun"
        " kendi canlı kararını DEĞİŞTİRMEZ.",
        "• <b>COT Raporu Yönü:</b> Sadece CFTC'nin haftalık ham verisine"
        " (Leveraged Funds net pozisyonu) dayanan, Karar Motoru'ndan"
        " BAĞIMSIZ ayrı bir yön okumasıdır. İkisi bazen aynı, bazen farklı"
        " yöne işaret edebilir — bu normaldir, iki farklı ölçümdür.",
        "• <b>Pozisyon Trendi:</b> Son 2-4 haftalık ardışık net pozisyon"
        " eğilimidir (artıyor/azalıyor/kararsız) — tek haftalık yön"
        " okumasından (COT Raporu Yönü) farklıdır, daha uzun vadeli bir"
        " resim verir.",
        "• <b>Spread Δ / OI Δ:</b> Spread'in düşmesi, tacirlerin kararsız"
        " (hem long hem short) pozisyonlarını çözüp net bir yöne"
        " kaydığını gösterir. OI'nin (açık pozisyon) artması, piyasaya"
        " net yeni para/katılım girdiğini gösterir.",
        "• <b>Konsensüs (Uyumlu / Karışık / Çelişkili):</b> CFTC'nin 3 ana"
        " yatırımcı sınıfının (Dealer, Asset Manager, Leveraged Funds)"
        " kaçının aynı yönde olduğunu gösterir — \"Uyumlu\" üçü de aynı"
        " yönde, \"Karışık\" ikisi, \"Çelişkili\" sadece biri demektir.",
        "• <b>⚠️ KİLİTLİ uyarısı:</b> \"Taze giriş\"/\"taze kısa baskısı\""
        " görünümü, ARKA PLANDA bir sinyalle (spread/net oranı yükseliyor"
        " ya da Money Manager spread'i çözülüyor) çeliştiği için metni"
        " BASKILANMIŞTIR — yani bu \"taze para\" iddiasına temkinli"
        " yaklaşın.",
        "• <b>[DUSUK_GUVEN] / [ZAYIF_SKOR]:</b> İkisi de \"motor BEKLE"
        " dedi\" anlamına gelir ama sebepleri farklıdır: [DUSUK_GUVEN]"
        " genel güven puanı düşük (%55'in altında) demektir; [ZAYIF_SKOR]"
        " ise güven yeterli AMA yönün kendisi zayıf/belirsiz demektir.",
        "• <b>Kaynak Yaşı (Radar/Tickmill, saat):</b> O kaynağın kullandığı"
        " verinin ne kadar süre önce toplandığını gösterir — ne kadar"
        " büyükse veri o kadar eskidir.",
        "",
        "⚠️ <b>Bu rapor tek başına AL/SAT emri değildir</b> — kendi risk"
        " yönetiminizin ve diğer analizlerinizin yerine geçmez.",
    ]


def _build_stale_data_banner_lines(current: dict) -> list:
    out = []
    report_dates = sorted({p["report_date"] for p in current.values() if p.get("report_date")})
    if report_dates:
        if len(report_dates) == 1:
            out.append(f"📅 CFTC Kesim Tarihi: <b>{report_dates[0]}</b>")
        else:
            out.append(
                f"📅 CFTC Kesim Tarihi: <b>{report_dates[0]} → {report_dates[-1]}</b>"
                " (ürünler arası kesim tarihi farkı var — bazı ürünler farklı kesime ait"
                " olabilir; bu KARMA kesim bilgisi ham diff/kayıt verisidir, canlı icra"
                " onayı gibi sunulmamalıdır)"
            )
    else:
        out.append("📅 CFTC Kesim Tarihi: Veri Yok")
    stale_urunler = sorted(
        code for code, p in current.items()
        if "STALE_COT" in (p.get("km_status_tags") or [])
    )
    if stale_urunler:
        out.append(
            f"⚠️ <b>STALE_DATA</b>: {', '.join(stale_urunler)} için COT verisi"
            " 48 saatten eski (COT_FRESH_HOURS eşiği) — yön/güven bu ürünlerde"
            " zayıflatılmış ağırlıklarla hesaplandı."
        )
    # FAZ_1_KARMA_KESIM_OZET_V1 (Reis onayi, 2026-12-31 -- Madde 2):
    # yukaridaki STALE_DATA satiri SADECE STALE_COT bayragi (48 saat
    # esigi) tasiyan urunleri yakaliyor -- ES/NQ/CL/GC gibi, raporun
    # GENELINDEKI en guncel kesimden (report_dates[-1]) GERIDE kalan
    # ama henuz 48 saat esigini gecmemis urunler bu satirda hic
    # gorunmuyordu (Reis'in gercek e-posta incelemesinde bulundu).
    # YENI bir esik UYDURULMADI -- zaten var olan report_date alaninin
    # raporun kendi max'iyla (report_dates[-1]) karsilastirmasi, tek
    # satirlik N/toplam ozeti olarak eklendi.
    if report_dates and len(report_dates) > 1:
        guncel_kesim = report_dates[-1]
        karma_urunler = sorted(
            code for code, p in current.items()
            if p.get("report_date") and p.get("report_date") != guncel_kesim
        )
        if karma_urunler:
            out.append(
                f"⚠️ <b>KARMA KESİM</b>: {len(karma_urunler)}/{len(current)} ürün"
                f" eski kesimde kaldı — {', '.join(karma_urunler)}"
            )
    return out


# ============================================================
# FAZ_C_13_ONE_CIKANLAR_V1 (Reis talebi, Faz C madde 13): "Oneri Cikanlar"
# ust ozeti -- Konsensus Uyumlu + |OI Delta| >= %10 olan urunler.
# YENI bir esik UYDURULMADI: "Uyumlu" zaten var olan "consensus" alani
# (cot_interpreter.py), %10 Reis'in KENDI verdigi esik (madde metninde
# acikca yazili), OI yuzdesi de ZATEN VAR OLAN _yuzde_degisim_str ile
# AYNI formul (change/abs(prev)*100) ile hesaplaniyor -- ikinci bir
# format UYDURULMUYOR.
# ============================================================
# ============================================================
# FAZ_2_FX_MACRO_CLUSTER_V1 (Reis onayi -- 2026-12-30): 6 majör FX
# paritesinin (6E/6J/6B/6A/6S/6C) DX/DXY anchor'una gore COT yonu
# uyumunu olcer. Grup uyeligi/esik Reis'in KENDI verdigi degerler
# (>=4/6 ayni yon -> ACTIVE, yoksa MIXED); "veri yok/okunamayan"
# parite "ayni yon" SAYILMAZ (Reis'in acik talimati) -- ne UP ne DOWN
# sayilir, sadece mevcut-veri sayacindan dusulur. DX/anchor yoklugu
# AYRI bir alanda (fx_anchor_status) izlenir, cluster hesabini
# ETKILEMEZ. YENI bir esik UYDURULMADI -- 4/6 esigi Reis'in kendi
# onayladigi deger, INSUFFICIENT_DATA SADECE grubun TAMAMEN veri
# gelmedigi (0/6 okunabilir) durumda tetiklenir -- Reis kismi veri icin
# ayri bir esik VERMEDI, bu yuzden YENI bir kismi-veri esigi
# UYDURULMADI; en muhafazakar/belirsizlik icermeyen sinir (sifir veri)
# kullanildi.
# ============================================================
FX_MACRO_CLUSTER_MEMBERS = ["6E", "6J", "6B", "6A", "6S", "6C"]
FX_MACRO_CLUSTER_ANCHOR = "DX"
FX_MACRO_CLUSTER_MIN_SAME_DIRECTION = 4  # Reis onayli: 6'da 4


def _fx_macro_cluster_info(current: dict) -> dict:
    up = down = available = 0
    for root in FX_MACRO_CLUSTER_MEMBERS:
        p = current.get(root)
        cot_yon = p.get("cot_yon") if p else None
        if cot_yon not in ("YUKSELIS", "DUSUS", "NOTR"):
            continue  # veri yok/okunamiyor -- "ayni yon" SAYILMAZ
        available += 1
        if cot_yon == "YUKSELIS":
            up += 1
        elif cot_yon == "DUSUS":
            down += 1
        # NOTR: available'a girer ama UP/DOWN'a girmez (ne ayni yon ne zit)

    if available == 0:
        fx_cluster_state = "INSUFFICIENT_DATA"
    else:
        majority = max(up, down)
        fx_cluster_state = (
            "ACTIVE" if majority >= FX_MACRO_CLUSTER_MIN_SAME_DIRECTION else "MIXED"
        )

    anchor_p = current.get(FX_MACRO_CLUSTER_ANCHOR)
    anchor_cot_yon = anchor_p.get("cot_yon") if anchor_p else None
    fx_anchor_status = "OK" if anchor_cot_yon in ("YUKSELIS", "DUSUS", "NOTR") else "NO_ANCHOR"

    return {
        "fx_cluster_state": fx_cluster_state,
        "fx_anchor_status": fx_anchor_status,
        "up_count": up,
        "down_count": down,
        "available_count": available,
        "anchor_cot_yon": anchor_cot_yon,
    }


def _build_fx_cluster_lines(current: dict) -> list:
    info = _fx_macro_cluster_info(current)
    state = info["fx_cluster_state"]
    missing = len(FX_MACRO_CLUSTER_MEMBERS) - info["available_count"]

    if state == "INSUFFICIENT_DATA":
        return [
            "🧭 <b>FX_MACRO_CLUSTER</b>: INSUFFICIENT_DATA"
            " (6E/6J/6B/6A/6S/6C için COT verisi yok)"
        ]

    detay = f"{info['up_count']}▲ {info['down_count']}▼"
    if missing:
        detay += f", {missing} veri yok"

    _anchor_yon_etiket = {"YUKSELIS": "▲", "DUSUS": "▼", "NOTR": "▬"}
    if info["fx_anchor_status"] == "OK":
        anchor_str = f"Anchor (DX): {_anchor_yon_etiket.get(info['anchor_cot_yon'], '—')}"
    else:
        anchor_str = "Anchor (DX): NO_ANCHOR (veri yok)"

    return [f"🧭 <b>FX_MACRO_CLUSTER</b>: {state} ({detay}) | {anchor_str}"]


# ============================================================
# PAKET4_MADDE_1_3_TATIL_REJIM_NOTU_V1 (Reis onayi -- 2026-12-31, Paket
# 4/Madde 1.3): "Tatil / yıl sonu likidite rejim notu ekle (açık bayrak,
# Aralık sonu-Ocak başı kesimler için)." YENİ bir takvim kuralı İCAT
# EDİLMEDİ -- cot_unwind/calendar_resolver.py'deki ZATEN var olan,
# standart OPM ABD federal tatil kurallarını kullanan
# us_federal_holidays()/_week_touches_holiday() fonksiyonları TEKRAR
# KULLANILIYOR (bu modül kendi klasöründen çalıştırılacak şekilde
# yazıldığı için sys.path'e cot_unwind/ eklenerek import ediliyor --
# repo dışına çıkılmıyor, yeni bir kopya/yeniden-yazım YOK).
# ============================================================
def _build_tatil_rejim_notu_lines(current: dict, now_utc=None) -> list:
    """Raporun EN GÜNCEL CFTC kesim tarihi VEYA raporun ÜRETİLDİĞİ hafta
    bir ABD federal tatil haftasına denk geliyorsa açık bir bayrak
    satırı döner. İkisi de denk gelmiyorsa [] (sessiz) döner. Import
    başarısız olursa (ortam sorunu) FAIL-CLOSED: [] döner, rapor
    gönderimi ASLA engellenmez."""
    if now_utc is None:
        now_utc = datetime.now(timezone.utc)
    try:
        import sys as _sys
        _cr_klasor = str(PROJECT_ROOT / "cot_unwind")
        if _cr_klasor not in _sys.path:
            _sys.path.insert(0, _cr_klasor)
        import calendar_resolver as _cr
    except Exception:
        return []

    _tetiklendi = False
    _cutoff_str = _report_overall_max_cutoff(current)
    if _cutoff_str:
        try:
            _cutoff_d = datetime.strptime(_cutoff_str, "%Y-%m-%d").date()
            if _cr._week_touches_holiday(_cutoff_d):
                _tetiklendi = True
        except (ValueError, TypeError):
            pass
    try:
        if _cr._week_touches_holiday(now_utc.date()):
            _tetiklendi = True
    except Exception:
        pass

    if not _tetiklendi:
        return []
    return [
        "🎄 <b>TATİL / YIL SONU LİKİDİTE REJİMİ</b>: bu rapor bir ABD "
        "federal tatil haftasına denk geliyor — hacim/OI/spread "
        "okumaları normalden sapmış olabilir (ABD tatil takvimi — "
        "roll/likidite ayrıca teyit edilmeli).",
        "",
    ]


def _append_fx_cluster_telemetry(current: dict, now_utc: datetime) -> None:
    """FAZ_2_FX_MACRO_CLUSTER_TELEMETRY_V1 (Reis onayi -- 2026-12-30):
    esigi OTOMATIK degistirmeden, her rapor calistirmasinda kumesin
    durumunu KALICI bir JSONL log'a ekler -- ileride Reis'in MANUEL
    kalibrasyon yapabilmesi icin ham veri biriktirir. Bu fonksiyon
    SADECE yazar/gozlemler, hicbir karari/esigi ETKILEMEZ. Hata
    durumunda (disk/izin sorunu vb.) sessizce yutulur -- telemetri
    kaybı raporun GONDERIMINI ENGELLEMEMELI (fail-closed'in "sistem
    asla kilitlenmesin" tarafi)."""
    try:
        info = _fx_macro_cluster_info(current)
        FX_CLUSTER_TELEMETRY_FILE.parent.mkdir(parents=True, exist_ok=True)
        kayit = {
            "ts_utc": now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "fx_cluster_state": info["fx_cluster_state"],
            "valid_fx_count": info["available_count"],
            "missing_fx_count": len(FX_MACRO_CLUSTER_MEMBERS) - info["available_count"],
            "up_count": info["up_count"],
            "down_count": info["down_count"],
            "anchor_status": info["fx_anchor_status"],
            "anchor_cot_yon": info["anchor_cot_yon"],
        }
        with open(FX_CLUSTER_TELEMETRY_FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps(kayit, ensure_ascii=False) + "\n")
    except Exception as e:
        print(f"[FX_CLUSTER_TELEMETRY] Yazilamadi (yoksayildi): {e}")


def _oi_delta_pct(p: dict):
    change = p.get("oi_change")
    prev = p.get("oi_prev")
    if change is None or prev is None or prev == 0:
        return None
    return (change / abs(prev)) * 100.0


# PAKET_2_CEKIRDEK_7_DURUM_V1 (Reis onayi, 2026-12-31 -- Paket 2/
# Secenek A, "sikisin, mail uzun olabilir, yeter ki faydali olsun"):
# Reis'in kendi belirledigi 7 "cekirdek bacak" (ES, NQ, CL, NG, GC,
# SI, DX) icin TEK SATIRLIK bir durum tablosu -- raporun EN USTUNDE,
# degisen urunler ozetinin hemen yaninda, hizli okunabilsin diye.
# YENI bir veri/skor UYDURULMADI -- zaten var olan alanlarin
# (cot_yon/trend/stars/locked_penalty_applied/km_status_tags/
# report_date) kisa bir OZETI, _format_product_lines()'in KENDI
# kullandigi _direction_arrow/_product_direction_info/_trend_display/
# _product_cutoff_tag yardimcilariyla. Liste Reis'in kendi
# 2026-12-31 talimatindaki 7 bacagin BIREBIR kopyasidir, yeni bir
# secim/esik UYDURULMADI. KAYIPSIZ BUDAMA (Secenek A): bu yeni
# bolum MEVCUT tam 26 urun kartlarinin YERINE GECMEZ, onlara EK
# olarak en uste eklenir -- hicbir detay kaybolmaz, sadece hizli-
# okuma katmani eklenir.
CEKIRDEK_7_BACAK = ["ES", "NQ", "CL", "NG", "GC", "SI", "DX"]


def _build_core_legs_status_lines(current: dict) -> list:
    # NOT: _canonical_products()'ta bu 7 bacagin HER BIRI icin kok
    # anahtar (current dict'in kendi key'i) ile 'code' alani BIREBIR
    # AYNIDIR (ES->ES, GC->GC, DX->DX, vb. -- proxy/mikro farklari
    # sadece MES/MNQ/MCL/MGC gibi AYRI, cekirdek-7'ye DAHIL OLMAYAN
    # kontratlarda var). Bu yuzden once dogrudan kok-anahtar araniyor
    # (persisted state'te 'code' alani HER ZAMAN bulunmayabilir --
    # bkz. data/last_weekly_cot_reported.json semasi), YENI bir
    # eslesme kurali UYDURULMADI, sadece zaten dogru olan bu esitlik
    # kullanildi. 'code' alani varsa (canli calisirken) ayrica onu
    # da yedek olarak kontrol ediyoruz.
    by_code = {p.get("code"): p for p in current.values() if p.get("code")}
    _overall_max_cutoff = _report_overall_max_cutoff(current)
    rows = []
    # PAKET4_MADDE_2_1_CEKIRDEK7_DIKKAT_SATIRI_V1 (Reis onayi --
    # 2026-12-31, Paket 4/Madde 2.1): "kilitli/STALE bacağı ayıran ayrı
    # bir 'Dikkat/Kilitli' satırı ekle" -- her bacak icin ZATEN hesaplanan
    # direction/tags bilgisi burada AYRICA toplanip tek bir ozet satirinda
    # gosteriliyor. YENI bir siniflandirma UYDURULMADI -- LOCKED =
    # _product_direction_info()'nun zaten dondugu "LOCKED" (GÜVEN
    # KİLİDİ); STALE/KARMA KESİM = zaten var olan STALE_COT etiketi VEYA
    # _product_cutoff_tag()'in zaten urettigi KARMA KESİM/eski-kesim
    # rozeti.
    _kilitli_bacaklar = []
    _stale_bacaklar = []
    for code in CEKIRDEK_7_BACAK:
        p = current.get(code) or by_code.get(code)
        if p is None:
            rows.append(f"  \u2022 <b>{code}</b>: Veri Yok")
            continue
        direction, _lock_reason, bias_context = _product_direction_info(p)
        if direction == "LOCKED":
            durum = f"\U0001F512 K\u0130L\u0130TL\u0130 ({bias_context})" if bias_context else "\U0001F512 K\u0130L\u0130TL\u0130"
            _kilitli_bacaklar.append(code)
        else:
            arrow = _direction_arrow(p.get("cot_yon", "NOTR"))
            trend_disp = _trend_display(p.get("trend")) or "Trend: Veri Yok"
            durum = f"{trend_disp} {arrow}"
        tags = set(p.get("km_status_tags") or [])
        bayrak = " \u26A0\uFE0F STALE_COT" if "STALE_COT" in tags else ""
        cutoff_tags = _product_cutoff_tag(p.get("report_date"), None, _overall_max_cutoff)
        kesim_str = f" [{', '.join(cutoff_tags)}]" if cutoff_tags else ""
        if "STALE_COT" in tags or cutoff_tags:
            _stale_bacaklar.append(code)
        yildiz = "\u2B50" * p.get("stars", 0) if p.get("stars") else "\u2606"
        rows.append(f"  \u2022 <b>{_buyuk(code)}</b>: {durum} {yildiz}{bayrak}{kesim_str}")

    dikkat_satiri = []
    if _kilitli_bacaklar or _stale_bacaklar:
        parcalar = []
        if _kilitli_bacaklar:
            parcalar.append(f"Kilitli (GÜVEN KİLİDİ)={', '.join(_kilitli_bacaklar)}")
        if _stale_bacaklar:
            parcalar.append(f"Eski Kesim (STALE/KARMA)={', '.join(_stale_bacaklar)}")
        dikkat_satiri.append(f"  ⚠️ <b>Dikkat</b>: {' | '.join(parcalar)}")

    return [
        "\U0001F3AF <b>\u00c7EK\u0130RDEK-7 DURUMU</b> (ES, NQ, CL, NG, GC, SI, DX \u2014 h\u0131zl\u0131 bak\u0131\u015f):",
        *rows,
        *dikkat_satiri,
        "",
    ]


def _build_one_cikanlar_lines(current: dict) -> list:
    # PAKET4_MADDE_1_4_STALE_KARANTINA_ONE_CIKANLAR_V1 (Reis onayi --
    # 2026-12-31, Paket 4/Madde 1.4, somut bulgu sonrasi onay: "A
    # onaylı"): eskiden SADECE locked_penalty_applied (GÜVEN KİLİDİ)
    # urunler hariç tutuluyordu -- KARMA KESİM (eski kesimde kalmış ama
    # henüz kilitlenmemiş) ürünler haric TUTULMUYORDU. Teorik olarak
    # eski veriye dayanan bir urun buyuk bir OI degisimiyle "Öne Çıkan"
    # gorunebiliyordu. YENI bir esik UYDURULMADI -- zaten var olan
    # _report_overall_max_cutoff()/report_date karsilastirmasi (ayni
    # mantik _product_cutoff_tag()'in KARMA KESİM kontrolunde) tekrar
    # kullanildi.
    _overall_max_cutoff = _report_overall_max_cutoff(current)
    adaylar = []
    kilitli_haric = 0
    stale_haric = 0
    for p in current.values():
        if p.get("consensus") != "UYUMLU":
            continue
        pct = _oi_delta_pct(p)
        if pct is None or abs(pct) < 10.0:
            continue
        if p.get("locked_penalty_applied"):
            kilitli_haric += 1
            continue
        if _overall_max_cutoff and p.get("report_date") != _overall_max_cutoff:
            stale_haric += 1
            continue
        adaylar.append((abs(pct), p["code"], pct))
    if not adaylar:
        if kilitli_haric or stale_haric:
            _sebepler = []
            if kilitli_haric:
                _sebepler.append(f"{kilitli_haric} ürün KİLİTLİ")
            if stale_haric:
                _sebepler.append(f"{stale_haric} ürün KARMA KESİM (eski veri)")
            return [
                f"🌟 <b>ÖNE ÇIKANLAR</b>: uygun aday yok ({', '.join(_sebepler)}"
                " olduğu için hariç tutuldu).",
                "",
            ]
        return []
    adaylar.sort(key=lambda x: x[0], reverse=True)
    out = ["🌟 <b>ÖNE ÇIKANLAR</b> (Konsensüs Uyumlu + |OI Δ| ≥ %10):"]
    for _, code, pct in adaylar:
        tri = "▲" if pct > 0 else "▼"
        out.append(f"  • {code}: {tri} %{pct:+.1f}")
    _notlar = []
    if kilitli_haric:
        _notlar.append(f"{kilitli_haric} ürün KİLİTLİ")
    if stale_haric:
        _notlar.append(f"{stale_haric} ürün KARMA KESİM (eski veri)")
    if _notlar:
        out.append(f"  ℹ️ ({', '.join(_notlar)} olduğu için hariç tutuldu)")
    out.append("")
    return out


# ============================================================
# PAKET4_MADDE_2_3_BRUT_LS_ARSIV_V1 (Reis onayi -- 2026-12-31, Paket 4/
# Madde 2.3): "Brüt Long/Short + CFTC metodoloji ayrımını kodda doğrula;
# e-postayı şişirmeden ayrı arşiv/dashboard katmanına taşınacak şekilde
# yapılandır." Reis'in acik talimati geregi bu veri e-posta/Telegram
# govdesine HIC GIRMEZ -- sadece data/ altina haftalik, ayri bir JSON
# dosyasi olarak yazilir. Zaten var olan snapshot_id (ayni CFTC kesimi
# icin kararlilik) dosya adinda kullanilir -- YENI bir kimlik/format
# UYDURULMADI.
# ============================================================
GROSS_LS_ARSIV_DIR = DATA_DIR / "gross_ls_arsiv"


def _write_gross_ls_archive(current: dict, snapshot_id: str) -> Path | None:
    """Her urun icin brut Long/Short (CTA proxy) + CFTC rapor tipini
    (TFF/DISAGG) data/gross_ls_arsiv/<snapshot_id>.json dosyasina yazar.
    FAIL-CLOSED: current bossa veya snapshot_id yoksa hicbir sey
    yazilmaz, hata firlatilmaz (rapor gonderimini ASLA engellemez)."""
    if not current or not snapshot_id:
        return None
    try:
        GROSS_LS_ARSIV_DIR.mkdir(parents=True, exist_ok=True)
        kayitlar = {}
        for root, p in current.items():
            kayitlar[root] = {
                "code": p.get("code"),
                "report_date": p.get("report_date"),
                "report_type": p.get("report_type"),
                "cta_long": p.get("cta_long"),
                "cta_short": p.get("cta_short"),
                "cta_net": p.get("net"),
            }
        payload = {
            "snapshot_id": snapshot_id,
            "yazilma_zamani_utc": datetime.now(timezone.utc).isoformat(),
            "not": (
                "Bu dosya e-posta/Telegram govdesine GIRMEZ (Reis onayi, "
                "Paket 4/Madde 2.3). 'report_type' CFTC'nin TFF/Disaggregated "
                "metodoloji ayrimidir; 'report_variant' (COMBINED/"
                "FUTURES_ONLY) bu veri katmaninda mevcut DEGILDIR (bkz. "
                "Paket 3 bulgusu -- merkez_cot_loader.py bu alani baska bir "
                "kayitta uretir, buraya tasinmaz)."
            ),
            "urunler": kayitlar,
        }
        dosya = GROSS_LS_ARSIV_DIR / f"{snapshot_id}.json"
        dosya.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return dosya
    except OSError as e:
        print(f"[UYARI] Brüt Long/Short arşivi yazılamadı (rapor gönderimi ETKİLENMEZ): {e}")
        return None


# ============================================================
# IDEMPOTENCY_SNAPSHOT_GATE_V1 (Reis onayi -- 2026-12-26, "iki rapor
# arasindaki fark" cift-rapor kok neden duzeltmesi):
# _load_current_products()/_compute_snapshot_id() ayri fonksiyonlara
# CIKARILDI (eskiden build_weekly_message() icinde inline'di) ki main()
# gonderimden ONCE AYNI hesaplamayi yapip "bu CFTC kesimi icin rapor
# zaten gonderildi mi" sorusuna cevap verebilsin -- build_weekly_
# message()'in KENDI davranisi/ciktisi (test_p2_4_kilit_yildiz_
# baskilama.py onu dogrudan cagiriyor) DEGISMEDI, sadece ayni hesap
# paylasilan bir fonksiyona tasindi.
# ============================================================
def _load_current_products() -> dict:
    prices = {}
    if WEEKLY_PRICES_FILE.exists():
        try:
            prices = json.loads(WEEKLY_PRICES_FILE.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            prices = {}

    by_root = _canonical_products()
    all_history = _load_all_history()

    current = {}
    for root, (code, name_tr, asset_class, micros) in by_root.items():
        entry = _build_product_entry(root, code, name_tr, asset_class, prices, all_history)
        if entry is not None:
            entry["micros"] = micros
            current[root] = entry
    return current


def _snapshot_alan_normalize(v):
    """snapshot_id hash'ine giren bir alani DETERMINISTIK bir metne
    cevirir -- float'larin ondalik gurultusunu (binary temsil farki)
    onlemek icin 4 hane yuvarlanir, None sabit bir sentinel'e ("—")
    cevrilir. Yeni bir deger/format UYDURULMUYOR, sadece ZATEN var olan
    alanlarin hash-stabil string temsili."""
    if v is None:
        return "—"
    if isinstance(v, float):
        return f"{round(v, 4)}"
    return str(v)


def _compute_snapshot_id(current: dict) -> str:
    """Bu raporun HANGI CFTC kesimini kapsadigini tek bir kimlige
    indirger -- Reis'in talep ettigi 'tek run_id/snapshot_id' kavraminin
    somut karsiligi.

    SERTLESTIRME (Reis onayi -- 2026-12-26, ikinci tur): SADECE
    report_date'e bakmak yetersizdi -- ayni kesim tarihinde urunun
    Karar Motoru/COT yonu/Konsensus/OI Δ/Spread Δ degerleri REVIZE
    edilirse (CFTC'nin kendisi veya pipeline'in yeniden hesaplamasiyla),
    eski mantik bu YENI raporu da "zaten gonderildi" sanip YUTARDI.
    Simdi her urunun ZATEN var olan su alanlarindan deterministik bir
    hash uretiliyor -- YENI bir veri alani UYDURULMADI, hepsi
    _build_product_entry()'nin zaten hesapladigi degerler:
      report_date, final_score (Karar Motoru yonu), km_signal (AL/SAT/
      BEKLE), stars (Karar Motoru yildizi), cot_yon (COT Raporu yonu),
      consensus (Konsensus), oi_change (OI Δ), spread_change VE
      traders_spread_change (Spread Δ, hangi metrik kullanildiysa).
    Ayni kesim + ayni bu alanlar = ayni rapor -- herhangi biri
    degisirse (revizyon) YENI bir snapshot_id uretilir, gonderim
    ATLANMAZ."""
    import hashlib
    parcalar = []
    for root in sorted(current):
        p = current[root]
        alanlar = "|".join(
            _snapshot_alan_normalize(v)
            for v in (
                p.get("report_date"),
                p.get("final_score"),
                p.get("km_signal"),
                p.get("stars"),
                p.get("cot_yon"),
                p.get("consensus"),
                p.get("oi_change"),
                p.get("spread_change"),
                p.get("traders_spread_change"),
            )
        )
        parcalar.append(f"{root}:{alanlar}")
    return hashlib.sha256("|".join(parcalar).encode("utf-8")).hexdigest()[:16]


_GUN_ADLARI_TR = {
    0: "PAZARTESİ", 1: "SALI", 2: "ÇARŞAMBA", 3: "PERŞEMBE",
    4: "CUMA", 5: "CUMARTESİ", 6: "PAZAR",
}
_AY_ADLARI_TR = {
    1: "Ocak", 2: "Şubat", 3: "Mart", 4: "Nisan", 5: "Mayıs", 6: "Haziran",
    7: "Temmuz", 8: "Ağustos", 9: "Eylül", 10: "Ekim", 11: "Kasım", 12: "Aralık",
}


def _rapor_gun_basligi(current: dict, now_utc=None):
    """BASLIK_GUN_TARIH_V1 (Reis'in 2026-12-26 ikinci-tur talebi: 'laf
    kalabalığı yapmadan konuya gir, günü ve tarihiyle yaz' -- örnek:
    'ÇARŞAMBA COT RAPORU — 23 Aralık 2026'). YENİ bir takvim kuralı
    İCAT EDİLMEDİ: .github/workflows/weekly_cot_report.yml'in kendi
    (2026-12-25, basın açıklaması 9336-26 ile Reis onaylı) belgelediği
    döngü zaten SABİT -- Pazartesi kesim -> Çarşamba yayın, Çarşamba
    kesim -> Cuma yayın (+2 gün). Bu fonksiyon sadece o ZATEN BELGELİ
    kuralı, ürünlerin en SIK görülen (mod) report_date'ine uygulayıp
    yayın gününün adını/tarihini üretir -- karma kesim varsa dahi
    başlık en baskın kesimi yansıtır, karışıklık zaten ayrı banner'da
    (bkz. _build_stale_data_banner_lines) açıkça belirtiliyor."""
    # FAZ_1_BUGFIX_V1 (Reis'in 2026-12-30 gercek e-posta incelemesi,
    # madde 1): artik (baslik, basligin_geride_mi, en_guncel_kesim) uclusu
    # donuyor -- YENI bir takvim kurali degil, sadece ZATEN hesaplanan
    # "baskin_kesim" (mod) ile "en_guncel_kesim" (max) birbirinden FARKLI
    # ise cagiran tarafin (bkz. _build_top_lines) acik bir STALE_HEADER
    # uyarisi basabilmesi icin bu bilgiyi disariya tasidik.
    FALLBACK = ("CTA ERHAN — İKİ RAPOR ARASINDAKİ FARK", False, None)
    report_dates = [p["report_date"] for p in current.values() if p.get("report_date")]
    if not report_dates:
        return FALLBACK
    baskin_kesim = Counter(report_dates).most_common(1)[0][0]
    en_guncel_kesim = max(report_dates)
    basligin_geride_mi = baskin_kesim != en_guncel_kesim
    try:
        kesim_dt = datetime.strptime(baskin_kesim, "%Y-%m-%d")
    except (ValueError, TypeError):
        return FALLBACK
    yayin_dt = kesim_dt + timedelta(days=2)
    gun_adi = _GUN_ADLARI_TR.get(yayin_dt.weekday())
    ay_adi = _AY_ADLARI_TR.get(yayin_dt.month)
    if not gun_adi or not ay_adi:
        return FALLBACK
    baslik = f"{gun_adi} COT RAPORU — {yayin_dt.day} {ay_adi} {yayin_dt.year}"

    # FAZ_1_BUGFIX_V2 (Reis'in 2026-12-30 ikinci tur geri bildirimi):
    # mod == max olsa BILE (yani baslik ic tutarli olsa bile), bu
    # kesimin temsil ettigi YAYIN tarihi "simdi"den COT_FRESH_HOURS'tan
    # (48 saat, core/signal_engine.py'nin KENDI onayli esigi) fazla
    # geride ise YINE STALE_HEADER basilsin -- Reis'in gercek
    # senaryosunda (force_resend ile 9 gun onceki kesim tekrar
    # gonderiliyordu) mod==max oldugu icin eski kontrol SESSIZ
    # kaliyordu. YENI bir esik UYDURULMADI, zaten projenin her yerinde
    # kullanilan 48 saatlik esik tekrar kullanildi.
    if now_utc is not None:
        yayin_dt_utc = yayin_dt.replace(tzinfo=timezone.utc)
        gecen_saat = (now_utc - yayin_dt_utc).total_seconds() / 3600.0
        if _is_data_stale(gecen_saat, _COT_FRESH_HOURS):
            basligin_geride_mi = True

    return baslik, basligin_geride_mi, en_guncel_kesim


def _build_top_lines(current: dict, prev_state: dict, now_label: str, now_tr: str, now_utc=None) -> list:
    """GÖRSEL_KIMLIK_V1 (Reis onayi -- 2026-12-26, ikinci tur): üst kısım
    (İKİ RAPOR ARASINDAKİ FARK kutusu + başlık/tarih + kesim banner'ı +
    ÖNE ÇIKANLAR) -- hem Telegram/düz metin (build_weekly_message) hem
    e-posta (main()) TEK BİR kaynaktan, AYNI içerikle üretsin diye ayrı
    bir fonksiyona çıkarıldı. İki kanal arasında görsel kimlik/metin
    farkı OLMASIN (Reis'in Madde 3/5 talebi). now_utc EKLENDI (Faz 1,
    snapshot_gap_minutes hesabi icin) -- verilmezse _build_changes_box
    kendi icinde datetime.now(timezone.utc) kullanir, davranis degismez."""
    if now_utc is None:
        now_utc = datetime.now(timezone.utc)
    lines = _build_changes_box(prev_state, current, now_label, now_utc)
    _rapor_basligi, _basligin_geride_mi, _en_guncel_kesim = _rapor_gun_basligi(current, now_utc)
    lines.extend([
        f"📋 <b>{_baslik(_rapor_basligi)}</b>",
        f"🕐 <b>{_buyuk(now_tr)}</b> (iki rapor arası kontrol zamanı)",
    ])
    if _basligin_geride_mi:
        # FAZ_1_BUGFIX_V1 (madde 1): baslik ürünlerin EN SIK görülen (mod)
        # kesimine göre hesaplanıyor (bkz. _rapor_gun_basligi) -- bu,
        # raporun GENELİNDEKİ en güncel kesimden GERİDE kalabilir (örn.
        # force_resend ile eski bir çalıştırma tekrar gönderildiğinde).
        # Sessizce yanlış izlenim vermek yerine (fail-closed) açıkça
        # belirtiliyor -- YENİ bir esik UYDURULMADI, sadece mod/max
        # karşılaştırması.
        lines.append(
            f"⚠️ <b>STALE_HEADER</b>: Bu başlık ürünlerin en sık görülen"
            f" kesimine göre hesaplandı; raporun en güncel kesimi"
            f" <b>{_en_guncel_kesim}</b> — başlık geride kalmış olabilir."
        )
    lines.append("")
    lines.extend(_build_stale_data_banner_lines(current))
    lines.extend(_build_fx_cluster_lines(current))
    lines.append("")
    lines.extend(_build_tatil_rejim_notu_lines(current, now_utc))
    # PAKET_2_CEKIRDEK_7_DURUM_V1 (Reis onayi, 2026-12-31): hizli-okuma
    # katmani, degisen urunler ozetinin ve kesim/FX banner'larinin
    # HEMEN ALTINDA -- Ozne Cikanlar'dan ONCE, boylece en kritik 7
    # bacagin durumu ilk bakista gorulur.
    lines.extend(_build_core_legs_status_lines(current))
    lines.append("")
    lines.extend(_build_one_cikanlar_lines(current))
    return lines


def _build_footer_lines(current: dict) -> list:
    """Alt kısım (Toplam sayısı + ℹ️ açıklama notları + Nasıl Okunur
    rehberi) -- AYNI gerekçeyle (bkz. _build_top_lines) ayrı fonksiyona
    çıkarıldı, içerik/metin DEĞİŞMEDİ."""
    lines = [f"📈 Toplam: <b>{len(current)}</b> ürün", ""]
    lines.append(
        "ℹ️ Yıldız/güven, Karar Motoru'nun (COT+Radar+Tickmill) güven %"
        " skoruna dayanır. Yön ve trend saf COT (Leveraged Funds) verisine"
        " dayanır — ikisi farklı kaynaklar, karıştırılmamalıdır."
    )
    lines.append(
        "ℹ️ OI (açık pozisyon) artması, piyasaya net yeni para/kontrat"
        " girdiğini — katılımın büyüdüğünü gösterir."
    )
    lines.append(
        "ℹ️ Spread azalması, tacirlerin dengeli (long+short) hedge"
        " pozisyonlarını çözüp net bir yöne kaydığını — yani kararsız"
        " paranın yönlü hale geldiğini gösterir."
    )
    # PAKET4_MADDE_3_2_ORTAK_DIPNOT_V1 (Reis onayi -- 2026-12-31, Paket
    # 4/Madde 3.2): [DUSUK_GUVEN]/[ZAYIF_SKOR]/KİLİTLİ aciklamalari ARTIK
    # her urun kartinda TEKRARLANMIYOR (bkz. _format_product_lines) --
    # BURADA, raporda o hafta GERCEKTEN gorulen etiketler icin TEK SEFER
    # gosteriliyor. Hic bir urun o etiketi tasimiyorsa o dipnot satiri
    # HIC gosterilmez (gereksiz dipnot UYDURULMAZ). Esik/anlam
    # DEGISMEDI, sadece TEKRAR konsolide edildi.
    _hepsi_tags = set()
    _herhangi_kilitli = False
    for _p in current.values():
        _hepsi_tags.update(_p.get("km_status_tags") or [])
        if _p.get("locked_penalty_applied"):
            _herhangi_kilitli = True
    if _hepsi_tags or _herhangi_kilitli:
        lines.append("")
        lines.append("ℹ️ <b>Etiket Sözlüğü</b> (bu raporda görülenler):")
        if "DUSUK_GUVEN" in _hepsi_tags:
            lines.append(
                "  • [DUSUK_GUVEN]: Genel güven puanı eşiğin (%55) altında."
            )
        if "ZAYIF_SKOR" in _hepsi_tags:
            # BUGFIX_V1 (2026-12-31, canli calistirmada bulundu): ham "<"
            # karakteri Telegram'in SIKI HTML parse_mode'unda "Unsupported
            # start tag" HTTP 400'une yol aciyordu (parca 8/9 basarisiz
            # oluyordu) -- metin/esik DEGISTIRILMEDI, sadece "<" karakteri
            # HTML entity'si olan "&lt;" ile kaciriliyor (hem e-posta hem
            # Telegram zaten HTML olarak render ediyor, ikisinde de dogru
            # gorunur).
            lines.append(
                "  • [ZAYIF_SKOR]: Güven eşiği geçildi ama yön gücü"
                " (final_score, ham skor) zayıf: |final_score| &lt; 0.25"
                " (bu, %0-100 güven ölçeğiyle AYNI ölçek DEĞİLDİR —"
                " birebir yüzde karşılığı yoktur)."
            )
        if _herhangi_kilitli:
            lines.append(
                "  • GÜVEN KİLİDİ: belirli bir senaryoda (Taze Giriş/Taze"
                " Kısa Baskısı metin kilidi tetiklendiğinde) rapor güveni"
                " -15p düşürülür (0'ın altına inmez); canlı karar/eşik"
                " DEĞİŞMEZ."
            )
        if "STALE_COT" in _hepsi_tags:
            lines.append(
                "  • STALE_COT: COT verisi 7 günden (168 saat) eski —"
                " sinyal otomatik BEKLE'ye zorlanır."
            )
    lines.append("")
    lines.extend(_build_nasil_okunur_lines())
    return lines


def build_weekly_message(current: dict = None) -> str:
    # KANAL_BAZLI_DEDUP_V1 (Reis onayi -- 2026-12-26, ikinci tur): `current`
    # artik OPSIYONEL bir parametre -- main() kendi hesapladigi urun
    # kumesini (idempotency kapisi icin zaten hesaplamak ZORUNDA) buraya
    # verip AYNI COT/Karar Motoru hesabini IKI KEZ yapmaktan kacinir.
    # Hicbir sey verilmezse (ESKI davranisla TAM UYUMLU -- mevcut testler
    # build_weekly_message() argumansiz cagiriyor) kendi hesaplar.
    #
    # Bu fonksiyon ARTIK state'i KENDISI KAYDETMIYOR -- devir main()'e
    # tasindi (KANAL_BAZLI_DEDUP_V1), cunku state'in nihai hali (hangi
    # kanalin basarili oldugu) ancak send_email()/send_telegram()
    # cagrildiktan SONRA belli olur. build_weekly_message()'in KENDI
    # ciktisi/davranisi (testlerin dogruladigi) DEGISMEDI.
    now_utc = datetime.now(timezone.utc)
    now_label = now_utc.strftime("%Y-%m-%dT%H:%M")
    now_tr = now_utc.strftime("%d %b %Y, %H:%M UTC")

    if current is None:
        current = _load_current_products()

    if not current:
        return f"📋 <b>{_baslik('CTA ERHAN — İKİ RAPOR ARASINDAKİ FARK')}</b>\n\nHiçbir ürün için COT verisi bulunamadı."

    prev_state = _load_last_weekly_state()
    prev_products = prev_state.get("products", {}) if prev_state else {}

    lines = _build_top_lines(current, prev_state, now_label, now_tr, now_utc)
    _overall_max_cutoff_bwm = _report_overall_max_cutoff(current)

    for asset_class in ASSET_CLASS_ORDER:
        items = [p for p in current.values() if p["asset_class"] == asset_class]
        if not items:
            continue
        items.sort(key=lambda p: p["stars"], reverse=True)
        # 4. tur talimatı: kategori başlığı biraz daha büyük -- <b> İÇİNE
        # DEĞİL, DIŞINA sarılıyor (bkz. _baslik ile aynı iç-içe-boyut
        # çakışması notu), böylece _mavi'nin kendi font-size'ı kazanır.
        lines.append(f"═══ <b>{_mavi(f'{asset_class.upper()} ({len(items)})')}</b> ═══")
        for idx, p in enumerate(items):
            lines.extend(_format_product_lines(
                p, prev_products.get(p["root"]),
                report_overall_max_cutoff=_overall_max_cutoff_bwm,
                now_utc=now_utc,
            ))
            if idx < len(items) - 1:
                # Her ürünü ayır -- yarım genişlik MAVİ çizgi (Reis'in
                # 4. tur talimatı: "altına mavi bir çizgi çek yarıya
                # kadar, bunu bütün ürünlerde yap").
                lines.append(_mavi("─" * 24))
            else:
                # Kategorinin SON ürününden sonra -- tam genişlik, KALIN
                # KIRMIZI çizgi (kategoriyi ayırmak için, mavi çizgiden
                # farklı/daha belirgin).
                lines.append(_kirmizi("━" * 48))
            lines.append("")

    lines.extend(_build_footer_lines(current))

    return "\n".join(lines)


def _sentinel_html_cevir(metin: str) -> str:
    """Sentinel karakterlerini (vurgu/renk/büyüklük) e-posta için inline-
    CSS span'lerine çevirir. main()'in ESKİDEN TÜM mesaj üzerinde tek
    seferde yaptığı dönüşüm AYNEN buraya taşındı -- YENİ bir renk/boyut
    İCAT EDİLMEDİ, sadece tek bir snippet (örn. tek bir ürün kartının sol
    detay metni ya da sağ panonun tek bir hücresi) üzerinde de
    çağrılabilsin diye fonksiyona çıkarıldı (SOL_DETAY_SAG_PANO_V1,
    Reis onayi -- 2026-12-26 ikinci tur)."""
    metin = re.sub(
        r"<b>(.*?)</b>",
        r'<span style="font-size:16px;font-weight:900">\1</span>',
        metin,
    )
    return (
        metin.replace(_VURGU2_BASLA, '<span style="font-size:14px;font-weight:700">')
        .replace(_VURGU2_BITIR, "</span>")
        .replace(_YESIL_BASLA, '<span style="color:#2e7d32;font-weight:700">')
        .replace(_YESIL_BITIR, "</span>")
        .replace(_KIRMIZI_BASLA, '<span style="color:#c62828;font-weight:700">')
        .replace(_KIRMIZI_BITIR, "</span>")
        .replace(_BUYUK_BASLA, '<span style="font-size:17px;font-weight:900">')
        .replace(_BUYUK_BITIR, "</span>")
        .replace(_UCGEN_BUYUK_BASLA, '<span style="font-size:26px">')
        .replace(_UCGEN_BUYUK_BITIR, "</span>")
        .replace(_MAVI_BASLA, '<span style="color:#1565c0;font-weight:900;font-size:19px">')
        .replace(_MAVI_BITIR, "</span>")
        .replace(_KUTU_BASLA, '<span style="border:2px solid #1565c0;border-radius:4px;padding:1px 7px;display:inline-block;">')
        .replace(_KUTU_BITIR, "</span>")
        .replace(_BASLIK_BASLA, '<span style="font-size:21px;font-weight:900;color:#c62828">')
        .replace(_BASLIK_BITIR, "</span>")
    )


# ============================================================
# SOL_DETAY_SAG_PANO_V1 (Reis onayi -- 2026-12-26, ikinci tur): tek bir
# ürünün Gmail/mobil-uyumlu (table + inline CSS) "Sol Detay / Sağ Pano"
# kartı. SADECE E-POSTA içindir (Telegram tablo DESTEKLEMEDİĞİ için
# platform sınırı -- orada _format_product_lines()'ın kendi ÖNCEKİ/YENİ
# metin bloğu kullanılıyor). Sol sütun = _format_product_lines()'ın
# AYNI içeriği (karşılaştırma bloğu VE Konsensüs HARİÇ, Madde 4: ikisi
# sağ panoya taşındı) -- YENİ bir veri/hesap İCAT EDİLMEDİ, sadece
# GÖRÜNÜM ikiye bölündü. Sağ sütun = ÖNCEKİ|YENİ başlıklı, 3 sabit
# satır (Karar Motoru/COT Raporu/Konsensüs) -- kırpmasız, eksikte "—".
# ============================================================

def _urun_karti_html(p: dict, prev: dict, report_overall_max_cutoff=None, now_utc=None) -> str:
    sol_satirlar = _format_product_lines(
        p, prev, karsilastirma_bloku=False, konsensus_dahil=False,
        report_overall_max_cutoff=report_overall_max_cutoff,
        now_utc=now_utc,
    )
    sol_html = "<br>".join(_sentinel_html_cevir(s) for s in sol_satirlar)

    satirlar_tanimlari = (
        ("Karar Motoru", _karar_motoru_satirlari),
        ("COT Raporu", _cot_raporu_satirlari),
        ("Konsensüs", _konsensus_satirlari),
    )

    # PAKET4_MADDE_3_1_ONCEKI_YENI_BUDAMA_V1 (Reis onayi -- 2026-12-31,
    # Paket 4/Madde 3.1, "Seçenek 2"): "değişmemiş ve STALE kartlarda
    # ÖNCEKİ/YENİ tekrarını kısalt, değişen kartlarda tam kalsın."
    # "Değişti mi" sorusu AYNI SSOT uyelik testiyle (_urun_degisti_mi,
    # Paket 1'in 7 alani) cevaplaniyor -- YENI bir tanim UYDURULMADI.
    # "STALE" = ZATEN var olan STALE_COT etiketi VEYA raporun en guncel
    # kesiminden geride olma (KARMA KESİM). Kisaltma SADECE GORUNUMU
    # degistirir -- YENİ degerler (tek kaynak) HICBIR BILGI KAYBI
    # OLMADAN gosterilmeye devam eder, SADECE tekrar eden/anlamsiz
    # ÖNCEKİ sütunu (degismedigi icin YENİ ile ozdes, ya da STALE
    # oldugu icin karsilastirmasi guvenilir degil) kaldirilir.
    _degisti = _urun_degisti_mi(prev, p)
    _stale_tags = set(p.get("km_status_tags") or [])
    _stale = bool("STALE_COT" in _stale_tags) or bool(
        report_overall_max_cutoff and p.get("report_date") != report_overall_max_cutoff
    )
    _kisalt = prev is not None and (not _degisti or _stale)

    if _kisalt:
        if not _degisti and _stale:
            _kisalt_sebep = "Değişmedi + STALE/KARMA KESİM"
        elif _stale:
            _kisalt_sebep = "STALE/KARMA KESİM"
        else:
            _kisalt_sebep = "Değişmedi"
        pano_satirlari_tr = "".join(
            f"""
        <tr>
          <td style="padding:4px 6px;font-weight:700;font-size:12px;color:#555;border-bottom:1px solid #eee;white-space:nowrap;">{etiket}</td>
          <td style="padding:4px 6px;font-size:12px;border-bottom:1px solid #eee;border-left:1px solid #eee;">{"<br>".join(_sentinel_html_cevir(s) for s in fonk(p))}</td>
        </tr>
        """
            for etiket, fonk in satirlar_tanimlari
        )
        pano_tablosu = f"""
          <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="width:100%;border-collapse:collapse;font-family:'Courier New',Courier,monospace;">
            <tr>
              <td colspan="2" style="padding:3px 6px;font-size:11px;font-style:italic;color:#777;background:#f8f8f8;border-bottom:1px solid #eee;">ℹ️ {_kisalt_sebep} — ÖNCEKİ/YENİ karşılaştırması kısaltıldı, sadece güncel durum gösteriliyor</td>
            </tr>
            {pano_satirlari_tr}
          </table>
        """
    else:
        pano_satirlari_html = []
        for etiket, fonk in satirlar_tanimlari:
            onceki_html = "<br>".join(_sentinel_html_cevir(s) for s in fonk(prev))
            yeni_html = "<br>".join(_sentinel_html_cevir(s) for s in fonk(p))
            pano_satirlari_html.append((etiket, onceki_html, yeni_html))

        pano_satirlari_tr = "".join(
            f"""
        <tr>
          <td style="padding:4px 6px;font-weight:700;font-size:12px;color:#555;border-bottom:1px solid #eee;white-space:nowrap;">{etiket}</td>
          <td style="padding:4px 6px;font-size:12px;border-bottom:1px solid #eee;border-left:1px solid #eee;">{onceki_html}</td>
          <td style="padding:4px 6px;font-size:12px;border-bottom:1px solid #eee;border-left:1px solid #eee;">{yeni_html}</td>
        </tr>
        """
            for etiket, onceki_html, yeni_html in pano_satirlari_html
        )
        pano_tablosu = f"""
          <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="width:100%;border-collapse:collapse;font-family:'Courier New',Courier,monospace;">
            <tr>
              <td style="padding:4px 6px;font-weight:900;font-size:12px;background:#f0f0f0;border-bottom:2px solid #1565c0;">&nbsp;</td>
              <td style="padding:4px 6px;font-weight:900;font-size:12px;background:#f0f0f0;border-bottom:2px solid #1565c0;border-left:1px solid #eee;">ÖNCEKİ</td>
              <td style="padding:4px 6px;font-weight:900;font-size:12px;background:#f0f0f0;border-bottom:2px solid #1565c0;border-left:1px solid #eee;">YENİ</td>
            </tr>
            {pano_satirlari_tr}
          </table>
        """

    return f"""
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="width:100%;border-collapse:collapse;margin:6px 0 14px 0;">
      <tr>
        <td valign="top" width="52%" style="padding:8px 10px;border:1px solid #e0e0e0;border-radius:4px 0 0 4px;font-family:'Courier New',Courier,monospace;font-size:13px;vertical-align:top;">
          {sol_html}
        </td>
        <td valign="top" width="48%" style="padding:0;border:1px solid #e0e0e0;border-left:none;border-radius:0 4px 4px 0;vertical-align:top;">
          {pano_tablosu}
        </td>
      </tr>
    </table>
    """


def main() -> int:
    print("=" * 60)
    print("CTA ERHAN — İki Rapor Arasındaki Fark (COT)")
    print(f"Zaman: {datetime.now(timezone.utc).isoformat()}")
    print("=" * 60)

    # ============================================================
    # IDEMPOTENCY_SNAPSHOT_GATE_V1 (Reis onayi -- 2026-12-26 cift-rapor
    # kok neden duzeltmesi). KOK NEDEN (bu oturumda kanitlandi, varsayim
    # DEGIL): weekly_cot_report.yml'nin DORT cron'u (Carsamba/Persembe/
    # Cuma/Cumartesi) GitHub Actions'in bilinen "best effort" zamanlama
    # gecikmesine tabi (fetch.yml'de AYNI sinif sorun -- bkz. core/
    # notification_schedule.py'deki itiraf notu) -- bir calistirma
    # gecikip bir SONRAKI'nin tetiklenme penceresine tasarsa, HER IKISI
    # de "Send weekly COT report" adimini kosulsuz calistirir, cunku
    # eskiden main() hicbir "zaten gonderildi mi" kontrolu YAPMIYORDU --
    # build_weekly_message() + send_email()/send_telegram() HER
    # CAGIRILDIGINDA kosulsuz gonderim yapiyordu. Bu, Reis'in 2026-12-26
    # tarihinde ayni gun 02:30 UTC ve 15:31 UTC'de iki ayri CTA ERHAN COT
    # raporu almasinin dogrulanmis kok nedenidir.
    #
    # DUZELTME: gonderimden ONCE, su an hesaplanacak raporun hangi CFTC
    # kesimini (snapshot_id = report_date'lerin ozeti) kapsadigi, EN SON
    # BASARIYLA GONDERILMIS raporunkiyle karsilastirilir. Ayniysa (ayni
    # CFTC yayini icin ikinci bir tetikleme) gonderim TAMAMEN ATLANIR --
    # yeni bir zaman penceresi/esik UYDURULMADI, sadece ZATEN var olan
    # report_date alanlarindan turetilen icerik-kimligi kullanildi.
    #
    # CTA_ERHAN_COT_FORCE_RESEND=1 ortam degiskeni bu kapiyi BILEREK
    # atlatir -- Reis'in GitHub Actions'tan elle (workflow_dispatch)
    # tekrar test etmek istedigi durumlar icin (fetch.yml'deki
    # TRIGGER_SOURCE="" manuel-kosulsuz desenine benzer bir kacis kapisi).
    # ============================================================
    # ============================================================
    # KANAL_BAZLI_DEDUP_V1 (Reis onayi -- 2026-12-26, ikinci tur):
    # eski kapi TEK bir "snapshot_id" alanina bakip HER IKI kanali
    # (email+Telegram) BIRLIKTE kilitliyordu -- bir kanal (orn.
    # Telegram API'nin gecici hatasi) basarisiz olursa, state HIC
    # kaydedilmiyordu, bu da BASARILI OLAN kanala bir SONRAKI
    # calistirmada MUKERRER gonderim yaptirirdi. Simdi email_sent_
    # snapshot_id / telegram_sent_snapshot_id AYRI tutuluyor -- her
    # kanal SADECE KENDI basarili gonderimini kaydeder, digeri
    # ETKILENMEZ. Eski tek-alanli state dosyalari (snapshot_id, kanal
    # ayrimi olmadan) GERIYE DONUK UYUMLU okunur: o tek deger HER IKI
    # kanal icin de "zaten gonderildi" sayilir (konservatif varsayim --
    # eski davranista zaten ikisi birlikte gonderiliyordu).
    # ============================================================
    import os as _os
    _onceki_durum = _load_last_weekly_state()
    _eski_tek_snapshot_id = _onceki_durum.get("snapshot_id")
    # KANAL_BAZLI_DEDUP_FIX_V2 (Claude tespiti -- 2026-12-26, canli vaka):
    # eski kalip "X.get('telegram_sent_snapshot_id') or _eski_tek_snapshot_id"
    # idi -- bu, kanalin ACIKCA basarisiz/hic denenmemis oldugunu belirten
    # GERCEK bir None degerini, alanin HIC VAR OLMADIGI (gercekten eski
    # format) durumuyla AYNI muamele edip yanlislikla eski (HER ZAMAN
    # guncel snapshot_id'ye esit olan) tekil "snapshot_id" alanina
    # dusuyordu -- bu da Telegram BASARISIZ olsa bile bir SONRAKI
    # calistirmada "zaten gonderildi" sayilip SONSUZA DEK atlanmasina yol
    # aciyordu (canli vaka: Reis'in ikinci manuel tetiklemesi Telegram'i
    # hic denemeden "HER IKI kanalda da ZATEN gonderilmis" dedi). Artik
    # SADECE alan state'te HIC YOKSA (gercekten eski/kanal-ayrimsiz
    # format) tekil alana dusuluyor; alan VARSA (None dahil) DOGRUDAN o
    # deger kullanilir -- ayni fail-closed ilkesi (None'u baska bir seyle
    # KARISTIRMA) burada da uygulandi.
    if "email_sent_snapshot_id" in _onceki_durum:
        _onceki_email_id = _onceki_durum.get("email_sent_snapshot_id")
    else:
        _onceki_email_id = _eski_tek_snapshot_id
    if "telegram_sent_snapshot_id" in _onceki_durum:
        _onceki_telegram_id = _onceki_durum.get("telegram_sent_snapshot_id")
    else:
        _onceki_telegram_id = _eski_tek_snapshot_id

    _guncel_urunler = _load_current_products()
    _guncel_snapshot_id = _compute_snapshot_id(_guncel_urunler) if _guncel_urunler else None
    _zorla_gonder = _os.environ.get("CTA_ERHAN_COT_FORCE_RESEND", "").strip() == "1"

    _email_zaten_gonderildi = bool(
        not _zorla_gonder and _guncel_snapshot_id is not None
        and _guncel_snapshot_id == _onceki_email_id
    )
    _telegram_zaten_gonderildi = bool(
        not _zorla_gonder and _guncel_snapshot_id is not None
        and _guncel_snapshot_id == _onceki_telegram_id
    )

    if _email_zaten_gonderildi and _telegram_zaten_gonderildi:
        print(
            f"[IDEMPOTENCY] Bu CFTC kesimi icin rapor HER IKI kanalda da "
            f"ZATEN gonderilmis (snapshot_id={_guncel_snapshot_id}, "
            f"son gonderim={_onceki_durum.get('generated_at')}) -- cifte "
            f"bildirimi onlemek icin gonderim TAMAMEN ATLANDI."
        )
        print("=" * 60)
        print("İKİ RAPOR ARASINDAKİ FARK (COT) ATLANDI (idempotency)")
        print("=" * 60)
        return 0

    if _email_zaten_gonderildi:
        print(f"[IDEMPOTENCY] E-posta bu kesim icin zaten gonderilmis -- SADECE e-posta atlanacak, Telegram denenecek.")
    if _telegram_zaten_gonderildi:
        print(f"[IDEMPOTENCY] Telegram bu kesim icin zaten gonderilmis -- SADECE Telegram atlanacak, e-posta denenecek.")

    # PAKET4_MADDE_2_3_BRUT_LS_ARSIV_V1: e-posta/Telegram govdesine hic
    # girmeyen, ayri data/gross_ls_arsiv/ JSON arsivi -- fail-closed,
    # rapor gonderimini ASLA engellemez.
    _arsiv_dosyasi = _write_gross_ls_archive(_guncel_urunler, _guncel_snapshot_id)
    if _arsiv_dosyasi:
        print(f"[ARŞİV] Brüt Long/Short + metodoloji arşivi yazıldı: {_arsiv_dosyasi}")

    msg = build_weekly_message(_guncel_urunler)
    print("--- Mesaj önizleme ---")
    print(msg[:1500])
    print("--- Gönderiliyor ---")

    subject = f"CTA ERHAN — İki Rapor Arasındaki Fark (COT) - {datetime.now(timezone.utc).strftime('%d %b %Y %H:%M')}"

    # ============================================================
    # SOL_DETAY_SAG_PANO_V1 (Reis onayi -- 2026-12-26, ikinci tur, Madde
    # 4-5): e-posta ARTIK üst/alt kısımlar için Telegram'la AYNI metin
    # kaynağını (bkz. _build_top_lines/_build_footer_lines -- görsel
    # kimlik/renk/ikon/alt-açıklama BİREBİR korunuyor) kullanıyor, ama
    # ÜRÜN LİSTESİ kısmı artık gerçek bir Gmail-uyumlu (table + inline
    # CSS) "Sol Detay / Sağ Pano (ÖNCEKİ|YENİ)" tablosu -- eski <pre>
    # düz-metin ürün listesi YERİNE. 26 ürünün TAMAMI aynı tablo
    # yapısıyla, aynı hizada akar.
    # ============================================================
    _prev_state_email = _load_last_weekly_state()
    _prev_products_email = _prev_state_email.get("products", {}) if _prev_state_email else {}
    _email_now_utc = datetime.now(timezone.utc)
    _top_lines_html = "<br>".join(
        _sentinel_html_cevir(s)
        for s in _build_top_lines(
            _guncel_urunler, _prev_state_email,
            _email_now_utc.strftime("%Y-%m-%dT%H:%M"),
            _email_now_utc.strftime("%d %b %Y, %H:%M UTC"),
        )
    )
    _footer_lines_html = "<br>".join(
        _sentinel_html_cevir(s)
        for s in _build_footer_lines(_guncel_urunler)
    )

    _overall_max_cutoff_email = _report_overall_max_cutoff(_guncel_urunler)
    _urun_tablolari_html = []
    for asset_class in ASSET_CLASS_ORDER:
        items = [p for p in _guncel_urunler.values() if p["asset_class"] == asset_class]
        if not items:
            continue
        items.sort(key=lambda p: p["stars"], reverse=True)
        # BASKI_MUREKKEP_TASARRUFU_V1 (Reis talebi, Madde 4): eskiden
        # kategori şeridi boydan boya mavi arka planla (beyaz yazı)
        # basılıyordu -- yazdırınca/okuyunca mürekkep israfı. Artık
        # ARKA PLAN YOK, sadece başlık METNİ mavi+kalın -- renk kimliği
        # (aynı #1565c0 mavisi) korunuyor, yeni bir renk İCAT EDİLMEDİ.
        _urun_tablolari_html.append(
            f'<div style="margin:18px 0 4px 0;padding:2px 0;color:#1565c0;'
            f'font-weight:900;font-size:14px;border-bottom:2px solid #1565c0;">'
            f'{asset_class.upper()} ({len(items)})</div>'
        )
        for p in items:
            _urun_tablolari_html.append(_urun_karti_html(
                p, _prev_products_email.get(p["root"]),
                report_overall_max_cutoff=_overall_max_cutoff_email,
                now_utc=_email_now_utc,
            ))

    html_msg = f"""
    <html>
      <body style="font-family: Arial, sans-serif; line-height: 1.6; color: #333; background-color: #f9f9f9; padding: 20px;">
        <div style="max-width: 820px; margin: 0 auto; background: #ffffff; border: 1px solid #e0e0e0; border-radius: 8px; padding: 20px;">
          <pre style="font-family: 'Courier New', Courier, monospace; font-size: 13px; white-space: pre-wrap; word-wrap: break-word;">{_top_lines_html}</pre>
          {''.join(_urun_tablolari_html)}
          <pre style="font-family: 'Courier New', Courier, monospace; font-size: 13px; white-space: pre-wrap; word-wrap: break-word;">{_footer_lines_html}</pre>
        </div>
      </body>
    </html>
    """

    if _email_zaten_gonderildi:
        email_basarili = False  # bu kanal bu kesim icin zaten basariliydi, TEKRAR DENENMEDI
    else:
        email_basarili = send_email(subject, html_msg)

    telegram_msg = _weekly_telegram_icin_temizle(msg)
    if not email_basarili and not _email_zaten_gonderildi:
        telegram_msg = telegram_msg + "\n\n[EMAIL GÖNDERİMİ BAŞARISIZ]"

    if _telegram_zaten_gonderildi:
        telegram_basarili = False  # bu kanal bu kesim icin zaten basariliydi, TEKRAR DENENMEDI
    else:
        telegram_basarili = _telegram_gonder_parcali(telegram_msg)

    # ============================================================
    # KANAL_BAZLI_DEDUP_V1: state SADECE gercekten basarili olan (veya
    # bu calistirmada zaten "atlanan", yani onceden basarili olmus)
    # kanal icin GUNCELLENIR -- basarisiz/denenmemis bir kanal eski
    # degerinde KALIR, bir SONRAKI calistirmada hala gonderime ACIK.
    # "products"/"generated_at" (DEGISENLER kutusunun baz aldigi) EN AZ
    # BIR kanal gercekten denendiyse (atlanmadiysa) guncellenir -- ikisi
    # de onceden atlanmissa (teorik olarak bu noktaya hic gelinmezdi,
    # yukaridaki TAM ATLAMA kontrolu yakalardi) zaten degismez.
    # ============================================================
    yeni_email_id = _guncel_snapshot_id if (email_basarili or _email_zaten_gonderildi) else _onceki_email_id
    yeni_telegram_id = _guncel_snapshot_id if (telegram_basarili or _telegram_zaten_gonderildi) else _onceki_telegram_id

    # SOL_DETAY_SAG_PANO_V1 (Reis onayi -- 2026-12-26, ikinci tur): state'e
    # ARTIK stars/trend/cot_yon'un YANINA -- bir SONRAKI raporun "ÖNCEKİ"
    # sağ-pano sütununu doldurabilmesi için -- Karar Motoru/COT Raporu/
    # Konsensüs panolarının render'ı için gereken TÜM alanlar da
    # kaydediliyor. Hiçbiri YENİ bir hesap değil, hepsi _build_product_
    # entry()'nin ZATEN hesapladığı ve bu raporun kendisinin de kullandığı
    # alanlar -- sadece bir SONRAKİ rapor için SAKLANIYOR.
    _now_utc = datetime.now(timezone.utc)
    _state_to_save = {
        root: {
            "stars": p["stars"],
            "trend": p["trend"],
            "cot_yon": p["cot_yon"],
            "consensus": p.get("consensus"),
            "cot_stars": p.get("cot_stars"),
            "confidence": p.get("confidence"),
            "confidence_raw": p.get("confidence_raw"),
            "final_score": p.get("final_score"),
            "km_signal": p.get("km_signal"),
            "km_status_tags": p.get("km_status_tags"),
            "locked_penalty_applied": p.get("locked_penalty_applied"),
            # EKLENDI (Faz 1, Reis onayi -- 2026-12-30): "İKİ RAPOR
            # ARASINDAKİ FARK" kutusunda fiyat %  değişimi ve kesim
            # tarihi eşleşmesi (SAME_CUTOFF/NEW_CUTOFF) gösterebilmek
            # için -- YENİ bir hesap değil, _build_product_entry()'nin
            # ZATEN ürettiği alanlar sadece bir SONRAKİ rapor için de
            # saklanıyor (üstteki diğer alanlarla AYNI gerekçe).
            "price": p.get("price"),
            "report_date": p.get("report_date"),
        }
        for root, p in _guncel_urunler.items()
    }
    # FAZ_2_FX_MACRO_CLUSTER_TELEMETRY_V1 (Reis onayi -- 2026-12-30):
    # esik SABIT (otomatik ayarlanmiyor), ama her calistirmada kume
    # durumu KALICI log'a ekleniyor -- ileride manuel kalibrasyon icin.
    _append_fx_cluster_telemetry(_guncel_urunler, _now_utc)

    _save_weekly_state(
        _state_to_save,
        _now_utc.strftime("%Y-%m-%dT%H:%M"),
        snapshot_id=_guncel_snapshot_id,
        email_sent_snapshot_id=yeni_email_id,
        telegram_sent_snapshot_id=yeni_telegram_id,
    )

    print("=" * 60)
    print(f"İKİ RAPOR ARASINDAKİ FARK (COT) TAMAMLANDI (email={'OK' if email_basarili else ('ATLANDI' if _email_zaten_gonderildi else 'BASARISIZ')}, "
          f"telegram={'OK' if telegram_basarili else ('ATLANDI' if _telegram_zaten_gonderildi else 'BASARISIZ')}, "
          f"snapshot_id={_guncel_snapshot_id})")
    print("=" * 60)
    return 0


if __name__ == "__main__":
    sys.exit(main())
