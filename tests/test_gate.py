"""The busy check, daily cap and refund shared by grading, playbooks and Poe."""

import asyncio
from datetime import datetime, timezone

import pytest

from app.daily_cap import DailyCap, Gate
from app.errors import AppError

NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


def gate(cap=1, slots=1) -> Gate:
    return Gate(slots, DailyCap(cap, "test_limit", "Spent.", lambda: NOW), "Busy.")


async def ok():
    return "done"


def failing(code):
    async def call():
        raise AppError(502, code, "Failed.")

    return call


def run(g: Gate, call, user="u1"):
    return asyncio.run(g.run(user, call))


def test_calls_count_against_the_cap():
    g = gate(cap=1)
    assert run(g, ok) == "done"
    with pytest.raises(AppError) as spent:
        run(g, ok)
    assert spent.value.code == "test_limit"
    assert spent.value.retry_after > 0


def test_each_user_has_their_own_cap():
    g = gate(cap=1)
    run(g, ok, "u1")
    assert run(g, ok, "u2") == "done"


def test_unanswered_failure_is_refunded():
    g = gate(cap=1)
    with pytest.raises(AppError):
        run(g, failing("provider_unavailable"))
    assert run(g, ok) == "done"


@pytest.mark.parametrize("code", ["response_truncated", "invalid_model_response"])
def test_answered_failure_still_counts(code):
    g = gate(cap=1)
    with pytest.raises(AppError):
        run(g, failing(code))
    with pytest.raises(AppError) as spent:
        run(g, ok)
    assert spent.value.code == "test_limit"


def test_busy_is_refused_before_spending_the_cap():
    g = gate(cap=1, slots=1)

    async def while_full():
        await g.slots.acquire()
        with pytest.raises(AppError) as busy:
            await g.run("u1", ok)
        g.slots.release()
        return busy.value

    busy = asyncio.run(while_full())
    assert (busy.status_code, busy.code, busy.retry_after) == (503, "busy", 30)
    assert run(g, ok) == "done"


def test_no_user_skips_the_cap():
    g = gate(cap=0)
    assert run(g, ok, None) == "done"
