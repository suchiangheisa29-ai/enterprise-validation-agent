"""One SQLite row per validation run."""
import hashlib
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

DB_PATH = Path(__file__).resolve().parents[1] / "data" / "runs.db"
FIELDS = ["timestamp", "input_hash", "row_count", "violation_count", "not_checked_count",
          "rule_version", "prompt_version", "mode", "model", "latency_ms"]


def hash_input(data):
    """Fingerprint the uploaded bytes, so the file itself is never stored."""
    return hashlib.sha256(data).hexdigest()


def log_run(record, path=None):
    """Save one run. `record` holds every field except the timestamp."""
    path = Path(path or DB_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    row = {**record, "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute(f"CREATE TABLE IF NOT EXISTS runs ({', '.join(FIELDS)})")
        connection.execute(
            f"INSERT INTO runs ({', '.join(FIELDS)}) VALUES ({', '.join('?' * len(FIELDS))})",
            [row[field] for field in FIELDS])
