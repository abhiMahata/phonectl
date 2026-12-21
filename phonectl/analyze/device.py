"""Read-only device inventory: identity, system state and processes."""

from __future__ import annotations

import re

from phonectl.core.adb import AdbClient

SECTION = "__PHONECTL__"

OVERVIEW_SCRIPT = "\n".join(
    [
        f"echo {SECTION}MODEL",
        "getprop ro.product.model",
        f"echo {SECTION}MANUFACTURER",
        "getprop ro.product.manufacturer",
        f"echo {SECTION}ANDROID",
        "getprop ro.build.version.release",
        f"echo {SECTION}SDK",
        "getprop ro.build.version.sdk",
        f"echo {SECTION}BUILD",
        "getprop ro.build.display.id",
        f"echo {SECTION}SERIAL",
        "getprop ro.serialno",
        f"echo {SECTION}SELINUX",
        "getenforce 2>/dev/null || echo unknown",
        f"echo {SECTION}VERIFIED_BOOT",
        "getprop ro.boot.verifiedbootstate",
        f"echo {SECTION}UID",
        "id -u",
        f"echo {SECTION}SU",
        "command -v su || true",
        f"echo {SECTION}UPTIME",
        "cat /proc/uptime",
        f"echo {SECTION}BATTERY",
        "dumpsys battery",
        f"echo {SECTION}STORAGE",
        "df -k /data /sdcard 2>/dev/null",
        f"echo {SECTION}MEMORY",
        "cat /proc/meminfo",
    ]
)

PS_SCRIPT = "ps -A -o PID,USER,NAME,RSS 2>/dev/null || ps -A"

PROP_LINE = re.compile(r"^\[([^\]]+)\]: \[(.*)\]$")


def _sections(text: str) -> dict[str, str]:
    sections: dict[str, list[str]] = {}
    current: str | None = None
    for line in text.splitlines():
        if line.startswith(SECTION):
            current = line[len(SECTION):].strip()
            sections[current] = []
        elif current is not None:
            sections[current].append(line)
    return {name: "\n".join(lines).strip() for name, lines in sections.items()}


def _int(value, default=None):
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


def _parse_battery(text: str) -> dict:
    fields: dict[str, str] = {}
    for line in text.splitlines():
        key, separator, value = line.partition(":")
        if separator:
            fields[key.strip()] = value.strip()
    statuses = {"1": "unknown", "2": "charging", "3": "discharging", "4": "not charging", "5": "full"}
    temperature = _int(fields.get("temperature"))
    return {
        "level": _int(fields.get("level")),
        "status": statuses.get(fields.get("status", ""), fields.get("status")),
        "health": _int(fields.get("health")),
        "temperature_c": None if temperature is None else temperature / 10,
        "voltage_mv": _int(fields.get("voltage")),
    }


def _parse_df(text: str) -> list[dict]:
    entries = []
    lines = [line for line in text.splitlines() if line.strip()]
    for line in lines[1:]:
        parts = line.split()
        if len(parts) < 6:
            continue
        entries.append(
            {
                "filesystem": parts[0],
                "total_kb": _int(parts[1]),
                "used_kb": _int(parts[2]),
                "available_kb": _int(parts[3]),
                "use": parts[4],
                "mount": parts[5],
            }
        )
    return entries


def _parse_meminfo(text: str) -> dict:
    fields: dict[str, int] = {}
    for line in text.splitlines():
        key, _, rest = line.partition(":")
        values = rest.strip().split()
        if values and values[0].isdigit():
            fields[key] = int(values[0])
    total = round(fields["MemTotal"] / 1024) if "MemTotal" in fields else None
    available = round(fields["MemAvailable"] / 1024) if "MemAvailable" in fields else None
    return {"total_mb": total, "available_mb": available}


def overview(adb: AdbClient) -> dict:
    """One batched shell call: identity, capabilities, battery, storage, memory."""
    adb.ensure_device()
    sections = _sections(adb.shell(OVERVIEW_SCRIPT, timeout=20))

    shell_uid = _int(sections.get("UID"))
    uptime_s = None
    uptime = sections.get("UPTIME", "").split()
    if uptime:
        try:
            uptime_s = float(uptime[0])
        except ValueError:
            pass

    return {
        "device": {
            "model": sections.get("MODEL") or None,
            "manufacturer": sections.get("MANUFACTURER") or None,
            "android": sections.get("ANDROID") or None,
            "sdk": _int(sections.get("SDK")),
            "build": sections.get("BUILD") or None,
            "serial": sections.get("SERIAL") or None,
        },
        "capabilities": {
            "shell": True,
            "shell_uid": shell_uid,
            "root_shell": shell_uid == 0,
            "su": sections.get("SU") or None,
            "selinux": sections.get("SELINUX") or "unknown",
        },
        "security": {"verified_boot": sections.get("VERIFIED_BOOT") or "unknown"},
        "battery": _parse_battery(sections.get("BATTERY", "")),
        "storage": _parse_df(sections.get("STORAGE", "")),
        "memory": _parse_meminfo(sections.get("MEMORY", "")),
        "uptime_s": uptime_s,
    }


def props(adb: AdbClient) -> dict[str, str]:
    adb.ensure_device()
    result: dict[str, str] = {}
    for line in adb.shell("getprop").splitlines():
        match = PROP_LINE.match(line.strip())
        if match:
            result[match.group(1)] = match.group(2)
    return result


def processes(adb: AdbClient) -> list[dict]:
    adb.ensure_device()
    return parse_ps(adb.shell(PS_SCRIPT))


def parse_ps(text: str) -> list[dict]:
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines:
        return []
    header = lines[0].split()
    keys = [column.lower() for column in header]
    rows = []
    for line in lines[1:]:
        columns = line.split(None, len(header) - 1)
        if len(columns) != len(header):
            continue
        row = dict(zip(keys, columns))
        rows.append(
            {
                "pid": _int(row.get("pid")),
                "user": row.get("user"),
                "name": row.get("name"),
                "rss_kb": _int(row.get("rss")),
            }
        )
    rows.sort(key=lambda row: row["rss_kb"] or 0, reverse=True)
    return rows
