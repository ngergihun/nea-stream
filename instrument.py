"""The one microscope connection shared by all pages of the app (no GUI code).

Every method can take a while, so the app calls them outside the GUI thread, one at a time.
"""

import sys
import time
from datetime import datetime, timezone

import numpy as np

from acquisition import Microscope, Recording
from live_stream import History, MicroscopeStream, SimulatedStream
from sensor_types import SENSOR_TYPES, SimulatedSensor
from sensors import SensorSet, load_sensors


class Instrument:
    """Records raw data or streams live demodulated signals into `history`, but never both at once."""

    def __init__(self):
        self.history = History()
        self.live = False
        self.microscope = Microscope()
        self.stream = MicroscopeStream(self.history)
        self.sensors = SensorSet()

    def connect(self, sdk_python, host, fingerprint, dll_directory):
        """Load the sensor settings, connect to the microscope and return the controller name."""
        if sys.platform != "win32":
            raise RuntimeError("The neaSNOM SDK only runs on Windows. Start the app with --demo to try it here.")
        self.sensors = load_sensors(SENSOR_TYPES)
        return self.microscope.connect(sdk_python, host, fingerprint, dll_directory)

    def disconnect(self):
        try:
            self.stop_live()
        finally:
            self.sensors.close()
            self.microscope.disconnect()

    def start_live(self):
        """Clear the history and start receiving data."""
        self.stream.start(self.microscope.context)
        self.live = True

    def stop_live(self):
        self.live = False
        self.stream.stop()

    def acquire(self, channel, sample_rate, duration):
        """Record raw data, then read the sensors, and return both as a Recording."""
        if self.live:
            raise RuntimeError("Stop the live signals before recording raw data.")
        recording = self.microscope.acquire(channel, sample_rate, duration)
        recording.sensors = self.sensors.read()
        return recording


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
        self.sensors = SensorSet([SimulatedSensor("simulated", {})])

    def connect(self, *_):
        return "SIMULATED DATA"
