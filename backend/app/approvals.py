"""Asynchronous manager of interactive approvals for diffs and terminal commands."""

from __future__ import annotations

import asyncio


class ApprovalManager:
    """Coordinate pending futures between the agent loop and decision endpoints."""

    def __init__(self) -> None:
        self._pending: dict[str, asyncio.Future[bool]] = {}

    def _create_future(self, key: str) -> asyncio.Future[bool]:
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[bool] = loop.create_future()
        self._pending[key] = fut
        return fut

    async def wait_for_diff(self, diff_id: str, timeout_s: float = 600.0) -> bool:
        key = f"diff:{diff_id}"
        fut = self._create_future(key)
        try:
            return await asyncio.wait_for(fut, timeout=timeout_s)
        except asyncio.TimeoutError:
            return False
        finally:
            self._pending.pop(key, None)

    async def wait_for_command(self, approval_id: str, timeout_s: float = 600.0) -> bool:
        key = f"cmd:{approval_id}"
        fut = self._create_future(key)
        try:
            return await asyncio.wait_for(fut, timeout=timeout_s)
        except asyncio.TimeoutError:
            return False
        finally:
            self._pending.pop(key, None)

    def resolve_diff(self, diff_id: str, approved: bool) -> bool:
        fut = self._pending.get(f"diff:{diff_id}")
        if fut and not fut.done():
            fut.set_result(approved)
            return True
        return False

    def resolve_command(self, approval_id: str, approved: bool) -> bool:
        fut = self._pending.get(f"cmd:{approval_id}")
        if fut and not fut.done():
            fut.set_result(approved)
            return True
        return False

    def cancel_all(self) -> None:
        for fut in list(self._pending.values()):
            if not fut.done():
                fut.set_result(False)
        self._pending.clear()
