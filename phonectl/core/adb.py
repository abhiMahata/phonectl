"""Low-level ADB process management."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass


class AdbError(Exception):
    """Base class for adb failures."""


class AdbNotFound(AdbError):
    """adb is not installed or not on PATH."""


class AdbTimeout(AdbError):
    """An adb command exceeded its timeout."""


class AdbCommandError(AdbError):
    """adb exited with a non-zero status."""

    def __init__(self, message: str, returncode: int | None = None, stderr: str = ""):
        super().__init__(message)
        self.returncode = returncode
        self.stderr = stderr


@dataclass(frozen=True)
class Device:
    serial: str
    state: str
    model: str | None = None
    product: str | None = None
    transport_id: str | None = None


class AdbClient:
    """Runs adb commands for one device (or the default device)."""

    def __init__(self, serial: str | None = None, adb_path: str = "adb", timeout: float = 15):
        self.serial = serial
        self.adb_path = adb_path
        self.timeout = timeout

    def _argv(self, *args: str) -> list[str]:
        argv = [self.adb_path]
        if self.serial:
            argv.extend(["-s", self.serial])
        argv.extend(args)
        return argv

    def _run(self, *args: str, timeout: float | None = None, binary: bool = False) -> str | bytes:
        argv = self._argv(*args)
        limit = self.timeout if timeout is None else timeout
        kwargs: dict = {"capture_output": True, "timeout": limit, "check": False}
        if binary:
            kwargs["text"] = False
        else:
            kwargs.update({"text": True, "encoding": "utf-8", "errors": "replace"})

        try:
            result = subprocess.run(argv, **kwargs)
        except FileNotFoundError:
            raise AdbNotFound("adb is not installed or not on PATH") from None
        except subprocess.TimeoutExpired:
            raise AdbTimeout(f"adb timed out after {limit:g}s: {' '.join(args)}") from None

        if result.returncode != 0:
            stderr = result.stderr
            if binary:
                stderr = stderr.decode(errors="replace")
            stderr = stderr.strip()
            message = stderr or f"adb exited with status {result.returncode}"
            raise AdbCommandError(message, result.returncode, stderr)

        return result.stdout if binary else result.stdout.strip()

    def run(self, *args: str, timeout: float | None = None) -> str:
        return self._run(*args, timeout=timeout)  # type: ignore[return-value]

    def run_bytes(self, *args: str, timeout: float | None = None) -> bytes:
        return self._run(*args, timeout=timeout, binary=True)  # type: ignore[return-value]

    def shell(self, script: str, timeout: float | None = None) -> str:
        return self.run("shell", script, timeout=timeout)

    def stream(self, *args: str) -> subprocess.Popen:
        try:
            return subprocess.Popen(
                self._argv(*args),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
            )
        except FileNotFoundError:
            raise AdbNotFound("adb is not installed or not on PATH") from None

    def devices(self) -> list[Device]:
        output = self.run("devices", "-l")
        devices: list[Device] = []
        for line in output.splitlines()[1:]:
            line = line.strip()
            if not line or line.startswith("*"):
                continue
            parts = line.split()
            if len(parts) < 2:
                continue
            attrs = dict(part.split(":", 1) for part in parts[2:] if ":" in part)
            devices.append(
                Device(
                    serial=parts[0],
                    state=parts[1],
                    model=attrs.get("model"),
                    product=attrs.get("product"),
                    transport_id=attrs.get("transport_id"),
                )
            )
        return devices

    def ensure_device(self) -> None:
        """Fail fast, with a helpful message, if no usable device is attached."""
        try:
            state = self.run("get-state", timeout=5)
        except AdbCommandError as exc:
            raise AdbCommandError(self._device_hint(exc), exc.returncode, exc.stderr) from None
        if state != "device":
            raise AdbCommandError(f"device is in '{state}' state, not ready for commands")

    def _device_hint(self, exc: AdbCommandError) -> str:
        try:
            devices = self.devices()
        except AdbError:
            devices = []
        ready = [device.serial for device in devices if device.state == "device"]
        if not devices:
            return "no Android device or emulator connected (check USB and USB debugging)"
        if self.serial and self.serial not in [device.serial for device in devices]:
            return f"device '{self.serial}' not found; connected: {', '.join(d.serial for d in devices)}"
        if len(ready) > 1 and not self.serial:
            return f"multiple devices connected ({', '.join(ready)}); select one with --serial"
        return exc.stderr or str(exc) or "adb could not reach a device"

    def screencap(self, timeout: float = 20) -> bytes:
        data = self.run_bytes("exec-out", "screencap", "-p", timeout=timeout)
        if not data.startswith(b"\x89PNG\r\n\x1a\n"):
            raise AdbCommandError("screencap returned data that is not a PNG image")
        return data
