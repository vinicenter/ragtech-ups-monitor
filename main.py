#!/usr/bin/env python3
import serial
import time
import os
import requests

SERIAL_PORT = os.getenv("SERIAL_PORT", "/dev/ttyACM0")
BAUD_RATE = int(os.getenv("BAUD_RATE", "2560"))
TIMEOUT = float(os.getenv("TIMEOUT", "0.1"))

ENABLE_UPTIME_KUMA = os.getenv("ENABLE_UPTIME_KUMA", "true").lower() == "true"
ENABLE_HOME_ASSISTANT = os.getenv("ENABLE_HOME_ASSISTANT", "true").lower() == "true"
DEBUG_UPS = os.getenv("DEBUG_UPS", "false").lower() == "true"

REQUEST_HEX = os.environ["UPS_REQUEST_HEX"]
REQUEST = bytes.fromhex(REQUEST_HEX)

UPTIME_KUMA_URL = os.getenv("UPTIME_KUMA_URL")
HA_WEBHOOK_URL = os.getenv("HA_WEBHOOK_URL")

MIN_AC_VOLTAGE = 80
MAX_AC_VOLTAGE = 300
AC_VOLTAGE_FACTOR = 1.06
INPUT_NOMINAL_VOLTAGE = int(os.getenv("INPUT_NOMINAL_VOLTAGE", "220"))
OUTPUT_NOMINAL_VOLTAGE = int(os.getenv("OUTPUT_NOMINAL_VOLTAGE", "110"))


def debug_log(message: str):
    if DEBUG_UPS:
        print(f"[DEBUG] {message}")


def push_kuma(status: str, msg: str):
    if not ENABLE_UPTIME_KUMA or not UPTIME_KUMA_URL:
        return
    try:
        requests.get(
            UPTIME_KUMA_URL,
            params={"status": status, "msg": msg, "ping": ""},
            timeout=5
        )
    except Exception as e:
        print("Error Uptime Kuma:", e)


def push_homeassistant(payload: dict):
    if not ENABLE_HOME_ASSISTANT or not HA_WEBHOOK_URL:
        return
    try:
        requests.post(
            HA_WEBHOOK_URL,
            json=payload,
            timeout=5
        )
    except Exception as e:
        print("Error Home Assistant:", e)


def is_valid_ac_voltage(voltage: int):
    """Return True when voltage is within configured AC operating bounds."""
    return MIN_AC_VOLTAGE <= voltage <= MAX_AC_VOLTAGE


def parse_frame(data: bytes):
    hex_str = ''.join(f'{b:02x}' for b in data)
    debug_log(f"Frame ({len(data)} bytes): {hex_str}")

    if not (hex_str.startswith("aa21") and len(hex_str) >= 62):
        debug_log("Frame rejected: unexpected header or frame too short")
        return None

    raw_battery = int(hex_str[22:24], 16)
    raw_charge  = int(hex_str[16:18], 16)
    raw_input   = int(hex_str[52:54], 16)
    raw_output  = int(hex_str[54:56], 16)
    raw_output_alt = int(hex_str[56:58], 16)
    raw_temp    = int(hex_str[30:32], 16)
    raw_load    = int(hex_str[28:30], 16)

    battery_charge  = round(raw_charge * 0.393)
    battery_voltage = round((raw_battery * 0.1342) / 2, 2)
    input_voltage   = round(raw_input * AC_VOLTAGE_FACTOR)
    output_voltage  = round(raw_output * AC_VOLTAGE_FACTOR)
    output_voltage_alt = round(raw_output_alt * AC_VOLTAGE_FACTOR)
    output_source = "primary"

    debug_log(
        "Raw bytes "
        f"input=0x{raw_input:02x} output=0x{raw_output:02x} output_alt=0x{raw_output_alt:02x} "
        f"load=0x{raw_load:02x} temp=0x{raw_temp:02x} charge=0x{raw_charge:02x}"
    )
    debug_log(
        "Converted volts "
        f"input={input_voltage} output={output_voltage} output_alt={output_voltage_alt}"
    )

    # Some UPS frames can report an invalid primary output value.
    # If it is outside MIN_AC_VOLTAGE..MAX_AC_VOLTAGE, use the alternate byte when valid.
    if (
        not is_valid_ac_voltage(output_voltage)
        and is_valid_ac_voltage(output_voltage_alt)
    ):
        output_voltage = output_voltage_alt
        output_source = "alternate"
    elif not is_valid_ac_voltage(output_voltage):
        # Some units report garbage in both output bytes.
        # Estimate output using configured nominal input/output (ex.: 220V -> 110V UPS).
        if is_valid_ac_voltage(input_voltage):
            output_voltage = round(
                input_voltage * OUTPUT_NOMINAL_VOLTAGE / INPUT_NOMINAL_VOLTAGE
            )
            output_source = "nominal_ratio_fallback"
        else:
            output_source = "primary_invalid_all_sources"
    # If everything is invalid, keep the primary value for visibility/debugging.

    debug_log(
        f"Output selected={output_voltage}V source={output_source} "
        f"(valid_range={MIN_AC_VOLTAGE}-{MAX_AC_VOLTAGE})"
    )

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
        "output_voltage": output_voltage,
        "load": raw_load,
        "temperature": raw_temp,
    }


def main():
    with serial.Serial(SERIAL_PORT, BAUD_RATE, timeout=TIMEOUT) as ser:
        while True:
            ser.reset_input_buffer()
            ser.write(REQUEST)
            time.sleep(0.5)

            metrics = parse_frame(ser.read(64))
            if not metrics:
                time.sleep(1)
                continue

            print("UPS:", metrics)

            if metrics["status"] == "Online":
                push_kuma("up", "ok")
            else:
                push_kuma("down", metrics["status"])

            push_homeassistant(metrics)

            time.sleep(1)


if __name__ == "__main__":
    main()
