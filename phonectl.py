import argparse
import subprocess
import sys
from datetime import datetime
from pathlib import Path


SCREENSHOT_DIR = Path(__file__).parent / "screenshots"


def run_adb(*args, timeout=15):
    """Run an ADB command and return its text output."""
    try:
        result = subprocess.run(
            ["adb", *args],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )

        if result.returncode != 0:
            print(result.stderr.strip() or "ADB command failed.")
            sys.exit(1)

        return result.stdout.strip()

    except FileNotFoundError:
        print("Error: ADB is not installed or not on PATH.")
        sys.exit(1)
    except subprocess.TimeoutExpired:
        print("Error: ADB command timed out.")
        sys.exit(1)


def capture_screenshot():
    """Capture the Android screen and save it as a PNG."""
    SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    output_file = SCREENSHOT_DIR / f"screenshot_{timestamp}.png"

    try:
        result = subprocess.run(
            ["adb", "exec-out", "screencap", "-p"],
            capture_output=True,
            timeout=20,
            check=False,
        )

        if result.returncode != 0 or not result.stdout:
            print("Error: Screenshot capture failed.")
            if result.stderr:
                print(result.stderr.decode(errors="replace"))
            sys.exit(1)

        # PNG files begin with this eight-byte signature.
        if not result.stdout.startswith(b"\x89PNG\r\n\x1a\n"):
            print("Error: Received data is not a valid PNG image.")
            sys.exit(1)

        output_file.write_bytes(result.stdout)

        print("Screenshot captured successfully.")
        print(f"Saved to: {output_file}")
        print(f"Size: {len(result.stdout):,} bytes")

    except FileNotFoundError:
        print("Error: ADB is not installed or not on PATH.")
        sys.exit(1)
    except subprocess.TimeoutExpired:
        print("Error: Screenshot capture timed out.")
        sys.exit(1)
    except OSError as exc:
        print(f"Error saving screenshot: {exc}")
        sys.exit(1)


def collect_logs():
    """Collect Android system logs and save them locally."""
    log_dir = Path(__file__).parent / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    output_file = log_dir / f"android_logs_{timestamp}.txt"

    print("Collecting Android logs...")

    try:
        with output_file.open("w", encoding="utf-8") as log_file:
            result = subprocess.run(
                ["adb", "logcat", "-d", "-v", "threadtime"],
                stdout=log_file,
                stderr=subprocess.PIPE,
                text=True,
                timeout=60,
                check=False,
            )

        if result.returncode != 0:
            output_file.unlink(missing_ok=True)
            print("Error: Log collection failed.")
            print(result.stderr.strip() or "Unknown ADB error.")
            sys.exit(1)

        print("Log collection completed.")
        print(f"Saved to: {output_file}")
        print(f"Size: {output_file.stat().st_size:,} bytes")

    except FileNotFoundError:
        output_file.unlink(missing_ok=True)
        print("Error: ADB is not installed or not on PATH.")
        sys.exit(1)

    except subprocess.TimeoutExpired:
        output_file.unlink(missing_ok=True)
        print("Error: Log collection timed out.")
        sys.exit(1)

    except OSError as exc:
        print(f"Error saving logs: {exc}")
        sys.exit(1)


def main():
    parser = argparse.ArgumentParser(
        prog="phonectl",
        description="Android device management over USB",
    )

    parser.add_argument(
        "command",
        choices=[
            "devices",
            "info",
            "battery",
            "screenshot",
            "logs",
        ],
        help="Command to execute",
    )

    args = parser.parse_args()

    if args.command == "devices":
        print(run_adb("devices", "-l"))

    elif args.command == "info":
        model = run_adb(
            "shell", "getprop", "ro.product.model"
        )
        android = run_adb(
            "shell", "getprop", "ro.build.version.release"
        )

        print(f"Device model:    {model}")
        print(f"Android version: {android}")

    elif args.command == "battery":
        print(run_adb("shell", "dumpsys", "battery"))

    elif args.command == "screenshot":
        capture_screenshot()

    elif args.command == "logs":
        collect_logs()


if __name__ == "__main__":
    main()