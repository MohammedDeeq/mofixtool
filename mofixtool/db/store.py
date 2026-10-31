"""A small SQLite store. No ORM — plain, auditable SQL."""
from __future__ import annotations

import json
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Any, Optional

from ..config import Config, CONFIG

_SCHEMA = """
CREATE TABLE IF NOT EXISTS customers (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, phone TEXT, note TEXT,
    created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS devices (
    serial TEXT PRIMARY KEY, brand TEXT, model TEXT, imei TEXT,
    last_seen REAL
);
CREATE TABLE IF NOT EXISTS tickets (
    id TEXT PRIMARY KEY, customer_id TEXT, serial TEXT, technician TEXT,
    complaint TEXT, status TEXT NOT NULL DEFAULT 'open', created REAL NOT NULL,
    FOREIGN KEY(customer_id) REFERENCES customers(id)
);
CREATE TABLE IF NOT EXISTS consents (
    id TEXT PRIMARY KEY, ticket_id TEXT, serial TEXT, technician TEXT,
    customer_name TEXT, ownership_proof TEXT, proof_note TEXT,
    data_wipe_accepted INTEGER, signature TEXT, created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY, ticket_id TEXT, serial TEXT, kind TEXT,
    state TEXT, data TEXT, created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS diagnostics (
    id TEXT PRIMARY KEY, ticket_id TEXT, serial TEXT, results TEXT,
    created REAL NOT NULL
);
"""


def _id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


class Store:
    def __init__(self, cfg: Config = CONFIG) -> None:
        self.cfg = cfg
        self.conn = sqlite3.connect(str(cfg.db_path))
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(_SCHEMA)
        self.conn.commit()

    # --- customers ---
    def add_customer(self, name: str, phone: str = "", note: str = "") -> str:
        cid = _id("C")
        self.conn.execute(
            "INSERT INTO customers(id,name,phone,note,created) VALUES(?,?,?,?,?)",
            (cid, name, phone, note, time.time()))
        self.conn.commit()
        return cid

    # --- devices ---
    def upsert_device(self, serial: str, brand: str = "", model: str = "",
                      imei: str = "") -> None:
        self.conn.execute(
            "INSERT INTO devices(serial,brand,model,imei,last_seen) "
            "VALUES(?,?,?,?,?) ON CONFLICT(serial) DO UPDATE SET "
            "brand=excluded.brand, model=excluded.model, "
            "imei=COALESCE(NULLIF(excluded.imei,''), devices.imei), "
            "last_seen=excluded.last_seen",
            (serial, brand, model, imei, time.time()))
        self.conn.commit()

    def device_sold_here(self, serial: str = "", imei: str = "") -> bool:
        cur = self.conn.execute(
            "SELECT 1 FROM devices WHERE serial=? OR (imei!='' AND imei=?)",
            (serial, imei))
        return cur.fetchone() is not None

    # --- tickets ---
    def open_ticket(self, customer_id: str, serial: str, technician: str,
                    complaint: str) -> str:
        tid = _id("T")
        self.conn.execute(
            "INSERT INTO tickets(id,customer_id,serial,technician,complaint,"
            "status,created) VALUES(?,?,?,?,?,?,?)",
            (tid, customer_id, serial, technician, complaint, "open", time.time()))
        self.conn.commit()
        return tid

    def set_ticket_status(self, ticket_id: str, status: str) -> None:
        self.conn.execute("UPDATE tickets SET status=? WHERE id=?",
                          (status, ticket_id))
        self.conn.commit()

    def recent_tickets(self, limit: int = 20) -> list[sqlite3.Row]:
        return self.conn.execute(
            "SELECT * FROM tickets ORDER BY created DESC LIMIT ?",
            (limit,)).fetchall()

    # --- consent ---
    def save_consent(self, rec: Any) -> str:
        cid = _id("CN")
        self.conn.execute(
            "INSERT INTO consents(id,ticket_id,serial,technician,customer_name,"
            "ownership_proof,proof_note,data_wipe_accepted,signature,created) "
            "VALUES(?,?,?,?,?,?,?,?,?,?)",
            (cid, rec.ticket_id, rec.serial, rec.technician, rec.customer_name,
             rec.ownership_proof.value, rec.proof_note,
             int(rec.data_wipe_accepted), rec.customer_signature, rec.created))
        self.conn.commit()
        return cid

    # --- jobs ---
    def save_job(self, job: Any) -> None:
        self.conn.execute(
            "INSERT INTO jobs(id,ticket_id,serial,kind,state,data,created) "
            "VALUES(?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET "
            "state=excluded.state, data=excluded.data",
            (job.id, job.ticket_id, job.serial, job.kind, job.state.value,
             json.dumps(job.data, ensure_ascii=False), job.created))
        self.conn.commit()

    # --- diagnostics ---
    def save_diagnostics(self, ticket_id: Optional[str], serial: str,
                         results: list[Any]) -> str:
        did = _id("D")
        payload = [
            {"check": r.check, "title": r.title, "status": r.status.value,
             "summary": r.summary, "likely_cause": r.likely_cause,
             "recommendation": r.recommendation, "metrics": r.metrics}
            for r in results
        ]
        self.conn.execute(
            "INSERT INTO diagnostics(id,ticket_id,serial,results,created) "
            "VALUES(?,?,?,?,?)",
            (did, ticket_id, serial, json.dumps(payload, ensure_ascii=False),
             time.time()))
        self.conn.commit()
        return did

    def close(self) -> None:
        self.conn.close()
