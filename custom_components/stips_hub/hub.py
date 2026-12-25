"""The integration's runtime connection to one hub.

Pure asyncio with no Home Assistant or aiohttp imports, so the reconnect,
resync and availability rules are unit-tested with the standard library
(tests/test_hub.py) against a scripted fake client.

Lifecycle (docs/INTERFACES.md (Part C) s6 and s7):

  loop:
    1. REST snapshot: newest event sequence number FIRST, then devices,
       alarm and network, so an event that lands during the snapshot is
       replayed from the stream rather than lost.
    2. Open the stream asking for events after the snapshot's sequence.
    3. The hub answers {"type":"subscribed"}: the hub is now available.
    4. Apply every message. {"type":"resync"} means events were lost:
       go back to 1. Never carry on with state known to be stale.
    5. On disconnect: every entity becomes unavailable at once, wait a
       jittered backoff (honouring Retry-After), go back to 1.
  An authentication failure stops the loop and raises the reauth flag;
  retrying a revoked token would only walk into the hub's lockout.
"""

from __future__ import annotations

import asyncio
from contextlib import aclosing
import logging
from typing import Any, Awaitable, Callable

from .backoff import Backoff
from .errors import StipsAuthError, StipsConnectionError, StipsError, StipsRateLimited
from .state import RESYNC, Change, HubState

_LOGGER = logging.getLogger(__name__)

ALARM = "_alarm"
NETWORK = "_network"
HUB = "_hub"
NEW_DEVICES = "_new_devices"   # new device or discovered capability identity
INVENTORY_REFRESH_S = 60

Listener = Callable[[], None]


class StipsHub:
    def __init__(
        self,
        client: Any,
        hub_id: str,
        *,
        backoff: Backoff | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        on_security_event: Callable[[dict[str, Any]], None] | None = None,
        on_automation_notice: Callable[[dict[str, Any]], None] | None = None,
        on_auth_failed: Callable[[], None] | None = None,
    ) -> None:
        self.client = client
        self.hub_id = hub_id
        self.state = HubState()
        self.connected = False
        self.auth_failed = False
        self.snapshots = 0
        self._backoff = backoff or Backoff()
        self._sleep = sleep
        self._on_security_event = on_security_event
        self._on_automation_notice = on_automation_notice
        self._on_auth_failed = on_auth_failed
        self._listeners: dict[str, set[Listener]] = {}
        self._task: asyncio.Task | None = None
        self._stopping = False

    # ------------------------------------------------------------ listeners

    def add_listener(self, key: str, cb: Listener) -> Callable[[], None]:
        """Register for changes to a device (by IEEE), ALARM, NETWORK or HUB
        (connection state). Returns the function that unregisters."""
        self._listeners.setdefault(key, set()).add(cb)

        def remove() -> None:
            self._listeners.get(key, set()).discard(cb)

        return remove

    def _notify(self, keys: set[str]) -> None:
        for key in keys:
            for cb in list(self._listeners.get(key, ())):
                cb()

    def _notify_all(self) -> None:
        # Availability changes reach every entity, but are not news about
        # which devices exist.
        self._notify(set(self._listeners) - {NEW_DEVICES})

    def _apply_change(self, change: Change) -> None:
        keys = set(change.devices)
        if change.alarm:
            keys.add(ALARM)
        if change.network:
            keys.add(NETWORK)
        self._notify(keys)
        if change.security_event is not None and self._on_security_event is not None:
            self._on_security_event(change.security_event)
        if change.automation_notice is not None and self._on_automation_notice is not None:
            self._on_automation_notice(change.automation_notice)

    def _set_connected(self, value: bool) -> None:
        if self.connected != value:
            self.connected = value
            # Availability of every entity follows the hub's.
            self._notify_all()

    # -------------------------------------------------------------- running

    async def snapshot(self) -> None:
        newest = await self.client.newest_event()
        devices = await self.client.devices()
        alarm = await self.client.alarm()
        network = await self.client.network()
        def identities(devices):
            return {(ieee, cap.get("endpoint", 1), cap.get("id"))
                    for ieee, dev in devices.items()
                    for cap in dev.get("capabilities", []) if isinstance(cap, dict)}
        known = identities(self.state.devices)
        change = self.state.load_snapshot(devices, alarm, network, newest)
        self.snapshots += 1
        self._apply_change(change)
        # Existing children may gain endpoints/capabilities after interview.
        # Platforms deduplicate by entity unique ID.
        if identities(self.state.devices) - known:
            self._notify({NEW_DEVICES})

    async def _session(self) -> bool:
        """One snapshot-then-stream session. True when it ended because the
        hub asked for a resync (reconnect at once); False when the stream
        closed (a disconnect). Raises on errors."""
        await self.snapshot()
        stream = asyncio.create_task(self._consume_stream())
        inventory = asyncio.create_task(self._watch_inventory())
        try:
            done, _ = await asyncio.wait((stream, inventory),
                                         return_when=asyncio.FIRST_COMPLETED)
            return (stream if stream in done else inventory).result()
        finally:
            stream.cancel()
            inventory.cancel()
            await asyncio.gather(stream, inventory, return_exceptions=True)

    async def _watch_inventory(self) -> bool:
        # Removal and late interview results can arrive without a push event.
        # Preserve duplicates because separate endpoints can share the same ID.
        while True:
            await asyncio.sleep(INVENTORY_REFRESH_S)
            summaries = await self.client.device_summaries()
            current = {ieee: sorted(c["id"] for c in dev.get("capabilities", [])
                                    if isinstance(c, dict) and "id" in c)
                       for ieee, dev in self.state.devices.items()}
            if {d["ieee"]: sorted(d.get("capabilities", [])) for d in summaries} != current:
                return True

    async def _consume_stream(self) -> bool:
        async with aclosing(self.client.stream(self.state.last_seq)) as stream:
            async for msg in stream:
                if msg.get("type") == "subscribed":
                    self._backoff.reset()
                    self._set_connected(True)
                    continue
                result = self.state.apply(msg)
                if result == RESYNC:
                    _LOGGER.info("hub %s: events were missed, resynchronising", self.hub_id)
                    return True
                if isinstance(result, Change):
                    self._apply_change(result)
        return False

    async def run(self) -> None:
        while not self._stopping:
            retry_after: float | None = None
            try:
                if await self._session():
                    # Resync: straight back for a fresh snapshot. Entities
                    # stay available; their state is replaced, not lost.
                    continue
            except StipsAuthError as err:
                # A rejected token, or a certificate that no longer matches the
                # pinned one (StipsIdentityChanged): both need the owner to pair again.
                _LOGGER.warning("hub %s: %s; re-pairing needed", self.hub_id, err)
                self.auth_failed = True
                self._set_connected(False)
                if self._on_auth_failed is not None:
                    self._on_auth_failed()
                return
            except StipsRateLimited as err:
                retry_after = err.retry_after
            except (StipsConnectionError, StipsError) as err:
                _LOGGER.debug("hub %s: %s", self.hub_id, err)
            self._set_connected(False)
            if self._stopping:
                return
            await self._sleep(self._backoff.next_delay(retry_after))

    def start(self) -> asyncio.Task:
        self._stopping = False
        self._task = asyncio.ensure_future(self.run())
        return self._task

    async def stop(self) -> None:
        self._stopping = True
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        self._set_connected(False)
