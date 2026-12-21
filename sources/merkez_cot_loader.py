# sources/merkez_cot_loader.py
"""MERKEZ cme_cot_raw_export.json'u okuyup CTA ERHAN evidence.db'sine yazar."""
from __future__ import annotations

import os
import json
import hashlib
from pathlib import Path
from datetime import datetime, timezone

from sources.evidence_pool import global_evidence_pool
from sources.cot_interpreter import interpret
from sources.cot_spread_interpreter import compute_spread_signal

# CTA Terminali'nin (ayrı bir terminal, C:\cta_terminal\) ürettiği dosya --
# terminaller-arası bağımlılık. Docker'da CTA_ERHAN_MERKEZ_COT_EXPORT_PATH
# ile override edilebiliyor (CTA Terminali Docker'a geçene kadar host'taki
# C:\cta_terminal\ klasörü bind-mount ile okunacak), tanımsızsa native
# fallback.
MERKEZ_EXPORT = Path(os.environ.get(
    "CTA_ERHAN_MERKEZ_COT_EXPORT_PATH",
    r"C:\cta_terminal\cme_cot_raw_export.json",
))


def _stable_evidence_id(product: str, as_of_date: str) -> str:
    base = f"merkez_cot|{product}|{as_of_date}"
    digest = hashlib.sha256(base.encode("utf-8")).hexdigest()[:24]
    return f"EV_MERKEZ_COT_{digest}"


def _safe_get(d, *keys, default=None):
    for k in keys:
        if isinstance(d, dict) and k in d:
            return d[k]
    return default


# CTA_ERHAN_DX_ALIAS_V1 (Reis onayli): CTA Terminali'nin export'u USD
# Endeksi'ni "DXY" anahtari altinda yaziyor (CTA Terminali'nin kendi
# sembol sozlesmesi), ama CTA ERHAN'in CFTC adaptoru (sources/adapters/
# cftc_cot.py::PRODUCT_TO_CFTC_MARKET) "DX" kodunu kullaniyor. CTA
# Terminali'nin export dosyasina DOKUNULMADAN -- sadece burada, okuma
# aninda anahtar CTA ERHAN'in kendi koduna cevriliyor. YENI bir veri
# UYDURULMUYOR, zaten var olan DXY/USD Endeksi verisi artik dogru urun
# koduyla (DX) evidence'a yaziliyor.
EXPORT_CODE_ALIAS = {"DXY": "DX"}


def load_merkez_snapshot(path=None) -> int:
    src = Path(path) if path else MERKEZ_EXPORT
    if not src.is_file():
        print(f"[MERKEZ_COT] Dosya yok: {src}")
        return 0

    with src.open("r", encoding="utf-8") as f:
        export = json.load(f)

    symbols = export.get("symbols", {})
    if not symbols:
        print("[MERKEZ_COT] symbols bos.")
        return 0

    added = 0
    total = 0

    for raw_code, entry in symbols.items():
        code = EXPORT_CODE_ALIAS.get(raw_code, raw_code)  # CTA_ERHAN_DX_ALIAS_V1
        observations = entry.get("weekly_observations", [])
        if not observations:
            continue

        report_type = entry.get("report_type", "TFF")
        # EKLENDI (2026-12-08, Reis talebi -- Futures Only/Combined secimi):
        # MERKEZ'in export'una yeni yazmaya basladigi alan, sadece okunup
        # metadata'ya tasiniyor -- hicbir secim/hesap burada YAPILMAZ (secim
        # zaten MERKEZ tarafinda, cftc_adapter.py'de yapildi).
        report_variant = entry.get("report_variant", "FUTURES_ONLY")
        market_name = entry.get("market_and_exchange_names", "")

        # DUZELTME (2026-11-12, Reis'in "COT ekstremite/gercek yuzdelik
        # dilim" talebi): ESKIDEN bu dongu SADECE observations[0]'i (en
        # guncel hafta) evidence olarak YAZIYORDU -- observations[1..]
        # (MERKEZ'in kendi penceresindeki ONCEKI haftalar) SADECE momentum
        # hesaplamasi icin OKUNUYOR, evidence'a hic YAZILMIYORDU. Bu da her
        # calistirmada MERKEZ'den zaten gelen gercek tarihsel veriyi copa
        # atiyordu -- ekstremite/yuzdelik-dilim hesaplamasi (bkz.
        # sources/cot_extremity.py) icin BUNA ihtiyacimiz var. Artik
        # MERKEZ'in penceresindeki TUM gozlemleri evidence_pool'a yaziyoruz
        # -- ayni stabil evidence_id (kod+tarih) sayesinde INSERT OR IGNORE
        # zaten tekrar-yazimi ENGELLIYOR, hicbir satir fazladan/duplicate
        # olmaz. Boylece evidence.db, MERKEZ'in kendi kayan penceresinin
        # OTESINDE, GORDUGU HER HAFTAYI SONSUZA KADAR biriktiren kendi
        # tarihsel arsivimiz haline gelir (MERKEZ bir haftayi penceresinden
        # dusurse bile, biz onu zaten evidence.db'ye yazmis oluruz).
        for i, obs in enumerate(observations):
            prev_obs = observations[i + 1] if i + 1 < len(observations) else None
            prev_categories = prev_obs.get("categories", {}) if prev_obs else None

            as_of = obs.get("as_of_date") or entry.get("as_of_date") or ""
            if not as_of:
                continue
            categories = obs.get("categories", {})
            oi = _safe_get(obs, "open_interest", default=entry.get("open_interest"))
            # EKLENDI (2026-12-16, Yapisal COT/Konsantrasyon/Akis modulu --
            # Overlap Index metrigi icin): MERKEZ'in export'unda rapor-
            # seviyesinde zaten VAR olan "traders_total" alani eskiden
            # metadata'ya TASINMIYORDU (sadece categories ici traders_long/
            # short/spread taniniyordu). Yeni bir alan UYDURULMADI -- sadece
            # zaten var olan kaynaktan okunup metadata'ya EKLENIYOR.
            traders_total = _safe_get(obs, "traders_total", default=entry.get("traders_total"))
            # EKLENDI (2026-12-16, Reis talebi -- "eksik kalanlari da
            # yapalim", Top4/Top8 Yogunlasma Oranlari): MERKEZ'in
            # cftc_adapter.py'sine (canli CFTC Socrata API'den dogrulanmis
            # conc_* alanlariyla) yeni eklenen "concentration" alani --
            # ayni traders_total yontemiyle, zaten var olan kaynaktan
            # okunup metadata'ya TASINIYOR. MERKEZ henuz guncellenmemisse
            # (eski export formati) sessizce None doner, UYDURULMAZ.
            concentration = _safe_get(obs, "concentration", default=entry.get("concentration"))

            interp = interpret(categories, report_type=report_type, prev_categories=prev_categories)
            # EKLENDI (2026-12-08, Reis'in "boyle mi olmasi lazimdi" bulgusu
            # sonrasi): app.py'nin "Spread / Net-OI Gostergesi" ve "Spread
            # Haftalik Trend" bolumleri metadata["spread_interpreter"]
            # anahtarini okuyor, ama bu anahtar hic yazilmiyordu -- her iki
            # bolum de her zaman "Veri Yok" gosteriyordu. sources/
            # cot_spread_interpreter.py zaten bu hesabi yapan fonksiyonu
            # (compute_spread_signal) icerdigi icin burada YENI bir
            # esik/format UYDURULMUYOR, sadece zaten var olan prev_categories/
            # oi ile cagriliyor.
            oi_prev = _safe_get(prev_obs, "open_interest") if prev_obs else None
            # GENISLETME (2026-12-08, Reis'in ucuncu COT-Spread metni --
            # "eksikleri eksiksiz uygula" talebi): product/report_date artik
            # veriliyor ki cot_spread_interpreter.py icindeki 8 yeni analiz
            # (grup odagi, duygu analizi, spread-to-net trendi, roll-over
            # baglami, whale kontrolu, unwinding siniflandirmasi, 0DTE
            # stratejisi, spread ekstremitesi) de HESAPLANSIN -- eskiden bu
            # iki parametre verilmedigi icin o alanlar hep bos kaliyordu.
            spread_interp = compute_spread_signal(
                categories,
                report_type=report_type,
                prev_categories=prev_categories,
                oi_now=oi,
                oi_prev=oi_prev,
                product=code,
                report_date=as_of,
            )

            lines = [f"CFTC {report_type}/{report_variant} | {code} | {as_of}"]
            if market_name:
                lines.append(f"Market: {market_name}")
            lines.append(f"Open Interest: {oi}")
            for cat_name, cat in categories.items():
                lines.append(f"  {cat_name}: L={cat.get('long')} S={cat.get('short')} Net={cat.get('net')}")
            lines.append(f"Yon: {interp['cot_yon']} | Momentum: {interp['momentum']} | Konsensus: {interp['consensus']}")
            lines.append(f"Non-Reportable: {interp['non_reportable']}")
            content = "\n".join(lines)

            primary_data = categories.get("LEVERAGED_FUNDS") or categories.get("MANAGED_MONEY") or {}

            # MADDE23_HARD_LOCK_VARIANT_V1 (Fail-Closed, 2. parca, Reis onayli):
            # _stable_evidence_id() KASITLI OLARAK degistirilmedi (report_variant'i
            # hash'e katmak gecmis evidence_id'leri kirardi) -- bunun yerine, bu
            # evidence_id icin DAHA ONCE kayitli olan report_variant ile SIMDI
            # gelen report_variant farkliysa (ornek: ayni urun+hafta icin bir
            # onceki yuklemede FUTURES_ONLY, simdi COMBINED gelmis), bu "sessiz
            # ezilme" riskini metadata'ya "variant_conflict" olarak isaretliyoruz.
            # calculate_signal() bunu okuyup HARD_LOCK/BEKLE'ye donduruyor. YENI
            # bir ID semasi/esik UYDURULMADI -- sadece var olan karsilastirma.
            _onceki_kayit = global_evidence_pool.get_by_evidence_id(_stable_evidence_id(code, as_of))
            _onceki_variant = ((_onceki_kayit or {}).get("metadata") or {}).get("report_variant")
            variant_conflict = bool(_onceki_variant) and _onceki_variant != report_variant

            metadata = {
                "report_date": as_of,
                "report_type": report_type,
                "report_variant": report_variant,
                "variant_conflict": variant_conflict,
                "market": market_name,
                "open_interest": oi,
                "traders_total": traders_total,
                "concentration": concentration,
                "categories": categories,
                "interpreter": interp,
                "spread_interpreter": spread_interp,
                # FAZ_A_1_CTA_PROXY_SPREAD_V1 (Reis onayli, Faz A madde 1 -- 17
                # urun Spread "Veri Yok" kok nedeni): primary_data (LEVERAGED_FUNDS
                # veya MANAGED_MONEY, rapor tipine gore zaten dogru secilmis) icinde
                # spread/traders_spread HER ZAMAN mevcuttu (canli teshisle dogrulandi:
                # GC/SI/CL/ZS/ZM icin MANAGED_MONEY altinda, ES/6B/6C/RTY/DXY icin
                # LEVERAGED_FUNDS altinda) ama buraya hic KOPYALANMIYORDU --
                # cot_spread_interpreter.py::compute_spread_signal() bu iki alani
                # okuyamayinca used_metric="VERI_YOK" donuyordu. Yeni bir alan/esik
                # UYDURULMADI -- sadece zaten var olan primary_data kaynagindan
                # okunup tasiniyor (yoksa None kalir, fail-closed).
                "cta_proxy": {
                    "long": primary_data.get("long", 0),
                    "short": primary_data.get("short", 0),
                    "net": interp["net_by_category"].get(interp["primary_category"], 0),
                    "change_net": interp["change_by_category"].get(interp["primary_category"], 0),
                    "spread": primary_data.get("spread"),
                    "traders_spread": primary_data.get("traders_spread"),
                },
                "provenance": {
                    "publisher": "CFTC",
                    "via": "MERKEZ_KAYNAK",
                    "retrieved_at": datetime.now(timezone.utc).isoformat(),
                },
            }
            _write_to_evidences_table(code, as_of, report_type, market_name, categories, interp, content, oi)
            evidence_id = _stable_evidence_id(code, as_of)
            record = {
                "evidence_id": evidence_id,
                "product": code.upper().strip(),
                "source_id": "SRC_COT_MERKEZ",
                "source_type": "COT",
                "publisher": "CFTC",
                "author": "",
                "published_at": as_of,
                "ingested_at": datetime.now(timezone.utc).isoformat(),
                "title": f"CFTC COT (MERKEZ) | {code} | {as_of}",
                "content": content,
                "canonical_url": "https://publicreporting.cftc.gov/",
                "metadata": metadata,
            }

            total += 1
            # SKIP_UNCHANGED_COT_WRITE_V1 (2026-12-19, Reis onayli, P0 Madde 2 -- "COT skoru 5
            # dakikada degisiyor" -- gecici ara-onlem): ESKIDEN bu kayit,
            # icerigi gercekten degismis olsun olmasin HER load_merkez_
            # snapshot() cagrisinda (app.py her COT RAPORU render'inda bunu
            # kosulsuz cagiriyor) INSERT OR REPLACE ile DB'ye yeniden
            # yaziliyordu. calculate_signal()'in COT skoru bu kaydin
            # metadata'sindan BIREBIR turetildigi icin (core/signal_engine.py
            # ::_get_cot_data), kaynak export dosyasi ayni haftaya ait KUCUK
            # bir duzeltmeyle yeniden yazildiginda skor da sessizce kayiyordu
            # -- Reis'in gozlemledigi 5 dakikalik drift'in mekanizmasi buydu.
            # YENI bir esik/formul ICAT EDILMEDI -- sadece "ayni evidence_id
            # icin skor hesabina giren alanlar (content + provenance DISINDAKI
            # metadata) gercekten degisti mi" kontrolu eklendi; degismediyse
            # DB'ye tekrar yazilmiyor. Asil/kalici cozum (snapshot_id ile
            # sabitleme) planin 21-22. maddelerinde -- bu sadece P0
            # asamasindaki ara-onlem.
            existing = global_evidence_pool.get_by_evidence_id(evidence_id)
            icerik_degisti = True
            if existing is not None:
                eski_meta = dict(existing.get("metadata") or {})
                eski_meta.pop("provenance", None)
                yeni_meta = dict(metadata)
                yeni_meta.pop("provenance", None)
                if (existing.get("content") == content
                        and json.dumps(eski_meta, sort_keys=True, ensure_ascii=False)
                            == json.dumps(yeni_meta, sort_keys=True, ensure_ascii=False)):
                    icerik_degisti = False

            if icerik_degisti:
                before = global_evidence_pool.count(code)
                global_evidence_pool.add_evidence(record)
                after = global_evidence_pool.count(code)
                if after > before:
                    added += 1

    print(f"[MERKEZ_COT] Islendi: {total} urun-hafta kombinasyonu | Yeni: {added}")
    return added


def _write_to_evidences_table(code, as_of, report_type, market_name, categories, interp, content, oi):
    """Radar (synthesis) icin evidences tablosuna da yaz."""
    import sqlite3
    db_path = Path(os.environ.get(
        "CTA_ERHAN_PROJECT_ROOT",
        r"C:\Users\erhan\Desktop\CTA ERHAN PYTHON DOSYASI\erhan_proje\erhan",
    )) / "data" / "evidence.db"
    signal = interp.get("primary_signal", "NEUTRAL")
    if "BULLISH" in signal:
        direction = "BULLISH"
    elif "BEARISH" in signal:
        direction = "BEARISH"
    else:
        direction = "NEUTRAL"

    net = interp.get("net_by_category", {}).get(interp.get("primary_category", ""), 0)
    ev_id = f"merkez_cot_{code}_{as_of}".replace("-", "_")
    claim = f"{report_type} {code}: {interp.get('primary_category')} net={net}"

    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS evidences (
                evidence_id TEXT PRIMARY KEY,
                source_type TEXT NOT NULL,
                source_name TEXT NOT NULL,
                source_document_id TEXT NOT NULL,
                asset_code TEXT NOT NULL,
                direction TEXT NOT NULL,
                claim_text TEXT NOT NULL,
                supporting_text TEXT,
                published_at TEXT NOT NULL,
                ingested_at TEXT NOT NULL,
                extraction_confidence REAL NOT NULL DEFAULT 0.0,
                source_url TEXT
            )
        """)
        conn.execute("""
            INSERT OR REPLACE INTO evidences (
                evidence_id, source_type, source_name, source_document_id,
                asset_code, direction, claim_text, supporting_text,
                published_at, ingested_at, extraction_confidence, source_url
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            ev_id, "COT", "CFTC COT (MERKEZ)", as_of, code,
            direction, claim, content[:500], as_of,
            datetime.now(timezone.utc).isoformat(), 0.9,
            "https://publicreporting.cftc.gov/",
        ))
        conn.commit()
    finally:
        conn.close()


if __name__ == "__main__":
    load_merkez_snapshot()