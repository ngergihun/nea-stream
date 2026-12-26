import os
import tempfile
import types
import unittest
from unittest import mock

from temperature import read_temperature


class TemperatureTests(unittest.TestCase):
    def setUp(self):
        self.responses = [b"+0123.456\r\n", b"000\r\n"]
        self.connection = mock.MagicMock()
        self.connection.__enter__.return_value = self.connection
        self.connection.write.side_effect = lambda value: len(value)
        self.connection.read_until.side_effect = lambda *args: self.responses.pop(0)
        self.serial = types.SimpleNamespace(
            Serial=mock.Mock(return_value=self.connection),
            SerialException=type("SerialException", (OSError,), {}),
        )
        self.modules = mock.patch.dict("sys.modules", {"serial": self.serial})
        self.modules.start()
        self.addCleanup(self.modules.stop)

    def config(self, without=None):
        """Return the path of a test configuration, so that the tests do not depend on the user's own."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = os.path.join(folder.name, "temperature.ini")
        lines = ("port=COM3", "baudrate=9600", "bytesize=7", "parity=O", "stopbits=1", "timeout=2", "channel=A")
        with open(path, "w", encoding="utf-8") as file:
            file.write("\n".join(["[serial]", *(line for line in lines if line.split("=")[0] != without)]))
        return path

    def test_missing_setting_is_reported(self):
        for name in ("port", "baudrate", "bytesize", "parity", "stopbits", "timeout", "channel"):
            with self.subTest(name), self.assertRaisesRegex(RuntimeError, f"'{name}' is missing"):
                read_temperature(self.config(without=name))
        self.serial.Serial.assert_not_called()

    def test_reads_kelvin_and_status_with_configured_serial_settings(self):
        with mock.patch("temperature.time.sleep") as sleep:
            self.assertEqual(read_temperature(self.config()), ("A", 123.456))
        self.serial.Serial.assert_called_once_with(
            port="COM3", baudrate=9600, bytesize=7, parity="O", stopbits=1,
            timeout=2, write_timeout=2, xonxoff=False, rtscts=False, dsrdtr=False,
        )
        self.assertEqual(self.connection.write.call_args_list, [
            mock.call(b"KRDG? A\r\n"), mock.call(b"RDGST? A\r\n"),
        ])
        sleep.assert_called_once_with(0.05)
        self.connection.__exit__.assert_called_once()

    def test_timeout_and_invalid_sensor_status_are_reported(self):
        for responses, message in (
            ([b"123"], "incomplete response"),
            ([b"123\r\n", b"17\r\n"], "invalid reading, temperature underrange"),
            ([b"nan\r\n"], "Non-finite"),
        ):
            with self.subTest(responses=responses):
                self.responses = responses[:]
                with mock.patch("temperature.time.sleep"), self.assertRaisesRegex(RuntimeError, message):
                    read_temperature(self.config())

    def test_bad_configuration_does_not_open_port(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "temperature.ini")
            with open(path, "w", encoding="utf-8") as file:
                file.write("[serial]\nport=COM3\nbaudrate=9600\nbytesize=7\n"
                           "parity=O\nstopbits=1\ntimeout=0\nchannel=A\n")
            with self.assertRaisesRegex(RuntimeError, "Invalid temperature configuration"):
                read_temperature(path)
        self.serial.Serial.assert_not_called()

    def test_custom_port_and_input_are_used(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "temperature.ini")
            with open(path, "w", encoding="utf-8") as file:
                file.write("[serial]\nport=COM8\nbaudrate=19200\nbytesize=7\n"
                           "parity=O\nstopbits=1\ntimeout=1\nchannel=B\n")
            with mock.patch("temperature.time.sleep"):
                self.assertEqual(read_temperature(path), ("B", 123.456))
        self.assertEqual(self.serial.Serial.call_args.kwargs["port"], "COM8")
        self.assertEqual(self.serial.Serial.call_args.kwargs["baudrate"], 19200)
        self.assertEqual(self.connection.write.call_args_list, [
            mock.call(b"KRDG? B\r\n"), mock.call(b"RDGST? B\r\n"),
        ])


if __name__ == "__main__":
    unittest.main()
