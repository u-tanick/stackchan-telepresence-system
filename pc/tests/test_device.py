"""Unit tests for StackchanDevice serial auto-detection and COM port hot-swap reconnect."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from telepresence import cli, device as device_mod
from telepresence.device import StackchanDevice


class FakeSerial:
    """Minimal in-memory stand-in for pyserial.Serial."""

    def __init__(self) -> None:
        self.port = None
        self.baudrate = 921600
        self.timeout = 0.05
        self.write_timeout = 0.25
        self.dtr = False
        self.rts = False
        self.is_open = False
        self.written: list[bytes] = []

    def open(self) -> None:
        self.is_open = True

    def close(self) -> None:
        self.is_open = False

    def reset_input_buffer(self) -> None:
        pass

    def write(self, data: bytes) -> int:
        self.written.append(data)
        return len(data)


def test_auto_detect_follows_new_com_port_on_reconnect(monkeypatch: pytest.MonkeyPatch) -> None:
    detected = iter(["COM3", "COM5"])
    opened_ports: list[str] = []

    def fake_find_port() -> str | None:
        return next(detected, None)

    class TrackingSerial(FakeSerial):
        def open(self) -> None:
            super().open()
            opened_ports.append(self.port)

    monkeypatch.setattr(device_mod, "find_stackchan_port", fake_find_port)
    monkeypatch.setattr(device_mod.serial, "Serial", TrackingSerial)

    connected_events: list[str | None] = []
    dev = StackchanDevice(port="", auto_reconnect=True)
    dev.on_connected = lambda: connected_events.append(dev.port)

    assert dev.requested_port is None
    assert dev._open_port() is True
    assert dev.connected is True
    assert dev.port == "COM3"

    # Simulate USB disconnect -> port resets to None in auto-detect mode
    dev._close_port()
    assert dev.connected is False
    assert dev.port is None

    # Simulate plugging into another USB port/cable that enumerates as COM5
    assert dev._open_port() is True
    assert dev.connected is True
    assert dev.port == "COM5"
    assert opened_ports == ["COM3", "COM5"]
    assert connected_events == ["COM3", "COM5"]


def test_pinned_port_stays_on_requested_port(monkeypatch: pytest.MonkeyPatch) -> None:
    opened_ports: list[str] = []

    class TrackingSerial(FakeSerial):
        def open(self) -> None:
            super().open()
            opened_ports.append(self.port)

    monkeypatch.setattr(device_mod, "find_stackchan_port", lambda: "COM9")
    monkeypatch.setattr(device_mod.serial, "Serial", TrackingSerial)

    dev = StackchanDevice(port=" COM3 ", auto_reconnect=True)
    assert dev.requested_port == "COM3"

    assert dev._open_port() is True
    assert dev.port == "COM3"

    dev._close_port()
    assert dev.port == "COM3"

    assert dev._open_port() is True
    assert dev.port == "COM3"
    assert opened_ports == ["COM3", "COM3"]


def test_cmd_discord_passes_none_for_auto_detect_hot_swap(monkeypatch: pytest.MonkeyPatch) -> None:
    captured_ports: list[str | None] = []

    class StubDevice:
        def __init__(self, port: str | None = None, auto_reconnect: bool = True) -> None:
            captured_ports.append(port)
            self.port = port
            self.auto_reconnect = auto_reconnect

    class StubBridge:
        def __init__(self, **kwargs) -> None:
            pass

        def start(self, enable_camera: bool = True) -> None:
            pass

        def stop(self) -> None:
            pass

    class StubBot:
        def run(self, token: str) -> None:
            pass

    monkeypatch.setattr(cli, "load_dotenv", lambda *a, **kw: None)
    monkeypatch.setenv("DISCORD_BOT_TOKEN", "dummy-token")
    monkeypatch.setenv("SERIAL_PORT", "")
    monkeypatch.setattr(cli, "find_stackchan_port", lambda: "COM3")
    monkeypatch.setattr(cli, "StackchanDevice", StubDevice)
    monkeypatch.setattr(cli, "SystemAudioMeter", lambda: object())
    monkeypatch.setattr(cli, "_make_video_source", lambda *a, **kw: object())
    monkeypatch.setattr(cli, "VirtualCameraOutput", lambda **kw: object())
    monkeypatch.setattr(cli, "TelepresenceBridge", StubBridge)

    import telepresence.discord_bot as discord_bot_mod

    monkeypatch.setattr(discord_bot_mod, "create_discord_bot", lambda *a, **kw: StubBot())

    args = SimpleNamespace(
        env_file=".env",
        token=None,
        channel_id=None,
        role_id=None,
        port=None,
        video_source="testcard",
        region_file=None,
        camera_fps=8,
        camera_quality=70,
        privacy_block_size=None,
        virtual_cam=False,
    )
    assert cli.cmd_discord(args) == 0
    assert captured_ports == [None]
