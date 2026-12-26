"""Page for acquiring neaSNOM analog dumps, once or repeatedly, with their FFT."""

import math
import os
import time
from dataclasses import dataclass
from datetime import datetime, timezone

import numpy as np
from PyQt5 import QtCore, QtGui, QtWidgets
import pyqtgraph as pg

from acquisition import (FFT_PEAK_LIMIT, envelope_indices, fft_amplitude,
                         integrate_fft_peaks, save_peak_recording, save_recording,
                         strongest_fft_peaks)
from app_ui import (LEFT, RIGHT, Page, WrappedLabel, destination_error, folder_row, form_panel, number_box,
                    plot_widget, push_button, style_plot_widget, tool_panel)


class DecimatedCurve:
    """Plots evenly spaced data, decimating only the visible x range to a min/max envelope."""

    def __init__(self, plot, curve):
        self.plot = plot
        self.curve = curve
        self.y = None
        self.dx = 1.0
        self.timer = QtCore.QTimer()
        self.timer.setSingleShot(True)
        self.timer.setInterval(20)
        self.timer.timeout.connect(self.refresh)
        plot.getViewBox().sigXRangeChanged.connect(lambda *_: self.timer.start())

    def set_data(self, y, dx):
        self.y = y
        self.dx = dx
        self.plot.enableAutoRange(axis="y")
        self.plot.setXRange(0, max(len(y), 1) * dx, padding=0)
        self.refresh()

    def clear(self):
        self.y = None
        self.curve.clear()

    def refresh(self):
        if self.y is None:
            return
        low, high = self.plot.viewRange()[0]
        start = max(0, math.floor(low / self.dx) - 1)
        stop = min(len(self.y), math.ceil(high / self.dx) + 2)
        if stop <= start:
            self.curve.clear()
            return
        segment = self.y[start:stop]
        indices = envelope_indices(segment)
        self.curve.setData((indices + start) * self.dx, segment[indices])


@dataclass
class PeakTrace:
    frequency: float
    values: list
    selector: QtWidgets.QCheckBox
    curve: pg.PlotDataItem


class PeakHistoryWindow(QtWidgets.QWidget):
    def __init__(self, parent, measurement):
        super().__init__(parent, QtCore.Qt.Window)
        self.setWindowTitle(f"Repeated measurement peak {measurement}s")
        self.resize(800, 450)
        self.times = []
        self.traces = []
        layout = QtWidgets.QHBoxLayout(self)
        self.plot = plot_widget(("Time since sequence start", "s"),
                                (f"Peak {measurement}", "mV" if measurement == "height" else "mV Hz"))
        layout.addWidget(self.plot, 1)
        choices = QtWidgets.QWidget()
        self.choices_layout = QtWidgets.QVBoxLayout(choices)
        self.choices_layout.addWidget(QtWidgets.QLabel("Show frequencies"))
        self.choices_layout.addStretch()
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(choices)
        scroll.setMinimumWidth(150)
        scroll.setMaximumWidth(230)
        layout.addWidget(scroll)
        self.set_colors(parent.colors)

    def set_colors(self, colors):
        style_plot_widget(self.plot, colors)

    def add_measurement(self, elapsed, peaks):
        peaks = [(frequency, math.nan if value is None else value) for frequency, value in peaks]
        self.times.append(elapsed)
        matches = sorted(
            (abs(trace.frequency - frequency), trace_index, peak_index)
            for trace_index, trace in enumerate(self.traces)
            for peak_index, (frequency, _) in enumerate(peaks)
            if abs(trace.frequency - frequency) <= 1000
        )
        matched_traces = set()
        matched_peaks = set()
        for trace in self.traces:
            trace.values.append(math.nan)
        for _, trace_index, peak_index in matches:
            if trace_index in matched_traces or peak_index in matched_peaks:
                continue
            frequency, value = peaks[peak_index]
            trace = self.traces[trace_index]
            trace.frequency = frequency
            trace.values[-1] = value
            trace.selector.setText(f"{frequency:.10g} Hz")
            matched_traces.add(trace_index)
            matched_peaks.add(peak_index)
        for peak_index, (frequency, value) in enumerate(peaks):
            if peak_index in matched_peaks:
                continue
            color = pg.intColor(len(self.traces), hues=20)
            curve = self.plot.plot(pen=pg.mkPen(color, width=2), symbol="o",
                                   symbolSize=5, symbolBrush=color, connect="finite")
            selector = QtWidgets.QCheckBox(f"{frequency:.10g} Hz")
            swatch = QtGui.QPixmap(14, 14)
            swatch.fill(color)
            selector.setIcon(QtGui.QIcon(swatch))
            selector.setChecked(True)
            selector.toggled.connect(curve.setVisible)
            self.choices_layout.insertWidget(self.choices_layout.count() - 1, selector)
            self.traces.append(PeakTrace(
                frequency, [math.nan] * (len(self.times) - 1) + [value], selector, curve))
        for trace in self.traces:
            trace.curve.setData(self.times, trace.values)


def sensor_text(readings):
    """Describe sensor readings with one line per quantity."""
    return "\n".join(f"{reading.name}: unavailable ({reading.error})" if reading.error
                     else f"{reading.name}: {reading.value:.7g} {reading.quantity.unit}".rstrip()
                     for reading in readings) or "No sensors in sensors.ini"


def acquire(instrument, channel, rate, duration, locked_frequencies):
    """Record once and analyze the data, outside the GUI thread.

    A failed analysis is reported in the result, so that it never costs the recording.
    """
    started = time.monotonic()
    recording = instrument.acquire(channel, rate, duration)
    try:
        frequency, amplitude = fft_amplitude(recording.samples, recording.sample_rate)
        frequency_step = frequency[1]
        if locked_frequencies is None:
            peaks = strongest_fft_peaks(amplitude, frequency_step)
        else:
            heights = np.interp(locked_frequencies, frequency, amplitude, left=np.nan, right=np.nan)
            peaks = [(center, float(height) if math.isfinite(height) else None)
                     for center, height in zip(locked_frequencies, heights)]
        fft_plot = (amplitude, frequency_step, integrate_fft_peaks(amplitude, frequency_step, peaks),
                    locked_frequencies is not None)
    except Exception as exc:
        fft_plot = None
        fft_error = str(exc) or type(exc).__name__
    else:
        fft_error = None
    return recording, fft_plot, fft_error, started


class RawPage(Page):
    title = "Raw signal and FFT"
    save_actions = ("save", "autosave", "autosave_peaks")

    def __init__(self, main):
        super().__init__(main)
        self.recording = None
        self.saving_path = ""
        self.repeat_capture_pending = False
        self.repeat_started = None
        self.repeat_capture_message = ""
        self.repeat_sequence_folder = ""
        self.repeat_sequence_prefix = ""
        self.repeat_sequence_peaks = False
        self.repeat_peak_measurement = "area"
        self.repeat_locked_frequencies = None
        self.repeat_sequence_started = None
        self.repeat_pending_peaks = []
        self.peak_history = None
        self.repeat_count = 0
        self.repeat_timer = QtCore.QTimer(self)
        self.repeat_timer.setSingleShot(True)
        self.repeat_timer.setTimerType(QtCore.Qt.PreciseTimer)
        self.repeat_timer.timeout.connect(self.start_repeat_if_ready)

        self.acquire_button = push_button("Acquire", self.acquire, "Record once")
        self.live = push_button("Start live", self.on_live_toggled, "Record repeatedly without saving", checkable=True)
        self.save_button = push_button("Save...", self.save)
        self.repeat = push_button("Start repeat", self.on_repeat_toggled,
                                  "Record and save at the period set under Repeated measurements", checkable=True)
        self.peak_history_button = push_button("Peak plot", self.show_peak_history)

        self.tools = (self.acquire_button, self.live, self.save_button, None, self.repeat, self.peak_history_button)
        self.microscope_buttons = (self.acquire_button, self.live, self.repeat)
        self.file_entries = (("Save raw data...", self.save),)

        self.set_content(self.plot_panel())
        self.acquisition_window = self.add_tool_window("Analog dump", self.acquisition_panel(), LEFT)
        self.peaks_window = self.add_tool_window(f"FFT peaks (up to {FFT_PEAK_LIMIT})", self.peaks_panel(), LEFT)
        self.sensors_window = self.add_tool_window("Sensors", self.sensors_panel(), RIGHT)
        self.repeat_window = self.add_tool_window("Repeated measurements", self.repeat_panel(), RIGHT)

    # Layout

    def arrange(self, connection):
        self.main.resizeDocks([self.acquisition_window, connection], [270, 260], QtCore.Qt.Horizontal)
        self.main.resizeDocks([self.acquisition_window, self.peaks_window], [100, 500], QtCore.Qt.Vertical)
        self.main.resizeDocks([connection, self.sensors_window, self.repeat_window], [100, 100, 400], QtCore.Qt.Vertical)

    def acquisition_panel(self):
        panel, form = form_panel()
        self.channel = QtWidgets.QComboBox()
        self.channel.addItems(["M", "O", "A", "B"])
        self.rate = number_box(1, 10_000_000, 2_500_000, 0, " samples/s")
        self.duration = number_box(0.001, 10, 1, 3)
        note = WrappedLabel(
            "The assumed rate does not configure the DAQ. Confirm it matches the active hardware settings. "
            "A/B require the corresponding installed inputs.")
        form.addRow("Input", self.channel)
        form.addRow("Assumed rate", self.rate)
        form.addRow("Duration", self.duration)
        form.addRow(note)
        return panel

    def sensors_panel(self):
        panel, form = form_panel()
        self.sensors_label = WrappedLabel("Read with every recording")
        self.sensors_label.setTextFormat(QtCore.Qt.PlainText)
        form.addRow(self.sensors_label)
        return panel

    def repeat_panel(self):
        panel, form = form_panel()
        self.repeat_period = number_box(0.1, 86_400, 60, 1)
        self.repeat_folder = QtWidgets.QLineEdit()
        self.repeat_folder.setPlaceholderText("Folder for automatic saves")
        self.repeat_folder_row = folder_row(self.repeat_folder)
        self.repeat_name = QtWidgets.QLineEdit("measurement")
        self.repeat_name.setPlaceholderText("Filename name")
        self.repeat_peaks = QtWidgets.QCheckBox("Save peaks only")
        self.repeat_lock_frequency = QtWidgets.QCheckBox("Lock freq.")
        form.addRow("Folder", self.repeat_folder_row)
        form.addRow("Name", self.repeat_name)
        form.addRow("Start-to-start period", self.repeat_period)
        form.addRow(self.repeat_peaks)
        form.addRow(self.repeat_lock_frequency)
        return panel

    def peaks_panel(self):
        panel, layout = tool_panel(QtWidgets.QVBoxLayout)
        measurement_layout = QtWidgets.QHBoxLayout()
        self.fft_peak_height = QtWidgets.QRadioButton("Height")
        self.fft_peak_area = QtWidgets.QRadioButton("Area")
        self.fft_peak_area.setChecked(True)
        measurement_layout.addWidget(self.fft_peak_height)
        measurement_layout.addWidget(self.fft_peak_area)
        layout.addLayout(measurement_layout)
        self.fft_peak_status = QtWidgets.QLabel("FFT unavailable")
        self.fft_peak_status.setWordWrap(True)
        self.fft_peaks = QtWidgets.QTableWidget(0, 2)
        self.fft_peaks.setHorizontalHeaderLabels(["Frequency (Hz)", "Area (mV·Hz)"])
        self.fft_peaks.horizontalHeader().setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeToContents)
        self.fft_peaks.horizontalHeader().setSectionResizeMode(1, QtWidgets.QHeaderView.Stretch)
        self.fft_peaks.verticalHeader().setVisible(False)
        self.fft_peaks.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        layout.addWidget(self.fft_peak_status)
        layout.addWidget(self.fft_peaks)
        self.fft_peak_area.toggled.connect(self.update_fft_peaks)
        self.fft_reference.sigPositionChanged.connect(self.update_fft_peaks)
        return panel

    def plot_panel(self):
        self.plot = plot_widget(("Time (assuming selected rate)", "s"), ("Raw signal (SDK units)", None))
        self.time_curve = DecimatedCurve(self.plot, self.plot.plot())
        self.fft_plot = plot_widget(("Frequency (assuming selected rate)", "Hz"), ("Peak amplitude per FFT bin", "mV"))
        self.fft_curve = self.fft_plot.plot()
        self.fft_reference = pg.InfiniteLine(pos=0, angle=0, movable=True, label="{value:.4g} mV",
                                             labelOpts={"position": 0.9})
        self.fft_reference_initialized = False
        self.fft_reference.sigDragged.connect(self.on_fft_reference_dragged)
        self.fft_plot.addItem(self.fft_reference, ignoreBounds=True)
        self.fft_decimated = DecimatedCurve(self.fft_plot, self.fft_curve)
        self.fft_peak_candidates = None
        self.fft_peaks_locked = False
        plots = QtWidgets.QSplitter(QtCore.Qt.Vertical)
        plots.addWidget(self.plot)
        plots.addWidget(self.fft_plot)
        plots.setStretchFactor(0, 1)
        plots.setStretchFactor(1, 1)
        return plots

    def theme_changed(self):
        colors = self.colors
        for plot in (self.plot, self.fft_plot):
            style_plot_widget(plot, colors)
        self.fft_plot.setTitle("FFT (Hann window, mean removed)", color=colors["axis"])
        self.time_curve.curve.setPen(pg.mkPen(colors["curve"], width=1))
        self.fft_curve.setPen(pg.mkPen(colors["curve2"], width=1))
        self.fft_reference.setPen(pg.mkPen(colors["marker"], width=2))
        self.fft_reference.setHoverPen(pg.mkPen(colors["text"], width=2))
        self.fft_reference.label.setColor(colors["marker"])
        if self.peak_history is not None:
            self.peak_history.set_colors(colors)

    # Behavior

    def on_fft_reference_dragged(self, _line):
        self.fft_reference_initialized = True

    def filtered_fft_peaks(self, measurement=None):
        if measurement is None:
            measurement = "area" if self.fft_peak_area.isChecked() else "height"
        return [(frequency, area if measurement == "area" else height) for frequency, height, area in
                (self.fft_peak_candidates or [])
                if self.fft_peaks_locked or (height is not None and height >= self.fft_reference.value())]

    def update_fft_peaks(self, *_):
        measurement = "area" if self.fft_peak_area.isChecked() else "height"
        self.fft_peaks.setHorizontalHeaderLabels(
            ["Frequency (Hz)", "Area (mV·Hz)" if measurement == "area" else "Height (mV)"])
        if self.fft_peak_candidates is None:
            peaks = []
            self.fft_peak_status.setText("FFT unavailable")
        else:
            peaks = self.filtered_fft_peaks()
            if self.fft_peaks_locked:
                missing = sum(value is None for _, value in peaks)
                message = f"{len(peaks)} locked frequency/frequencies"
                if missing:
                    message += f"; {missing} height(s) outside FFT range"
                self.fft_peak_status.setText(message)
            else:
                self.fft_peak_status.setText(
                    f"{len(peaks)} peak(s) at or above threshold" if peaks else "No peaks above threshold")
        self.fft_peaks.setRowCount(len(peaks))
        for row, (frequency, value) in enumerate(peaks):
            self.fft_peaks.setItem(row, 0, QtWidgets.QTableWidgetItem(f"{frequency:.10g}"))
            self.fft_peaks.setItem(row, 1, QtWidgets.QTableWidgetItem(
                "--" if value is None else f"{value:.6g}"))

    def show_peak_history(self):
        if self.peak_history is not None:
            self.peak_history.show()
            self.peak_history.raise_()
            self.peak_history.activateWindow()

    @property
    def active(self):
        return super().active or self.live.isChecked() or self.repeat.isChecked()

    @property
    def recording_active(self):
        return self.repeat.isChecked()

    @property
    def locks_connection(self):
        return self.repeat.isChecked()

    def update_controls(self):
        repeating = self.repeat.isChecked()
        idle = not self.busy and not repeating
        self.acquire_button.setEnabled(self.available and idle)
        self.live.setEnabled(self.available and not repeating and (not self.busy or self.current_action == "acquire"))
        self.save_button.setEnabled(self.recording is not None and idle and self.main.blocker(self) is None)
        self.file_actions[0].setEnabled(self.save_button.isEnabled())
        self.repeat.setEnabled(self.available and not self.live.isChecked() and (not self.busy or repeating))
        self.show_toggle(self.live, self.live.isChecked(), "Start live", "Stop live", "play", "go")
        self.show_toggle(self.repeat, repeating, "Start repeat", "Stop repeat", "record", "stop")
        self.set_icon(self.acquire_button, "step", "go")
        self.set_icon(self.save_button, "save")
        self.set_icon(self.peak_history_button, "chart")
        for field in (self.channel, self.rate, self.duration, self.repeat_period, self.repeat_folder_row,
                      self.repeat_name, self.repeat_peaks, self.repeat_lock_frequency):
            field.setEnabled(idle)
        measurement_enabled = not repeating and not (
            self.busy and (self.repeat_capture_pending
                           or self.current_action in ("autosave", "autosave_peaks")))
        self.fft_peak_height.setEnabled(measurement_enabled)
        self.fft_peak_area.setEnabled(measurement_enabled)
        self.peak_history_button.setEnabled(self.peak_history is not None and not self.closing)

    # Measurements

    def stop(self):
        self.live.setChecked(False)
        self.repeat.setChecked(False)

    def acquire(self):
        self.sensors_label.setText("Awaiting acquisition")
        locked = self.repeat_locked_frequencies if self.repeat_capture_pending else None
        self.start("acquire", acquire, (self.main.instrument, self.channel.currentText(), self.rate.value(),
                                        self.duration.value(), locked),
                   "Recording with the analog dump stream, then retrieving data...")

    def on_live_toggled(self, checked):
        if checked:
            self.start_live_if_ready()
        elif self.busy:
            self.show_status("Live stopped; waiting for the current operation to finish...")
        self.main.update_controls()

    def start_live_if_ready(self):
        if self.live.isChecked() and self.available and not self.busy:
            self.acquire()

    def on_repeat_toggled(self, checked):
        if checked:
            folder = self.repeat_folder.text().strip()
            name = self.repeat_name.text().strip()
            problem = destination_error(folder, name)
            if problem:
                self.repeat.setChecked(False)
                QtWidgets.QMessageBox.warning(self, *problem)
                return
            locked_frequencies = None
            if self.repeat_lock_frequency.isChecked():
                locked_frequencies = tuple(frequency for frequency, _ in self.filtered_fft_peaks())
                if not locked_frequencies:
                    self.repeat.setChecked(False)
                    QtWidgets.QMessageBox.warning(
                        self, "No peaks to lock",
                        "Acquire an FFT and select peaks with the threshold before starting.")
                    return
            stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d-%H-%M-%S")
            self.repeat_sequence_folder = folder
            self.repeat_sequence_prefix = f"{stamp}_{name}"
            self.repeat_sequence_peaks = self.repeat_peaks.isChecked()
            self.repeat_peak_measurement = "area" if self.fft_peak_area.isChecked() else "height"
            self.repeat_locked_frequencies = locked_frequencies
            self.repeat_count = 0
            if self.repeat_sequence_peaks:
                self.repeat_sequence_started = time.monotonic()
                if self.peak_history is not None:
                    self.peak_history.close()
                    self.peak_history.deleteLater()
                self.peak_history = PeakHistoryWindow(self.main, self.repeat_peak_measurement)
                self.show_peak_history()
            self.start_repeat_if_ready()
        else:
            self.repeat_timer.stop()
            if self.busy:
                self.show_status("Repeat stopped; finishing the current operation...")
            elif not self.closing:
                self.show_status("Repeated measurements stopped.")
        self.main.update_controls()

    def start_repeat_if_ready(self):
        if self.repeat.isChecked() and self.available and not self.busy:
            self.repeat_capture_pending = True
            self.acquire()

    def save(self):
        path, selected = QtWidgets.QFileDialog.getSaveFileName(
            self, "Save raw data", "", "NumPy archive (*.npz);;CSV (*.csv)")
        if not path:
            return
        if not os.path.splitext(path)[1]:
            path += ".csv" if selected.startswith("CSV") else ".npz"
        self.saving_path = path
        self.start("save", save_recording, (path, self.recording), "Saving raw data...")

    def on_finished(self, action, result):
        if action == "acquire":
            recording, fft_plot, fft_error, started = result
            self.recording = recording
            self.sensors_label.setText(sensor_text(recording.sensors))
            self.time_curve.set_data(recording.samples, 1 / recording.sample_rate)
            if fft_plot is None:
                self.fft_decimated.clear()
                self.fft_peak_candidates = None
                self.fft_peaks_locked = False
            else:
                amplitude, frequency_step, self.fft_peak_candidates, self.fft_peaks_locked = fft_plot
                if not self.fft_reference_initialized:
                    self.fft_reference.setValue(float((amplitude.min() + amplitude.max()) / 2))
                    self.fft_reference_initialized = True
                self.fft_decimated.set_data(amplitude, frequency_step)
            self.update_fft_peaks()
            expected = int(recording.sample_rate * recording.requested_duration)
            message = f"Channel {recording.channel}: {len(recording.samples):,} raw samples."
            if len(recording.samples) < expected:
                message += f" Warning: expected {expected:,} at the assumed rate; dump may be incomplete."
            if fft_error:
                message += f" FFT unavailable: {fft_error}."
            failed = [reading.name for reading in recording.sensors if reading.error]
            if failed:
                message += f" No reading from {', '.join(failed)}."
            self.show_status(message)
            if self.repeat_capture_pending:
                self.repeat_capture_pending = False
                self.repeat_started = started
                self.repeat_capture_message = message
                if self.repeat_sequence_peaks:
                    filename = f"{self.repeat_sequence_prefix}.csv"
                    save_action, function = "autosave_peaks", save_peak_recording
                    self.repeat_pending_peaks = self.filtered_fft_peaks(self.repeat_peak_measurement)
                    save_args = (os.path.join(self.repeat_sequence_folder, filename),
                                 recording, self.repeat_pending_peaks, self.repeat_count == 0,
                                 self.repeat_peak_measurement, started - self.repeat_sequence_started)
                else:
                    filename = f"{self.repeat_sequence_prefix}_{self.repeat_count:03d}.npz"
                    save_action, function = "autosave", save_recording
                    save_args = (os.path.join(self.repeat_sequence_folder, filename), recording, True)
                self.saving_path = save_args[0]
                self.repeat_count += 1
                self.start(save_action, function, save_args, "Saving repeated measurement...")
            elif self.live.isChecked():
                QtCore.QTimer.singleShot(0, self.start_live_if_ready)
        elif action == "save":
            self.show_status("Saved " + self.saving_path)
        elif action in ("autosave", "autosave_peaks"):
            if action == "autosave_peaks":
                self.peak_history.add_measurement(
                    self.repeat_started - self.repeat_sequence_started, self.repeat_pending_peaks)
            self.show_status(self.repeat_capture_message + " Saved " + self.saving_path)
            if self.repeat.isChecked():
                remaining = self.repeat_period.value() - (time.monotonic() - self.repeat_started)
                self.repeat_timer.start(max(0, math.ceil(remaining * 1000)))

    def on_failed(self, action, error):
        self.repeat_capture_pending = False
        self.repeat.setChecked(False)
        if action == "acquire":
            self.live.setChecked(False)
            self.sensors_label.setText("Unavailable (acquisition failed)")
