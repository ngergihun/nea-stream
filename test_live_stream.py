from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np

from live_stream import CHANNELS, History, Recorder


def add_points(history, times):
    for t in times:
        history.append([t, *(t * 10 + index for index in range(len(CHANNELS)))])


class HistoryTest(unittest.TestCase):
    def test_window_returns_requested_time_and_channels(self):
        history = History()
        add_points(history, np.arange(100) * 0.1)
        times, values = history.window(2.0, ["O2A", "M0A"])
        self.assertAlmostEqual(times[0], 7.9)
        self.assertAlmostEqual(times[-1], 9.9)
        np.testing.assert_allclose(values[:, 0], times * 10 + CHANNELS.index("O2A"))
        np.testing.assert_allclose(values[:, 1], times * 10 + CHANNELS.index("M0A"))

    def test_empty_window(self):
        times, values = History().window(10, ["M1A", "M1P"])
        self.assertEqual((len(times), values.shape), (0, (0, 2)))

    def test_keeps_newest_points_when_full(self):
        history = History(max_points=10)
        add_points(history, range(57))
        np.testing.assert_array_equal(history.window(1e9, ["M0A"])[0], np.arange(47, 57))

    def test_since_returns_each_point_once(self):
        history = History(max_points=10)
        position, seen = 0, []
        for start in range(0, 60, 6):
            add_points(history, range(start, start + 6))
            rows, position = history.since(position)
            seen.extend(rows[:, 0])
        np.testing.assert_array_equal(seen, np.arange(60))


class RecorderTest(unittest.TestCase):
    def record(self, times, **options):
        history = History()
        add_points(history, [1.0, 2.0])  # received before the recording: must not be saved
        with TemporaryDirectory() as folder:
            path = Path(folder) / "test.txt"
            recorder = Recorder(path, ["M1A", "AveragedZ"], history, **options)
            finished = False
            for part in np.array_split(times, 7):
                add_points(history, part)
                finished = recorder.update() or finished
            recorder.close()
            header = [line for line in path.read_text(encoding="utf-8").splitlines() if line.startswith("#")]
            return np.loadtxt(path, ndmin=2), header, finished

    def test_saves_every_point(self):
        times = 5 + np.arange(200) * 0.02
        data, header, finished = self.record(times)
        self.assertEqual(header[-1], "# time_s\tM1A\tAveragedZ")
        np.testing.assert_allclose(data[:, 0], times - 5, atol=1e-4)
        np.testing.assert_allclose(data[:, 1], times * 10 + CHANNELS.index("M1A"))
        np.testing.assert_allclose(data[:, 2], times * 10 + CHANNELS.index("AveragedZ"))
        self.assertFalse(finished)

    def test_interval_does_not_drift(self):
        # 20 ms points saved every 50 ms: 20 per second on average, not one per 60 ms.
        data, _, _ = self.record(5 + np.arange(501) * 0.02, interval=0.05)
        self.assertAlmostEqual(len(data), 201, delta=2)

    def test_stops_after_duration(self):
        data, _, finished = self.record(5 + np.arange(500) * 0.02, duration=3)
        self.assertTrue(finished)
        self.assertLessEqual(data[-1, 0], 3)
        self.assertGreater(data[-1, 0], 2.95)

    def test_requires_channels_and_never_overwrites(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "test.txt"
            with self.assertRaises(ValueError):
                Recorder(path, [], History())
            path.write_text("existing")
            with self.assertRaises(FileExistsError):
                Recorder(path, ["M1A"], History())
            self.assertEqual(path.read_text(), "existing")


if __name__ == "__main__":
    unittest.main()
