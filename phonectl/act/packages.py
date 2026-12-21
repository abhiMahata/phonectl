"""Package mutations: plan first, then execute with an audit trail."""

from __future__ import annotations

import json
import re
from datetime import datetime

from phonectl.core.adb import AdbClient
from phonectl.paths import AUDIT_LOG

PACKAGE_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.]*$")

ACTIONS = {
    "disable": {
        "template": "pm disable-user --user 0 {package}",
        "reversible": "pm enable {package}",
    },
    "enable": {
        "template": "pm enable {package}",
        "reversible": None,
    },
    "uninstall-user": {
        "template": "pm uninstall --user 0 {package}",
        "reversible": "cmd package install-existing {package}",
    },
    "force-stop": {
        "template": "am force-stop {package}",
        "reversible": None,
    },
    "clear": {
        "template": "pm clear --user 0 {package}",
        "reversible": None,
    },
}


def plan(action: str, package: str) -> dict:
    """Describe an action without running it."""
    if action not in ACTIONS:
        raise ValueError(f"unknown action: {action!r}")
    if not package or not PACKAGE_RE.match(package):
        raise ValueError(f"invalid package name: {package!r}")
    spec = ACTIONS[action]
    return {
        "action": action,
        "package": package,
        "command": spec["template"].format(package=package),
        "reversible": spec["reversible"].format(package=package) if spec["reversible"] else None,
    }


def execute(adb: AdbClient, action: str, package: str, armed: bool = False, dry_run: bool = False) -> dict:
    planned = plan(action, package)
    if dry_run:
        return {"plan": planned}
    if not armed:
        raise PermissionError("actions are disarmed; arm them first")
    adb.ensure_device()
    output = adb.shell(planned["command"], timeout=30)
    _audit(planned, output)
    return {"ok": True, "plan": planned, "output": output}


def _audit(planned: dict, output: str) -> None:
    AUDIT_LOG.parent.mkdir(parents=True, exist_ok=True)
    entry = {
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        **planned,
        "output": output[-4000:],
    }
    with AUDIT_LOG.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry) + "\n")
