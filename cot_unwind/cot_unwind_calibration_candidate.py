# cot_unwind/cot_unwind_calibration_candidate.py
"""FAZ 5 SONRASI -- cme_oi_history.json BAGLANMADAN, SADECE mevcut
haftalik COT eksenleriyle (managed_money_net_change, cot_oi_change)
kalibrasyon ANALIZI + config/unwind_thresholds.json icin ADAY (DRAFT)
esik taslagi.

NE YAPMAZ (kesin sinirlar):
  - config/unwind_thresholds.json'a DOKUNMAZ (hala tamamen null/
    UNCALIBRATED kalir). Aday degerler AYRI bir dosyaya
    (config/unwind_thresholds_candidate_PROXY.json) yazilir -- bu dosya
    unwind_detector.load_thresholds() tarafindan ASLA otomatik
    OKUNMAZ, sadece bu scriptin KENDI karsilastirma dry-run'inda
    manuel olarak verilir.
  - cot_unwind_export.json uretmez, audit zincirine kayit eklemez
    (finalize_and_export() hic cagrilmaz).
  - cme_oi_loader.py/contracts.py/sources/cot_interpreter.py/
    cta_cot_cme_adapter.py/cta_data_quality.py'ye dokunmaz/import etmez
    (cot_unwind_runner.py'nin KENDI izolasyonunu miras alir).

TEK KRITIK BULGU (asagidaki analiz BUNU ampirik olarak KANITLAR):
  contracts.py::resolve_evidence_completeness() -- kilitli, degistirilemez
  -- FULL ve MARKET_ONLY icin HER IKISI de daily_oi (gunluk borsa OI,
  cme_oi_history.json'dan gelir) ZORUNLU kilar: "has_daily = daily_oi is
  not None" olmadan sonuc HER ZAMAN NONE'dur. unwind_detector.py::
  _classify_regime()'in ILK satiri da evidence_completeness==NONE ise
  HICBIR ESIGE BAKMADAN direkt UNDETERMINED doner. Yani: cme_oi_history
  baglanmadan, config/unwind_thresholds.json'a HANGI SAYI yazilirsa
  yazilsin, detect()'in urettigi regime/unwind_score HICBIR SEKILDE
  DEGISMEZ -- esik doldurmak su an FONKSIYONEL OLARAK ETKISIZDIR. Bu
  script bunu, gercek 26 sembol uzerinde CALISTIRIP KANITLAR (asagidaki
  karsilastirma tablosu).

Calistirma:
    cd C:\\Users\\erhan\\cta-erhan-terminal\\cot_unwind
    python cot_unwind_calibration_candidate.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Dict, List, Optional

_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE))

import cot_unwind_runner as runner

EXCLUDED_MICRO_CONTRACTS = ("MCL", "MES", "MGC", "MNQ")
CANDIDATE_OUT_PATH = str(_HERE / "config" / "unwind_thresholds_candidate_PROXY.json")


def _percentile(data: List[float], p: float) -> Optional[float]:
    if not data:
        return None
    data = sorted(data)
    k = (len(data) - 1) * p
    f = int(k)
    c = min(f + 1, len(data) - 1)
    if f == c:
        return data[f]
    return data[f] + (data[c] - data[f]) * (k - f)


def _consecutive_deltas(history: list, field_path) -> List[float]:
    """history'deki ARDISIK her hafta ciftinin (i, i+1 -- en-yeni-once
    sirali) farkini doner. Eksik/None alanlar SESSIZCE ATLANIR (0.0
    UYDURULMAZ, sadece o cift listeye hic GIRMEZ)."""
    out = []
    for i in range(len(history) - 1):
        a, b = history[i], history[i + 1]
        av = field_path(a)
        bv = field_path(b)
        if isinstance(av, (int, float)) and not isinstance(av, bool) and isinstance(bv, (int, float)) and not isinstance(bv, bool):
            out.append(float(av) - float(bv))
    return out


def analyze_distribution(symbol_map_path: str, weekly_history_path: str):
    symbol_map = runner._load_symbol_map(symbol_map_path)
    weekly = runner._load_weekly_history(weekly_history_path)
    targets = sorted(s for s in symbol_map if s not in EXCLUDED_MICRO_CONTRACTS)

    per_symbol = {}
    all_mm, all_oi = [], []
    for s in targets:
        hist = weekly.get(s, [])
        mm = _consecutive_deltas(hist, lambda x: (x.get("cta_proxy") or {}).get("net"))
        oi = _consecutive_deltas(hist, lambda x: x.get("open_interest"))
        per_symbol[s] = {"managed_money_net_change": mm, "cot_oi_change": oi, "hafta_sayisi": len(hist)}
        all_mm.extend(mm)
        all_oi.extend(oi)

    def _summary(data):
        absd = [abs(x) for x in data]
        if not absd:
            return {"n": 0, "min": None, "p25": None, "medyan": None, "p75": None, "max": None}
        return {
            "n": len(absd),
            "min": min(absd),
            "p25": _percentile(absd, 0.25),
            "medyan": _percentile(absd, 0.5),
            "p75": _percentile(absd, 0.75),
            "max": max(absd),
        }

    return {
        "sembol_sayisi": len(targets),
        "semboller": targets,
        "disarida_kalan_mikro_kontratlar": list(EXCLUDED_MICRO_CONTRACTS),
        "managed_money_net_change_ozet": _summary(all_mm),
        "cot_oi_change_ozet": _summary(all_oi),
        "per_symbol": per_symbol,
    }


def print_distribution_report(report: dict) -> None:
    print(f"Islenen sembol sayisi: {report['sembol_sayisi']} (disarida: {report['disarida_kalan_mikro_kontratlar']})")
    print()
    for label, key in (("managed_money_net_change", "managed_money_net_change_ozet"), ("cot_oi_change", "cot_oi_change_ozet")):
        s = report[key]
        print(f"--- {label} (|degisim|, tum semboller/ardisik hafta ciftleri birlesik) ---")
        print(f"  gozlem sayisi: {s['n']}  min: {s['min']}  p25: {s['p25']}  medyan: {s['medyan']}  p75: {s['p75']}  max: {s['max']}")
    print()
    print("Sembol bazli olcek (sira: managed_money_net_change |max|, kucukten buyuge):")
    rows = []
    for sym, d in report["per_symbol"].items():
        mm = [abs(x) for x in d["managed_money_net_change"]]
        oi = [abs(x) for x in d["cot_oi_change"]]
        rows.append((sym, d["hafta_sayisi"], max(mm) if mm else None, max(oi) if oi else None))
    rows.sort(key=lambda r: (r[2] is None, r[2]))
    print(f"  {'SEMBOL':<6} {'HAFTA':<6} {'MAX|MM_NET_CHANGE|':<20} {'MAX|OI_CHANGE|':<16}")
    for sym, n, mm_max, oi_max in rows:
        print(f"  {sym:<6} {n:<6} {str(mm_max):<20} {str(oi_max):<16}")
    print()
    mm_vals = [r[2] for r in rows if r[2] is not None]
    oi_vals = [r[3] for r in rows if r[3] is not None]
    if mm_vals and oi_vals:
        print(
            f"  OLCEK UYARISI: managed_money_net_change en kucuk/en buyuk sembol orani "
            f"~{max(mm_vals)/min(mm_vals):.0f}x, cot_oi_change ~{max(oi_vals)/min(oi_vals):.0f}x -- "
            f"TEK bir global (sembol-basi degil) min_significant_oi_change esigi, kucuk/buyuk "
            f"piyasalar arasinda ESIT DUYARLILIKTA CALISMAZ."
        )


def build_per_symbol_overrides(report: dict) -> dict:
    """EKLENDI (2026-12-23, Reis onayli): her sembolun KENDI haftalik
    |managed_money_net_change| medyanini o sembolun min_significant_oi_
    change ADAYI yapar -- boylece tek bir GLOBAL (karistirilmis) esik
    yerine, her piyasa KENDI olcegine gore degerlendirilir (bkz. yukaridaki
    OLCEK UYARISI). Veri yoksa (0 gozlem) o sembol icin HICBIR OVERRIDE
    yazilmaz (global fallback'a dusmesi icin, 0/None UYDURULMAZ).
    squeeze_magnitude_multiplier KASITLI OLARAK sembol-basi degil --
    zaten (sembol-basi) min_significant_oi_change'in bir KATI olarak
    uygulandigi icin olcek sorunu taban degerde cozulunce bu oran ayrica
    sembol-basi olmaya ihtiyac duymaz."""
    overrides = {}
    for sym, d in report["per_symbol"].items():
        mm = [abs(x) for x in d["managed_money_net_change"]]
        if not mm:
            continue
        medyan = _percentile(mm, 0.5)
        if medyan is None:
            continue
        overrides[sym] = {"min_significant_oi_change": round(medyan, 1)}
    return overrides


def print_per_symbol_overrides(overrides: dict) -> None:
    print("\n=== SEMBOL-BASI ADAY min_significant_oi_change (KENDI medyanindan) ===")
    print(json.dumps(overrides, indent=2, ensure_ascii=False))


def build_candidate_thresholds(report: dict) -> dict:
    """Aday (DRAFT) esik seti. YAZILDIGI dosya (config/unwind_thresholds_
    candidate_PROXY.json) unwind_detector.load_thresholds() tarafindan
    ASLA otomatik okunmaz -- SADECE bu scriptin kendi karsilastirma dry-
    run'inda elle verilir. Reis'in ACIK onayi olmadan gercek config/
    unwind_thresholds.json'a KOPYALANMAMALIDIR."""
    mm = report["managed_money_net_change_ozet"]
    return {
        "schema_version": "1.0",
        "calibration_status": "PROXY",
        "calibration_note": (
            "ADAY/DRAFT -- gercek config/unwind_thresholds.json DEGIL. SADECE "
            "managed_money_net_change/cot_oi_change (haftalik COT eksenleri) "
            "dagiliminin p25/medyan/p75 degerlerinden turetildi. "
            "evidence_weight_full/evidence_weight_market_only/reward_penalty_scale/"
            "reward_penalty_cap istatistiksel olarak TURETILEMEZ (risk/boyutlandirma "
            "karari) -- burada Kokboru'nun kendi config.py'sindeki ZATEN VAR OLAN "
            "bonus/ceza olcegine (CTA_ALIGNMENT_BONUS=5, COT_ALIGNMENT_BONUS=7, "
            "COT_CONTRADICTION_PENALTY=-12 vb.) CAPA edilerek, YENI bir olcek "
            "UYDURULMADAN onerildi -- bunlar Reis'in ACIK onayi olmadan "
            "KULLANILMAMALIDIR. rollover_window_days takvim/vade verisi olmadan "
            "HALA null -- hicbir aday deger ONERILMEDI."
        ),
        "freshness_fresh_max_hours": None,
        "freshness_stale_max_hours": None,
        "rollover_window_days": None,
        "rollover_note": "cme_oi_history.json baglanmadan days_to_expiry hic saglanmiyor -- bu esik hala ANLAMSIZ, aday deger ONERILMEDI.",
        "min_significant_oi_change": mm["p25"],
        "min_significant_oi_change_note": (
            f"ADAY: managed_money_net_change dagiliminin p25'i ({mm['p25']}) -- "
            f"OLCEK UYARISI icin asagidaki rapora bak, sembol-basi tek bir esigin "
            f"kucuk/buyuk piyasalar arasi tutarsizligi BILEREK KABUL EDILMISTIR."
        ),
        "squeeze_magnitude_multiplier": 3.0,
        "squeeze_magnitude_multiplier_note": (
            "ADAY, istatistiksel DEGIL -- yaygin bir baslangic konvansiyonu (esigin "
            "3 kati). Su an cme_oi_history baglanmadigi icin bu deger FONKSIYONEL "
            "OLARAK ETKISIZ (bkz. dosya docstring'i) -- Reis'in ACIK onayi gerekir."
        ),
        "evidence_weight_full": 1.0,
        "evidence_weight_market_only": 0.5,
        "evidence_weight_note": (
            "ADAY, istatistiksel DEGIL -- FULL/MARKET_ONLY arasinda 2x fark, "
            "Kokboru'nun kendi mevcut filtrelerindeki agirlik oranlariyla TUTARLI "
            "bir baslangic konvansiyonu. Su an evidence_completeness HICBIR sembolde "
            "FULL/MARKET_ONLY olamadigi icin (daily_oi yok) bu deger de FONKSIYONEL "
            "OLARAK ETKISIZ. Reis'in ACIK onayi gerekir."
        ),
        "reward_penalty_scale": 1.0,
        "reward_penalty_cap": 12.0,
        "reward_penalty_note": (
            "ADAY -- cap=12.0, Kokboru'nun config.py'sindeki ZATEN VAR OLAN en "
            "buyuk tekil ceza (COT_CONTRADICTION_PENALTY=-12) ile AYNI olcege "
            "capalandi, YENI bir olcek UYDURULMADI. Reis'in ACIK onayi gerekir."
        ),
    }


def dry_run_comparison(symbols: List[str]) -> List[dict]:
    """AYNI 26 sembolu HEM gercek (kilitli, UNCALIBRATED) esiklerle HEM
    aday (PROXY) esiklerle calistirir -- HICBIR dosyaya YAZMAZ
    (finalize_and_export cagrilmaz). Beklenen/kanitlanacak sonuc: ikisi
    de AYNI (evidence_completeness=NONE erken-cikisi her ikisinde de
    esikleri devre disi birakir)."""
    real_results = runner.run_all(symbols=symbols)  # gercek config/unwind_thresholds.json (hep null)
    candidate_results = runner.run_all(symbols=symbols, thresholds_path=CANDIDATE_OUT_PATH)

    rows = []
    for real, cand in zip(real_results, candidate_results):
        assert real.symbol == cand.symbol
        real_regime = real.detection.regime.value if real.error is None else "HATA"
        cand_regime = cand.detection.regime.value if cand.error is None else "HATA"
        real_score = real.detection.unwind_score if real.error is None else None
        cand_score = cand.detection.unwind_score if cand.error is None else None
        rows.append({
            "symbol": real.symbol,
            "real_regime": real_regime,
            "candidate_regime": cand_regime,
            "real_score": real_score,
            "candidate_score": cand_score,
            "fark_var_mi": (real_regime != cand_regime) or (real_score != cand_score),
        })
    return rows


def print_comparison(rows: List[dict]) -> None:
    print(f"{'SEMBOL':<6} {'GERCEK_REGIME':<16} {'ADAY_REGIME':<16} {'GERCEK_SKOR':<12} {'ADAY_SKOR':<12} {'FARK'}")
    for r in rows:
        print(
            f"{r['symbol']:<6} {r['real_regime']:<16} {r['candidate_regime']:<16} "
            f"{str(r['real_score']):<12} {str(r['candidate_score']):<12} "
            f"{'EVET' if r['fark_var_mi'] else 'yok'}"
        )
    farkli = [r for r in rows if r["fark_var_mi"]]
    print()
    if farkli:
        print(f"UYARI: {len(farkli)} sembolde fark bulundu (beklenmiyordu) -> {[r['symbol'] for r in farkli]}")
    else:
        print(
            "SONUC (kanitlandi): 0/{} sembolde fark YOK -- aday esikler su an TAMAMEN "
            "ETKISIZ. evidence_completeness=NONE erken-cikisi (contracts.py, kilitli) "
            "her iki esik setinde de AYNI UNDETERMINED/None sonucunu uretiyor. "
            "cme_oi_history.json baglanmadan esik doldurmanin pratik bir faydasi YOK.".format(len(rows))
        )


def main() -> int:
    symbol_map_path = runner.DEFAULT_SYMBOL_MAP_PATH
    weekly_history_path = runner.DEFAULT_WEEKLY_HISTORY_PATH

    report = analyze_distribution(symbol_map_path, weekly_history_path)
    print_distribution_report(report)

    candidate = build_candidate_thresholds(report)
    per_symbol = build_per_symbol_overrides(report)
    candidate["per_symbol_overrides"] = per_symbol
    Path(CANDIDATE_OUT_PATH).write_text(json.dumps(candidate, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\n[YAZILDI -- gercek config/unwind_thresholds.json DEGIL, sadece aday taslak] {CANDIDATE_OUT_PATH}")
    print_per_symbol_overrides(per_symbol)

    print("\n=== DRY-RUN KARSILASTIRMA: gercek (UNCALIBRATED) vs aday (PROXY) esikler ===")
    rows = dry_run_comparison(report["semboller"])
    print_comparison(rows)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
