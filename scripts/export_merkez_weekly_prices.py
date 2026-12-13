# scripts/export_merkez_weekly_prices.py
"""
MERKEZ Haftalık Fiyat İhracatı (SADECE Reis'in PC'sinde çalışır)
=============================================================
Reis'in talimatı (2026-12-13): data/merkez_weekly_prices.json dosyasını
artık elle (notepad ile) yazmak yerine, MERKEZ'in kendi ürettiği
merkez_snapshot.json dosyasından OTOMATİK türetmek için.

ÖNEMLİ: Bu script BULUTTA (GitHub Actions) ÇALIŞMAZ ve pipeline'ın bir
parçası DEĞİLDİR -- sadece Reis'in Windows PC'sinde, Windows Task
Scheduler ile haftada bir (Cuma akşamı, bkz. scripts/run_merkez_export.bat)
tetiklenir. Sebep: MERKEZ'in snapshot dosyası sadece PC'de var, bulut
(GitHub Actions) oraya hiçbir zaman doğrudan erişemez -- tek köprü
GitHub'ın kendisi (git push). Yani bu script PC'de üretip push eder,
fetch_weekly_prices.py (bulutta) sadece OKUR.

AKIŞ:
  1. merkez_snapshot.json'daki ("instruments" altında, "KÖK-VADE" anahtarlı,
     örn. "ES-202612") her enstrümandan kök sembolü ve fiyatı çıkarır.
  2. Fiyatı SADECE o kaynak MERKEZ'in KENDİ hesapladığı "freshness": "FRESH"
     etiketine sahipse alır -- yeni bir tazelik eşiği İCAT EDİLMEDİ, MERKEZ'in
     zaten ürettiği etiket kullanılıyor. Fiyat olarak önce "last", o yoksa
     "close" denenir; ikisi de yoksa o kök fail-closed ATLANIR.
  3. data/merkez_weekly_prices.json'u, VAR OLAN kayıtlarla BİRLEŞTİREREK
     (eskiyi sessizce silmeden) yazar.
  4. git add + commit + push yapar (origin main'e).

Format, fetch_weekly_prices.py'deki load_merkez()'in beklediği sözleşmeyle
BİREBİR aynı (bu script o dosyaya dokunmuyor, sadece üretilen çıktı aynı
sözleşmeye uyuyor):
    {"ES": {"price": 6050.25, "as_of": "2026-12-12"}, ...}

Hiçbir fiyat TAHMİN EDİLMEZ veya icat edilmez; MERKEZ snapshot'ında FRESH
bulunamayan kökler için data/merkez_weekly_prices.json'daki eski kayıt
(varsa) olduğu gibi kalır, fetch_weekly_prices.py tarafında zaten
MERKEZ_MAX_YAS_GUN (7 gün) kuralıyla bayatsa otomatik elenir.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

# --- AYARLAR (gerekirse ortam değişkeniyle override edilebilir) ---
SNAPSHOT_PATH = Path(
    os.environ.get(
        "MERKEZ_SNAPSHOT_PATH",
        r"C:\Users\erhan\Downloads\merkez_kaynak_39enstruman\merkez_kaynak_proje\data\merkez_snapshot.json",
    )
)
REPO_DIR = Path(
    os.environ.get("CTA_ERHAN_REPO_DIR", r"C:\Users\erhan\cta-erhan-terminal")
)
OUT_REL_PATH = Path("data") / "merkez_weekly_prices.json"


def _extract_price(inst: dict) -> Optional[tuple]:
    """inst['sources'] içindeki FRESH bir PRICE kaynağından (önce "last",
    yoksa "close") fiyatı ve as_of tarihini (o kaynağın KENDİ zaman
    damgasından) çıkarır. FRESH bir PRICE kaynağı yoksa None döner
    (fail-closed -- bu kök bu çalıştırmada atlanır)."""
    sources = inst.get("sources")
    if not isinstance(sources, dict):
        return None
    # IBKR:PRICE varsa önce onu dene, sonra diğer *:PRICE kaynaklarını
    # (isim sırasına göre, deterministik).
    anahtarlar = sorted(sources.keys(), key=lambda k: (0 if k.startswith("IBKR") else 1, k))
    for key in anahtarlar:
        src = sources.get(key)
        if not isinstance(src, dict):
            continue
        if src.get("data_type") != "PRICE":
            continue
        if src.get("freshness") != "FRESH":
            continue
        data = src.get("data")
        if not isinstance(data, dict):
            continue
        fiyat = data.get("last")
        if fiyat is None:
            fiyat = data.get("close")
        if fiyat is None:
            continue
        ts = src.get("received_at") or src.get("source_timestamp")
        if not ts:
            continue
        try:
            as_of = datetime.fromisoformat(ts).date().isoformat()
        except ValueError:
            continue
        try:
            return float(fiyat), as_of
        except (TypeError, ValueError):
            continue
    return None


def extract_merkez_prices() -> dict:
    if not SNAPSHOT_PATH.exists():
        print(f"[FATAL] MERKEZ snapshot bulunamadı: {SNAPSHOT_PATH}")
        return {}
    try:
        snapshot = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        print(f"[FATAL] MERKEZ snapshot okunamadı: {e}")
        return {}

    instruments = snapshot.get("instruments")
    if not isinstance(instruments, dict):
        print("[FATAL] snapshot['instruments'] bulunamadı/bozuk")
        return {}

    sonuc: dict = {}
    for key, inst in instruments.items():
        if not isinstance(inst, dict):
            continue
        root = key.split("-", 1)[0]
        cikti = _extract_price(inst)
        if cikti is None:
            continue
        fiyat, as_of = cikti
        # Aynı kök için birden fazla enstrüman girişi olabilir (örn.
        # mikro+normal kontrat ayrı anahtarlarsa) -- en taze as_of'u tut.
        onceki = sonuc.get(root)
        if onceki is not None and onceki["as_of"] >= as_of:
            continue
        sonuc[root] = {"price": round(fiyat, 4), "as_of": as_of}
    return sonuc


def main() -> int:
    print("=" * 60)
    print("MERKEZ Haftalık Fiyat İhracatı (PC-lokal)")
    print(f"Zaman     : {datetime.now(timezone.utc).isoformat()}")
    print(f"Snapshot  : {SNAPSHOT_PATH}")
    print(f"Repo      : {REPO_DIR}")
    print("=" * 60)

    yeni = extract_merkez_prices()
    if not yeni:
        print("[UYARI] Hiçbir FRESH fiyat çıkarılamadı -- dosya değiştirilmedi, "
              "commit/push yapılmayacak.")
        return 1

    out_path = REPO_DIR / OUT_REL_PATH
    mevcut = {}
    if out_path.exists():
        try:
            mevcut = json.loads(out_path.read_text(encoding="utf-8"))
            if not isinstance(mevcut, dict):
                mevcut = {}
        except (OSError, json.JSONDecodeError):
            mevcut = {}

    birlesik = dict(mevcut)
    birlesik.update(yeni)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(birlesik, ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    print(f"[OK] {len(yeni)} ürün çıkarıldı -> {out_path}")
    for root, bilgi in sorted(yeni.items()):
        print(f"     {root}: {bilgi['price']}  (as_of={bilgi['as_of']})")

    # --- git add + commit + push ---
    def _calistir(args):
        return subprocess.run(
            args, cwd=str(REPO_DIR), check=True, capture_output=True, text=True
        )

    try:
        _calistir(["git", "add", str(OUT_REL_PATH)])
        durum = subprocess.run(
            ["git", "diff", "--cached", "--quiet"], cwd=str(REPO_DIR)
        )
        if durum.returncode == 0:
            print("[BİLGİ] Önceki push'tan beri değişiklik yok -- commit/push atlandı.")
            return 0
        bugun = datetime.now().strftime("%Y-%m-%d")
        _calistir(["git", "commit", "-m", f"auto: MERKEZ haftalık fiyat güncelleme ({bugun})"])
        _calistir(["git", "push", "origin", "main"])
        print("[OK] commit + push tamamlandı.")
    except subprocess.CalledProcessError as e:
        print(f"[HATA] git komutu başarısız: {e.cmd}")
        print(e.stdout)
        print(e.stderr)
        return 1

    print("=" * 60)
    return 0


if __name__ == "__main__":
    sys.exit(main())
