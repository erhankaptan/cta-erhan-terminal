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
from datetime import datetime, timezone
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
KILIT_ETKI_NOTU = "blokaj: sadece METİN baskılanır, confidence/yıldıza ceza YOK"


def _yorum_parcalari(p: dict) -> list:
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

    konsensus_etiket = KONSENSUS_ETIKET.get(p["consensus"])
    if konsensus_etiket:
        if p["consensus"] == "UYUMLU" and p["cot_yon"] == "YUKSELIS":
            parcalar.append(f"Konsensüs: {_yesil(konsensus_etiket)}")
        elif p["consensus"] == "UYUMLU" and p["cot_yon"] == "DUSUS":
            parcalar.append(f"Konsensüs: {_kirmizi(konsensus_etiket)}")
        else:
            parcalar.append(f"Konsensüs: {konsensus_etiket}")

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
                    f"⚠️ {senaryo_etiket} — KİLİTLİ: {_aciklama} "
                    f"({KILIT_ETKI_NOTU})"
                )
            else:
                # Bilinmeyen/yeni bir ham kod -- fail-closed, haritada
                # olmayani UYDURMADAN ham haliyle goster.
                parcalar.append(
                    f"⚠️ {senaryo_etiket} — KİLİTLİ ({_ham_kod}, "
                    f"taze iddiası baskılandı, {KILIT_ETKI_NOTU})"
                )
        else:
            parcalar.append(senaryo_etiket)

    if not parcalar:
        parcalar.append("Yorum için yeterli veri yok.")
    return parcalar


# ============================================================
# TEK ÜRÜN SATIRI (Telegram + email ortak, sentinel'li)
# ============================================================

def _format_product_lines(p: dict) -> list:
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
            f"    (KİLİTLİ: rapor güveni -15p düşürüldü, ham değer "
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
        lines.append(f"    {' '.join(_tag_parts)}")
        # P2_4_DUSUK_GUVEN_ZAYIF_SKOR_NOT_V1 (2026-12-22, Reis onayli, gosterim
        # amacli): core/signal_engine.py'deki GERCEK kural (dogrulandi,
        # degistirilmedi) -- DUSUK_GUVEN: confidence < 55; ZAYIF_SKOR:
        # confidence >= 55 AMA |final_score| < 0.25. Iki FARKLI eksen
        # (guven kalitesi vs. yonun gucu), rapor bunu hic aciklamiyordu.
        if "DUSUK_GUVEN" in _km_tags:
            lines.append(
                "    ↳ [DUSUK_GUVEN]: Genel güven puanı eşiğin (%55) altında."
            )
        if "ZAYIF_SKOR" in _km_tags:
            lines.append(
                "    ↳ [ZAYIF_SKOR]: Güven yeterli ama yönün gücü (skor) zayıf."
            )

    cot_arrow = _direction_arrow(p["cot_yon"])
    cot_star_str = "⭐" * p["cot_stars"] if p["cot_stars"] else "☆"
    lines.append(f"    <b>COT Raporu Yönü:</b> {cot_arrow} {cot_star_str}")
    # P2_3_CUTOFF_TIME_LABEL_V1 (Reis onayli): rapor URETIM zamani (bu
    # fonksiyon disinda, now_label/generated_at) ile bu urunun COT
    # verisinin GERCEKTE hangi CFTC haftasina ait oldugu (report_date,
    # veri "kesilimi") ayri kavramlar -- rapor eskiden ikincisini hic
    # GOSTERMIYORDU. YENI bir hesap degil, zaten _build_product_entry()
    # tarafindan toplanan "report_date" alani gorunur kilindi.
    if p.get("report_date"):
        lines.append(f"    Veri Kesilimi (CFTC): {p['report_date']}")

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
        lines.append(f"    Kaynak Yaşı: {_ra_str} / {_ta_str}")

    # 4) Yorum parçaları -- ilki KALIN, altı alt alta (Reis'in 9. maddesi)
    for i, parca in enumerate(_yorum_parcalari(p)):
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


def _build_changes_box(prev_state: dict, current: dict, now_label: str) -> list:
    prev_products = prev_state.get("products", {}) if prev_state else {}
    prev_label = (prev_state.get("generated_at") or "—")[:16] if prev_state else "—"

    if not prev_products:
        return []  # ilk rapor -- kıyaslanacak önceki yok

    change_lines = []
    for root, p in current.items():
        old = prev_products.get(root)
        if old is None:
            continue
        if old.get("stars") == p["stars"] and old.get("trend") == p["trend"] and old.get("cot_yon") == p["cot_yon"]:
            continue
        arrow = _direction_arrow(p["cot_yon"])
        trend_disp = _trend_display(p["trend"]) or "Trend: Veri Yok"
        change_lines.append(
            (p["stars"], f"  • {p['code']}: {trend_disp} {arrow} "
                         f"{'⭐' * p['stars'] if p['stars'] else '☆'}")
        )

    # MADDE9_MISSING_PRODUCT_WARNING_V1 (2026-12-19, Reis onayli): eskiden
    # bu fonksiyon SADECE current.items() uzerinde donuyordu -- bir urun
    # onceki haftada vardi ama bu hafta current'ta hic yoksa (ornegin
    # master_source/asset_catalog.py'den kazayla silinmisse, 7f86520
    # commit'indeki gibi), bu loop onu HICBIR ZAMAN gormuyordu, yani urun
    # sessizce kayboluyordu. Artik prev_products'ta olup current'ta
    # OLMAYAN kokler ayrica tespit edilip GORUNUR bir uyari satiri olarak
    # raporlaniyor -- fail-closed: sessiz kayip yasak, yeni bir esik/format
    # UYDURULMADI, sadece zaten var olan prev/current karsilastirmasi
    # genisletildi.
    missing_roots = [root for root in prev_products if root not in current]
    missing_lines = []
    if missing_roots:
        missing_labels = []
        for root in sorted(missing_roots):
            old = prev_products.get(root) or {}
            missing_labels.append(old.get("code") or root)
        missing_lines.append("⚠️ <b>KAYBOLAN ÜRÜNLER</b> (önceki raporda vardı, bu raporda yok):")
        missing_lines.append(f"  {', '.join(missing_labels)}")
        missing_lines.append("")

    if not change_lines and not missing_lines:
        return []

    # FAZ_C_6_TAM_DIFF_V1 (Reis talebi, Faz C madde 6): ESKIDEN sadece ilk
    # 10 degisiklik basiliyordu, kalani "... ve N degisiklik daha" ile
    # KIRPILIYORDU -- Reis'in acik talebi tam diff gormek, YENI bir
    # siralama/format UYDURULMADI, sadece [:10] kirpmasi kaldirildi, AYNI
    # siralama (yildiz sayisina gore azalan) TUM satirlara uygulanıyor.
    change_lines.sort(key=lambda x: x[0], reverse=True)
    top = [line for _, line in change_lines]

    box = [f"📊 <b>SON HAFTALIK RAPORA GÖRE DEĞİŞENLER</b> ({prev_label} → {now_label})"]
    box.extend(missing_lines)
    box.extend(top)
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
                " (ürünler arası kesim tarihi farkı var — bazı ürünler farklı haftaya ait olabilir)"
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
def _oi_delta_pct(p: dict):
    change = p.get("oi_change")
    prev = p.get("oi_prev")
    if change is None or prev is None or prev == 0:
        return None
    return (change / abs(prev)) * 100.0


def _build_one_cikanlar_lines(current: dict) -> list:
    adaylar = []
    for p in current.values():
        if p.get("consensus") != "UYUMLU":
            continue
        pct = _oi_delta_pct(p)
        if pct is None or abs(pct) < 10.0:
            continue
        adaylar.append((abs(pct), p["code"], pct))
    if not adaylar:
        return []
    adaylar.sort(key=lambda x: x[0], reverse=True)
    out = ["🌟 <b>ÖNE ÇIKANLAR</b> (Konsensüs Uyumlu + |OI Δ| ≥ %10):"]
    for _, code, pct in adaylar:
        tri = "▲" if pct > 0 else "▼"
        out.append(f"  • {code}: {tri} %{pct:+.1f}")
    out.append("")
    return out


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
        return f"📋 <b>{_baslik('CTA ERHAN — HAFTALIK COT RAPORU')}</b>\n\nHiçbir ürün için COT verisi bulunamadı."

    prev_state = _load_last_weekly_state()

    lines = _build_changes_box(prev_state, current, now_label)
    lines.extend([
        # 4. tur talimatı: başlık büyük + kırmızı, tarih/saat büyük + kalın.
        f"📋 <b>{_baslik('CTA ERHAN — HAFTALIK COT RAPORU')}</b>",
        f"🕐 <b>{_buyuk(now_tr)}</b>",
        "",
    ])

    lines.extend(_build_stale_data_banner_lines(current))
    lines.extend(_build_one_cikanlar_lines(current))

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
            lines.extend(_format_product_lines(p))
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

    lines.append(f"📈 Toplam: <b>{len(current)}</b> ürün")
    lines.append("")
    lines.append(
        "ℹ️ Yıldız/güven, Karar Motoru'nun (COT+Radar+Tickmill) güven %"
        " skoruna dayanır. Yön ve trend saf COT (Leveraged Funds) verisine"
        " dayanır — ikisi farklı kaynaklar, karıştırılmamalıdır."
    )
    # 5. tur talimatı: "OI artması" ve "Spread azalması" ne demek, 2
    # cümleyle özetle -- cot_spread_interpreter.py'nin kendi dokümante
    # ettiği teoriden (bkz. dosya başı docstring), yeni bir yorum
    # İCAT EDİLMİYOR.
    lines.append(
        "ℹ️ OI (açık pozisyon) artması, piyasaya net yeni para/kontrat"
        " girdiğini — katılımın büyüdüğünü gösterir."
    )
    lines.append(
        "ℹ️ Spread azalması, tacirlerin dengeli (long+short) hedge"
        " pozisyonlarını çözüp net bir yöne kaydığını — yani kararsız"
        " paranın yönlü hale geldiğini gösterir."
    )
    lines.append("")
    lines.extend(_build_nasil_okunur_lines())

    return "\n".join(lines)


def main() -> int:
    print("=" * 60)
    print("CTA ERHAN — Haftalık COT Raporu")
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
    _onceki_email_id = _onceki_durum.get("email_sent_snapshot_id") or _eski_tek_snapshot_id
    _onceki_telegram_id = _onceki_durum.get("telegram_sent_snapshot_id") or _eski_tek_snapshot_id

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
        print("HAFTALIK COT RAPORU ATLANDI (idempotency)")
        print("=" * 60)
        return 0

    if _email_zaten_gonderildi:
        print(f"[IDEMPOTENCY] E-posta bu kesim icin zaten gonderilmis -- SADECE e-posta atlanacak, Telegram denenecek.")
    if _telegram_zaten_gonderildi:
        print(f"[IDEMPOTENCY] Telegram bu kesim icin zaten gonderilmis -- SADECE Telegram atlanacak, e-posta denenecek.")

    msg = build_weekly_message(_guncel_urunler)
    print("--- Mesaj önizleme ---")
    print(msg[:1500])
    print("--- Gönderiliyor ---")

    subject = f"CTA ERHAN — Haftalık COT Raporu - {datetime.now(timezone.utc).strftime('%d %b %Y %H:%M')}"

    email_msg = re.sub(
        r"<b>(.*?)</b>",
        r'<span style="font-size:16px;font-weight:900">\1</span>',
        msg,
    )
    email_msg = (
        email_msg.replace(_VURGU2_BASLA, '<span style="font-size:14px;font-weight:700">')
        .replace(_VURGU2_BITIR, "</span>")
        .replace(_YESIL_BASLA, '<span style="color:#2e7d32;font-weight:700">')
        .replace(_YESIL_BITIR, "</span>")
        .replace(_KIRMIZI_BASLA, '<span style="color:#c62828;font-weight:700">')
        .replace(_KIRMIZI_BITIR, "</span>")
        # 2. tur (2026-12-13): "Güven" -- kalın + biraz daha büyük.
        .replace(_BUYUK_BASLA, '<span style="font-size:17px;font-weight:900">')
        .replace(_BUYUK_BITIR, "</span>")
        # 2. tur (2026-12-13): yön üçgenleri (▲/▼) -- iki katı büyük
        # (taban <pre> punto 13px, 2x ~= 26px).
        .replace(_UCGEN_BUYUK_BASLA, '<span style="font-size:26px">')
        .replace(_UCGEN_BUYUK_BITIR, "</span>")
        # 3. tur (2026-12-13): kategori başlıkları -- mavi (nötr, YÖN
        # anlamı yok, sadece ayrıştırma/kimlik rengi). 4. tur: "biraz
        # daha büyült" -- font-size eklendi (<b> DIŞARIDA sarıldığı
        # için bu span'in boyutu artık ezilmiyor, bkz. build_weekly_
        # message'daki kategori başlığı satırı).
        .replace(_MAVI_BASLA, '<span style="color:#1565c0;font-weight:900;font-size:19px">')
        .replace(_MAVI_BITIR, "</span>")
        # 3. tur: ürün isimleri (4. tur'dan itibaren kod+isim birlikte)
        # -- mavi çerçeveli kutu (Reis'in talimatı: "bir kare içine al,
        # mavi şerit çek etrafına"). Telegram border DESTEKLEMEDİĞİ için
        # (platform sınırı) orada sessizce düşer, sadece kalın metin kalır.
        .replace(_KUTU_BASLA, '<span style="border:2px solid #1565c0;border-radius:4px;padding:1px 7px;display:inline-block;">')
        .replace(_KUTU_BITIR, "</span>")
        # 4. tur (2026-12-13): rapor başlığı -- büyük + kırmızı (<b>
        # DIŞARIDA sarıldığı için bu span'in boyutu ezilmiyor).
        .replace(_BASLIK_BASLA, '<span style="font-size:21px;font-weight:900;color:#c62828">')
        .replace(_BASLIK_BITIR, "</span>")
    )
    html_msg = f"""
    <html>
      <body style="font-family: Arial, sans-serif; line-height: 1.6; color: #333; background-color: #f9f9f9; padding: 20px;">
        <div style="max-width: 650px; margin: 0 auto; background: #ffffff; border: 1px solid #e0e0e0; border-radius: 8px; padding: 20px;">
          <pre style="font-family: 'Courier New', Courier, monospace; font-size: 13px; white-space: pre-wrap; word-wrap: break-word;">{email_msg}</pre>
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
        telegram_basarili = send_telegram(telegram_msg)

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

    _now_utc = datetime.now(timezone.utc)
    _state_to_save = {
        root: {"stars": p["stars"], "trend": p["trend"], "cot_yon": p["cot_yon"]}
        for root, p in _guncel_urunler.items()
    }
    _save_weekly_state(
        _state_to_save,
        _now_utc.strftime("%Y-%m-%dT%H:%M"),
        snapshot_id=_guncel_snapshot_id,
        email_sent_snapshot_id=yeni_email_id,
        telegram_sent_snapshot_id=yeni_telegram_id,
    )

    print("=" * 60)
    print(f"HAFTALIK COT RAPORU TAMAMLANDI (email={'OK' if email_basarili else ('ATLANDI' if _email_zaten_gonderildi else 'BASARISIZ')}, "
          f"telegram={'OK' if telegram_basarili else ('ATLANDI' if _telegram_zaten_gonderildi else 'BASARISIZ')})")
    print("=" * 60)
    return 0


if __name__ == "__main__":
    sys.exit(main())
