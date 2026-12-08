# sources/price_loader.py
"""MERKEZ'in historical_bar_runner.py'sinin urettigi historical_bars.json'dan
(saatlik bar, IBKR) fiyat + gunluk degisim okur.

DUZELTME (2026-12-07, Reis'in "urun secimini kaldirip yakip listesi, fiyat +
gunluk degisim ekle" talebi): CTA Erhan'in kendi fiyat/bar verisi yok --
YENI bir veri kaynagi ICAT ETMIYORUZ, ENERJI/KURSAD gibi diger terminallerin
ZATEN kullandigi ayni koprunun (merkez_data Docker volume'unun KOKU, docker-
compose.yml'de zaten "/mnt/merkez_health" olarak mount edilmis -- su an
SADECE merkez_health.json icin kullaniliyordu, ayni mount'un ayni kokunde
oturan historical_bars.json'u okumak icin YENI bir mount GEREKMEDI) uzerinden
okuyoruz.

Veri saatlik bar (bar_size="1 hour", gunde ~6-7 bar, surekli 24h degil) --
bu yuzden "gunluk degisim" = EN SON takvim gununun son kapanisi vs bir ONCEKI
takvim gununun son kapanisi (standart piyasa konvansiyonu), ardisik iki
bar'in farki DEGIL (o sadece ~1 saatlik degisim olurdu).

Fail-closed: dosya yoksa/bozuksa/urun yoksa/sadece 1 gunluk veri varsa
exception FIRLATMAZ, ilgili alanlar None doner -- cagiran taraf (app.py)
bunu "Veri Yok" olarak gostermeli, ASLA 0/eski deger ile doldurmamali.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

HISTORICAL_BARS_PATH = Path(os.environ.get(
    "CTA_ERHAN_HISTORICAL_BARS_PATH",
    "/mnt/merkez_health/historical_bars.json",
))

# merkez_hizli/merkez_historical_bar servisleri saatte bir (varsayilan
# MERKEZ_HISTORICAL_BAR_INTERVAL_SECONDS=900-3600 araligi) tazeliyor --
# cta_erhan/core/signal_engine.py'deki TREND_FRESH_HOURS (36h) ile AYNI
# mantik/olcek, yeni bir esik UYDURULMADI.
PRICE_FRESH_HOURS = 36.0

_EMPTY: Dict[str, Any] = {
    "last": None, "prev_close": None, "change": None, "change_pct": None,
    "as_of": None, "freshness": "UNAVAILABLE", "age_hours": None,
}


def _load() -> dict:
    if not HISTORICAL_BARS_PATH.is_file():
        return {}
    try:
        with HISTORICAL_BARS_PATH.open("r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _bar_date(bar: dict) -> Optional[str]:
    t = bar.get("time")
    if not t:
        return None
    return str(t)[:10]  # "YYYY-MM-DD"


def get_price_data(symbol: str) -> Dict[str, Any]:
    """Verilen urun icin: son fiyat, bir onceki gunun kapanisi, mutlak ve
    yuzde gunluk degisim. Veri eksikse/bayatsa ilgili alanlar None/UNAVAILABLE
    doner, HICBIR ZAMAN exception firlatmaz."""
    symbol = symbol.upper().strip()
    out = dict(_EMPTY)
    try:
        doc = _load()
        if not doc:
            return out
        entry = (doc.get("symbols") or {}).get(symbol)
        if not entry:
            return out
        bars = entry.get("bars") or []
        if not bars:
            return out

        last_bar = bars[-1]
        last_close = last_bar.get("close")
        if last_close is None:
            return out
        last_date = _bar_date(last_bar)

        # Bir onceki (farkli) takvim gununun SON bar'ini bul.
        prev_close = None
        for b in reversed(bars[:-1]):
            if _bar_date(b) != last_date:
                prev_close = b.get("close")
                break

        change = None
        change_pct = None
        if prev_close is not None and prev_close != 0:
            change = last_close - prev_close
            change_pct = (change / prev_close) * 100.0

        generated_at = doc.get("generated_at")
        age_hours = None
        freshness = "UNAVAILABLE"
        if generated_at:
            try:
                gen_dt = datetime.fromisoformat(str(generated_at).replace("Z", "+00:00"))
                age_hours = (datetime.now(timezone.utc) - gen_dt).total_seconds() / 3600.0
                freshness = "OK" if age_hours <= PRICE_FRESH_HOURS else "STALE"
            except Exception:
                pass

        out.update({
            "last": last_close,
            "prev_close": prev_close,
            "change": change,
            "change_pct": change_pct,
            "as_of": last_bar.get("time"),
            "freshness": freshness,
            "age_hours": round(age_hours, 2) if age_hours is not None else None,
        })
        return out
    except Exception:
        return dict(_EMPTY)
