import asyncio

import pytest

from app.services.thread_lock import ThreadLock, advisory_key


def test_advisory_key_is_stable_and_fits_signed_bigint():
    assert advisory_key("thread:a") == advisory_key("thread:a")
    assert advisory_key("thread:a") != advisory_key("thread:b")
    assert -(2**63) <= advisory_key("thread:a") < 2**63


@pytest.mark.asyncio
async def test_in_process_lock_serializes_the_same_thread():
    lock = ThreadLock()
    assert not lock.distributed
    active = 0
    peak = 0

    async def worker():
        nonlocal active, peak
        async with lock.hold("thread"):
            active += 1
            peak = max(peak, active)
            await asyncio.sleep(0.05)
            active -= 1

    await asyncio.gather(*(worker() for _ in range(4)))
    assert peak == 1


@pytest.mark.asyncio
async def test_in_process_lock_does_not_block_other_threads():
    lock = ThreadLock()
    started = asyncio.Event()
    release = asyncio.Event()

    async def holder():
        async with lock.hold("a"):
            started.set()
            await release.wait()

    async def other():
        await started.wait()
        async with lock.hold("b"):
            release.set()

    await asyncio.wait_for(asyncio.gather(holder(), other()), timeout=2)
