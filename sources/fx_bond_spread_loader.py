# sources/fx_bond_spread_loader.py
"""MERKEZ'in fx_bond_spread_calculator.py'sinin urettigi fx_bond_spreads.json'u
okur (Reis'in 2026-12-12 onayladigi FX/Tahvil Farki/Rollover eklentisi).

YENI bir mount/volume ICAT EDILMEDI: docker-compose.yml'de zaten var olan,
merkez_data Docker volume'unun KOKUNU "/mnt/merkez_health" olarak mount eden
read-only baglanti -- su ana kadar merkez_health.json ve historical_bars.json
icin kullaniliyordu (bkz. sources/price_loader.py) -- ayni kokte oturan
fx_bond_spreads.json icin de AYNEN kullaniliyor.

Fail-closed: dosya yoksa/bozuksa/ilgili parite yoksa exception FIRLATMAZ,
bos sozluk/None doner -- cagiran taraf (app.py) bunu "Veri Yok" olarak
gostermeli, ASLA 0/uydurma deger ile doldurmamali.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, Optional

FX_BOND_SPREADS_PATH = Path(os.environ.get(
    "CTA_ERHAN_FX_BOND_SPREADS_PATH",
    "/mnt/merkez_health/fx_bond_spreads.json",
))

# MERKEZ'in fx_bond_spread_calculator.py'si FUTURES_PREFIX uzerinden parite
# esliyor (6E-> EURUSD vb.) -- ayni esleme, CTA ERHAN'in "Dovizler" kategorisinin
# CME kontrat kodlarindan (6E/6J/6B/6A/6C/6S) MERKEZ'in parite anahtarlarina
# (EURUSD/USDJPY/...) gitmesi icin burada TEKRAR kullaniliyor. DXY kendi
# anahtari. 6N (NZD) icin MERKEZ tarafinda bir parite tanimi YOK (Reis'in
# onayladigi 7 parite/DXY setinde NZD yok) -- bilerek esleme disinda, fail-
# closed olarak "Veri Yok" gosterilecek.
FUTURES_CODE_TO_PAIR: Dict[str, str] = {
    "6E": "EURUSD",
    "6B": "GBPUSD",
    "6J": "USDJPY",
    "6C": "USDCAD",
    "6A": "AUDUSD",
    "6S": "USDCHF",
    "DXY": "DXY",
}


def _load() -> dict:
    if not FX_BOND_SPREADS_PATH.is_file():
        return {}
    try:
        with FX_BOND_SPREADS_PATH.open("r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def read_fx_bond_spreads() -> Dict[str, Any]:
    """Tum dosyayi oldugu gibi doner (generated_at/note/pairs/dollar_wind_fact).
    Dosya yoksa/bozuksa bos sozluk doner."""
    return _load()


def get_pair_spread(product_code: str) -> Optional[Dict[str, Any]]:
    """CTA ERHAN urun kodundan (6E, 6J, DXY, ...) MERKEZ'in ilgili parite
    kaydini (pairs[...]) doner. Eslesme yoksa veya veri yoksa None doner --
    cagiran taraf bunu "Veri Yok" olarak gostermeli."""
    pair_code = FUTURES_CODE_TO_PAIR.get(product_code.upper().strip())
    if not pair_code:
        return None
    doc = _load()
    if not doc:
        return None
    pairs = doc.get("pairs") or {}
    entry = pairs.get(pair_code)
    if not isinstance(entry, dict):
        return None
    return entry
