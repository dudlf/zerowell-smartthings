from __future__ import annotations

import asyncio
import logging
from typing import Any, Dict, List, Optional

from .dp_mapper import HumidifierLogicalState
from .st_schema import SmartThingsSchemaService

logger = logging.getLogger(__name__)


class StateSyncWorker:
    """Polls Tuya Cloud and proactively pushes SmartThings stateCallback updates on DP changes."""

    def __init__(self, service: SmartThingsSchemaService, interval_seconds: int = 30):
        self.service = service
        self.interval_seconds = max(5, interval_seconds)
        self._last_states: Dict[str, HumidifierLogicalState] = {}
        self._task: Optional[asyncio.Task[None]] = None
        self._stop_event = asyncio.Event()

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._stop_event.clear()
            self._task = asyncio.create_task(self._run_loop(), name="nuckelavee-state-poller")

    async def stop(self) -> None:
        self._stop_event.set()
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    async def sync_once(self) -> int:
        callbacks = self.service.store.list_st_callbacks()
        if not callbacks:
            return 0
        if not self.service.settings.tuya_access_id or not self.service.settings.tuya_access_secret:
            return 0

        cats = self.service.mapper.profile.get("tuya_categories") or ["jsq", "kj"]
        raw_devices = await self.service.tuya.list_devices(
            configured_ids=self.service.settings.tuya_device_ids or None,
            categories=cats,
        )

        changed_entries: List[Dict[str, Any]] = []
        for dev in raw_devices:
            dev_id = str(dev.get("id") or "")
            if not dev_id:
                continue
            snapshot = await self.service.tuya.get_device_snapshot(dev_id)
            logical = self.service.mapper.snapshot_to_logical(snapshot)
            prev = self._last_states.get(dev_id)
            if prev != logical:
                self._last_states[dev_id] = logical
                changed_entries.extend(self.service.build_full_device_state_entries(logical))

        if changed_entries:
            return await self.service.push_state_callbacks(changed_entries)
        return 0

    async def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                await self.sync_once()
            except Exception as exc:
                logger.warning("Background Tuya->SmartThings state sync error: %s", exc)

            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=self.interval_seconds)
            except asyncio.TimeoutError:
                continue
