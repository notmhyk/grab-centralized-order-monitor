import asyncio
import json
import logging
import re
from typing import Set, Dict, Any, Optional
from fastapi import WebSocket

logger = logging.getLogger("GrabMonitor1B.EventBus")

class EventBus:
    def __init__(self, storage):
        self.storage = storage
        self._active_connections: Set[WebSocket] = set()

    async def register_connection(self, websocket: WebSocket):
        await websocket.accept()
        self._active_connections.add(websocket)
        logger.info(f"Dashboard client connected. Active connections: {len(self._active_connections)}")

    def unregister_connection(self, websocket: WebSocket):
        self._active_connections.discard(websocket)
        logger.info(f"Dashboard client disconnected. Active connections: {len(self._active_connections)}")

    async def broadcast(self, message_type: str, data: Dict[str, Any]):
        if not self._active_connections:
            return
        payload = json.dumps({"type": message_type, "data": data})
        stale_connections = set()
        for ws in self._active_connections:
            try:
                await ws.send_text(payload)
            except Exception:
                stale_connections.add(ws)

        for ws in stale_connections:
            self._active_connections.discard(ws)

    async def publish_verified_order(self, store_id: str, store_name: str, order_reference: str, order_status: str = "incoming", raw_summary: str = "", source: str = "") -> Optional[Dict[str, Any]]:
        if not order_reference or not str(order_reference).strip():
            return None

        ref_str = str(order_reference).strip().upper()
        # Must contain at least one digit and no synthetic / subtotal keywords
        if not re.search(r'\d', ref_str) or any(k in ref_str.lower() for k in ["mock", "test", "fake", "subtotal", "total", "kimbap", "ramyun", "history", "completed"]):
            logger.warning(f"Rejected invalid or synthetic order candidate for store {store_id}: '{order_reference}'")
            return None

        if any(k in str(raw_summary).lower() for k in ["history", "completed", "past", "cancelled", "net sales", "long order id"]):
            logger.warning(f"Rejected non-preparing order reference for store {store_id}: '{order_reference}' (summary: {raw_summary})")
            return None

        allow_auto_resurrect = str(source).strip().lower() in ("table_row", "order_card")
        if self.storage.order_exists(store_id, ref_str, allow_auto_resurrect=allow_auto_resurrect):
            logger.debug(f"Order {ref_str} for {store_id} already exists in DB. Skipping duplicate.")
            return None

        record = self.storage.record_order(store_id, store_name, ref_str, order_status, raw_summary)
        if record:
            logger.info(f"Verified Real Order Detected: Store '{store_name}' ({store_id}) - Order Ref '{order_reference}'")
            # Fallback to host audio player only if no active dashboard WebSocket client is connected
            if not self._active_connections:
                try:
                    from core.audio_player import default_audio_player
                    default_audio_player.play_ringtone()
                except Exception as audio_err:
                    logger.debug(f"Audio trigger note: {audio_err}")
            await self.broadcast("NEW_ORDER_TICKET", record)
            return record

        return None

    async def publish_system_alert(self, alert_type: str, message: str, severity: str = "warning", store_id: Optional[str] = None, store_name: Optional[str] = None):
        alert = self.storage.record_alert(alert_type, message, severity, store_id, store_name)
        if alert and alert.get("is_new", True):
            logger.warning(f"System Alert [{alert_type}] {message} (Store: {store_id or 'System'})")
            await self.broadcast("SYSTEM_ALERT", alert)

    async def publish_store_update(self, store_state: Dict[str, Any]):
        await self.broadcast("STORE_UPDATE", store_state)

    async def publish_telemetry(self, metrics: Dict[str, Any]):
        await self.broadcast("TELEMETRY_UPDATE", metrics)

