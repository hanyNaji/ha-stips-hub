"""Jittered exponential backoff for reconnecting to the hub.

Pure Python. Jitter matters: when a hub reboots, every client (phones, Home
Assistant, a second HA instance) reconnects at once, and without jitter they
retry in lock-step against a hub whose pairing and read rate limits are per
client but whose CPU is shared.
"""

from __future__ import annotations

import random
from typing import Callable


class Backoff:
    def __init__(
        self,
        base: float = 1.0,
        cap: float = 60.0,
        rand: Callable[[], float] = random.random,
    ) -> None:
        if base <= 0 or cap < base:
            raise ValueError("need 0 < base <= cap")
        self._base = base
        self._cap = cap
        self._rand = rand
        self.attempt = 0

    def next_delay(self, retry_after: float | None = None) -> float:
        """Seconds to wait before the next attempt.

        A Retry-After from the hub (429) is a floor, never shortened by
        jitter: the hub has said when it will accept the client again.
        """
        ceiling = min(self._cap, self._base * (2 ** min(self.attempt, 16)))
        self.attempt += 1
        delay = ceiling * (0.5 + 0.5 * self._rand())
        if retry_after is not None and retry_after > delay:
            delay = float(retry_after)
        return delay

    def reset(self) -> None:
        self.attempt = 0
