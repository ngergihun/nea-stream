"""Live demodulated neaSNOM data: streaming, history and recording (no GUI code)."""

import math
import threading
import time
from datetime import datetime

import numpy as np


def _harmonics(letter):
    # Channel 0 is the DC component and has no phase.
    return [f"{letter}0A"] + [f"{letter}{n}{part}" for n in range(1, 6) for part in "AP"]


CHANNEL_GROUPS = {
    "Mechanical": _harmonics("M"),
    "Optical": _harmonics("O"),
    "Input A": _harmonics("A"),
    "Input B": _harmonics("B"),
    "Electrical": ["EA", "EP"],
    "Position": ["AveragedX", "AveragedY", "AveragedZ", "AveragedM"],
}
CHANNELS = [channel for group in CHANNEL_GROUPS.values() for channel in group]
HISTORY_POINTS = 200_000  # just over one hour at the usual 20 ms per point


def channel_unit(channel):
    if channel.startswith("Averaged"):
        return "µm"
    return "mV" if channel.endswith("A") else "rad"


class History:
    """Thread-safe store of the newest points. Column 0 is the time in s, then one column per CHANNELS entry."""

    def __init__(self, max_points=HISTORY_POINTS):
        self._max_points = max_points
        self._data = np.empty((2 * max_points, 1 + len(CHANNELS)))
        self._end = 0
        self._total = 0  # points ever received; never reset, so readers can keep their position
        self._lock = threading.Lock()

    @property
    def total(self):
        return self._total

    def clear(self):
        with self._lock:
            self._end = 0

    def append(self, row):
        with self._lock:
            if self._end == len(self._data):
                self._data[:self._max_points] = self._data[-self._max_points:]
                self._end = self._max_points
            self._data[self._end] = row
            self._end += 1
            self._total += 1

    def window(self, seconds, channels):
        """Return (times, values) for the last `seconds`; values has one column per channel."""
        columns = [1 + CHANNELS.index(channel) for channel in channels]
        with self._lock:
            times = self._data[max(0, self._end - self._max_points):self._end, 0]
            if not len(times):
                return np.empty(0), np.empty((0, len(columns)))
            start = self._end - len(times) + np.searchsorted(times, times[-1] - seconds)
            return self._data[start:self._end, 0].copy(), self._data[start:self._end][:, columns]

    def since(self, position):
        """Return (rows received after `position`, new position)."""
        with self._lock:
            count = min(self._total - position, self._end)
            return self._data[self._end - count:self._end].copy(), self._total


class MicroscopeStream:
    """Feeds a History from nea_tools.microscope.stream.Stream."""

    def __init__(self, history):
        self.history = history
        self._stream = None

    def start(self, context):
        """Clear the history and start receiving data from the connected microscope."""
        # Only importable while connected.
        from nea_tools.microscope import stream

        # The module keeps the context of the first connection, which is disposed after a reconnect.
        stream.context = context
        self.history.clear()
        live = stream.Stream(buffersize=1, callback=self._on_data)
        live.start()
        self._stream = live

    def stop(self):
        stream, self._stream = self._stream, None
        if stream is not None:
            stream.stop()

    def _on_data(self, data):
        # Runs in an SDK thread for every new point, so it only stores the values.
        row = data[-1]
        self.history.append([row["time"], *(row[channel] for channel in CHANNELS)])


class SimulatedStream:
    """Made-up signals for trying the app without a microscope."""

    def __init__(self, history):
        self.history = history
        self._stop = threading.Event()
        self._thread = None

    def start(self, _context):
        self.history.clear()
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self):
        thread, self._thread = self._thread, None
        if thread is not None:
            self._stop.set()
            thread.join()

    def _run(self):
        rng = np.random.default_rng()
        started = time.perf_counter()
        while not self._stop.wait(0.02):
            elapsed = time.perf_counter() - started
            row = [elapsed]
            for index, channel in enumerate(CHANNELS):
                wave = math.sin(2 * math.pi * elapsed / (3 + index % 7))
                if channel.startswith("Averaged"):
                    row.append(50 + wave + rng.normal(0, 0.005))
                elif channel.endswith("P"):
                    row.append(wave + rng.normal(0, 0.05))
                else:
                    level = 100 / 3 ** int(channel[1] if channel[1].isdigit() else 0)
                    row.append(level * (1 + 0.1 * wave + rng.normal(0, 0.01)))
            self.history.append(row)


class Recorder:
    """Writes new points from a History to a tab-separated text file."""

    def __init__(self, path, channels, history, interval=0.0, duration=0.0, source=""):
        """interval: minimum spacing between saved points in s (0 = all); duration: in s (0 = until closed)."""
        if not channels:
            raise ValueError("Select at least one channel to save.")
        self.path = path
        self.channels = list(channels)
        self.elapsed = 0.0
        self.points = 0
        self._columns = [1 + CHANNELS.index(channel) for channel in channels]
        self._history = history
        self._position = history.total
        self._interval = interval
        self._duration = duration
        self._first_time = None
        self._next_due = 0.0
        self._file = open(path, "x", encoding="utf-8")
        self._file.write(f"# source: {source}\n"
                         f"# started: {datetime.now().astimezone().isoformat(timespec='milliseconds')}\n"
                         "# " + "\t".join(["time_s", *self.channels]) + "\n")
        self._file.flush()

    def update(self):
        """Write the points received since the last call. Returns True once the duration is reached."""
        rows, self._position = self._history.since(self._position)
        lines = []
        finished = False
        for row in rows:
            if self._first_time is None:
                self._first_time = row[0]
            elapsed = row[0] - self._first_time
            if self._duration and elapsed > self._duration:
                finished = True
                break
            self.elapsed = elapsed
            if elapsed < self._next_due - 1e-6:  # tolerate rounding at exact multiples of the interval
                continue
            if self._interval:
                self._next_due = (math.floor((elapsed + 1e-6) / self._interval) + 1) * self._interval
            lines.append("\t".join([f"{elapsed:.4f}", *(f"{row[column]:.9g}" for column in self._columns)]) + "\n")
        if lines:
            self._file.writelines(lines)
            self._file.flush()
            self.points += len(lines)
        return finished

    def close(self):
        self._file.close()
