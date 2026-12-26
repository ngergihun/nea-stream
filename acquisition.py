"""neaSNOM analog-dump acquisition and export."""

import asyncio
import csv
import math
import os
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone

import numpy as np
from scipy.signal import find_peaks
from scipy.integrate import trapezoid


CHANNELS = {"A": "A", "B": "B", "M": "Mechanical", "O": "Optical"}
ANALOG_DUMP_CHUNK_SIZE = 250_000
FFT_PEAK_LIMIT = 20
FFT_PEAK_HALF_WIDTH = 1000.0  # Hz; integration range on each side of a peak and minimum peak spacing


@dataclass
class Recording:
    samples: np.ndarray
    channel: str
    sample_rate: float
    requested_duration: float
    captured_at: str
    sensors: list = field(default_factory=list)  # sensors.Reading of every quantity


def asNumpyArray(net_array):
    """Copy a .NET array of numbers, such as System.Single[], to a numpy array of the same type and shape."""
    return np.array(memoryview(net_array))  # pythonnet 3 gives direct access to the memory of the .NET array


class Microscope:
    def __init__(self):
        self.context = None
        self.signals = None
        self._uses_helper = False
        self._previous_neaspec = None

    def connect(self, sdk_python, host, fingerprint, dll_directory):
        """Connect and return the controller name.

        Uses neaspec.py from the SDK Python folder if both folders are given. Otherwise uses nea_tools,
        which finds the DLLs of the local neaSCAN by itself unless their folder is given.
        """
        if not host:
            raise ValueError("Enter the database host.")
        if dll_directory and not os.path.isfile(os.path.join(dll_directory, "Nea.Client.PythonSDK.dll")):
            raise ValueError("DLL folder must contain Nea.Client.PythonSDK.dll.")
        use_helper = not dll_directory or not sdk_python
        previous_neaspec = None
        if use_helper:
            previous_neaspec = sys.modules.pop("neaspec", None)
        else:
            if not os.path.isfile(os.path.join(sdk_python, "neaspec.py")):
                raise ValueError("SDK Python folder must contain neaspec.py. Leave it empty to use nea_tools instead.")
            if not fingerprint:
                raise ValueError("Enter the controller fingerprint.")
            if sdk_python not in sys.path:
                sys.path.insert(0, sdk_python)

        connected = False
        try:
            if use_helper:
                import nea_tools as connector
            else:
                import neaspec as connector

            async def open_context():
                return await connector.connect(host, fingerprint or None, dll_directory)

            try:
                context = asyncio.run(open_context())
            except SystemExit as exc:
                raise RuntimeError("The SDK could not load its DLLs; check the SDK installation.") from exc
            if context is None:
                raise ConnectionError("The SDK did not return a microscope context; check its console output.")
            try:
                import Nea.Client.SharedDefinitions as shared
                controller_name = str(context.Database.ActiveController.Name)
            except Exception:
                context.Dispose()
                raise
            self.context = context
            self.signals = shared.Signal
            self._uses_helper = use_helper
            self._previous_neaspec = previous_neaspec
            connected = True
            return controller_name
        finally:
            if use_helper and not connected:
                self._restore_neaspec(previous_neaspec)

    @staticmethod
    def _restore_neaspec(previous):
        sys.modules.pop("neaspec", None)
        if previous is not None:
            sys.modules["neaspec"] = previous

    def disconnect(self):
        if self.context is not None:
            self.context.Dispose()
            self.context = None
            self.signals = None
            if self._uses_helper:
                self._restore_neaspec(self._previous_neaspec)
                self._uses_helper = False
                self._previous_neaspec = None

    def acquire(self, channel, sample_rate, duration):
        if self.context is None or self.signals is None:
            raise RuntimeError("Connect to the microscope first.")
        if channel not in CHANNELS or not (0 < sample_rate <= 10_000_000) or not (0 < duration <= 10):
            raise ValueError("Choose a valid channel, sample rate, and duration up to 10 seconds.")
        count = int(sample_rate * duration)
        if count < 1 or count > 0xFFFFFFFF:
            raise ValueError("Duration must be between 0 and 10 seconds, with a positive UInt32 sample count.")

        microscope = self.context.Microscope
        if microscope.get_IsAnalogDumpEnabled():
            raise RuntimeError("An analog dump is already running. Stop it before using this application.")

        started = datetime.now(timezone.utc).isoformat()
        signal_name = CHANNELS[channel]

        signal = getattr(self.signals, signal_name)
        buffers = []
        try:
            # Clear previously dumped samples, then start dumping.
            microscope.set_IsDumpResetEnabled(True)
            microscope.set_IsDumpResetEnabled(False)
            if not microscope.get_IsAnalogDumpEnabled():
                microscope.set_IsAnalogDumpEnabled(True)
            time.sleep(duration)
        finally:
            microscope.set_IsAnalogDumpEnabled(False)

        for low in range(0, count, ANALOG_DUMP_CHUNK_SIZE):
            high = min(low + ANALOG_DUMP_CHUNK_SIZE, count)
            task = microscope.GetDumpedAnalogIn(signal, low, high)
            task.Wait()
            samples = asNumpyArray(task.Result)
            if samples.ndim != 1 or len(samples) > high - low:
                raise RuntimeError("SDK returned an unexpected analog dump shape or length.")
            if len(samples):
                buffers.append(samples)
            if len(samples) < high - low:
                break

        if not buffers:
            raise RuntimeError("The SDK returned no samples for this channel.")
        samples = np.concatenate(buffers)
        if len(samples) > count:
            raise RuntimeError("SDK returned an unexpected analog dump shape or length.")
        return Recording(samples, channel, sample_rate, duration, started)


def envelope_indices(samples, max_bins=100_000):
    """Keep local extrema in order while limiting the plot size."""
    if len(samples) <= max_bins * 2:
        indices = np.arange(len(samples))
    else:
        width = (len(samples) + max_bins - 1) // max_bins
        full = len(samples) // width
        groups = samples[:full * width].reshape(full, width)
        offsets = np.arange(full) * width
        first = offsets + groups.argmin(axis=1)
        second = offsets + groups.argmax(axis=1)
        indices = np.column_stack((np.minimum(first, second), np.maximum(first, second))).ravel()
        if full * width < len(samples):
            tail = samples[full * width:]
            extrema = np.array([tail.argmin(), tail.argmax()]) + full * width
            indices = np.concatenate((indices, np.sort(extrema)))
    return indices


def plot_envelope(samples, sample_rate, max_bins=100_000):
    indices = envelope_indices(samples, max_bins)
    return indices / sample_rate, samples[indices]


def fft_amplitude(samples, sample_rate):
    samples = np.asarray(samples, dtype=np.float64)
    if samples.ndim != 1 or len(samples) < 3:
        raise ValueError("FFT requires at least three samples")
    if not np.all(np.isfinite(samples)) or not np.isfinite(sample_rate) or sample_rate <= 0:
        raise ValueError("FFT requires finite samples and a positive, finite sample rate")
    count = len(samples)
    window = np.hanning(count)
    spectrum = np.abs(np.fft.rfft((samples - np.mean(samples)) * window)) / window.sum()
    spectrum[1:-1 if count % 2 == 0 else None] *= 2
    return np.fft.rfftfreq(count, d=1 / sample_rate), spectrum


def strongest_fft_peaks(amplitude, frequency_step):
    """Return the strongest local maxima from the full FFT, ordered by frequency.

    Maxima within FFT_PEAK_HALF_WIDTH of a stronger one are skipped. Otherwise the skirt of one broadened peak
    could use up the limit and hide weaker peaks elsewhere.
    """
    indices, _ = find_peaks(amplitude)
    if len(amplitude) >= 2:
        endpoints = []
        if amplitude[0] > amplitude[1]:
            endpoints.append(0)
        if amplitude[-1] > amplitude[-2]:
            endpoints.append(len(amplitude) - 1)
        if endpoints:
            indices = np.sort(np.concatenate((indices, np.asarray(endpoints))))
    selected = []
    while len(indices) and len(selected) < FFT_PEAK_LIMIT:
        strongest = indices[np.argmax(amplitude[indices])]
        selected.append(strongest)
        indices = indices[np.abs(indices - strongest) * frequency_step > FFT_PEAK_HALF_WIDTH]
    return [(float(index * frequency_step), float(amplitude[index])) for index in sorted(selected)]


def integrate_fft_peaks(amplitude, frequency_step, peaks):
    """Integrate the full FFT amplitude over +/- FFT_PEAK_HALF_WIDTH around each peak."""
    result = []
    max_frequency = (len(amplitude) - 1) * frequency_step
    for frequency, height in peaks:
        low = max(0.0, frequency - FFT_PEAK_HALF_WIDTH)
        high = min(max_frequency, frequency + FFT_PEAK_HALF_WIDTH)
        if low >= high:
            raise ValueError(f"No FFT data in the integration window around {frequency:.10g} Hz")
        start = max(0, int(np.floor(low / frequency_step)))
        end = min(len(amplitude) - 1, int(np.ceil(high / frequency_step)))
        grid = np.arange(start, end + 1) * frequency_step
        segment = amplitude[start:end + 1]
        interior = (grid > low) & (grid < high)
        boundaries = np.interp([low, high], grid, segment)
        x = np.concatenate(([low], grid[interior], [high]))
        y = np.concatenate(([boundaries[0]], segment[interior], [boundaries[1]]))
        result.append((frequency, height, float(trapezoid(y, x))))
    return result


def sensor_columns(recording):
    """Return {label: value} of all sensor readings, with an empty value for the failed ones."""
    return {reading.label: "" if math.isnan(reading.value) else reading.value for reading in recording.sensors}


def save_peak_recording(path, recording, peaks, first, measurement, elapsed):
    """Add one row to a peak table, creating the file if first; elapsed: time since the sequence started in s."""
    if len(peaks) > FFT_PEAK_LIMIT:
        raise ValueError(f"Cannot save more than {FFT_PEAK_LIMIT} FFT peaks.")
    if measurement not in ("area", "height"):
        raise ValueError("Peak measurement must be area or height.")
    with open(path, "x" if first else "r+", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        if first:
            columns = []
            for index in range(1, FFT_PEAK_LIMIT + 1):
                columns.extend((f"peakfreq{index}", f"peak{measurement}{index}"))
            columns.extend(("captured_at_utc", "elapsed_s", "channel", "sample_rate_hz", "requested_duration_s",
                            *sensor_columns(recording)))
            writer.writerow(columns)
        else:
            file.seek(0, os.SEEK_END)
        row = []
        for frequency, value in peaks:
            row.extend((frequency, value))
        row.extend([""] * (2 * (FFT_PEAK_LIMIT - len(peaks))))
        row.extend((recording.captured_at, f"{elapsed:.3f}", recording.channel, recording.sample_rate,
                    recording.requested_duration, *sensor_columns(recording).values()))
        writer.writerow(row)


def save_recording(path, recording, exclusive=False):
    if path.lower().endswith(".npz"):
        with open(path, "xb" if exclusive else "wb") as file:
            np.savez_compressed(
                file, samples=recording.samples, channel=recording.channel,
                sample_rate_hz=recording.sample_rate, requested_duration_s=recording.requested_duration,
                captured_at_utc=recording.captured_at,
                **{reading.label: reading.value for reading in recording.sensors},
            )
    elif path.lower().endswith(".csv"):
        with open(path, "x" if exclusive else "w", newline="", encoding="utf-8") as file:
            writer = csv.writer(file)
            for name, value in (
                ("channel", recording.channel),
                ("sample_rate_hz", recording.sample_rate),
                ("requested_duration_s", recording.requested_duration),
                ("captured_at_utc", recording.captured_at),
                ("sample_count", len(recording.samples)),
                *sensor_columns(recording).items(),
            ):
                writer.writerow((f"# {name}", value))
            writer.writerow(["sample_index", "time_s_assumed", "raw_value"])
            for index, value in enumerate(recording.samples):
                writer.writerow((index, index / recording.sample_rate, value))
    else:
        raise ValueError("Choose an .npz or .csv file.")
