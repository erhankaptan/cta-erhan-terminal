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
    "TAZE_KISA_BASKISI": "Taze Kısa Baskısı",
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
    return _yesil("▲")


def _tri_down() -> str:
    return _kirmizi("▼")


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


# ============================================================
# KARAR MOTORU GÜVEN % → YILDIZ (Reis'in onayladığı A şıkkı)
# ============================================================

def _confidence_stars(code: str):
    """Dönüş: (yıldız 0-5, güven% veya None). Motor kullanılamıyorsa/
    patlarsa fail-closed: 0 yıldız + None (uydurma yok)."""
    if not KARAR_MOTORU_AVAILABLE:
        return 0, None
    try:
        sig = _karar_motoru_hesapla(code)
        conf = sig.get("confidence")
        if conf is None:
            return 0, None
        # Reis'in onayladığı %20/40/60/80 bantları -- YENİ bir eşik DEĞİL,
        # aynı star_rating() güven%/100 girdisiyle çağrılıyor.
        return star_rating(conf / 100.0), conf
    except Exception:
        return 0, None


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
    stars, confidence = _confidence_stars(code)
    price_info = prices.get(root)

    return {
        "root": root,
        "code": code,
        "name_tr": name_tr,
        "asset_class": asset_class,
        "report_date": latest.get("report_date"),
        "net": cta_now.get("net"),
        "change_net": cta_now.get("change_net"),
        "oi": oi_now,
        "oi_change": oi_change,
        "cot_yon": latest.get("cot_yon", "NOTR"),
        "consensus": latest.get("consensus"),
        "trend": trend,
        "stars": stars,
        "confidence": confidence,
        "price": price_info,
        "spread_now": spread_sig.get("spread_now"),
        "spread_change": spread_sig.get("spread_change"),
        "traders_spread_change": spread_sig.get("traders_spread_change"),
        "used_metric": spread_sig.get("used_metric"),
        "net_oi_scenario": spread_sig.get("net_oi_scenario"),
        "micros": [],  # build_weekly_message doldurur
    }


# ============================================================
# YORUM PARÇALARI (Reis'in 9. maddesi: tek yatay paragraf YERİNE,
# hangi bilgi önce geliyorsa o KALIN, altında alt alta devam eder)
# ============================================================

def _yorum_parcalari(p: dict) -> list:
    """Mevcut bilgileri (trend, konsensüs, net/OI senaryosu) öncelik
    sırasıyla liste olarak döner. Hiçbiri yoksa fail-closed tek satır.
    İlk eleman çağıran tarafta KALIN basılır."""
    parcalar = []

    trend_disp = _trend_display(p["trend"])
    if trend_disp:
        parcalar.append(trend_disp)

    konsensus_etiket = KONSENSUS_ETIKET.get(p["consensus"])
    if konsensus_etiket:
        parcalar.append(f"Konsensüs: {konsensus_etiket}")

    senaryo_etiket = SENARYO_ETIKET.get(p["net_oi_scenario"])
    if senaryo_etiket:
        parcalar.append(senaryo_etiket)

    if not parcalar:
        parcalar.append("Yorum için yeterli veri yok.")
    return parcalar


# ============================================================
# TEK ÜRÜN SATIRI (Telegram + email ortak, sentinel'li)
# ============================================================

def _format_product_lines(p: dict) -> list:
    arrow = _direction_arrow(p["cot_yon"])
    star_str = "⭐" * p["stars"] if p["stars"] else "☆"
    conf_str = f"Güven %{p['confidence']:.0f}" if p["confidence"] is not None else "Güven: Veri Yok"

    # 1) Başlık satırı -- isim artık KALIN (Reis'in 2. maddesi)
    lines = [
        f"  {_vurgu2(p['code'])} — <b>{p['name_tr']}</b>  {arrow} {star_str}  ({conf_str})",
    ]

    # 2) Mikro kontratlar -- sessizce yutulmuyor (Reis'in 4. maddesi)
    for micro_code, micro_name in p.get("micros", []):
        lines.append(
            f"    ↳ {micro_code} — {micro_name} "
            f"(yukarıdaki veriler bu ürün için de geçerlidir)"
        )

    # 3) Yorum parçaları -- ilki KALIN, altı alt alta (Reis'in 9. maddesi)
    for i, parca in enumerate(_yorum_parcalari(p)):
        lines.append(f"    <b>{parca}</b>" if i == 0 else f"    {parca}")

    # 4) Spread -- Δ yoksa (ilk hafta) HAM değer gösterilir (Reis'in 5. maddesi)
    if p["used_metric"] == "DEGISIM" and p["spread_change"] is not None:
        tri = _sign_triangle(p["spread_change"])
        lines.append(f"    Spread Δ: {tri} {p['spread_change']:+.0f}")
    elif p["used_metric"] == "TRADER_SAYISI" and p["traders_spread_change"] is not None:
        tri = _sign_triangle(p["traders_spread_change"])
        lines.append(f"    Spread Δ (trader sayısı): {tri} {p['traders_spread_change']:+.0f}")
    elif p.get("spread_now") is not None:
        lines.append(f"    Spread: {p['spread_now']:.0f} (bu hafta — Δ için ikinci rapor gerekli)")
    else:
        lines.append("    Spread: Veri Yok")

    # 5) OI -- aynı mantık
    if p["oi_change"] is not None:
        tri = _sign_triangle(p["oi_change"])
        lines.append(f"    OI Δ: {tri} {p['oi_change']:+.0f}")
    elif p.get("oi") is not None:
        lines.append(f"    OI: {p['oi']:.0f} (bu hafta — Δ için ikinci rapor gerekli)")
    else:
        lines.append("    OI: Veri Yok")

    # 6) Son fiyat
    if p["price"]:
        lines.append(f"    Son Fiyat: {p['price']['price']:.2f} ({p['price']['as_of']} kapanış)")
    else:
        lines.append("    Son Fiyat: Veri Yok")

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


def _save_weekly_state(products: dict, generated_at: str) -> None:
    LAST_WEEKLY_REPORTED_FILE.parent.mkdir(parents=True, exist_ok=True)
    payload = {"generated_at": generated_at, "products": products}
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

    if not change_lines:
        return []

    change_lines.sort(key=lambda x: x[0], reverse=True)
    top = [line for _, line in change_lines[:10]]

    box = [f"📊 <b>SON HAFTALIK RAPORA GÖRE DEĞİŞENLER</b> ({prev_label} → {now_label})"]
    box.extend(top)
    if len(change_lines) > 10:
        box.append(f"  … ve {len(change_lines) - 10} değişiklik daha")
    box.append("")
    return box


# ============================================================
# ANA MESAJ İNŞASI
# ============================================================

def build_weekly_message() -> str:
    now_utc = datetime.now(timezone.utc)
    now_label = now_utc.strftime("%Y-%m-%dT%H:%M")
    now_tr = now_utc.strftime("%d %b %Y, %H:%M UTC")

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

    if not current:
        return "📋 <b>CTA ERHAN — HAFTALIK COT RAPORU</b>\n\nHiçbir ürün için COT verisi bulunamadı."

    prev_state = _load_last_weekly_state()

    # STATE'İ KAYDET (bir sonraki raporun kıyaslayacağı -- gönderim
    # denemesinden ÖNCE, günlük raporun save_last_reported'ıyla AYNI
    # desen: amaç mükemmel teslimat değil, tekrar/çifte bildirimi önlemek).
    state_to_save = {
        root: {"stars": p["stars"], "trend": p["trend"], "cot_yon": p["cot_yon"]}
        for root, p in current.items()
    }

    lines = _build_changes_box(prev_state, current, now_label)
    lines.extend([
        "📋 <b>CTA ERHAN — HAFTALIK COT RAPORU</b>",
        f"🕐 {now_tr}",
        "",
    ])

    for asset_class in ASSET_CLASS_ORDER:
        items = [p for p in current.values() if p["asset_class"] == asset_class]
        if not items:
            continue
        items.sort(key=lambda p: p["stars"], reverse=True)
        lines.append(f"═══ <b>{asset_class.upper()} ({len(items)})</b> ═══")
        for p in items:
            lines.extend(_format_product_lines(p))
            lines.append("")

    lines.append(f"📈 Toplam: <b>{len(current)}</b> ürün")
    lines.append("")
    lines.append(
        "ℹ️ Yıldız/güven, Karar Motoru'nun (COT+Radar+Tickmill) güven %"
        " skoruna dayanır. Yön ve trend saf COT (Leveraged Funds) verisine"
        " dayanır — ikisi farklı kaynaklar, karıştırılmamalıdır."
    )

    _save_weekly_state(state_to_save, now_label)

    return "\n".join(lines)


def main() -> int:
    print("=" * 60)
    print("CTA ERHAN — Haftalık COT Raporu")
    print(f"Zaman: {datetime.now(timezone.utc).isoformat()}")
    print("=" * 60)

    msg = build_weekly_message()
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

    email_basarili = send_email(subject, html_msg)

    telegram_msg = _telegram_icin_temizle(msg)
    if not email_basarili:
        telegram_msg = telegram_msg + "\n\n[EMAIL GÖNDERİMİ BAŞARISIZ]"

    send_telegram(telegram_msg)

    print("=" * 60)
    print("HAFTALIK COT RAPORU TAMAMLANDI")
    print("=" * 60)
    return 0


if __name__ == "__main__":
    sys.exit(main())
