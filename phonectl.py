import argparse
import subprocess
import sys
def run_adb(*args):

    try:
        result = subprocess.run(
            ["adb", *args],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )

        if result.returncode != 0:
            print(result.stderr.strip() or "ADB command failed.")
            sys.exit(1)

        return result.stdout.strip()

    except FileNotFoundError:
        print("ADB is not installed or is not on PATH.")
        sys.exit(1)
    except subprocess.TimeoutExpired:
        print("ADB command timed out.")
        sys.exit(1)

def main():
    parser = argparse.ArgumentParser(
        prog="phonectl",
        description="Android device control utility over USB",
    )

    parser.add_argument(
        "command",
        choices=["devices", "info", "battery"],
        help="Command to execute",
    )

    args = parser.parse_args()

    if args.command == "devices":
        print(run_adb("devices", "-l"))

    elif args.command == "info":
        model = run_adb("shell", "getprop", "ro.product.model")
        android = run_adb(
            "shell", "getprop", "ro.build.version.release"
        )

        print(f"Device model:   {model}")
        print(f"Android version: {android}")

    elif args.command == "battery":
        print(run_adb("shell", "dumpsys", "battery"))


if __name__ == "__main__":
    main()
