from array import array
import csv
import os
from tempfile import TemporaryDirectory
import unittest
from unittest import mock

import numpy as np

from acquisition import (ANALOG_DUMP_CHUNK_SIZE, FFT_PEAK_HALF_WIDTH, FFT_PEAK_LIMIT, Microscope, Recording,
                         asNumpyArray, fft_amplitude, save_peak_recording,
                         save_recording, strongest_fft_peaks)
import raw_page
from sensors import Quantity, Reading


SENSORS = [Reading("cryostat", Quantity("temperature_A", "K"), 77.5),
           Reading("cryostat", Quantity("temperature_B", "K"), float("nan"), "not connected"),
           Reading("room", Quantity("humidity"), 0.4)]
LABELS = ["cryostat.temperature_A [K]", "cryostat.temperature_B [K]", "room.humidity"]


def recording(samples=100):
    return Recording(np.arange(samples, dtype=np.float32), "M", 1000.0, 0.1, "2026-01-02T03:04:05+00:00", SENSORS)


class PeakSelectionTest(unittest.TestCase):
    def test_broadened_peak_does_not_hide_weaker_ones(self):
        rate = 2.5e6
        rng = np.random.default_rng(0)
        times = np.arange(int(rate)) / rate
        phase = 2 * np.pi * 250e3 * times + np.cumsum(rng.normal(0, 0.002, len(times)))
        samples = sum(amplitude * np.sin(harmonic * phase) for harmonic, amplitude in ((1, 100), (2, 30), (3, 10)))
        frequency, amplitude = fft_amplitude(samples + rng.normal(0, 5, len(times)), rate)
        peaks = strongest_fft_peaks(amplitude, frequency[1])
        strongest = sorted(sorted(peaks, key=lambda peak: -peak[1])[:3])
        np.testing.assert_allclose([peak[0] for peak in strongest], [250e3, 500e3, 750e3], atol=50)
        self.assertEqual(len(peaks), FFT_PEAK_LIMIT)
        self.assertGreater(np.diff([peak[0] for peak in peaks]).min(), FFT_PEAK_HALF_WIDTH)

    def test_includes_endpoints_and_orders_by_frequency(self):
        amplitude = np.array([5.0, 0, 3, 0, 0, 4, 0, 9])
        self.assertEqual(strongest_fft_peaks(amplitude, 1000.0), [(0, 5), (2000, 3), (5000, 4), (7000, 9)])

    def test_no_peaks(self):
        self.assertEqual(strongest_fft_peaks(np.zeros(10), 1.0), [])


class PeakTableTest(unittest.TestCase):
    def test_rows_hold_peaks_and_capture_time(self):
        with TemporaryDirectory() as folder:
            path = os.path.join(folder, "peaks.csv")
            save_peak_recording(path, recording(), [(250e3, 2.0)], True, "area", 0.0)
            save_peak_recording(path, recording(), [(250e3, 3.0), (500e3, 1.0)], False, "area", 60.1234)
            with open(path, newline="", encoding="utf-8") as file:
                rows = list(csv.DictReader(file))
        self.assertEqual([row["elapsed_s"] for row in rows], ["0.000", "60.123"])
        self.assertEqual([row["peakarea2"] for row in rows], ["", "1.0"])
        for row in rows:
            self.assertNotIn(None, row)  # no more values than columns
            self.assertEqual([row[label] for label in LABELS], ["77.5", "", "0.4"])
            self.assertEqual((row["captured_at_utc"], row["channel"]), ("2026-01-02T03:04:05+00:00", "M"))
            self.assertEqual((row["sample_rate_hz"], row["requested_duration_s"]), ("1000.0", "0.1"))


class AnalogDumpTest(unittest.TestCase):
    """Uses array.array in place of .NET arrays, because both give access to their memory in the same way."""

    def acquire(self, available):
        """Record 300,000 samples, of which only some are available, and return them."""
        dump = np.arange(available, dtype=np.float32)
        microscope = Microscope()
        microscope.context = mock.MagicMock()
        microscope.signals = mock.Mock()
        sdk = microscope.context.Microscope
        sdk.get_IsAnalogDumpEnabled.return_value = False
        sdk.GetDumpedAnalogIn.side_effect = lambda _signal, low, high: mock.Mock(Result=array("f", dump[low:high]))
        with mock.patch("acquisition.time.sleep"):
            samples = microscope.acquire("M", 300_000, 1).samples
        sdk.set_IsAnalogDumpEnabled.assert_called_with(False)
        np.testing.assert_array_equal(samples, dump)
        self.assertEqual(samples.dtype, np.float32)

    def test_joins_chunks(self):
        self.assertGreater(300_000, ANALOG_DUMP_CHUNK_SIZE)
        self.acquire(300_000)

    def test_incomplete_dump(self):
        self.acquire(260_000)
        self.acquire(ANALOG_DUMP_CHUNK_SIZE)  # the second chunk is empty

    def test_no_samples(self):
        with self.assertRaisesRegex(RuntimeError, "no samples"):
            self.acquire(0)

    def test_converted_array_is_a_copy(self):
        source = array("f", [1, 2])
        converted = asNumpyArray(source)
        source[0] = 5
        np.testing.assert_array_equal(converted, [1, 2])


class RawFileTest(unittest.TestCase):
    def test_npz_holds_one_entry_per_quantity(self):
        with TemporaryDirectory() as folder:
            path = os.path.join(folder, "raw.npz")
            save_recording(path, recording())
            with np.load(path) as data:
                self.assertEqual([name for name in data.files if "." in name], LABELS)
                np.testing.assert_array_equal([data[label] for label in LABELS], [77.5, np.nan, 0.4])
                np.testing.assert_array_equal(data["samples"], recording().samples)

    def test_csv_header_holds_one_line_per_quantity(self):
        with TemporaryDirectory() as folder:
            path = os.path.join(folder, "raw.csv")
            save_recording(path, recording())
            with open(path, newline="", encoding="utf-8") as file:
                header = dict(row for row in csv.reader(file) if row[0].startswith("#"))
        self.assertEqual([header["# " + label] for label in LABELS], ["77.5", "", "0.4"])


class KeepRecordingTest(unittest.TestCase):
    """Whatever fails after recording must not discard the data."""

    def setUp(self):
        self.instrument = mock.Mock()
        self.instrument.acquire.return_value = recording()

    def test_analysis_fails(self):
        with mock.patch.object(raw_page, "fft_amplitude", side_effect=MemoryError):
            result, fft_plot, error, *_ = raw_page.acquire(self.instrument, "M", 1000, 0.1, None)
        self.assertIs(result, self.instrument.acquire.return_value)
        self.assertEqual((fft_plot, error), (None, "MemoryError"))


if __name__ == "__main__":
    unittest.main()
