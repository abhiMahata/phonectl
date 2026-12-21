"""Filesystem locations used by phonectl."""

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SCREENSHOT_DIR = PROJECT_ROOT / "screenshots"
LOG_DIR = PROJECT_ROOT / "logs"
SNAPSHOT_DIR = LOG_DIR / "snapshots"
AUDIT_LOG = LOG_DIR / "audit.jsonl"
