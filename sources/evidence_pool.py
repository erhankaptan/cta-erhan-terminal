# sources/evidence_pool.py
from __future__ import annotations
import os
import sqlite3
import json
from pathlib import Path
from typing import Any, Dict, List, Optional
from datetime import datetime, timezone

class EvidencePool:
    _instance: Optional["EvidencePool"] = None

    def __new__(cls, db_path: str | Path | None = None) -> "EvidencePool":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self, db_path: str | Path | None = None) -> None:
        if getattr(self, "_initialized", False):
            return
        
        # Native'deki sabit masaüstü yolu -- Docker'da CTA_ERHAN_PROJECT_ROOT
        # ortam değişkeniyle override edilebiliyor, tanımsızsa native fallback.
        PROJECT_ROOT = Path(os.environ.get(
            "CTA_ERHAN_PROJECT_ROOT",
            r"C:\Users\erhan\Desktop\CTA ERHAN PYTHON DOSYASI\erhan_proje\erhan",
        ))
        DATA_DIR = PROJECT_ROOT / "data"
        default_db = DATA_DIR / "evidence.db"
        
        self.db_path = Path(db_path or default_db).resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        
        self._initialize_database()
        self._initialized = True

    def _connection(self):
        conn = sqlite3.connect(
            str(self.db_path),
            timeout=30.0,
            check_same_thread=False,
        )
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        return conn

    def _initialize_database(self) -> None:
        with self._connection() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS evidence (
                    evidence_id TEXT PRIMARY KEY,
                    product TEXT,
                    source_id TEXT,
                    source_type TEXT,
                    publisher TEXT,
                    author TEXT,
                    published_at TEXT,
                    ingested_at TEXT,
                    title TEXT,
                    content TEXT NOT NULL,
                    canonical_url TEXT,
                    metadata_json TEXT
                )
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_evidence_product
                ON evidence(product)
            """)
            # P0_2_EVIDENCE_HISTORY_V1 (Reis onayli, P0-2 tam cozumun GUVENLI
            # ILK ADIMI): "evidence" tablosu evidence_id PRIMARY KEY oldugu
            # icin add_evidence()'in INSERT OR REPLACE'i, ayni kayit
            # DUZELTILDIGINDE (ornegin bir haftalik COT verisi yeniden ingest
            # edildiginde) ESKI halini SESSIZCE YOK EDIYORDU -- karar o anki
            # (artik kaybolmus) eski veriye dayanmis olsa bile sonradan
            # GERIYE DONUK dogrulanamiyordu. Bu APPEND-ONLY (hic UPDATE/DELETE
            # edilmeyen, hic PRIMARY KEY CAKISMASI olmayan) tablo, add_evidence()
            # cagrilan HER seferinde (degisse de degismese de) gelen kaydin TAM
            # halini, bir de ne zaman yazildigini ayrica saklar. "evidence"
            # tablosunun OKUMA davranisi (get_evidence_for_product,
            # get_by_evidence_id, vb.) HICBIR SEKILDE DEGISTIRILMEDI -- bu
            # sadece paralel bir denetim izi (audit log). Tam snapshot_id
            # bazli okuma mimarisi (P0-2'nin geri kalani) SONRAKI bir adimda,
            # bu gecmis biriktikce ve ihtiyac netlestikce kurulacak.
            conn.execute("""
                CREATE TABLE IF NOT EXISTS evidence_history (
                    history_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    snapshot_id TEXT,
                    evidence_id TEXT,
                    product TEXT,
                    source_id TEXT,
                    source_type TEXT,
                    publisher TEXT,
                    author TEXT,
                    published_at TEXT,
                    ingested_at TEXT,
                    title TEXT,
                    content TEXT,
                    canonical_url TEXT,
                    metadata_json TEXT,
                    recorded_at TEXT
                )
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_evidence_history_evidence_id
                ON evidence_history(evidence_id)
            """)
            conn.commit()

    def add_evidence(self, record: Dict[str, Any]) -> None:
        evidence_id = record.get("evidence_id") or f"REC_{datetime.now(timezone.utc).timestamp()}"
        product = record.get("product", "UNKNOWN").upper().strip()
        
        if "ingested_at" not in record:
            record["ingested_at"] = datetime.now(timezone.utc).isoformat()

        with self._connection() as conn:
            metadata_json = json.dumps(record.get("metadata", {}), ensure_ascii=False)
            # P0_2_EVIDENCE_HISTORY_V1: "evidence" tablosuna INSERT OR REPLACE
            # YAPILMADAN ONCE, gelen kaydin TAM halini append-only gecmis
            # tablosuna yaz -- boylece bu cagri bir ONCEKI kaydi silip
            # degistirse bile, hicbir versiyon KAYBOLMAZ. snapshot_id =
            # evidence_id + bu yazmanin ingested_at'i (her yazim BENZERSIZ).
            recorded_at = datetime.now(timezone.utc).isoformat()
            conn.execute("""
                INSERT INTO evidence_history (
                    snapshot_id, evidence_id, product, source_id, source_type,
                    publisher, author, published_at, ingested_at, title,
                    content, canonical_url, metadata_json, recorded_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                f"{evidence_id}@{record.get('ingested_at')}",
                evidence_id,
                product,
                record.get("source_id"),
                record.get("source_type"),
                record.get("publisher"),
                record.get("author"),
                record.get("published_at"),
                record.get("ingested_at"),
                record.get("title"),
                record.get("content", ""),
                record.get("canonical_url"),
                metadata_json,
                recorded_at,
            ))
            conn.execute("""
                INSERT OR REPLACE INTO evidence (
                    evidence_id, product, source_id, source_type, publisher,
                    author, published_at, ingested_at, title, content,
                    canonical_url, metadata_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                evidence_id,
                product,
                record.get("source_id"),
                record.get("source_type"),
                record.get("publisher"),
                record.get("author"),
                record.get("published_at"),
                record.get("ingested_at"),
                record.get("title"),
                record.get("content", ""),
                record.get("canonical_url"),
                metadata_json,
            ))
            conn.commit()

    def get_evidence_for_product(self, product: str) -> List[Dict[str, Any]]:
        product = product.upper().strip()
        with self._connection() as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute("""
                SELECT *
                FROM evidence
                WHERE product = ?
                ORDER BY published_at DESC
            """, (product,)).fetchall()

        results = []
        for row in rows:
            d = dict(row)
            if d.get("metadata_json"):
                try:
                    d["metadata"] = json.loads(d["metadata_json"])
                except Exception:
                    d["metadata"] = {}
            results.append(d)
        return results

    def get_all(self, product: str) -> List[Dict[str, Any]]:
        return self.get_evidence_for_product(product)

    def get_by_evidence_id(self, evidence_id: str) -> Optional[Dict[str, Any]]:
        """GET_BY_EVIDENCE_ID_V1 (2026-12-19, Reis onayli, P0 Madde 2 ara-onlem):
        Tek bir kaydi evidence_id'siyle dogrudan okur -- cagiran taraf (bkz.
        merkez_cot_loader.py) bunu "bu kayit zaten var, icerigi degisti mi"
        kontrolu icin kullanir, boylece degismeyen veriler icin gereksiz
        INSERT OR REPLACE yapilmaz. Kayit yoksa None doner, exception
        firlatmaz."""
        with self._connection() as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                "SELECT * FROM evidence WHERE evidence_id = ?",
                (evidence_id,),
            ).fetchone()
        if row is None:
            return None
        d = dict(row)
        if d.get("metadata_json"):
            try:
                d["metadata"] = json.loads(d["metadata_json"])
            except Exception:
                d["metadata"] = {}
        return d

    def get_by_snapshot_id(self, snapshot_id: str) -> Optional[Dict[str, Any]]:
        """GET_BY_SNAPSHOT_ID_V1 (2026-12-22, Reis onayli, P0-2 tam cozum,
        dar kapsam): evidence_history'den (append-only, P0_2_EVIDENCE_
        HISTORY_V1) TEK bir gecmis kaydi, o anki TAM icerigiyle okur --
        add_evidence() sonradan "evidence" tablosunu uzerine yazsa/
        duzeltse bile, bu fonksiyon o ANIN donusunu GARANTI eder. Kayit
        yoksa (yanlis/eski/hic var olmayan snapshot_id) None doner --
        exception FIRLATILMAZ, uydurma deger URETILMEZ; cagiran taraf
        (core/signal_engine.py) bunu fail-closed "SNAPSHOT_NOT_FOUND"
        olarak isler. "evidence" tablosunun OKUMA davranisi (get_
        evidence_for_product, get_by_evidence_id) HICBIR SEKILDE
        DEGISTIRILMEDI."""
        with self._connection() as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                "SELECT * FROM evidence_history WHERE snapshot_id = ?"
                " ORDER BY history_id DESC LIMIT 1",
                (snapshot_id,),
            ).fetchone()
        if row is None:
            return None
        d = dict(row)
        if d.get("metadata_json"):
            try:
                d["metadata"] = json.loads(d["metadata_json"])
            except Exception:
                d["metadata"] = {}
        else:
            d["metadata"] = {}
        return d

    def count(self, product: str | None = None) -> int:
        with self._connection() as connection:
            if product is None:
                row = connection.execute("SELECT COUNT(*) FROM evidence").fetchone()
            else:
                row = connection.execute(
                    "SELECT COUNT(*) FROM evidence WHERE product = ?",
                    (product.upper().strip(),),
                ).fetchone()
        return int(row[0])

global_evidence_pool = EvidencePool()