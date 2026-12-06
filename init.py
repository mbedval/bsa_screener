#!/usr/bin/env python3
"""
BSA Screener - Database & Master Data Initialization Script (SQLite).

Sets up the SQLite database schema and seeds all master metadata tables
(Phase 0 Golden Master Baseline) in a single command.

Usage:
    python init.py            Initialize schema & seed full master data (safe / idempotent)
    python init.py --reset    Delete existing SQLite database and recreate from scratch
    python init.py --offline  Skip online NSE sync and seed from local data/*.csv files
    python init.py --sample   Seed *_sample.csv datasets instead of *_production.csv
"""

import argparse
import os
import sqlite3
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from engine.database.seeder import load_csv_files
from engine.utils.checkpoint import clear_all_checkpoints

MASTER_SUMMARY_TABLES = [
    "system_config",
    "ticker_mappings",
    "sectors",
    "indices_master",
    "ticker_master",
    "ticker_sector",
    "fno_stock_master",
    "fno_index_master",
    "opportunities_risk",
    "watchlist",
    "watchlist_items",
    "users",
    "alternative_names",
    "excluded_tickers",
    "broker_recommendations",
]


def _load_env(env_file: Path) -> None:
    """Ensure .env exists and load environment variables into os.environ."""
    if not env_file.exists():
        env_file.write_text(
            "# BSA Screener Environment Configuration\n"
            "SQLITE_PATH=data/bsa_db.sqlite3\n",
            encoding="utf-8",
        )
        print(f"[+] Created default '{env_file.name}' configuration.")

    try:
        from dotenv import load_dotenv
        load_dotenv(env_file)
    except ImportError:
        for line in env_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip())


def _resolve_db_path() -> Path:
    """Resolve the SQLite database path relative to project root."""
    raw = os.getenv("SQLITE_PATH", "data/bsa_db.sqlite3")
    p = Path(raw)
    if not p.is_absolute():
        p = ROOT_DIR / p
    os.environ["SQLITE_PATH"] = str(p)
    return p


def _delete_existing_db(db_path: Path) -> None:
    """Remove existing SQLite database and WAL/SHM sidecar files."""
    removed = []
    for target in (db_path, Path(f"{db_path}-wal"), Path(f"{db_path}-shm")):
        if target.exists():
            target.unlink()
            removed.append(target.name)
    if removed:
        print(f"[OK] Removed existing database files: {', '.join(removed)}")
    else:
        print(f"[i] No existing database at '{db_path}'. Starting fresh.")


def _apply_schema(db_path: Path, schema_file: Path) -> bool:
    """Create database directory and apply DDL schema."""
    if not schema_file.exists():
        print(f"[X] Schema file not found: {schema_file}")
        return False

    db_path.parent.mkdir(parents=True, exist_ok=True)
    schema_sql = schema_file.read_text(encoding="utf-8")

    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.executescript(schema_sql)
        conn.commit()
        print(f"[OK] Schema initialized at '{db_path}'.")
        return True
    except Exception as exc:
        print(f"[X] Failed to apply schema: {exc}")
        return False
    finally:
        conn.close()


def _print_summary(db_path: Path) -> None:
    """Print row counts for all master tables after initialization."""
    conn = sqlite3.connect(str(db_path))
    try:
        print("\nMaster Table Summary:")
        for table in MASTER_SUMMARY_TABLES:
            try:
                count = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                print(f"  - {table:<24} {count:>5} rows")
            except sqlite3.Error:
                pass
    finally:
        conn.close()


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Initialize BSA Screener SQLite database and seed master data."
    )
    parser.add_argument(
        "--reset", "--fresh",
        action="store_true",
        dest="reset",
        help="Delete any existing SQLite database file and rebuild from scratch.",
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Skip online NSE Nifty 500 / F&O sync and use cached local CSV files.",
    )
    parser.add_argument(
        "--sample",
        action="store_true",
        help="Seed *_sample.csv datasets instead of *_production.csv.",
    )
    parser.add_argument(
        "-y", "--yes",
        action="store_true",
        help="Accepted for compatibility (script runs non-interactively by default).",
    )
    args = parser.parse_args()

    os.chdir(ROOT_DIR)
    _load_env(ROOT_DIR / ".env")
    db_path = _resolve_db_path()
    schema_file = ROOT_DIR / "engine" / "database" / "schema.sql"
    data_dir = str(ROOT_DIR / "data")
    suffix = "_sample.csv" if args.sample else "_production.csv"

    print("==================================================")
    print("BSA SCREENER - DATABASE & MASTER INITIALIZATION")
    print("==================================================")
    print(f"Database : {db_path}")
    print(f"Dataset  : *{suffix}")

    if args.reset:
        print("\n[1/3] Resetting existing database...")
        _delete_existing_db(db_path)
    else:
        print("\n[1/3] Preparing database environment...")

    clear_all_checkpoints()

    print("\n[2/3] Initializing database schema...")
    if not _apply_schema(db_path, schema_file):
        return 1

    print("\n[3/3] Seeding master data...")
    if not load_csv_files(
        file_suffix=suffix,
        data_dir=data_dir,
        verbose=True,
        offline=args.offline,
    ):
        print("[X] Master data seeding failed.")
        return 1

    _print_summary(db_path)

    print("\n==================================================")
    print("[OK] DATABASE & MASTER SETUP COMPLETE!")
    if not args.reset:
        print("Tip: Run 'python init.py --reset' to wipe and rebuild from scratch.")
    print("==================================================")
    return 0


if __name__ == "__main__":
    sys.exit(main())
