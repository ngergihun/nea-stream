"""Page for plotting and recording the live demodulated signals of a neaSNOM."""

import os
import time
from datetime import datetime

from PyQt5 import QtCore, QtWidgets
import pyqtgraph as pg

from app_ui import (LEFT, RIGHT, Page, choose_folder, destination_error, folder_row, form_panel, number_box,
                    push_button, show_grid)
from live_stream import CHANNEL_GROUPS, CHANNELS, Recorder, channel_unit
from vs_theme import style_axes

DEFAULT_CHANNELS = ("M1A", "O2A")
MAX_WINDOW_S = 3600
REFRESH_MS = 50
PLOT_COLUMN, SAVE_COLUMN = 1, 2
PLOT_TITLES = {"mV": "Amplitude", "rad": "Phase", "µm": "Position"}  # one plot per channel_unit()
LINE_STYLES = (QtCore.Qt.SolidLine, QtCore.Qt.DashLine, QtCore.Qt.DotLine, QtCore.Qt.DashDotLine)
MIN_PLOT_HEIGHT, LEGEND_WIDTH, LEGEND_ROW_HEIGHT = 200, 90, 24  # pixels


def signal_name(channel):
    """Return the name shared by the amplitude and phase of a signal, e.g. O2 for O2A and O2P."""
    return channel if channel.startswith("Averaged") else channel[:-1]


class LegendLine(pg.ItemSample):
    """Legend entry with a thicker line than the curve, which would be too thin to recognize its color."""

    def paint(self, painter, *args):
        if not self.item.isVisible():
            super().paint(painter, *args)  # icon of a hidden curve
            return
        pen = pg.mkPen(self.item.opts["pen"])
        pen.setWidth(3)
        painter.setPen(pen)
        painter.drawLine(0, 11, 20, 11)


class LivePage(Page):
    title = "Live signals"

    def __init__(self, main):
        super().__init__(main)
        self.history = main.instrument.history
        self.live = False
        self.recorder = None
        self.plots = []
        self.curves = {}  # by channel
        self.pen_slots = {}  # see curve_pen()
        self.last_total = 0
        self.last_data = time.monotonic()
        self.rate_total = 0
        self.rate_started = time.monotonic()

        self.live_button = push_button("Start live", self.toggle_live)
        self.record_button = push_button("Record", self.toggle_recording)

        self.set_content(self.plot_panel())
        self.channels_window = self.add_tool_window("Channels", self.channel_tree(), LEFT)
        self.recording_window = self.add_tool_window("Recording", self.recording_panel(), RIGHT)
        self.time_window = number_box(0.5, MAX_WINDOW_S, 30, 1)
        self.time_window.setKeyboardTracking(False)  # apply typed values on Enter, not at every digit
        self.time_window.setToolTip(f"Length of the plotted time range, up to {MAX_WINDOW_S} s. "
                                    "Does not affect the recording.")
        self.time_window.valueChanged.connect(self.draw)
        self.tools = (self.live_button, self.record_button, None, "Time window", self.time_window)
        self.microscope_buttons = (self.live_button,)
        self.file_entries = (("Recording folder...", lambda: choose_folder(self.folder)),)
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(REFRESH_MS)

    # Layout

    def arrange(self, connection):
        self.main.resizeDocks([self.channels_window, connection], [230, 250], QtCore.Qt.Horizontal)
        self.main.resizeDocks([connection, self.recording_window], [100, 500], QtCore.Qt.Vertical)

    def theme_changed(self):
        self.graphics.setBackground(self.colors["editor"])
        self.rebuild_plots()

    def recording_panel(self):
        panel, form = form_panel()
        desktop = os.path.join(os.path.expanduser("~"), "Desktop")
        self.folder = QtWidgets.QLineEdit(desktop if os.path.isdir(desktop) else os.path.expanduser("~"))
        folder = folder_row(self.folder)
        self.name = QtWidgets.QLineEdit("recorded_data")
        self.interval = number_box(0, 3600, 0, 2, zero_text="every point")
        self.interval.setToolTip("Saves the newest point at this interval. Points in between are skipped, not averaged.")
        self.duration = number_box(0, 7 * 86_400, 0, 0, zero_text="never")
        self.recording_fields = (folder, self.name, self.interval, self.duration)
        form.addRow("Folder", folder)
        form.addRow("Name", self.name)
        form.addRow("Save interval", self.interval)
        form.addRow("Stop after", self.duration)
        return panel

    def channel_tree(self):
        self.tree = QtWidgets.QTreeWidget()
        self.tree.setHeaderLabels(["Channel", "Plot", "Save"])
        self.tree.headerItem().setToolTip(SAVE_COLUMN, "Applies to the next recording, not to one already running.")
        self.channel_items = {}
        for group, channels in CHANNEL_GROUPS.items():
            parent = QtWidgets.QTreeWidgetItem(self.tree, [group])
            parent.setFlags(QtCore.Qt.ItemIsEnabled)
            parent.setExpanded(any(channel in DEFAULT_CHANNELS for channel in channels))
            for channel in channels:
                item = QtWidgets.QTreeWidgetItem(parent, [channel])
                state = QtCore.Qt.Checked if channel in DEFAULT_CHANNELS else QtCore.Qt.Unchecked
                item.setCheckState(PLOT_COLUMN, state)
                item.setCheckState(SAVE_COLUMN, state)
                self.channel_items[channel] = item
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, QtWidgets.QHeaderView.Stretch)
        for column in (PLOT_COLUMN, SAVE_COLUMN):
            self.tree.header().setSectionResizeMode(column, QtWidgets.QHeaderView.ResizeToContents)
        self.tree.itemChanged.connect(self.on_channel_changed)
        return self.tree

    def plot_panel(self):
        self.graphics = pg.GraphicsLayoutWidget()
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.graphics)
        return scroll

    # Channels and plots

    def selected_channels(self, column):
        return [channel for channel, item in self.channel_items.items()
                if item.checkState(column) == QtCore.Qt.Checked]

    def on_channel_changed(self, _item, column):
        if column == PLOT_COLUMN:
            self.rebuild_plots()
        else:
            self.main.update_controls()

    def curve_pen(self, channel):
        """Return the pen of a channel, which it keeps while it is plotted. Amplitude and phase share theirs."""
        signal = signal_name(channel)
        if signal not in self.pen_slots:
            self.pen_slots[signal] = next(slot for slot in range(len(CHANNELS))
                                          if slot not in self.pen_slots.values())
        colors = self.colors["series"]
        repeat, index = divmod(self.pen_slots[signal], len(colors))
        return pg.mkPen(colors[index], width=1, style=LINE_STYLES[repeat % len(LINE_STYLES)])

    def rebuild_plots(self):
        """One plot per kind of signal, because amplitudes, phases and positions have different units."""
        self.graphics.clear()
        self.plots = []
        self.curves = {}
        channels = self.selected_channels(PLOT_COLUMN)
        signals = {signal_name(channel) for channel in channels}
        self.pen_slots = {signal: slot for signal, slot in self.pen_slots.items() if signal in signals}
        for unit, title in PLOT_TITLES.items():
            shown = [channel for channel in channels if channel_unit(channel) == unit]
            if shown:
                self.add_plot(f"{title} ({unit})", shown)
        if self.plots:
            self.plots[-1].setLabel("bottom", "Time since live start (s)")
        self.graphics.setMinimumHeight(sum(int(plot.minimumHeight()) + 10 for plot in self.plots))
        self.draw()

    def add_plot(self, label, channels):
        """Add a plot with one curve per channel below the others, and its legend on the right."""
        row = len(self.plots)
        plot = self.graphics.addPlot(row=row, col=0)
        plot.setMinimumHeight(max(MIN_PLOT_HEIGHT, LEGEND_ROW_HEIGHT * len(channels) + 20))  # room for the legend
        show_grid(plot)
        plot.setMouseEnabled(x=False)  # the time window sets the x range
        plot.getAxis("left").setWidth(80)
        for side in ("left", "bottom"):
            plot.getAxis(side).enableAutoSIPrefix(False)
        style_axes(plot, self.colors)
        plot.setLabel("left", label)
        legend_area = self.graphics.addViewBox(row=row, col=1, enableMouse=False, enableMenu=False)
        legend_area.setFixedWidth(LEGEND_WIDTH)
        legend = pg.LegendItem(labelTextColor=self.colors["text"], sampleType=LegendLine)
        legend.setParentItem(legend_area)
        legend.anchor((0, 0), (0, 0))
        for channel in channels:
            curve = plot.plot(pen=self.curve_pen(channel), connect="finite")
            curve.setDownsampling(auto=True, method="peak")
            legend.addItem(curve, channel.replace("Averaged", ""))
            self.curves[channel] = curve
        self.plots.append(plot)

    def draw(self, *_):
        if not self.curves:
            return
        window = self.time_window.value()
        times, values = self.history.window(window, self.curves)
        start = max(0.0, times[-1] - window) if len(times) else 0.0
        for plot in self.plots:
            plot.setXRange(start, start + window, padding=0)
        for index, curve in enumerate(self.curves.values()):
            curve.setData(times, values[:, index])

    def refresh(self):
        now = time.monotonic()
        total = self.history.total
        if total != self.last_total:
            self.last_total = total
            self.last_data = now
            self.draw()
        self.update_recording()
        if now - self.rate_started >= 1:
            rate = (total - self.rate_total) / (now - self.rate_started)
            self.rate_total = total
            self.rate_started = now
            if self.live and not self.busy:
                self.show_stream_status(now, rate)

    def show_stream_status(self, now, rate):
        if now - self.last_data > 2:
            message = f"{self.main.source_name}: no new data for {now - self.last_data:.0f} s"
        else:
            message = f"{self.main.source_name}: {rate:.0f} points/s"
        if self.recorder is not None:
            message += (f" | Recording {', '.join(self.recorder.channels)}: {self.recorder.points:,} points, "
                        f"{self.recorder.elapsed:.0f} s -> {os.path.basename(self.recorder.path)}")
        elif self.note:
            message += " | " + self.note
        self.show_status(message)

    # Recording

    def toggle_recording(self):
        if self.recorder is not None:
            self.stop_recording()
            return
        folder = self.folder.text().strip()
        name = self.name.text().strip()
        problem = destination_error(folder, name)
        if problem:
            QtWidgets.QMessageBox.warning(self, *problem)
            return
        path = os.path.join(folder, f"{datetime.now():%Y-%m-%d_%H-%M-%S}_{name}.txt")
        try:
            self.recorder = Recorder(path, self.selected_channels(SAVE_COLUMN), self.history,
                                     self.interval.value(), self.duration.value(), self.main.source_name)
        except OSError as exc:
            QtWidgets.QMessageBox.critical(self, "Cannot start recording", str(exc))
        self.main.update_controls()

    def update_recording(self):
        if self.recorder is None:
            return
        try:
            finished = self.recorder.update()
        except OSError as exc:
            self.stop_recording(error=str(exc))
        else:
            if finished:
                self.stop_recording()

    def stop_recording(self, error=None):
        recorder, self.recorder = self.recorder, None
        try:
            if error is None:
                recorder.update()
            recorder.close()
        except OSError as exc:
            error = error or str(exc)
        self.note = f"Saved {recorder.points:,} points to {recorder.path}"
        if error:
            self.note = f"Recording stopped after {recorder.points:,} points: {error}"
        self.show_status(self.note)
        self.main.update_controls()
        if error:
            QtWidgets.QMessageBox.critical(self, "Recording stopped", self.note)

    # Connection

    @property
    def active(self):
        return super().active or self.live

    @property
    def recording_active(self):
        return self.recorder is not None

    def update_controls(self):
        recording = self.recorder is not None
        for field in (*self.recording_fields, *self.file_actions):
            field.setEnabled(not recording)
        self.live_button.setEnabled(self.available and not self.busy)
        self.show_toggle(self.live_button, self.live, "Start live", "Stop live", "play", "go")
        self.show_toggle(self.record_button, recording, "Record", "Stop recording", "record", "stop")
        self.record_button.setEnabled(recording or (self.live and not self.busy
                                                    and bool(self.selected_channels(SAVE_COLUMN))))

    def toggle_live(self):
        if self.live:
            self.stop()
            self.start("stop_live", self.main.instrument.stop_live, (), "Stopping the live trace...")
        else:
            self.start("start_live", self.main.instrument.start_live, (), "Starting the live trace...")

    def stop(self):
        if self.recorder is not None:
            self.stop_recording()

    def connection_changed(self):
        self.live = False

    def on_finished(self, action, _result):
        self.live = action == "start_live"
        if self.live:
            self.last_data = self.rate_started = time.monotonic()
            self.rate_total = self.history.total
            self.show_status(f"{self.main.source_name}: live trace started")
        else:
            self.show_status(f"Connected to {self.main.source_name}. Live trace stopped. {self.note}")

    def on_failed(self, _action, _error):
        self.live = False
