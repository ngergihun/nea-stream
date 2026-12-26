import csv
import os
from tempfile import TemporaryDirectory
import unittest
from unittest import mock

import numpy as np

from acquisition import (FFT_PEAK_HALF_WIDTH, FFT_PEAK_LIMIT, Recording, fft_amplitude, save_peak_recording,
                         strongest_fft_peaks)
import raw_page


def recording(samples=100):
    return Recording(np.arange(samples, dtype=np.float32), "M", 1000.0, 0.1, "2026-01-02T03:04:05+00:00", 77.5, "A")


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
            self.assertEqual((row["temperature"], row["captured_at_utc"], row["channel"]),
                             ("77.5", "2026-01-02T03:04:05+00:00", "M"))
            self.assertEqual((row["sample_rate_hz"], row["requested_duration_s"]), ("1000.0", "0.1"))


class KeepRecordingTest(unittest.TestCase):
    """Whatever fails after recording must not discard the data."""

    def setUp(self):
        self.instrument = mock.Mock()
        self.instrument.acquire.return_value = recording()
        self.instrument.read_temperature.return_value = ("A", 77.5)

    def test_temperature_fails(self):
        self.instrument.read_temperature.side_effect = TypeError("bad setting")
        result, fft_plot, _, temperature, error, _ = raw_page.acquire(self.instrument, "M", 1000, 0.1, None)
        self.assertIs(result, self.instrument.acquire.return_value)
        self.assertIsNotNone(fft_plot)
        self.assertEqual((temperature, error), (None, "bad setting"))

    def test_analysis_fails(self):
        with mock.patch.object(raw_page, "fft_amplitude", side_effect=MemoryError):
            result, fft_plot, error, *_ = raw_page.acquire(self.instrument, "M", 1000, 0.1, None)
        self.assertIs(result, self.instrument.acquire.return_value)
        self.assertEqual((fft_plot, error), (None, "MemoryError"))


if __name__ == "__main__":
    unittest.main()
