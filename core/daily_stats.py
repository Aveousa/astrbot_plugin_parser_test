"""Daily successful group parses, independent of the media cache."""

import asyncio
import sqlite3
from contextlib import closing
from datetime import datetime, time, timedelta, tzinfo
from pathlib import Path


class DailyParseStats:
    def __init__(self, data_dir: Path, timezone: tzinfo):
        self.path = data_dir / "daily_parses.sqlite3"
        self.timezone = timezone

    def _now(self) -> datetime:
        return datetime.now(self.timezone)

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=2)
        try:
            db.execute("""CREATE TABLE IF NOT EXISTS counts (
                platform_id TEXT NOT NULL, group_id TEXT NOT NULL,
                day TEXT NOT NULL, count INTEGER NOT NULL,
                PRIMARY KEY (platform_id, group_id)
            )""")
        except sqlite3.Error:
            db.close()
            raise
        return db

    async def record(self, platform_id: str, group_id: str) -> None:
        day = self._now().date().isoformat()
        await asyncio.to_thread(self._increment, platform_id, group_id, day)

    def _increment(self, platform_id: str, group_id: str, day: str) -> None:
        # 同一群并发解析时由 SQLite 原子累加。跨零点延迟执行的旧任务不能覆盖新一天。
        with closing(self._connect()) as db, db:
            db.execute("DELETE FROM counts WHERE day < ?", (day,))
            db.execute(
                """INSERT INTO counts (platform_id, group_id, day, count) VALUES (?, ?, ?, 1)
                   ON CONFLICT(platform_id, group_id) DO UPDATE SET count = count + 1
                   WHERE counts.day = excluded.day""",
                (platform_id, group_id, day),
            )

    async def snapshot(self) -> dict:
        return await asyncio.to_thread(self._snapshot)

    def _snapshot(self) -> dict:
        now = self._now()
        day = now.date().isoformat()
        midnight = datetime.combine(
            now.date() + timedelta(days=1), time.min, self.timezone
        )
        # 即使零点后没有新消息，也不返回昨天的数据。
        with closing(self._connect()) as db:
            db.row_factory = sqlite3.Row
            groups = [
                dict(row)
                for row in db.execute(
                    """SELECT platform_id, group_id, count FROM counts WHERE day = ?
                   ORDER BY count DESC, platform_id, group_id""",
                    (day,),
                )
            ]
        return {
            "date": day,
            "timezone": str(self.timezone),
            "updated_at": now.strftime("%H:%M:%S"),
            "reset_in_ms": int((midnight.timestamp() - now.timestamp()) * 1000),
            "total": sum(row["count"] for row in groups),
            "groups": groups,
        }
