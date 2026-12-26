"""The available sensors, one class per kind of hardware. See sensors.py for how to add one."""

import math
import time

import numpy as np

from sensors import Quantity, Sensor


class LakeShore325(Sensor):
    """Temperatures of a Lake Shore 325 controller over RS-232.

    Settings: port, baudrate, bytesize, parity, stopbits, timeout in s, and channels ("A", "B" or "A, B").
    """

    STATUS_BITS = {
        1: "invalid reading",
        16: "temperature underrange",
        32: "temperature overrange",
        64: "sensor units zero",
        128: "sensor units overrange",
    }

    def __init__(self, name, settings):
        super().__init__(name, settings)
        self.channels = [channel.strip().upper() for channel in settings["channels"].split(",")]
        timeout = float(settings["timeout"])
        self.serial_settings = {
            "port": settings["port"].strip(), "baudrate": int(settings["baudrate"]),
            "bytesize": int(settings["bytesize"]), "parity": settings["parity"].strip().upper(),
            "stopbits": float(settings["stopbits"]), "timeout": timeout, "write_timeout": timeout,
            "xonxoff": False, "rtscts": False, "dsrdtr": False,
        }
        if self.channels not in (["A"], ["B"], ["A", "B"], ["B", "A"]):
            raise ValueError("channels must be A, B or both")
        if (not self.serial_settings["port"] or self.serial_settings["baudrate"] <= 0
                or self.serial_settings["bytesize"] not in (5, 6, 7, 8)
                or self.serial_settings["parity"] not in ("N", "E", "O", "M", "S")
                or self.serial_settings["stopbits"] not in (1, 1.5, 2)
                or not math.isfinite(timeout) or timeout <= 0):
            raise ValueError("invalid serial settings")

    @property
    def quantities(self):
        return [Quantity(f"temperature_{channel}", "K") for channel in self.channels]

    def read(self):
        try:
            import serial
        except ImportError as exc:
            raise RuntimeError("The Lake Shore 325 requires pyserial.") from exc

        values = []
        # The port is only open while reading, so that other programs can use it in between.
        with serial.Serial(**self.serial_settings) as connection:
            for channel in self.channels:
                if values:
                    time.sleep(0.05)
                temperature = self._query(connection, f"KRDG? {channel}")
                time.sleep(0.05)
                status = self._query(connection, f"RDGST? {channel}")
                try:
                    values.append(self._checked(channel, temperature, status))
                except ValueError as exc:
                    values.append(exc)  # the other channel may still be fine
        return values

    @staticmethod
    def _query(connection, command):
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

    def _checked(self, channel, temperature, status):
        """Return the temperature in K, or raise a ValueError if it is not valid."""
        try:
            code = int(status)
        except ValueError:
            code = -1
        if not 0 <= code <= 255:
            raise ValueError(f"Invalid sensor status: {status!r}")
        if code:
            messages = [message for bit, message in self.STATUS_BITS.items() if code & bit]
            unknown = code & ~sum(self.STATUS_BITS)
            if unknown:
                messages.append(f"unknown bits 0x{unknown:X}")
            raise ValueError(f"Input {channel}: {', '.join(messages)} (status {code})")
        try:
            value = float(temperature)
        except ValueError:
            value = math.nan
        if not math.isfinite(value):
            raise ValueError(f"Invalid temperature response: {temperature!r}")
        return value


class SimulatedSensor(Sensor):
    """Made-up values for trying the app without hardware."""

    quantities = (Quantity("temperature", "K"), Quantity("pressure", "mbar"))

    def read(self):
        rng = np.random.default_rng()
        return rng.normal(295, 0.01), rng.normal(1e-6, 1e-8)


SENSOR_TYPES = {
    "lakeshore325": LakeShore325,
    "simulated": SimulatedSensor,
}
