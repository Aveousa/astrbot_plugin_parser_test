import asyncio
from datetime import datetime, timedelta, timezone

from core.daily_stats import DailyParseStats


def test_concurrent_counts_survive_restart_and_separate_instances(tmp_path):
    tz = timezone(timedelta(hours=8))

    async def run():
        stats = DailyParseStats(tmp_path, tz)
        assert (await stats.snapshot())["total"] == 0
        await asyncio.gather(*(stats.record("a", "123") for _ in range(12)))
        await stats.record("a", "456")
        await stats.record("b", "123")
        data = await DailyParseStats(tmp_path, tz).snapshot()
        assert data["total"] == 14
        assert data["groups"] == [
            {"platform_id": "a", "group_id": "123", "count": 12},
            {"platform_id": "a", "group_id": "456", "count": 1},
            {"platform_id": "b", "group_id": "123", "count": 1},
        ]

    asyncio.run(run())


def test_midnight_rollover_without_new_messages(tmp_path, monkeypatch):
    tz = timezone(timedelta(hours=8))
    stats = DailyParseStats(tmp_path, tz)
    now = datetime(2026, 12, 31, 23, 59, 59, tzinfo=tz)
    monkeypatch.setattr(stats, "_now", lambda: now)
    asyncio.run(stats.record("bot", "123"))
    assert asyncio.run(stats.snapshot())["reset_in_ms"] == 1000
    now += timedelta(seconds=1)
    snapshot = asyncio.run(stats.snapshot())
    assert snapshot["date"] == "2027-01-01"
    assert snapshot["total"] == 0 and snapshot["groups"] == []
    asyncio.run(stats.record("bot", "123"))
    stats._increment("bot", "123", "2026-12-31")
    assert asyncio.run(stats.snapshot())["total"] == 1
