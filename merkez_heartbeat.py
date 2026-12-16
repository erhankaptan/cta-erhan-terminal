# -*- coding: utf-8 -*-
"""
MERKEZ Saglik Banner'i -- CTA ERHAN
=====================================
EKLENEN (2026-11-23, Reis talebi -- "MERKEZ az once ki gibi takilinca ben
nasil haberdar olacagim" sorusu uzerine, uc parcali cozumun 3. parcasi,
diger terminallerdeki AYNI mekanizma).

ONEMLI FARK -- diger terminallerden: CTA ERHAN, MERKEZ'in named volume'une
SADECE "cta_terminal_bridge" subpath'i (tek dosya: cme_cot_raw_export.json)
uzerinden bagli (bkz. docker-compose.yml, CTA_ERHAN_MERKEZ_COT_EXPORT_PATH)
-- bu terminalde daha once MERKEZ'in "consumer_heartbeats" yazma mekanizmasi
(write_merkez_heartbeat) HIC KULLANILMADI, cunku CTA ERHAN MERKEZ'den
DOGRUDAN veri OKUMUYOR, CTA Terminal'in UREttigi bir ara dosyayi okuyor.

Bu yuzden merkez_health.json'a erismek icin docker-compose.yml'de AYRI,
subpath'SIZ (merkez_data'nin KOKUNE) YENI bir salt-okunur mount EKLENDI --
yeni bir env var adi (CTA_ERHAN_MERKEZ_HEALTH_PATH) ICAT EDILDI cunku
mevcut hicbir env var merkez_data'nin kokune bakmiyordu. Esikler ise diger
terminallerdeki/healthcheck_merkez_live.py'deki AYNI degerler (120sn/60sn)
-- esik ICAT EDILMEDI.
"""
import json
import os
from datetime import datetime, timezone
from pathlib import Path

_MERKEZ_HEALTH_PATH = Path(os.environ.get(
    "CTA_ERHAN_MERKEZ_HEALTH_PATH",
    r"C:\Users\erhan\Downloads\merkez_kaynak_39enstruman\merkez_kaynak_proje\data\merkez_health.json",
))


def read_merkez_health():
    """MERKEZ'in kendi dongu sagligini okur (varsa). Donen deger None ise
    dosya yok/okunamadi -- cagiran taraf bunu "bilinmiyor" olarak ele
    almali, "sorun var" olarak DEGIL (MERKEZ bu ozelligi henuz DEPLOY
    ETMEMIS olabilir VEYA docker-compose.yml'deki yeni mount henuz
    uygulanmamis olabilir -- CTA ERHAN'i hic BOZMAMALI)."""
    try:
        with open(_MERKEZ_HEALTH_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def merkez_health_banner_html():
    """MERKEZ gercekten tikali/bayatsa KUCUK, GOZARDI EDILEMEZ bir uyari
    seridi HTML'i doner (Streamlit st.markdown(unsafe_allow_html=True)
    ile kullanilmak uzere TAMAMEN inline style); her sey normalse BOS
    STRING doner."""
    health = read_merkez_health()
    if health is None:
        return ""
    since_fresh = health.get("since_last_fresh_data_seconds")
    generated_at_raw = health.get("generated_at")
    try:
        generated_at = datetime.fromisoformat(generated_at_raw) if generated_at_raw else None
    except Exception:
        generated_at = None
    file_age = (
        (datetime.now(timezone.utc) - generated_at).total_seconds()
        if generated_at
        else None
    )
    _style = (
        'margin:6px 0 10px; padding:10px 16px; '
        'background:rgba(246,93,93,0.14); border:1px solid rgba(246,93,93,0.5); '
        'border-radius:6px; font-size:13px; color:#ffd7d7; font-weight:600;'
    )
    if file_age is not None and file_age > 120:
        return (
            f'<div style="{_style}">'
            '🔴 MERKEZ TIKALI OLABİLİR — sağlık dosyası '
            f'{int(file_age)} saniyedir güncellenmiyor. Bu terminal (COT köprüsü '
            'üzerinden) okuyabiliyor olsa bile, altındaki veri bayat/donmuş olabilir. '
            'MERKEZ KAYNAK ekranını kontrol edin.'
            '</div>'
        )
    if since_fresh is not None and since_fresh > 60:
        return (
            f'<div style="{_style}">'
            f'🔴 MERKEZ VERİSİ BAYAT — son başarılı MERKEZ turu {int(since_fresh)} '
            'saniye önce tamamlandı. Bu terminalin altındaki veri donmuş olabilir.'
            '</div>'
        )
    # KATMAN 6 (Reis onayi 2026-11-25, "veri canliligi" 6 katmanli
    # sertlestirme promptunun 6. maddesi): bu banner daha ONCE vardi,
    # SADECE Katman 1'in YENI content_frozen sinyalini (bkz.
    # live_runner.py::_content_freshness) henuz GORMUYORDU -- dongu
    # saglikli gorunse (yukaridaki iki kontrol gecse) bile MERKEZ'in
    # CME+CBOE icerik-tazeligi kontrolu "donuk" diyorsa, bu da AYNI
    # seritte gosterilsin ("sahte yesil" SADECE karar motorunda degil,
    # burada da yakalansin). YENI bir esik ICAT EDILMEDI -- live_runner.
    # py'deki content_frozen bayragi DOGRUDAN okunuyor.
    if health.get("content_frozen") is True:
        reason = health.get("content_frozen_reason") or "MERKEZ icerigi donmus (sebep bilinmiyor)"
        return (
            f'<div style="{_style}">'
            f'🧊 MERKEZ İÇERİĞİ DONUK — {reason}'
            '</div>'
        )
    return ""
