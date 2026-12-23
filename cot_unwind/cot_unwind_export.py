# -*- coding: utf-8 -*-
"""
cot_unwind/cot_unwind_export.py
================================
COT Pozisyon Cozulmesi (Unwind) Motoru -- FAZ 4: Serialization + audit-zinciri
baglama katmani.

KAPSAM (dar ve kesin): bu dosya SADECE iki sey yapar --
  1) unwind_detector.detect()'in urettigi UnwindDetectionResult nesnelerini
     audit_writer.py'nin (Faz 2) append-only JSONL hash zincirine EKLER ve
     zincirden donen chain_prev_hash/chain_hash'i, contracts.py'nin
     FROZEN SymbolUnwindAdjustment'ina dataclasses.replace() ile (yeni bir
     nesne olusturarak -- frozen dataclass'in KENDISI asla mutate edilmez)
     geri yazar.
  2) Sonucu, Kokboru'nun (readers/cta_unwind_reader.py) ve CTA Terminali'nin
     (cta_unwind_cme_adapter.py) okuyacagi tek bir JSON dosyasina
     (cot_unwind_export.json) serialize eder -- cta_terminal/cta_synthesis_
     export.py'nin FAZ7'deki felsefesiyle AYNI: "SADECE serialization, YENI
     bir iş mantığı/skor/esik İCAT ETMEZ".

KAPSAM DISI (bilinçli, bu dosyada YOK): hangi sembollerin ne zaman
islenecegi, CotOiSeries/CotBreakdown/DailyExchangeOiSeries/haftalik
deltalerin GERCEK veriden (evidence.db, cme_oi_loader.py, cot_weekly_
history.json) nasil toplanacagi -- bu, Faz 4 teslimati SONRASI icin
ACIKCA BIRAKILAN, Reis'in onayini bekleyen bir orkestrasyon/dongu
sorusudur (bkz. Faz 4 raporundaki "tekil risk notu"). Bu dosya SADECE,
o orkestrasyon ne zaman yazilirsa yazilsin, onun TEK cagiracagi iki
fonksiyonu (finalize_with_audit_chain, write_export) saglar.

DOKUNULMAYAN YERLER: contracts.py/unwind_detector.py/audit_writer.py'nin
sozlesmeleri/mantigi DEGISTIRILMEDI (sadece cagrildi). Tulpar'a ait
hicbir modul import edilmez.
"""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Mapping, Optional, Sequence

from contracts import ContractValidationError, SymbolUnwindAdjustment
from unwind_detector import UnwindDetectionResult
from audit_writer import append_record


class ExportError(ContractValidationError):
    """Export/audit-baglama asamasinda fail-closed hata."""


def _adjustment_audit_payload(adjustment: SymbolUnwindAdjustment) -> Mapping[str, object]:
    """append_record()'a verilecek payload -- adjustment'in KENDI
    inputs_hash'i (unwind_detector.py'nin detect() cagrisinda ONCEDEN
    hesaplanmis, detection-girdilerinin kanonik hash'i) dahil, TUM
    karar alanlari. chain_prev_hash/chain_hash BILEREK DISARIDA
    birakildi -- onlar HENUZ bu asamada yoklar (audit zincirine
    eklenince append_record() tarafindan URETILECEKLER), payload'a
    simdiden eklenirse circular/anlamsiz olurdu."""
    return {
        "symbol": adjustment.symbol,
        "regime": adjustment.regime,
        "evidence_completeness": adjustment.evidence_completeness,
        "calibration_status": adjustment.calibration_status,
        "freshness_state": adjustment.freshness_state,
        "unwind_score": adjustment.unwind_score,
        "adjustment_type": adjustment.adjustment_type,
        "reason_codes": tuple(sorted(rc.value for rc in adjustment.reason_codes)),
        "detector_inputs_hash": adjustment.inputs_hash,
        "evidence_only_note": adjustment.evidence_only_note,
    }


def finalize_with_audit_chain(
    result: UnwindDetectionResult, audit_path: str
) -> UnwindDetectionResult:
    """Tek bir UnwindDetectionResult'i audit_writer.py'nin append-only
    JSONL hash zincirine EKLER (var olan hicbir satira DOKUNMADAN,
    SADECE yeni bir satir ekler -- bkz. audit_writer.append_record())
    ve donen chain_prev_hash/chain_hash'i, YENI bir SymbolUnwindAdjustment
    (dataclasses.replace -- contracts.py'nin frozen=True kuralina
    SAYGILI, orijinal nesne DEGISTIRILMEZ) icine tasir.

    Fail-closed: append_record() bir AuditWriteError firlatirsa (ör.
    kilit alinamadi, son satir bozuk) burada YUTULMAZ -- cagiran taraf
    bu sembol icin export URETMEMELI/eski degeri KORUMALI, sessizce
    chain_hash=None ile devam ETMEMELI (zincir bir kez kirilirsa
    SESSIZCE 'audit yok' durumuna dusulemez)."""
    record = append_record(audit_path, _adjustment_audit_payload(result.adjustment))
    finalized_adjustment = replace(
        result.adjustment,
        chain_prev_hash=record["chain_prev_hash"],
        chain_hash=record["chain_hash"],
    )
    return replace(result, adjustment=finalized_adjustment)


def finalize_all_with_audit_chain(
    results: Sequence[UnwindDetectionResult], audit_path: str
) -> List[UnwindDetectionResult]:
    """Birden fazla sonucu, VERILEN SIRAYLA (zincir sirasi onemli --
    her birinin chain_prev_hash'i bir ONCEKININ chain_hash'idir) audit
    zincirine ekler. Sembol sirasi cagiran tarafin sorumlulugundadir
    (bu fonksiyon SIRALAMA/DEDUP YAPMAZ, oldugu gibi isler)."""
    return [finalize_with_audit_chain(r, audit_path) for r in results]


def _json_safe(value: object) -> object:
    """Enum -> .value, tuple -> list, None/str/float/bool/int oldugu
    gibi. Baska bir tip gelirse (icat edilmemis/beklenmeyen) fail-closed
    ExportError firlatir -- sessizce str(value) ile SIFRE/ANLAMSIZLASTIRILMAZ."""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if hasattr(value, "value"):  # Enum
        return value.value
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    raise ExportError(f"JSON'a guvenle cevrilemeyen tip: {type(value)!r} (deger={value!r})")


def build_export_payload(
    results: Sequence[UnwindDetectionResult],
    generated_at: Optional[datetime] = None,
) -> dict:
    """Finalize edilmis (audit zincirine BAGLANMIS -- chain_hash dolu
    olmasi BEKLENMEZ ama varsa TASINIR) UnwindDetectionResult listesini,
    Kokboru/CTA Terminali'nin okuyacagi JSON semasina cevirir. SADECE
    serialization -- hicbir yeni skor/esik/karar URETMEZ (cta_synthesis_
    export.py/FAZ7 ile AYNI felsefe)."""
    generated_at = generated_at or datetime.now(timezone.utc)
    if generated_at.tzinfo is None:
        raise ExportError("generated_at timezone-aware olmali (naive kabul edilmez)")

    symbols: dict = {}
    for r in results:
        a = r.adjustment
        symbols[a.symbol] = {
            "symbol": a.symbol,
            "regime": _json_safe(a.regime),
            "evidence_completeness": _json_safe(a.evidence_completeness),
            "calibration_status": _json_safe(a.calibration_status),
            "freshness_state": _json_safe(a.freshness_state),
            "unwind_score_adjustment": a.unwind_score,
            "adjustment_type": _json_safe(a.adjustment_type),
            "reason_codes": _json_safe(a.reason_codes),
            "market_unwind_detected": r.market_unwind_detected,
            "institutional_unwind_confirmed": r.institutional_unwind_confirmed,
            "evidence_only_note": a.evidence_only_note,
            "inputs_hash": a.inputs_hash,
            "chain_prev_hash": a.chain_prev_hash,
            "chain_hash": a.chain_hash,
        }

    return {
        "schema_version": "1.0",
        "generated_at": generated_at.isoformat(),
        "symbols": symbols,
    }


def write_export(payload: Mapping[str, object], out_path: str) -> None:
    """payload'u out_path'e ATOMIK (temp-dosya + os.replace) ve fsync'li
    yazar -- okuyan taraf (Kokboru/CTA Terminali) ASLA yarim-yazilmis bir
    dosya GORMEZ. audit_writer.py'nin kendi fsync disiplinine PARALEL,
    AYNI dikkat (ama tek dosya, hash-zinciri YOK -- bu sadece bir
    export/mirror, append-only log DEGIL)."""
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, sort_keys=True, ensure_ascii=False, indent=2)

    fd, tmp_name = tempfile.mkstemp(
        dir=str(out.parent), prefix=out.name + ".", suffix=".tmp"
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_name, str(out))
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
