"""The one microscope connection shared by all pages of the app (no GUI code).

Every method can take a while, so the app calls them outside the GUI thread, one at a time.
"""

import sys
import time
from datetime import datetime, timezone

import numpy as np

from acquisition import Microscope, Recording
from live_stream import History, MicroscopeStream, SimulatedStream
from temperature import read_temperature


class Instrument:
    """Records raw data or streams live demodulated signals into `history`, but never both at once."""

    def __init__(self):
        self.history = History()
        self.live = False
        self.microscope = Microscope()
        self.stream = MicroscopeStream(self.history)

    def connect(self, sdk_python, host, fingerprint, dll_directory):
        """Connect and return the controller name."""
        if sys.platform != "win32":
            raise RuntimeError("The neaSNOM SDK only runs on Windows. Start the app with --demo to try it here.")
        return self.microscope.connect(sdk_python, host, fingerprint, dll_directory)

    def disconnect(self):
        try:
            self.stop_live()
        finally:
            self.microscope.disconnect()

    def start_live(self):
        """Clear the history and start receiving data."""
        self.stream.start(self.microscope.context)
        self.live = True

    def stop_live(self):
        self.live = False
        self.stream.stop()

    def acquire(self, channel, sample_rate, duration):
        """Record and return raw data."""
        if self.live:
            raise RuntimeError("Stop the live signals before recording raw data.")
        return self.microscope.acquire(channel, sample_rate, duration)

    def read_temperature(self):
        """Return (sensor channel, temperature in K)."""
        return read_temperature()


class SimulatedMicroscope:
    """Made-up raw data for trying the app without a microscope."""

    context = None

    def disconnect(self):
        pass

    def acquire(self, channel, sample_rate, duration):
        started = datetime.now(timezone.utc).isoformat()
        time.sleep(duration)
        rng = np.random.default_rng()
        times = np.arange(int(sample_rate * duration)) / sample_rate
        samples = rng.normal(0, 5, len(times))
        for harmonic, amplitude in enumerate((100, 30, 10), start=1):
            samples += amplitude * rng.normal(1, 0.02) * np.sin(2 * np.pi * harmonic * 250e3 * times)
        return Recording(samples.astype(np.float32), channel, sample_rate, duration, started)


class SimulatedInstrument(Instrument):
    def __init__(self):
        super().__init__()
        self.microscope = SimulatedMicroscope()
        self.stream = SimulatedStream(self.history)

    def connect(self, *_):
        return "SIMULATED DATA"

    def read_temperature(self):
        return "A", float(np.random.default_rng().normal(295, 0.01))
