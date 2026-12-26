"""Read a Lake Shore 325 temperature and sensor status over RS-232."""

import configparser
import math
import os
import time


CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "temperature.ini")
STATUS_BITS = {
    1: "invalid reading",
    16: "temperature underrange",
    32: "temperature overrange",
    64: "sensor units zero",
    128: "sensor units overrange",
}


def read_temperature(config_path=CONFIG_PATH):
    try:
        import serial
    except ImportError as exc:
        raise RuntimeError("Temperature reading requires pyserial.") from exc

    config = configparser.ConfigParser()
    try:
        with open(config_path, encoding="utf-8") as file:
            config.read_file(file)
        settings = config["serial"]
        port = settings["port"].strip()
        baudrate = int(settings["baudrate"])
        bytesize = int(settings["bytesize"])
        parity = settings["parity"].strip().upper()
        stopbits = float(settings["stopbits"])
        timeout = float(settings["timeout"])
        channel = settings["channel"].strip().upper()
        if (not port or baudrate <= 0 or bytesize not in (5, 6, 7, 8)
                or parity not in ("N", "E", "O", "M", "S")
                or stopbits not in (1, 1.5, 2) or not math.isfinite(timeout)
                or timeout <= 0 or channel not in ("A", "B")):
            raise ValueError("Invalid serial settings or sensor channel.")
    except KeyError as exc:
        raise RuntimeError(f"Invalid temperature configuration {config_path}: {exc} is missing") from exc
    except (OSError, UnicodeError, configparser.Error, ValueError) as exc:
        raise RuntimeError(f"Invalid temperature configuration {config_path}: {exc}") from exc

    try:
        with serial.Serial(
            port=port, baudrate=baudrate, bytesize=bytesize, parity=parity,
            stopbits=stopbits, timeout=timeout, write_timeout=timeout,
            xonxoff=False, rtscts=False, dsrdtr=False,
        ) as connection:
            def query(command):
                request = (command + "\r\n").encode("ascii")
                if connection.write(request) != len(request):
                    raise RuntimeError(f"Incomplete serial write for {command}")
                raw = connection.read_until(b"\r\n", 256)
                if not raw.endswith(b"\r\n"):
                    raise RuntimeError(f"Timeout or incomplete response to {command}: {raw!r}")
                try:
                    return raw[:-2].decode("ascii").strip()
                except UnicodeDecodeError as exc:
                    raise RuntimeError(f"Non-ASCII response to {command}: {raw!r}") from exc

            response = query(f"KRDG? {channel}")
            try:
                value = float(response)
            except ValueError as exc:
                raise RuntimeError(f"Invalid temperature response: {response!r}") from exc
            if not math.isfinite(value):
                raise RuntimeError(f"Non-finite temperature response: {response!r}")
            time.sleep(0.05)
            response = query(f"RDGST? {channel}")
            try:
                status = int(response)
            except ValueError as exc:
                raise RuntimeError(f"Invalid sensor status: {response!r}") from exc
            if not 0 <= status <= 255:
                raise RuntimeError(f"Invalid sensor status: {response!r}")
            if status:
                messages = [message for bit, message in STATUS_BITS.items() if status & bit]
                unknown = status & ~sum(STATUS_BITS)
                if unknown:
                    messages.append(f"unknown bits 0x{unknown:X}")
                raise RuntimeError(f"Input {channel}: {', '.join(messages)} (status {status})")
            return channel, value
    except (serial.SerialException, OSError, ValueError) as exc:
        raise RuntimeError(f"Temperature serial communication failed: {exc}") from exc
