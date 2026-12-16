"""Process-local queue and concurrency control."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from time import perf_counter

from nexus.core.tools import ToolStatus

from .types import ToolFault


class ToolScheduler:
    def __init__(self, concurrency: int = 8, queue_capacity: int = 32) -> None:
        if concurrency < 1 or queue_capacity < 0:
            raise ValueError("Invalid scheduler capacity")
        self._slots = asyncio.Semaphore(concurrency)
        self._serial = asyncio.Lock()
        self._capacity = concurrency + queue_capacity
        self._tasks: set[asyncio.Task[object]] = set()
        self.queued = 0
        self.active = 0
        self.peak = 0

    @asynccontextmanager
    async def slot(self, *, serial: bool, wait: float) -> AsyncIterator[float]:
        if self.queued + self.active >= self._capacity:
            raise ToolFault("TOOL_QUEUE_FULL", ToolStatus.DENIED)
        self.queued += 1
        admission = perf_counter()
        lock = False
        slot = False
        try:
            try:
                async with asyncio.timeout(wait):
                    if serial:
                        await self._serial.acquire()
                        lock = True
                    await self._slots.acquire()
                    slot = True
            except TimeoutError:
                raise ToolFault("TOOL_QUEUE_TIMEOUT", ToolStatus.TIMEOUT) from None
            finally:
                self.queued -= 1
            self.active += 1
            self.peak = max(self.peak, self.active)
            try:
                yield perf_counter() - admission
            finally:
                self.active -= 1
        finally:
            if slot:
                self._slots.release()
            if lock:
                self._serial.release()

    def detach[T](self, task: asyncio.Task[T]) -> None:
        # The task keeps its slot until the still-running operation actually exits.
        self._tasks.add(task)

        def observe(done: asyncio.Task[T]) -> None:
            self._tasks.discard(done)
            if not done.cancelled():
                done.exception()

        task.add_done_callback(observe)

    async def drain(self, timeout: float = 2) -> bool:
        if not self._tasks:
            return True
        _, pending = await asyncio.wait(tuple(self._tasks), timeout=timeout)
        return not pending
