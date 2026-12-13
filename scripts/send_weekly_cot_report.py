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

TREND_ETIKET = {
    "ARTIYOR": "📈 Pozisyon Yükseliş Yönlü",
    "AZALIYOR": "📉 Pozisyon Düşüş Yönlü",
    "KARARSIZ": "➡️ Kararsız",
    "YETERSIZ_GECMIS": "— Yetersiz Geçmiş (henüz karşılaştırılacak ikinci rapor yok)",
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
    """root_symbol -> (canonical_code, name_tr, asset_class).
    Mikro/ana aynı kök sembolü paylaşıyorsa (ör. ES/MES) ANA kontrat
    (code == root_symbol olan) tercih edilir."""
    by_root = {}
    for code, a in ASSET_CATALOG.items():
        root = a.get("root_symbol", code)
        if root not in by_root or code == root:
            by_root[root] = (code, a.get("name_tr", code), a.get("asset_class", "Diğer"))
    return by_root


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


def _direction_arrow(cot_yon: str) -> str:
    if cot_yon == "YUKSELIS":
        return _yesil("🟢⬆️")
    if cot_yon == "DUSUS":
        return _kirmizi("🔴⬇️")
    return "⚪➡️"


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
        "spread_change": spread_sig.get("spread_change"),
        "traders_spread_change": spread_sig.get("traders_spread_change"),
        "used_metric": spread_sig.get("used_metric"),
        "net_oi_scenario": spread_sig.get("net_oi_scenario"),
    }


# ============================================================
# YORUMLANMIŞ ÖZET CÜMLESİ
# ============================================================

def _yorum_cumlesi(p: dict) -> str:
    trend_parca = {
        "ARTIYOR": "Leveraged Funds net long'u artırıyor",
        "AZALIYOR": "Leveraged Funds net short'a kayıyor",
        "KARARSIZ": "Leveraged Funds net pozisyonu kararsız seyrediyor",
        "YETERSIZ_GECMIS": "Leveraged Funds pozisyon geçmişi henüz yetersiz",
    }.get(p["trend"], "")

    konsensus_parca = {
        "UYUMLU": "Dealer/Asset Manager/Leveraged Funds yönü uyumlu",
        "KARISIK": "kategoriler arası görüş karışık",
        "CELISKILI": "kategoriler arası görüş çelişkili",
    }.get(p["consensus"], "")

    senaryo_etiket = SENARYO_ETIKET.get(p["net_oi_scenario"])

    parcalar = [x for x in (trend_parca, konsensus_parca) if x]
    cumle = ", ".join(parcalar)
    if senaryo_etiket:
        cumle += f" ({senaryo_etiket})"
    if p["price"]:
        cumle += f". Son kapanış: {p['price']['price']:.2f}"
    return (cumle + "." ) if cumle else "Yorum için yeterli veri yok."


# ============================================================
# TEK ÜRÜN SATIRI (Telegram + email ortak, sentinel'li)
# ============================================================

def _format_product_lines(p: dict) -> list:
    arrow = _direction_arrow(p["cot_yon"])
    star_str = "⭐" * p["stars"] if p["stars"] else "☆"
    conf_str = f"Güven %{p['confidence']:.0f}" if p["confidence"] is not None else "Güven: Veri Yok"
    trend_str = TREND_ETIKET.get(p["trend"], "—")
    konsensus_str = KONSENSUS_ETIKET.get(p["consensus"], "Veri Yok")

    if p["price"]:
        price_str = f"{p['price']['price']:.2f} ({p['price']['as_of']} kapanış)"
    else:
        price_str = "Veri Yok"

    if p["used_metric"] == "DEGISIM" and p["spread_change"] is not None:
        spread_str = f"{p['spread_change']:+.0f}"
    elif p["used_metric"] == "TRADER_SAYISI" and p["traders_spread_change"] is not None:
        spread_str = f"trader sayısı {p['traders_spread_change']:+.0f}"
    else:
        spread_str = "Veri Yok"

    oi_str = f"{p['oi_change']:+.0f}" if p["oi_change"] is not None else "Veri Yok"

    lines = [
        f"  {_vurgu2(p['code'])} — {p['name_tr']}  {arrow} {star_str}  ({conf_str})",
        f"    {trend_str}  |  Konsensüs: {konsensus_str}",
        f"    Spread Δ: {spread_str}  |  OI Δ: {oi_str}  |  Son Fiyat: {price_str}",
        f"    <i>{_yorum_cumlesi(p)}</i>",
    ]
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
        change_lines.append(
            (p["stars"], f"  • {p['code']}: {TREND_ETIKET.get(p['trend'], '—')} {arrow} "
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
    for root, (code, name_tr, asset_class) in by_root.items():
        entry = _build_product_entry(root, code, name_tr, asset_class, prices, all_history)
        if entry is not None:
            current[root] = entry

    if not current:
        return "⚠️ <b>CTA ERHAN — HAFTALIK COT RAPORU</b>\n\nHiçbir ürün için COT verisi bulunamadı."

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
        lines.append(f"═══ <b>{asset_class.upper()}</b> ═══")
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
        telegram_msg = telegram_msg + "\n\n⚠️ EMAIL GÖNDERİMİ BAŞARISIZ"

    send_telegram(telegram_msg)

    print("=" * 60)
    print("HAFTALIK COT RAPORU TAMAMLANDI")
    print("=" * 60)
    return 0


if __name__ == "__main__":
    sys.exit(main())
