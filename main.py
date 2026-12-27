#!/usr/bin/env python3
"""Reads a Ragtech UPS over serial and reports to Uptime Kuma and Home Assistant.

Three independent threads share a `State`:
  * reader          polls the UPS and reconnects by itself when the port fails
  * uptime-kuma     sends a heartbeat on a fixed interval, whatever the UPS does
  * home-assistant  sends the metrics whenever there is fresh data

Uptime Kuma therefore always hears from us: if the UPS cannot be read, it gets an
explicit "down" with the reason instead of silence ("No heartbeat in the time window").
"""
import logging
import os
import signal
import sys
import threading
import time
from dataclasses import dataclass
from urllib.parse import urlsplit, urlunsplit

import requests
import serial

log = logging.getLogger("ups")

FRAME_HEADER = b"\xaa\x21"
FRAME_MIN_LEN = 31
RESPONSE_TIMEOUT = 2.0     # how long the UPS has to answer one request
MAX_FAILED_READS = 5       # reopen the port after this many bad answers in a row
RECONNECT_DELAY = 5.0
MISSING_PORT_LIMIT = 300.0  # restart after the port is missing for this long
PUSH_RETRY_DELAY = 3.0
STARTUP_GRACE = 15.0       # time to get the very first reading
HTTP_TIMEOUT = (3.05, 5)   # connect, read


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class Config:
    request: bytes
    serial_port: str = "/dev/ttyACM0"
    baud_rate: int = 2560
    timeout: float = 0.1
    kuma_url: str = ""
    ha_url: str = ""
    poll_interval: float = 2.0
    kuma_interval: float = 10.0
    ha_interval: float = 10.0
    stale_after: float = 60.0

    @classmethod
    def from_env(cls, env=os.environ):
        def number(name, default, cast=float):
            raw = (env.get(name) or "").strip()
            try:
                value = cast(raw) if raw else default
            except ValueError:
                raise ConfigError(f"{name} must be a number, got {raw!r}") from None
            if not 0 < value < float("inf"):
                raise ConfigError(f"{name} must be greater than zero, got {raw!r}")
            return value

        def url(name, flag):
            if (env.get(flag) or "true").strip().lower() != "true":
                return ""
            value = (env.get(name) or "").strip()
            if value and not value.startswith(("http://", "https://")):
                raise ConfigError(f"{name} must start with http:// or https://")
            return value

        raw_request = (env.get("UPS_REQUEST_HEX") or "").strip()
        try:
            request = bytes.fromhex(raw_request)
        except ValueError:
            request = b""
        if not request:
            raise ConfigError(
                "UPS_REQUEST_HEX is required and must be hexadecimal, e.g. AA0400801E9E"
            )

        return cls(
            request=request,
            serial_port=(env.get("SERIAL_PORT") or "").strip() or cls.serial_port,
            baud_rate=number("BAUD_RATE", cls.baud_rate, int),
            timeout=number("TIMEOUT", cls.timeout),
            kuma_url=strip_query(url("UPTIME_KUMA_URL", "ENABLE_UPTIME_KUMA")),
            ha_url=url("HA_WEBHOOK_URL", "ENABLE_HOME_ASSISTANT"),
            poll_interval=number("POLL_INTERVAL", cls.poll_interval),
            kuma_interval=number("KUMA_INTERVAL", cls.kuma_interval),
            ha_interval=number("HA_INTERVAL", cls.ha_interval),
            stale_after=number("STALE_AFTER", cls.stale_after),
        )


def strip_query(url: str) -> str:
    """Kuma shows its push URL as `...?status=up&msg=OK&ping=`. Pasted like that, our own
    parameters would be duplicated and Kuma would read every push as "down"."""
    return urlunsplit(urlsplit(url)._replace(query="", fragment=""))


def redact(text: str, url: str) -> str:
    """Request errors quote the URL path, which carries the push token / webhook id."""
    path = urlsplit(url).path
    return text.replace(path, "/***") if len(path) > 1 else text


def parse_frame(data: bytes):
    """Returns the metrics in `data`, or None if there is no complete frame in it."""
    start = data.find(FRAME_HEADER)
    if start < 0 or len(data) - start < FRAME_MIN_LEN:
        return None
    frame = data[start:]

    battery_charge = round(frame[8] * 0.393)
    battery_voltage = round((frame[11] * 0.1342) / 2, 2)
    input_voltage = round(frame[26] * 1.06)

    if input_voltage < 100:
        ups_status = "Low Battery" if battery_charge < 30 else "On Battery"
    else:
        ups_status = "Online"

    if battery_charge < 5:
        ups_status = "Replace Battery"

    return {
        "status": ups_status,
        "battery_percentage": battery_charge,
        "battery_voltage": battery_voltage,
        "input_voltage": input_voltage,
        "load": frame[14],
        "temperature": frame[15],
    }


class State:
    """Latest known UPS state, shared between the threads."""

    def __init__(self, stale_after: float, clock=time.monotonic):
        self._changed = threading.Condition()
        self._clock = clock
        self._stale_after = stale_after
        self._started_at = clock()
        self._metrics = None
        self._last_read_at = None
        self._pending_status = None
        self._error = "no answer yet"
        self._version = 0

    def record(self, metrics: dict):
        """Stores a reading. A change of status needs two equal readings in a row, so one
        corrupted frame cannot raise a false alarm."""
        with self._changed:
            if not self._is_fresh():
                self._metrics = None  # too old to compare with
            self._last_read_at = self._clock()
            self._error = None
            if self._metrics is None or metrics["status"] == self._metrics["status"]:
                changed = self._metrics is None
            elif metrics["status"] == self._pending_status:
                changed = True
            else:
                self._pending_status = metrics["status"]
                return
            self._pending_status = None
            self._metrics = metrics
            if changed:
                log.info("UPS status: %s %s", metrics["status"], metrics)
                self._version += 1
                self._changed.notify_all()

    def record_error(self, reason: str):
        """Stores why reading failed. Logged once per distinct reason, not on every try."""
        with self._changed:
            if reason != self._error:
                log.warning("Cannot read the UPS: %s", reason)
            self._error = reason

    def _is_fresh(self):
        return (
            self._last_read_at is not None
            and self._clock() - self._last_read_at <= self._stale_after
        )

    def fresh_metrics(self):
        with self._changed:
            return dict(self._metrics) if self._is_fresh() else None

    def heartbeat(self):
        """Returns the (status, msg) for Uptime Kuma, or None while still starting up."""
        with self._changed:
            if self._is_fresh():
                status = self._metrics["status"]
                return ("up", "ok") if status == "Online" else ("down", status)
            if (
                self._last_read_at is None
                and self._clock() - self._started_at < STARTUP_GRACE
            ):
                return None
            return "down", f"No data from the UPS ({self._error or 'reader stalled'})"

    @property
    def version(self):
        with self._changed:
            return self._version

    def wait_for_change(self, version: int, timeout: float):
        """Sleeps up to `timeout`, returning early if the status changed since `version`."""
        with self._changed:
            self._changed.wait_for(lambda: self._version != version, timeout)


def query_ups(ser, request: bytes):
    """Sends one request and collects the answer until it holds a complete frame."""
    ser.reset_input_buffer()
    ser.write(request)
    data = b""
    deadline = time.monotonic() + RESPONSE_TIMEOUT
    while time.monotonic() < deadline:
        data += ser.read(64)
        metrics = parse_frame(data)
        if metrics:
            return metrics, data
    return None, data


def read_until_failure(config: Config, state: State, stop: threading.Event):
    with serial.Serial(
        config.serial_port,
        config.baud_rate,
        timeout=config.timeout,
        write_timeout=RESPONSE_TIMEOUT,  # without it a hung USB device blocks forever
    ) as ser:
        log.info("Serial port %s opened", config.serial_port)
        failures = 0
        while failures < MAX_FAILED_READS and not stop.is_set():
            metrics, raw = query_ups(ser, config.request)
            if metrics:
                failures = 0
                log.debug("UPS: %s", metrics)
                state.record(metrics)
            else:
                failures += 1
                log.debug("Bad answer: %s", raw.hex() or "(empty)")
                state.record_error("invalid answer" if raw else "no answer")
            stop.wait(config.poll_interval)


def reader_loop(config: Config, state: State, stop: threading.Event):
    """Keeps reading forever. Returns only if the port has been missing for too long: without
    /dev mounted, a container only sees devices connected later once it is restarted."""
    last_seen = time.monotonic()
    while not stop.is_set():
        if os.path.exists(config.serial_port):
            last_seen = time.monotonic()
        elif time.monotonic() - last_seen > MISSING_PORT_LIMIT:
            log.error("%s is still missing, restarting to look for it again", config.serial_port)
            return
        try:
            read_until_failure(config, state, stop)
        except Exception as e:  # unplugged cable, missing device, driver errors...
            state.record_error(f"serial port error: {e}")
        stop.wait(RECONNECT_DELAY)


def push(name: str, method: str, url: str, **kwargs) -> bool:
    """Sends one request. Returns whether the server accepted it; never raises."""
    try:
        response = requests.request(method, url, timeout=HTTP_TIMEOUT, **kwargs)
    except Exception as e:
        log.error("%s: %s", name, redact(str(e), url))
        return False
    if not response.ok:
        log.error("%s: HTTP %s %s", name, response.status_code, redact(response.text[:200], url))
        return False
    return True


def push_loop(send, interval: float, state: State, stop: threading.Event):
    """Calls `send` every `interval`, sooner on a status change or after a failure."""
    while not stop.is_set():
        version = state.version
        delay = interval if send() else min(interval, PUSH_RETRY_DELAY)
        state.wait_for_change(version, delay)


def kuma_sender(config: Config, state: State):
    def send():
        beat = state.heartbeat()
        if beat is None:
            return False
        status, msg = beat
        params = {"status": status, "msg": msg, "ping": ""}
        return push("Uptime Kuma", "GET", config.kuma_url, params=params)

    return send


def ha_sender(config: Config, state: State):
    def send():
        metrics = state.fresh_metrics()
        if metrics is None:
            return False
        return push("Home Assistant", "POST", config.ha_url, json=metrics)

    return send


def main():
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", stream=sys.stdout
    )
    try:
        log.setLevel((os.getenv("LOG_LEVEL") or "INFO").strip().upper())
        config = Config.from_env()
    except (ConfigError, ValueError) as e:
        log.error("Invalid configuration: %s", e)
        return 2

    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())

    state = State(config.stale_after)
    loops = {"reader": (reader_loop, config, state, stop)}
    if config.kuma_url:
        loops["uptime-kuma"] = (
            push_loop, kuma_sender(config, state), config.kuma_interval, state, stop)
    if config.ha_url:
        loops["home-assistant"] = (
            push_loop, ha_sender(config, state), config.ha_interval, state, stop)

    log.info("Starting: port=%s %s", config.serial_port, ", ".join(loops))
    threads = [
        threading.Thread(target=target, args=args, name=name, daemon=True)
        for name, (target, *args) in loops.items()
    ]
    for thread in threads:
        thread.start()

    # If a thread ends, exit so Docker restarts the container.
    while not stop.wait(1):
        dead = [t.name for t in threads if not t.is_alive()]
        if dead:
            log.critical("Thread ended: %s", ", ".join(dead))
            return 1
    log.info("Stopping")
    return 0


if __name__ == "__main__":
    sys.exit(main())
