"""Command line interface for phonectl."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime

from phonectl.analyze import device as device_inventory
from phonectl.analyze.packages import list_packages
from phonectl.core.adb import AdbClient, AdbCommandError, AdbError
from phonectl.paths import LOG_DIR, SCREENSHOT_DIR
from phonectl.ui.server import serve


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="phonectl", description="Android device management over USB")
    parser.add_argument("-s", "--serial", help="device serial, passed to adb -s")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("devices", help="list connected devices")
    sub.add_parser("info", help="device model and Android version")
    sub.add_parser("battery", help="battery status")
    sub.add_parser("screenshot", help="capture the screen to screenshots/")
    sub.add_parser("logs", help="dump logcat to logs/")

    scan = sub.add_parser("scan", help="full device inventory")
    scan.add_argument("--json", action="store_true", help="print raw JSON")

    packages = sub.add_parser("packages", help="list installed packages")
    packages.add_argument("--json", action="store_true")
    packages.add_argument("--system", action="store_true", help="only system packages")
    packages.add_argument("--user", action="store_true", help="only non-system packages")
    packages.add_argument("--disabled", action="store_true", help="only disabled packages")

    procs = sub.add_parser("processes", help="list running processes")
    procs.add_argument("--json", action="store_true")

    props = sub.add_parser("props", help="dump system properties")
    props.add_argument("--json", action="store_true")

    shell = sub.add_parser("shell", help="run a raw shell command on the device")
    shell.add_argument("command")

    web = sub.add_parser("web", help="start the local web console")
    web.add_argument("--host", default="127.0.0.1", help="bind address (default: 127.0.0.1)")
    web.add_argument("--port", type=int, default=8765, help="port (default: 8765)")
    web.add_argument("--no-browser", action="store_true", help="do not open a browser")
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    adb = AdbClient(serial=args.serial)
    try:
        return _dispatch(args, adb)
    except AdbError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


def _dispatch(args, adb: AdbClient) -> int:
    if args.command == "devices":
        devices = adb.devices()
        if not devices:
            print("No devices connected.")
        for device in devices:
            label = f"{device.serial}\t{device.state}"
            if device.model:
                label += f"\t{device.model}"
            print(label)
    elif args.command == "info":
        adb.ensure_device()
        model = adb.shell("getprop ro.product.model")
        android = adb.shell("getprop ro.build.version.release")
        print(f"Device model:    {model or 'unknown'}")
        print(f"Android version: {android or 'unknown'}")
    elif args.command == "battery":
        adb.ensure_device()
        print(adb.shell("dumpsys battery"))
    elif args.command == "screenshot":
        _capture_screenshot(adb)
    elif args.command == "logs":
        _collect_logs(adb)
    elif args.command == "scan":
        data = device_inventory.overview(adb)
        print(json.dumps(data, indent=2) if args.json else _format_scan(data))
    elif args.command == "packages":
        packages = list_packages(adb)
        if args.system:
            packages = [p for p in packages if p["system"]]
        if args.user:
            packages = [p for p in packages if not p["system"]]
        if args.disabled:
            packages = [p for p in packages if p["disabled"]]
        if args.json:
            print(json.dumps(packages, indent=2))
        else:
            for package in packages:
                flags = []
                if package["system"]:
                    flags.append("system")
                if package["disabled"]:
                    flags.append("disabled")
                print(f"{package['name']}\t{','.join(flags)}" if flags else package["name"])
    elif args.command == "processes":
        rows = device_inventory.processes(adb)
        if args.json:
            print(json.dumps(rows, indent=2))
        else:
            for row in rows:
                print(f"{row['pid'] or 0:>6}  {(row['user'] or '?'):<12} {row['rss_kb'] or 0:>8} KB  {row['name']}")
    elif args.command == "props":
        data = device_inventory.props(adb)
        if args.json:
            print(json.dumps(data, indent=2))
        else:
            for key in sorted(data):
                print(f"{key}={data[key]}")
    elif args.command == "shell":
        adb.ensure_device()
        print(adb.shell(args.command))
    elif args.command == "web":
        serve(adb, host=args.host, port=args.port, open_browser=not args.no_browser)
    return 0


def _capture_screenshot(adb: AdbClient) -> None:
    SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
    output = SCREENSHOT_DIR / f"screenshot_{datetime.now():%Y%m%d_%H%M%S}.png"
    adb.ensure_device()
    data = adb.screencap()
    output.write_bytes(data)
    print("Screenshot captured successfully.")
    print(f"Saved to: {output}")
    print(f"Size: {len(data):,} bytes")


def _collect_logs(adb: AdbClient) -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    output = LOG_DIR / f"android_logs_{datetime.now():%Y%m%d_%H%M%S}.txt"
    adb.ensure_device()  # fail fast instead of hanging on logcat
    print("Collecting Android logs...")
    proc = adb.stream("logcat", "-d", "-v", "threadtime")
    try:
        with output.open("w", encoding="utf-8") as handle:
            for line in proc.stdout:
                handle.write(line)
    finally:
        proc.wait()
    if proc.returncode != 0:
        stderr = (proc.stderr.read() or "").strip()
        output.unlink(missing_ok=True)
        raise AdbCommandError(stderr or "logcat failed", proc.returncode, stderr)
    print("Log collection completed.")
    print(f"Saved to: {output}")
    print(f"Size: {output.stat().st_size:,} bytes")


def _format_scan(data: dict) -> str:
    device = data.get("device", {})
    caps = data.get("capabilities", {})
    battery = data.get("battery", {})
    memory = data.get("memory", {})
    lines = [
        f"Model:         {device.get('model')} ({device.get('manufacturer')})",
        f"Android:       {device.get('android')} (SDK {device.get('sdk')})",
        f"Build:         {device.get('build')}",
        f"Serial:        {device.get('serial')}",
        f"SELinux:       {caps.get('selinux')}",
        f"su binary:     {caps.get('su') or 'none'}",
        f"Shell UID:     {caps.get('shell_uid')}",
        f"Verified boot: {data.get('security', {}).get('verified_boot')}",
        f"Battery:       {battery.get('level')}% ({battery.get('status')}) {battery.get('temperature_c')} C",
        f"Memory:        {memory.get('available_mb')} MB available / {memory.get('total_mb')} MB",
        f"Uptime:        {data.get('uptime_s')} s",
    ]
    for entry in data.get("storage", []):
        lines.append(f"Storage {entry.get('mount')}: {entry.get('used_kb')} KB used / {entry.get('total_kb')} KB")
    return "\n".join(lines)
