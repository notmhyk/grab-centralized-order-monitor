import sqlite3
import json
import logging
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Dict, Any, Optional
from config.settings import DB_PATH

logger = logging.getLogger("GrabMonitor1B.Storage")

class Storage:
    def __init__(self, db_path: Path = DB_PATH):
        self.db_path = db_path
        self._absent_order_tracker: Dict[int, Dict[str, Any]] = {}
        self._init_db()

    def _get_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        return conn

    def _init_db(self):
        conn = self._get_connection()
        try:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS verified_orders (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    store_id TEXT NOT NULL,
                    store_name TEXT NOT NULL,
                    order_reference TEXT NOT NULL,
                    order_status TEXT DEFAULT 'incoming',
                    detected_at TEXT NOT NULL,
                    acknowledged INTEGER DEFAULT 0,
                    acknowledged_at TEXT,
                    resolved INTEGER DEFAULT 0,
                    resolved_at TEXT,
                    raw_data_summary TEXT,
                    UNIQUE(store_id, order_reference)
                );

                CREATE TABLE IF NOT EXISTS system_alerts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    store_id TEXT,
                    store_name TEXT,
                    alert_type TEXT NOT NULL,
                    message TEXT NOT NULL,
                    severity TEXT NOT NULL DEFAULT 'warning',
                    created_at TEXT NOT NULL,
                    dismissed INTEGER DEFAULT 0
                );

                CREATE INDEX IF NOT EXISTS idx_orders_ack ON verified_orders(acknowledged, resolved);
                CREATE INDEX IF NOT EXISTS idx_orders_store ON verified_orders(store_id);
                CREATE INDEX IF NOT EXISTS idx_alerts_active ON system_alerts(dismissed);
            """)
            # Migration: add resolved_by column to distinguish manual "Done" from auto-resolution
            try:
                conn.execute("ALTER TABLE verified_orders ADD COLUMN resolved_by TEXT DEFAULT 'manual'")
            except sqlite3.OperationalError:
                pass
            # Automatically purge any legacy synthetic/non-digit order records (e.g. GF-SUBTOTAL)
            conn.execute("DELETE FROM verified_orders WHERE order_reference NOT GLOB '*[0-9]*'")
            conn.commit()
            logger.info(f"Database initialized at {self.db_path}")
        finally:
            conn.close()


    def order_exists(self, store_id: str, order_reference: str, allow_auto_resurrect: bool = False) -> bool:
        conn = self._get_connection()
        try:
            cur = conn.execute(
                "SELECT resolved, resolved_at, resolved_by FROM verified_orders WHERE store_id = ? AND order_reference = ? LIMIT 1",
                (store_id, order_reference)
            )
            row = cur.fetchone()
            if row is None:
                return False
            if row["resolved"] == 0:
                return True
            # If manually resolved ("Done" clicked), ALWAYS suppress duplicates for 2 hours.
            # If only auto-resolved and genuinely still present in the Preparing DOM table, allow self-healing resurrection.
            resolved_by = (row["resolved_by"] or "manual").lower()
            if resolved_by == "auto" and allow_auto_resurrect:
                return False
            # If resolved, treat as duplicate only if resolved within the last 2 hours (7200s)
            resolved_at_str = row["resolved_at"]
            if resolved_at_str:
                try:
                    resolved_dt = datetime.fromisoformat(resolved_at_str)
                    if resolved_dt.tzinfo is None:
                        resolved_dt = resolved_dt.replace(tzinfo=timezone.utc)
                    age_seconds = (datetime.now(timezone.utc) - resolved_dt).total_seconds()
                    if age_seconds < 7200:
                        return True
                    return False
                except Exception:
                    return True
            return True
        finally:
            conn.close()


    def record_order(self, store_id: str, store_name: str, order_reference: str, order_status: str = "incoming", raw_summary: str = "") -> Optional[Dict[str, Any]]:
        # Strictly reject any order reference without digits (e.g. food items or subtotal words)
        if not order_reference or not any(c.isdigit() for c in str(order_reference)):
            logger.warning(f"Storage rejected non-digit order reference: '{order_reference}' for store {store_id}")
            return None

        now_iso = datetime.now(timezone.utc).isoformat()
        conn = self._get_connection()
        try:
            cur = conn.execute(
                """
                INSERT INTO verified_orders (store_id, store_name, order_reference, order_status, detected_at, raw_data_summary, resolved_by)
                VALUES (?, ?, ?, ?, ?, ?, NULL)
                ON CONFLICT(store_id, order_reference) DO UPDATE SET
                    store_name = excluded.store_name,
                    order_status = excluded.order_status,
                    detected_at = excluded.detected_at,
                    acknowledged = 0,
                    acknowledged_at = NULL,
                    resolved = 0,
                    resolved_at = NULL,
                    resolved_by = NULL,
                    raw_data_summary = excluded.raw_data_summary
                """,
                (store_id, store_name, order_reference, order_status, now_iso, raw_summary)
            )
            conn.commit()
            cur_id = conn.execute(
                "SELECT id FROM verified_orders WHERE store_id = ? AND order_reference = ? LIMIT 1",
                (store_id, order_reference)
            ).fetchone()
            row_id = cur_id["id"] if cur_id else cur.lastrowid
            return {
                "id": row_id,
                "store_id": store_id,
                "store_name": store_name,
                "order_reference": order_reference,
                "order_status": order_status,
                "detected_at": now_iso,
                "acknowledged": 0,
                "resolved": 0
            }
        except sqlite3.IntegrityError:
            return None
        finally:
            conn.close()

    insert_detected_order = record_order

    def update_order_store_name(self, store_id: str, store_name: str) -> List[Dict[str, Any]]:
        conn = self._get_connection()
        try:
            conn.execute(
                """
                UPDATE verified_orders
                SET store_name = ?
                WHERE store_id = ? AND resolved = 0 AND (store_name LIKE '%loading%' OR store_name LIKE 'store_%' OR store_name = '')
                """,
                (store_name, store_id)
            )
            conn.commit()
            cur = conn.execute(
                """
                SELECT id, store_id, store_name, order_reference, order_status, detected_at, acknowledged
                FROM verified_orders
                WHERE store_id = ? AND resolved = 0
                """,
                (store_id,)
            )
            return [dict(row) for row in cur.fetchall()]
        finally:
            conn.close()

    def get_active_orders(self) -> List[Dict[str, Any]]:
        conn = self._get_connection()
        try:
            cur = conn.execute(
                """
                SELECT id, store_id, store_name, order_reference, order_status, detected_at, acknowledged
                FROM verified_orders
                WHERE resolved = 0
                ORDER BY id DESC
                """
            )
            return [dict(row) for row in cur.fetchall()]
        finally:
            conn.close()


    def acknowledge_order(self, order_id: int) -> bool:
        now_iso = datetime.now(timezone.utc).isoformat()
        conn = self._get_connection()
        try:
            cur = conn.execute(
                "UPDATE verified_orders SET acknowledged = 1, acknowledged_at = ? WHERE id = ?",
                (now_iso, order_id)
            )
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


    def get_order_by_id(self, order_id: int) -> Optional[Dict[str, Any]]:
        conn = self._get_connection()
        try:
            cur = conn.execute(
                "SELECT id, store_id, store_name, order_reference, order_status, detected_at, acknowledged, resolved FROM verified_orders WHERE id = ?",
                (order_id,)
            )
            row = cur.fetchone()
            return dict(row) if row else None
        finally:
            conn.close()


    def resolve_order(self, order_id: int) -> bool:
        now_iso = datetime.now(timezone.utc).isoformat()
        self._absent_order_tracker.pop(order_id, None)
        conn = self._get_connection()
        try:
            cur = conn.execute(
                "UPDATE verified_orders SET resolved = 1, resolved_at = ?, resolved_by = 'manual' WHERE id = ?",
                (now_iso, order_id)
            )
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()

    def resolve_absent_preparing_orders(
        self,
        store_id: str,
        active_refs: List[str],
        store_name: Optional[str] = None,
        min_age_seconds: float = 10.0,
        min_consecutive_misses: int = 3,
        min_absent_seconds: float = 6.0
    ) -> List[Dict[str, Any]]:
        now = datetime.now(timezone.utc)
        now_iso = now.isoformat()
        now_ts = time.monotonic()
        resolved_orders = []
        active_set = {str(r).strip().upper() for r in active_refs if r}
        conn = self._get_connection()
        try:
            # Match STRICTLY by store_id so one store tab can NEVER accidentally resolve another store's orders
            cur = conn.execute(
                """
                SELECT id, store_id, store_name, order_reference, detected_at
                FROM verified_orders
                WHERE store_id = ? AND resolved = 0
                """,
                (store_id,)
            )
            rows = cur.fetchall()
            active_row_ids = set()
            for row in rows:
                order_id = row["id"]
                active_row_ids.add(order_id)
                ref = str(row["order_reference"]).strip().upper()

                if ref in active_set:
                    # Order is confirmed visible in the preparing tab -> reset any miss counter immediately
                    self._absent_order_tracker.pop(order_id, None)
                    continue

                det_at_str = row["detected_at"]
                try:
                    det_dt = datetime.fromisoformat(det_at_str)
                    if det_dt.tzinfo is None:
                        det_dt = det_dt.replace(tzinfo=timezone.utc)
                    age = (now - det_dt).total_seconds()
                except Exception:
                    age = 999.0

                if age < min_age_seconds:
                    # Still within initial detection/rendering grace period
                    continue

                entry = self._absent_order_tracker.get(order_id)
                if not entry:
                    self._absent_order_tracker[order_id] = {
                        "store_id": store_id,
                        "count": 1,
                        "first_missed_at": now_ts
                    }
                    continue

                entry["count"] += 1
                absent_duration = now_ts - entry["first_missed_at"]

                if entry["count"] >= min_consecutive_misses and absent_duration >= min_absent_seconds:
                    conn.execute(
                        "UPDATE verified_orders SET resolved = 1, resolved_at = ?, resolved_by = 'auto' WHERE id = ?",
                        (now_iso, order_id)
                    )
                    self._absent_order_tracker.pop(order_id, None)
                    resolved_orders.append({
                        "id": order_id,
                        "store_id": row["store_id"],
                        "store_name": row["store_name"],
                        "order_reference": row["order_reference"]
                    })

            # Clean up stale tracker entries for this store
            stale_ids = [
                oid for oid, info in self._absent_order_tracker.items()
                if info.get("store_id") == store_id and oid not in active_row_ids
            ]
            for oid in stale_ids:
                self._absent_order_tracker.pop(oid, None)

            if resolved_orders:
                conn.commit()
            return resolved_orders
        finally:
            conn.close()


    def record_alert(self, alert_type: str, message: str, severity: str = "warning", store_id: Optional[str] = None, store_name: Optional[str] = None) -> Optional[Dict[str, Any]]:
        conn = self._get_connection()
        try:
            # Deduplicate: if an undismissed alert with the same alert_type exists, return existing without inserting
            cur = conn.execute(
                """
                SELECT id, store_id, store_name, alert_type, message, severity, created_at
                FROM system_alerts
                WHERE alert_type = ? AND dismissed = 0 AND (store_id = ? OR (store_id IS NULL AND ? IS NULL))
                ORDER BY id DESC LIMIT 1
                """,
                (alert_type, store_id, store_id)
            )
            existing = cur.fetchone()
            if existing:
                res = dict(existing)
                res["is_new"] = False
                return res

            now_iso = datetime.now(timezone.utc).isoformat()
            cur = conn.execute(
                """
                INSERT INTO system_alerts (store_id, store_name, alert_type, message, severity, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (store_id, store_name, alert_type, message, severity, now_iso)
            )
            conn.commit()
            return {
                "id": cur.lastrowid,
                "store_id": store_id,
                "store_name": store_name,
                "alert_type": alert_type,
                "message": message,
                "severity": severity,
                "created_at": now_iso,
                "is_new": True
            }
        finally:
            conn.close()


    def get_active_alerts(self) -> List[Dict[str, Any]]:
        conn = self._get_connection()
        try:
            cur = conn.execute(
                """
                SELECT id, store_id, store_name, alert_type, message, severity, created_at
                FROM system_alerts
                WHERE dismissed = 0
                ORDER BY id DESC LIMIT 50
                """
            )
            return [dict(row) for row in cur.fetchall()]
        finally:
            conn.close()


    def dismiss_alert(self, alert_id: int) -> bool:
        conn = self._get_connection()
        try:
            cur = conn.execute("UPDATE system_alerts SET dismissed = 1 WHERE id = ?", (alert_id,))
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


    def dismiss_alerts_by_type(self, alert_type: str) -> int:
        conn = self._get_connection()
        try:
            cur = conn.execute("UPDATE system_alerts SET dismissed = 1 WHERE alert_type = ? AND dismissed = 0", (alert_type,))
            conn.commit()
            return cur.rowcount
        finally:
            conn.close()

    def dismiss_alerts_by_store(self, store_id: str) -> int:
        conn = self._get_connection()
        try:
            cur = conn.execute("UPDATE system_alerts SET dismissed = 1 WHERE store_id = ? AND dismissed = 0", (store_id,))
            conn.commit()
            return cur.rowcount
        finally:
            conn.close()


    def dismiss_all_alerts(self) -> int:
        conn = self._get_connection()
        try:
            cur = conn.execute("UPDATE system_alerts SET dismissed = 1 WHERE dismissed = 0")
            conn.commit()
            return cur.rowcount
        finally:
            conn.close()


