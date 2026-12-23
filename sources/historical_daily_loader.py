# sources/historical_daily_loader.py
"""merkez_historical_daily servisinin urettigi historical_daily_closes.json'u
okur (haftalik yenilenen, 6 aylik derinlikte GUNLUK futures kapanis fiyati)
-- sources/cot_structural.py::metric_oi_price_matrix icin gereken "Sali
COT-kesim tarihindeki kapanis fiyati"ni saglar.

EKLENDI (2026-12-17, Reis talebi -- "OI-vs-Fiyat (Sali-Sali) Matrisi" icin
KOK SEBEP cozumu, "en saglalikisi nasilsa oyle yap" onayi): MERKEZ tarafinda
yeni bir servis (merkez_historical_daily, historical_daily_runner.py) --
mevcut historical_bar_runner.py/historical_bar_adapter.py'nin AYNI adapter'i
(sadece duration="6 M"/bar_size="1 day"), AYNI merkez_merkez_data Docker
volume'una, GEX/OI koprusuyle BIREBIR AYNI yontemle (salt-okunur subpath
mount) yaziyor.

Fail-closed, cme_oi_loader.py ile AYNI disiplin: "Sali kesinti fiyati" icin
SADECE tam tarih esleyen gunluk kayit kullanilir, en yakin tarihe YUVARLAMA
YAPILMAZ (o gun gercekten islem gormediyse/veri yoksa None doner, yanlis
bir fiyati dogruymus gibi gostermemek icin).

BILINEN SINIRLAMA (uydurulmadi, Reis'e ayrica bildirildi): Bu seri HER
urun icin TEK bir ("su anki en yakin vade") futures kontratini sorguluyor
-- roll-adjusted/continuous DEGIL. 6 ay geriye giderken bir onceki vade
donemine denk gelen haftalarda GERCEK ama o kontratin o tarihteki fiyati
donuyor, roll-spread'i kadar bir sapma icerebilir.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

HISTORICAL_DAILY_PATH = Path(os.environ.get("CTA_ERHAN_HISTORICAL_DAILY_PATH", ""))

# cme_oi_loader.py/gex_loader.py'deki AYNI eslesme -- iki terminal farkli
# isim kullanabiliyor, yeni bir kaynak/esik UYDURULMADI, sadece ayni
# urunun iki adi. (historical_daily_runner.py'nin kendi listesi hem "DXY"
# hem "DX" anahtarini AYRI AYRI zaten barindiriyor -- ikisi de ayni IBKR
# kontratina cozulur (bkz. o dosyadaki FUTURES_EXCHANGE haritasi) -- bu
# alias sadece diger kopruler (OI/GEX) ile TUTARLILIK icin var, zorunlu
# degil.)
_SYMBOL_ALIASES = {
    "DXY": "DX",
}


def _load() -> dict:
    if not HISTORICAL_DAILY_PATH or not HISTORICAL_DAILY_PATH.is_file():
        return {}
    try:
        with HISTORICAL_DAILY_PATH.open("r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _bars(symbol: str) -> List[Dict[str, Any]]:
    symbol = (symbol or "").upper().strip()
    doc = _load()
    if not doc:
        return []
    entry = (doc.get("symbols") or {}).get(symbol)
    if not isinstance(entry, dict):
        # Dogrudan bulunamadiysa alias ile tekrar dene (ör. "DXY" istendi,
        # dosyada "DX" olarak kayitli olabilir -- ama once dogrudan isim
        # denendi, UYDURULMUS bir oncelik DEGIL, sadece fallback).
        aliased = _SYMBOL_ALIASES.get(symbol)
        if aliased:
            entry = (doc.get("symbols") or {}).get(aliased)
    bars = entry.get("bars") if isinstance(entry, dict) else None
    return bars if isinstance(bars, list) else []


def get_close_on_date(symbol: str, date_str: str) -> Optional[float]:
    """Verilen tarihe (YYYY-MM-DD) TAM eslesen gunluk kapanis fiyati.
    Yuvarlama YAPILMAZ -- o tarih yoksa (retention disi/henuz
    yayinlanmamis/piyasa kapaliydi) None (fail-closed)."""
    if not date_str:
        return None
    target = str(date_str)[:10]
    for bar in _bars(symbol):
        t = bar.get("time")
        if t and str(t)[:10] == target:
            v = bar.get("close")
            try:
                return float(v) if v is not None else None
            except (TypeError, ValueError):
                return None
    return None


def get_volume_on_date(symbol: str, date_str: str) -> Optional[float]:
    """EKLENDI (2026-12-23, Reis onayli -- 'hafta ici ara takip' icin):
    verilen tarihe TAM eslesen gunluk hacim. get_close_on_date ile AYNI
    disiplin: yuvarlama/en-yakin-tarih YOK, o tarih yoksa None. YENI bir
    veri kaynagi/kopru ACILMADI -- historical_daily_closes.json'daki her
    bar zaten 'volume' alanini tasiyor (bkz. merkez tarafindaki
    historical_bar_adapter.py), sadece bu alan simdiye kadar hic
    okunmuyordu."""
    if not date_str:
        return None
    target = str(date_str)[:10]
    for bar in _bars(symbol):
        t = bar.get("time")
        if t and str(t)[:10] == target:
            v = bar.get("volume")
            try:
                return float(v) if v is not None else None
            except (TypeError, ValueError):
                return None
    return None


def get_latest_close(symbol: str) -> Optional[Dict[str, Any]]:
    """En son gunluk kapanis kaydi: {"date": ..., "close": ...}. Veri
    yoksa None."""
    bars = _bars(symbol)
    if not bars:
        return None
    last = bars[-1]
    if last.get("close") is None or not last.get("time"):
        return None
    try:
        return {"date": str(last["time"])[:10], "close": float(last["close"])}
    except (TypeError, ValueError):
        return None
