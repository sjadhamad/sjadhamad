"""SQLite storage for runs and time-series samples (blueprint tool choice: SQLite)."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    scenario TEXT NOT NULL,
    ts TEXT NOT NULL,
    power_source TEXT,
    context_json TEXT NOT NULL,
    result_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS samples (
    run_id INTEGER NOT NULL REFERENCES runs(id),
    ts TEXT NOT NULL,
    metric TEXT NOT NULL,
    value REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_runs_scenario_ts ON runs(scenario, ts);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Store:
    def __init__(self, data_dir: Path):
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.data_dir / "baseline_lab.db"
        self.conn = sqlite3.connect(self.db_path)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def save_run(self, scenario: str, context: dict, result: dict,
                 power_source: Optional[str] = None) -> int:
        cur = self.conn.execute(
            "INSERT INTO runs (scenario, ts, power_source, context_json, result_json) "
            "VALUES (?, ?, ?, ?, ?)",
            (
                scenario,
                _now(),
                power_source or context.get("power_source"),
                json.dumps(context, ensure_ascii=False),
                json.dumps(result, ensure_ascii=False),
            ),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def save_samples(self, run_id: int, rows: list[tuple[str, str, float]]) -> None:
        self.conn.executemany(
            "INSERT INTO samples (run_id, ts, metric, value) VALUES (?, ?, ?, ?)",
            [(run_id, ts, metric, float(value)) for ts, metric, value in rows],
        )
        self.conn.commit()

    def latest(self, scenario: str, power_source: Optional[str] = None) -> Optional[dict]:
        sql = "SELECT * FROM runs WHERE scenario = ?"
        args: list = [scenario]
        if power_source:
            sql += " AND power_source = ?"
            args.append(power_source)
        sql += " ORDER BY id DESC LIMIT 1"
        row = self.conn.execute(sql, args).fetchone()
        return self._row(row) if row else None

    def history(self, scenario: str, limit: int = 50) -> list[dict]:
        rows = self.conn.execute(
            "SELECT * FROM runs WHERE scenario = ? ORDER BY id DESC LIMIT ?",
            (scenario, limit),
        ).fetchall()
        return [self._row(r) for r in rows]

    @staticmethod
    def _row(row: sqlite3.Row) -> dict:
        return {
            "id": row["id"],
            "scenario": row["scenario"],
            "ts": row["ts"],
            "power_source": row["power_source"],
            "context": json.loads(row["context_json"]),
            "result": json.loads(row["result_json"]),
        }

    def close(self) -> None:
        self.conn.close()
