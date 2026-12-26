import math
import os
from tempfile import TemporaryDirectory
import types
import unittest
from unittest import mock

from instrument import SimulatedInstrument
from sensor_types import SENSOR_TYPES, LakeShore325
from sensors import CONFIG_PATH, Quantity, Sensor, SensorSet, load_sensors


class FakeSensor(Sensor):
    quantities = (Quantity("x", "V"), Quantity("y"))

    def __init__(self, name, result):
        super().__init__(name, {})
        self.result = result
        self.calls = []

    def open(self):
        self.calls.append("open")

    def close(self):
        self.calls.append("close")

    def read(self):
        self.calls.append("read")
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


class SensorSetTest(unittest.TestCase):
    def test_failures_do_not_affect_other_values(self):
        sensors = SensorSet([FakeSensor("broken", OSError("unplugged")), FakeSensor("short", [1]),
                             FakeSensor("partial", [ValueError("no y"), 2]), FakeSensor("good", [3, 4])])
        readings = sensors.read()
        self.assertEqual([reading.name for reading in readings],
                         [f"{name}.{axis}" for name in ("broken", "short", "partial", "good") for axis in "xy"])
        self.assertEqual([reading.value for reading in readings if not reading.error], [2, 3, 4])
        self.assertTrue(all(math.isnan(reading.value) for reading in readings if reading.error))
        self.assertEqual(readings[0].error, "unplugged")
        self.assertEqual((readings[-2].label, readings[-1].label), ("good.x [V]", "good.y"))

    def test_opened_once_and_reopened_after_failure(self):
        sensor = FakeSensor("s", [1, 2])
        sensors = SensorSet([sensor])
        sensors.read()
        sensors.read()
        sensor.result = OSError()
        sensors.read()
        sensor.result = [1, 2]
        sensors.read()
        sensors.close()
        sensors.close()
        self.assertEqual(sensor.calls, ["open", "read", "read", "read", "close", "open", "read", "close"])

    def test_recording_includes_sensors(self):
        instrument = SimulatedInstrument()
        instrument.sensors = SensorSet([FakeSensor("s", OSError("unplugged"))])
        recording = instrument.acquire("M", 1e6, 0.01)
        self.assertEqual(len(recording.samples), 10_000)
        self.assertEqual([reading.error for reading in recording.sensors], ["unplugged"] * 2)


class LoadTest(unittest.TestCase):
    def load(self, text):
        with TemporaryDirectory() as folder:
            path = os.path.join(folder, "sensors.ini")
            with open(path, "w", encoding="utf-8") as file:
                file.write(text)
            return load_sensors(SENSOR_TYPES, path)

    def test_several_sensors_of_the_same_type(self):
        sensors = self.load("[a]\ntype=simulated\n[b]\ntype=simulated\n")
        self.assertEqual([sensor.name for sensor in sensors.sensors], ["a", "b"])

    def test_missing_file_means_no_sensors(self):
        self.assertEqual(load_sensors(SENSOR_TYPES, os.path.join("missing", "sensors.ini")).read(), [])

    def test_mistakes_name_the_section(self):
        for text, message in (("[a]\nport=COM1\n", r"\[a\].*'type' is missing"),
                              ("[a]\ntype=other\n", r"\[a\].*unknown type 'other'"),
                              ("[a]\ntype=lakeshore325\nchannels=A\n", r"\[a\].*'timeout' is missing"),
                              ("port=COM1\n", "Cannot read")):
            with self.subTest(text), self.assertRaisesRegex(RuntimeError, message):
                self.load(text)

    def test_own_sensors_file_is_valid(self):
        load_sensors(SENSOR_TYPES, CONFIG_PATH)


class LakeShore325Test(unittest.TestCase):
    SETTINGS = {"port": "COM3", "baudrate": "9600", "bytesize": "7", "parity": "O", "stopbits": "1", "timeout": "2",
                "channels": "A"}

    def setUp(self):
        self.connection = mock.MagicMock()
        self.connection.__enter__.return_value = self.connection
        self.connection.write.side_effect = len
        self.serial = types.SimpleNamespace(Serial=mock.Mock(return_value=self.connection))
        for patch in (mock.patch.dict("sys.modules", {"serial": self.serial}), mock.patch("sensor_types.time.sleep")):
            patch.start()
            self.addCleanup(patch.stop)

    def read(self, responses, **settings):
        self.connection.read_until.side_effect = responses
        return SensorSet([LakeShore325("ls", {**self.SETTINGS, **settings})]).read()

    def test_reads_kelvin_with_configured_serial_settings(self):
        reading, = self.read([b"+0123.456\r\n", b"000\r\n"])
        self.assertEqual((reading.label, reading.value, reading.error), ("ls.temperature_A [K]", 123.456, ""))
        self.serial.Serial.assert_called_once_with(
            port="COM3", baudrate=9600, bytesize=7, parity="O", stopbits=1,
            timeout=2, write_timeout=2, xonxoff=False, rtscts=False, dsrdtr=False)
        self.assertEqual(self.connection.write.call_args_list, [mock.call(b"KRDG? A\r\n"), mock.call(b"RDGST? A\r\n")])
        self.connection.__exit__.assert_called_once()

    def test_one_bad_input_keeps_the_other(self):
        bad, good = self.read([b"0\r\n", b"17\r\n", b"4.2\r\n", b"0\r\n"], channels="a, b")
        self.assertIn("Input A: invalid reading, temperature underrange (status 17)", bad.error)
        self.assertEqual((good.name, good.value), ("ls.temperature_B", 4.2))

    def test_bad_responses_are_reported(self):
        for responses, message in (([b"123"], "incomplete response"), ([b"nan\r\n", b"0\r\n"], "Invalid temperature"),
                                   ([b"1\r\n", b"x\r\n"], "Invalid sensor status")):
            with self.subTest(responses):
                self.assertIn(message, self.read(responses)[0].error)

    def test_invalid_settings(self):
        for name, value in (("channels", "C"), ("channels", ""), ("timeout", "0"), ("baudrate", "x"), ("port", " ")):
            with self.subTest(name=name, value=value), self.assertRaises(ValueError):
                LakeShore325("ls", {**self.SETTINGS, name: value})


if __name__ == "__main__":
    unittest.main()
