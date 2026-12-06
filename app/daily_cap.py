"""Rolling 24 hour request cap per user, shared by every model-calling feature."""

import asyncio
from collections import defaultdict, deque
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from typing import TypeVar

from app.errors import AppError

DAY = timedelta(days=1)
# The provider generated a reply (and charged for it) before these were raised.
ANSWERED = {"response_truncated", "invalid_model_response"}
BUSY_RETRY_SECONDS = 30
T = TypeVar("T")


class DailyCap:
    """ponytail: process memory, so a restart or Render wake resets it; accepted
    risk (code scanning #8). Move to Supabase if that starts costing quota."""

    def __init__(
        self, cap: int, code: str, message: str, clock: Callable[[], datetime]
    ) -> None:
        self.cap = cap
        self.code = code
        self.message = message
        self.clock = clock
        self._spent: dict[str, deque] = defaultdict(deque)

    def spend(self, user_id: str) -> datetime:
        """Count one call, or raise 429 with the seconds until a slot frees up."""
        now = self.clock()
        spent = self._spent[user_id]
        while spent and now - spent[0] >= DAY:
            spent.popleft()
        if len(spent) >= self.cap:
            wait = int((spent[0] + DAY - now).total_seconds()) + 1 if spent else 3600
            raise AppError(429, self.code, self.message, retry_after=wait)
        spent.append(now)
        return now

    def refund(self, user_id: str, spent: datetime, error: AppError) -> None:
        """Give back a call the provider never answered; answered ones cost quota."""
        if error.code in ANSWERED:
            return
        try:
            self._spent[user_id].remove(spent)
        except ValueError:
            pass


class Gate:
    """Busy check, then the daily cap, then the call; refunds calls the provider
    never answered. Busy comes first so a refused request costs nothing."""

    def __init__(self, slots: int, cap: DailyCap, busy_message: str) -> None:
        self.slots = asyncio.Semaphore(slots)
        self.cap = cap
        self.busy_message = busy_message

    async def run(self, user_id: str | None, call: Callable[[], Awaitable[T]]) -> T:
        """user_id None skips the cap (internal calls already counted elsewhere)."""
        if self.slots.locked():
            raise AppError(
                503, "busy", self.busy_message, retry_after=BUSY_RETRY_SECONDS
            )
        spent = self.cap.spend(user_id) if user_id else None
        try:
            async with self.slots:
                return await call()
        except AppError as error:
            if spent:
                self.cap.refund(user_id, spent, error)
            raise
