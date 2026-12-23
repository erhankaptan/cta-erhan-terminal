# -*- coding: utf-8 -*-
"""
cot_unwind/audit_writer.py
=============================
COT Unwind Motoru -- FAZ 2: Append-only hash-zincirli JSONL audit yazici
ve dogrulayicisi.

contracts.py'deki compute_canonical_inputs_hash() ile UYUMLU calisir --
hash ureten mantik burada TEKRAR YAZILMAZ, dogrudan contracts.py'den
cagrilir. Bu modul SADECE bu motora ozel olan ZINCIRLEME (chain_prev_hash
-> chain_hash) ve dosyaya append-only, tek-yazarli, fsync'li yazma/
dogrulama islerini ekler.

TASARIM:
  - Her satir bagimsiz bir JSON nesnesidir (JSONL -- "JSON Lines").
  - Her satir: {"seq", "written_at", "payload", "inputs_hash",
    "chain_prev_hash", "chain_hash"}.
  - chain_hash = compute_canonical_inputs_hash({"chain_prev_hash": ...,
    "inputs_hash": ...}) -- yani bir ONCEKI satirin chain_hash'i ile BU
    satirin inputs_hash'inin DETERMINISTIK birlesimi.
  - Ilk satirda chain_prev_hash = "GENESIS" sabit degeri kullanilir
    (None degil -- None, hash fonksiyonunda "alan yok" ile "bu zincirin
    basi" anlamlarini KARISTIRIR; GENESIS acik bir isarettir).
  - Yazma SADECE append modunda yapilir ("a" degil, "x"/"a" + fsync);
    VAROLAN SATIRLAR ASLA DEGISTIRILMEZ/SILINMEZ -- revizyon gerekiyorsa
    YENI bir satir eklenir (ustteki satiri "gecersiz kilan" bir sonraki
    kayit payload'u icinde acikca belirtilir, dosya seviyesinde HICBIR
    UPDATE/DELETE operasyonu YOKTUR).
  - Tek-yazarli kilit: platformdan bagimsiz (Windows+Linux) calismasi
    icin fcntl/msvcrt yerine ATOMIK dosya olusturma (os.O_CREAT|O_EXCL)
    tabanli bir lock-dosyasi kullanilir -- hem CTA Erhan'in Windows
    gelistirme ortaminda hem Docker/Linux container'da calisir.
  - fsync: her append'ten sonra hem dosyanin kendi file descriptor'u hem
    (mumkunse) icinde bulundugu dizin fsync'lenir -- guc kesintisi/crash
    durumunda yazilan son satirin diske gercekten ulastigindan emin olmak
    icin (yalnizca OS sayfa onbellegine degil).

DOKUNULMAYAN YERLER: contracts.py'nin hash/sozlesme mantigi degistirilmedi,
sadece cagrildi. Tulpar'a ait hicbir modul import edilmez.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Mapping, Optional, Tuple

from contracts import ContractValidationError, compute_canonical_inputs_hash

_GENESIS = "GENESIS"


class AuditWriteError(ContractValidationError):
    """Audit satiri yazilamadiginda (kilit alinamadi, disk hatasi, vb.)."""


class AuditChainCorruptionError(ContractValidationError):
    """verify_audit_chain() bir manipulasyon/tutarsizlik tespit ettiginde,
    cagiran taraf bunu istisna olarak da almak isterse kullanilabilir
    (verify_audit_chain'in kendisi varsayilan olarak istisna FIRLATMAZ,
    bir sonuc nesnesi doner -- bu sinif sadece cagiran tarafin tercih
    ederse kullanabilecegi bir yardimci tiptir)."""


class _FileLock:
    """Atomik dosya-olusturma tabanli, platformdan bagimsiz tek-yazarli
    kilit. fcntl (sadece POSIX) veya msvcrt (sadece Windows) yerine
    os.open(..., O_CREAT|O_EXCL) kullanilir -- bu sistem cagrisi hem
    Linux hem Windows'ta ATOMIKTIR, bu yuzden CTA Erhan'in hem Windows
    gelistirme ortaminda hem Docker/Linux container'da ayni kodla
    calisir."""

    def __init__(self, lock_path: str, timeout_seconds: float = 10.0, poll_interval: float = 0.05):
        self._lock_path = lock_path
        self._timeout = timeout_seconds
        self._poll_interval = poll_interval
        self._acquired = False

    def __enter__(self) -> "_FileLock":
        deadline = time.monotonic() + self._timeout
        while True:
            try:
                fd = os.open(self._lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(fd, str(os.getpid()).encode("ascii"))
                os.close(fd)
                self._acquired = True
                return self
            except FileExistsError:
                if time.monotonic() >= deadline:
                    raise AuditWriteError(
                        f"Audit kilidi alinamadi (baska bir yazici kullaniyor "
                        f"olabilir): {self._lock_path!r}, timeout={self._timeout}s"
                    )
                time.sleep(self._poll_interval)

    def __exit__(self, exc_type, exc, tb) -> None:
        if self._acquired:
            try:
                os.remove(self._lock_path)
            except FileNotFoundError:
                pass


def _fsync_dir(path: Path) -> None:
    """path'in icinde bulundugu DIZININ dosya sistemi girdisini fsync'lemeyi
    DENER (POSIX'e ozgu, ek bir durabilirlik guvencesi).

    DIKKAT -- DUZELTILEN HATA: Bu fonksiyon daha once dosyanin kendisini de
    "rb" (salt-okunur) modunda YENIDEN ACIP fsync'liyordu. Bu, Windows'ta
    HER ZAMAN "Bad file descriptor" (EBADF) ile patlar, cunku Windows'un
    FlushFileBuffers() cagrisi (os.fsync'in Windows'taki karsiligi) tanitici
    uzerinde GENERIC_WRITE erisimi OLMASINI SART KOSAR -- salt-okunur
    acilmis bir tanitida bu erisim yoktur. Dosyanin kendisi zaten
    append_record() icinde, ONU YAZAN (yazma izinli) tanitici uzerinden
    fsync'lenmistir -- burada dosya TEKRAR ACILMAZ, sadece dizin fsync'i
    denenir."""
    if os.name == "nt":
        # Windows ayrica dizin tanitisi (handle) uzerinde fsync'i de
        # DESTEKLEMEZ -- bu yuzden Windows'ta bu adim hic denenmez. Dosyanin
        # kendi fsync'i (append_record icinde, yazma tanitisi uzerinden)
        # zaten asil durabilirlik garantisini saglar; dizin girisi fsync'i
        # SADECE POSIX'e ozgu ek bir guvencedir, atlanmasi fail-closed
        # kuralini ihlal ETMEZ.
        return
    try:
        dir_fd = os.open(str(path.parent), os.O_RDONLY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
    except (OSError, NotImplementedError):
        # POSIX'te de bazi dosya sistemleri (orn. bazi agli/sanal FS'ler)
        # dizin fsync'ini desteklemeyebilir -- bu durumda sadece dosyanin
        # kendi fsync'i ile yetinilir; bu fail-closed bir hata DEGILDIR.
        pass


def _compute_chain_hash(chain_prev_hash: str, inputs_hash: str) -> str:
    return compute_canonical_inputs_hash({
        "chain_prev_hash": chain_prev_hash,
        "inputs_hash": inputs_hash,
    })


def read_last_record(path: str) -> Optional[dict]:
    """Dosyanin son satirini (JSON nesnesi olarak) doner, dosya yoksa/
    bossa None doner. Bozuk (parse edilemeyen) bir son satir varsa
    AuditWriteError firlatir (sessizce yok sayilmaz -- zincirin ucu
    belirsiz birakilamaz)."""
    p = Path(path)
    if not p.is_file() or p.stat().st_size == 0:
        return None
    last_line = None
    with open(p, "r", encoding="utf-8") as f:
        for line in f:
            stripped = line.strip()
            if stripped:
                last_line = stripped
    if last_line is None:
        return None
    try:
        return json.loads(last_line)
    except Exception as exc:
        raise AuditWriteError(
            f"Audit dosyasinin son satiri JSON olarak ayristirilamadi "
            f"({path}): {exc}"
        ) from exc


def append_record(path: str, payload: Mapping[str, object]) -> dict:
    """payload'u, zincire baglanmis YENI bir satir olarak dosyaya EKLER
    (var olan satirlar asla degistirilmez/silinmez). Tek-yazarli kilit +
    fsync ile korunur.

    Donus: yazilan tam satir (dict olarak) -- seq, written_at, payload,
    inputs_hash, chain_prev_hash, chain_hash alanlarini icerir."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    lock_path = str(p) + ".lock"

    with _FileLock(lock_path):
        last = read_last_record(path)
        prev_chain_hash = last["chain_hash"] if last is not None else _GENESIS
        seq = (last["seq"] + 1) if last is not None else 0

        inputs_hash = compute_canonical_inputs_hash(dict(payload))
        chain_hash = _compute_chain_hash(prev_chain_hash, inputs_hash)

        record = {
            "seq": seq,
            "written_at": datetime.now(timezone.utc).isoformat(),
            "payload": json.loads(json.dumps(
                dict(payload), sort_keys=True,
                default=lambda o: o.value if hasattr(o, "value") else str(o),
            )),
            "inputs_hash": inputs_hash,
            "chain_prev_hash": prev_chain_hash,
            "chain_hash": chain_hash,
        }

        line = json.dumps(record, sort_keys=True, separators=(",", ":"))
        # 'a' modu POSIX'te append-atomik garantisi verir (O_APPEND);
        # dosya yoksa olusturur, var olan icerige ASLA DOKUNMAZ.
        with open(p, "a", encoding="utf-8", newline="\n") as f:
            f.write(line + "\n")
            f.flush()
            os.fsync(f.fileno())
        _fsync_dir(p)

        return record


@dataclass(frozen=True, slots=True)
class ChainVerificationResult:
    ok: bool
    total_records: int
    broken_at_seq: Optional[int]
    reason: Optional[str]


def verify_audit_chain(path: str) -> ChainVerificationResult:
    """Dosyanin basindan sonuna kadar zincir butunlugunu dogrular:
      1) Her satirin inputs_hash'i, o satirin KENDI payload'undan
         YENIDEN HESAPLANIR ve kayitli inputs_hash ile karsilastirilir
         (payload sessizce degistirilmisse burada yakalanir).
      2) Her satirin chain_hash'i, (chain_prev_hash, inputs_hash)
         ciftinden YENIDEN HESAPLANIR ve kayitli chain_hash ile
         karsilastirilir (chain_hash'in kendisi degistirilmisse yakalanir).
      3) Her satirin chain_prev_hash'i, BIR ONCEKI satirin chain_hash'i
         ile ESIT olmalidir (ilk satir icin GENESIS) -- bir satir
         SILINMIS veya ARAYA SOKULMUSSA burada kopukluk yakalanir.

    Dosya yoksa veya bossa ok=True, total_records=0 doner (bos zincir
    gecerli bir zincirdir -- henuz hic yazilmamis olmak bozulma
    DEGILDIR)."""
    p = Path(path)
    if not p.is_file() or p.stat().st_size == 0:
        return ChainVerificationResult(ok=True, total_records=0, broken_at_seq=None, reason=None)

    expected_prev = _GENESIS
    count = 0
    with open(p, "r", encoding="utf-8") as f:
        for line_no, raw_line in enumerate(f):
            stripped = raw_line.strip()
            if not stripped:
                continue
            try:
                rec = json.loads(stripped)
            except Exception as exc:
                return ChainVerificationResult(
                    ok=False, total_records=count, broken_at_seq=None,
                    reason=f"Satir {line_no} JSON olarak ayristirilamadi: {exc}",
                )

            for req in ("seq", "payload", "inputs_hash", "chain_prev_hash", "chain_hash"):
                if req not in rec:
                    return ChainVerificationResult(
                        ok=False, total_records=count, broken_at_seq=rec.get("seq"),
                        reason=f"Satir {line_no}: zorunlu alan eksik: {req!r}",
                    )

            recomputed_inputs_hash = compute_canonical_inputs_hash(rec["payload"])
            if recomputed_inputs_hash != rec["inputs_hash"]:
                return ChainVerificationResult(
                    ok=False, total_records=count, broken_at_seq=rec["seq"],
                    reason=(
                        f"seq={rec['seq']}: payload degistirilmis -- kayitli "
                        f"inputs_hash ({rec['inputs_hash']}) payload'dan "
                        f"yeniden hesaplanan hash ({recomputed_inputs_hash}) "
                        f"ile eslesmiyor."
                    ),
                )

            if rec["chain_prev_hash"] != expected_prev:
                return ChainVerificationResult(
                    ok=False, total_records=count, broken_at_seq=rec["seq"],
                    reason=(
                        f"seq={rec['seq']}: chain_prev_hash ({rec['chain_prev_hash']}) "
                        f"bir onceki satirin chain_hash'i ({expected_prev}) ile "
                        f"eslesmiyor -- satir silinmis/araya sokulmus olabilir."
                    ),
                )

            recomputed_chain_hash = _compute_chain_hash(rec["chain_prev_hash"], rec["inputs_hash"])
            if recomputed_chain_hash != rec["chain_hash"]:
                return ChainVerificationResult(
                    ok=False, total_records=count, broken_at_seq=rec["seq"],
                    reason=(
                        f"seq={rec['seq']}: chain_hash dogrudan manipule edilmis -- "
                        f"beklenen {recomputed_chain_hash}, kayitli {rec['chain_hash']}."
                    ),
                )

            expected_prev = rec["chain_hash"]
            count += 1

    return ChainVerificationResult(ok=True, total_records=count, broken_at_seq=None, reason=None)
