# sources/cme_oi_loader.py
"""merkez_cme_oi servisinin urettigi cme_oi_history.json'u okur (gunluk
futures Open Interest tarihcesi) -- Post-Cutoff Delta OI (Yapisal COT
modulu, sources/cot_structural.py) icin gerekli "Sali kesinti OI'si" ve
"en son gunluk OI" degerlerini saglar.

EKLENDI (2026-12-16, Reis talebi -- "eksik kalanlari da yapalim"):
merkez_cme_oi, CTA ERHAN'in COT/GEX kopruleriyle (merkez_cot_loader.py,
gex_loader.py) AYNI paylasilan Docker volume'une (merkez_merkez_data)
yaziyor -- sadece farkli bir dosyada (cme_oi_history.json, subpath olarak
/app/data/cme_oi_history.json). docker-compose.yml'e GEX ile BIREBIR AYNI
yontemle (salt-okunur subpath mount) bir satir eklendi, MERKEZ tarafinda
HICBIR DEGISIKLIK gerekmedi.

Fail-closed: dosya/urun/tarih yoksa None doner, UYDURULMAZ -- "Sali
kesinti OI'si" icin SADECE tam tarih esleyen gunluk kaydi kullanilir,
en yakin tarihe YUVARLAMA yapilmaz (yanlis bir OI'yi dogruymus gibi
gostermemek icin).

NOT (rollover): on-vade (front-month) sozlesme rollunde gunluk OI
degerleri sert duser/yukselir (gercek bir piyasa olayi, veri hatasi
degil) -- bu modul bunu DUZELTMEYE/YORUMLAMAYA calismiyor, ham degerleri
oldugu gibi doner. Yorum (Kor Nokta Uyarisi mi, roll mu) caller'a
(cot_structural.py'nin Somut Sonuc'u) ve nihayetinde Reis'in kendi
degerlendirmesine birakilir.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

CME_OI_HISTORY_PATH = Path(os.environ.get("CTA_ERHAN_CME_OI_HISTORY_PATH", ""))

# sources/gex_loader.py'deki AYNI eslesme -- iki terminal farkli isim
# kullaniyor, yeni bir kaynak/esik UYDURULMADI, sadece ayni urunun iki adi.
_SYMBOL_ALIASES = {
    "DXY": "DX",
}


def _load() -> dict:
    if not CME_OI_HISTORY_PATH or not CME_OI_HISTORY_PATH.is_file():
        return {}
    try:
        with CME_OI_HISTORY_PATH.open("r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _series(symbol: str) -> List[Dict[str, Any]]:
    symbol = (symbol or "").upper().strip()
    symbol = _SYMBOL_ALIASES.get(symbol, symbol)
    doc = _load()
    if not doc:
        return []
    hist = (doc.get("history") or {}).get(symbol)
    if not isinstance(hist, list):
        return []
    return hist


def get_latest_oi(symbol: str) -> Optional[Dict[str, Any]]:
    """En son gunluk OI kaydi: {"date": ..., "oi": ...}. Veri yoksa None."""
    series = _series(symbol)
    if not series:
        return None
    last = series[-1]
    if last.get("oi") is None or not last.get("date"):
        return None
    try:
        return {"date": str(last["date"])[:10], "oi": float(last["oi"])}
    except (TypeError, ValueError):
        return None


def get_oi_on_date(symbol: str, date_str: str) -> Optional[float]:
    """Verilen tarihe (YYYY-MM-DD) TAM eslesen gunluk OI. Yuvarlama
    YAPILMAZ -- o tarih yoksa (retention disi/henuz yayinlanmamis) None."""
    if not date_str:
        return None
    target = str(date_str)[:10]
    for row in _series(symbol):
        if str(row.get("date", ""))[:10] == target:
            v = row.get("oi")
            try:
                return float(v) if v is not None else None
            except (TypeError, ValueError):
                return None
    return None
