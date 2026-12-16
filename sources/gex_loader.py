# sources/gex_loader.py
"""merkez_cme_gex servisinin urettigi cme_gex.json'u okur (gamma exposure /
GEX verisi -- call/put wall, gamma flip, pin/magnet strike, net GEX, rejim).

EKLENDI (2026-12-16, Reis talebi -- "GEX + Spread Cakismasi" baglantisi):
sources/cot_spread_interpreter.py'deki compute_gex_spread_confluence()
onceden hic GEX verisi alamadigi icin HER ZAMAN "VERI_YOK" donuyordu (bkz.
o dosyadaki 8. madde yorumu -- "hangi terminalden, hangi dosyadan
okunacagi Reis'le netlesmeden kodlanmadi"). Kaynak artik netlesti:
merkez_cme_gex servisi, CTA ERHAN'in COT kopru­susuyle (merkez_cot_loader.py)
AYNI Docker volume'une (merkez_merkez_data) yaziyor, sadece farkli bir
dosyada (cme_gex.json, subpath olarak /app/data/cme_gex.json).

Bu modul SADECE ham veriyi okuyup urun bazinda doner -- "cakisma"
(confluence) ESIGI/MANTIGI burada UYDURULMUYOR, o hala Reis'in onayini
bekliyor (cot_spread_interpreter.py'deki ayni disiplin burada da gecerli).
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, Optional

# Docker'da docker-compose.yml, merkez_data volume'unun "cme_gex.json"
# subpath'ini bu yola bagliyor (salt-okunur). Native/non-Docker fallback
# olarak (MERKEZ henuz Docker'a gecmeden once oldugu gibi) bos birakiliyor
# -- is_file() False donup fail-closed None sonucu verir, asla uydurma
# bir native yol varsayilmaz.
GEX_EXPORT_PATH = Path(os.environ.get("CTA_ERHAN_GEX_EXPORT_PATH", ""))


def get_gex_data(symbol: str) -> Optional[Dict[str, Any]]:
    """Verilen urun (ornek: 'ES', 'NG') icin en guncel GEX snapshot'ini
    doner. Dosya/urun yoksa veya bozuksa None (fail-closed) -- hicbir
    uydurma/varsayilan deger doner."""
    symbol = (symbol or "").upper().strip()
    if not symbol or not GEX_EXPORT_PATH or not GEX_EXPORT_PATH.is_file():
        return None
    try:
        with GEX_EXPORT_PATH.open("r", encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError):
        return None
    entry = (doc.get("gex") or {}).get(symbol)
    if not isinstance(entry, dict):
        return None
    return entry
