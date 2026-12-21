"""Package inventory from a single batched adb shell call."""

from phonectl.core.adb import AdbClient

SECTION = "__PHONECTL__"

PACKAGE_SCRIPT = "\n".join(
    [
        "pm list packages -f",
        f"echo {SECTION}SYSTEM",
        "pm list packages -s",
        f"echo {SECTION}THIRD",
        "pm list packages -3",
        f"echo {SECTION}ENABLED",
        "pm list packages -e",
        f"echo {SECTION}DISABLED",
        "pm list packages -d",
    ]
)


def list_packages(adb: AdbClient) -> list[dict]:
    adb.ensure_device()
    return parse_packages(adb.shell(PACKAGE_SCRIPT, timeout=30))


def _new_entry(name: str, apk: str | None = None) -> dict:
    return {
        "name": name,
        "apk": apk,
        "system": False,
        "third_party": False,
        "enabled": True,
        "disabled": False,
    }


def parse_packages(text: str) -> list[dict]:
    sections: dict[str, list[str]] = {"paths": []}
    current = "paths"
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith(SECTION):
            current = line[len(SECTION):].strip().lower()
            sections.setdefault(current, [])
        else:
            sections[current].append(line)

    packages: dict[str, dict] = {}
    for entry in sections["paths"]:
        if not entry.startswith("package:"):
            continue
        apk, _, name = entry[len("package:"):].rpartition("=")
        packages[name] = _new_entry(name, apk or None)

    for section, flag in (
        ("system", "system"),
        ("third", "third_party"),
        ("enabled", "enabled"),
        ("disabled", "disabled"),
    ):
        for entry in sections.get(section, []):
            name = entry[len("package:"):] if entry.startswith("package:") else entry
            package = packages.setdefault(name, _new_entry(name))
            if flag == "disabled":
                package["disabled"] = True
                package["enabled"] = False
            else:
                package[flag] = True

    return sorted(packages.values(), key=lambda package: package["name"])
