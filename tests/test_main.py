import os
import sys

import pytest
import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import main

URL = "http://kuma.local/api/push/SECRET"
ENV = {"UPS_REQUEST_HEX": "AA0400801E9E"}


def frame(charge=255, voltage=207):
    data = bytearray(35)
    data[0:2] = b"\xaa\x21"
    data[8], data[11], data[14], data[15], data[26] = charge, 200, 20, 30, voltage
    return bytes(data)


ONLINE = main.parse_frame(frame())
ON_BATTERY = main.parse_frame(frame(voltage=0))


class Clock:
    now = 0.0

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def state(clock):
    return main.State(stale_after=60, clock=clock)


def test_parse_frame():
    assert ONLINE == {
        "status": "Online",
        "battery_percentage": 100,
        "battery_voltage": 13.42,
        "input_voltage": 219,
        "load": 20,
        "temperature": 30,
    }


@pytest.mark.parametrize("charge,voltage,status", [
    (255, 0, "On Battery"), (50, 0, "Low Battery"), (5, 207, "Replace Battery"),
])
def test_parse_status(charge, voltage, status):
    assert main.parse_frame(frame(charge, voltage))["status"] == status


def test_parse_skips_leading_noise_and_rejects_incomplete_frames():
    assert main.parse_frame(b"\x00\xff" + frame()) == ONLINE
    assert main.parse_frame(frame()[:30]) is None
    assert main.parse_frame(b"") is None


def test_query_joins_a_frame_split_across_reads():
    class Port:
        chunks = [frame()[:10], b"", frame()[10:]]

        def reset_input_buffer(self): pass

        def write(self, data): pass

        def read(self, size): return self.chunks.pop(0)

    assert main.query_ups(Port(), b"x")[0] == ONLINE


def test_brief_failure_keeps_heartbeat_up_then_goes_down_with_reason(state, clock):
    state.record(ONLINE)
    state.record_error("no answer")
    clock.now = 59
    assert state.heartbeat() == ("up", "ok")
    clock.now = 61
    assert state.heartbeat() == ("down", "No data from the UPS (no answer)")
    assert state.fresh_metrics() is None
    state.record(ONLINE)
    assert state.heartbeat() == ("up", "ok")


def test_never_reports_up_without_a_reading(state, clock):
    assert state.heartbeat() is None
    clock.now = main.STARTUP_GRACE
    assert state.heartbeat()[0] == "down"


def test_status_change_needs_two_readings(state):
    state.record(ONLINE)
    state.record(ON_BATTERY)
    assert state.heartbeat() == ("up", "ok")
    state.record(ONLINE)
    state.record(ON_BATTERY)
    assert state.heartbeat() == ("up", "ok")
    state.record(ON_BATTERY)
    assert state.heartbeat() == ("down", "On Battery")


def test_push_reports_rejection_and_hides_token(monkeypatch, caplog):
    response = requests.Response()
    response.status_code, response._content = 404, b"bad /api/push/SECRET"
    monkeypatch.setattr(requests, "request", lambda *a, **k: response)
    assert main.push("Kuma", "GET", URL) is False

    def fail(*a, **k):
        raise requests.ConnectionError("Max retries exceeded with url: /api/push/SECRET?status=up")

    monkeypatch.setattr(requests, "request", fail)
    assert main.push("Kuma", "GET", URL) is False
    assert "404" in caplog.text and "SECRET" not in caplog.text


def test_config_defaults_and_kuma_url_cleanup():
    config = main.Config.from_env({**ENV, "UPTIME_KUMA_URL": URL + "?status=up&msg=OK&ping="})
    assert config.kuma_url == URL
    assert (config.serial_port, config.baud_rate) == ("/dev/ttyACM0", 2560)


def test_disabled_integration_has_no_url():
    env = {**ENV, "UPTIME_KUMA_URL": URL, "ENABLE_UPTIME_KUMA": "false"}
    assert main.Config.from_env(env).kuma_url == ""


@pytest.mark.parametrize("env", [
    {}, {"UPS_REQUEST_HEX": "XXX"}, {**ENV, "BAUD_RATE": "fast"}, {**ENV, "KUMA_INTERVAL": "0"},
    {**ENV, "STALE_AFTER": "nan"}, {**ENV, "UPTIME_KUMA_URL": "kuma.local/api/push/x"},
])
def test_invalid_config(env):
    with pytest.raises(main.ConfigError):
        main.Config.from_env(env)


def test_first_reading_after_a_long_outage_is_trusted(state, clock):
    state.record(ONLINE)
    clock.now = 100
    state.record(ON_BATTERY)
    assert state.heartbeat() == ("down", "On Battery")


def test_reader_gives_up_only_after_the_port_is_missing_for_long(state, monkeypatch, tmp_path):
    monkeypatch.setattr(main, "RECONNECT_DELAY", 0.01)
    monkeypatch.setattr(main, "MISSING_PORT_LIMIT", 0.1)
    config = main.Config(request=b"x", serial_port=str(tmp_path / "missing"))
    started = main.time.monotonic()
    main.reader_loop(config, state, main.threading.Event())
    assert main.time.monotonic() - started >= 0.1
