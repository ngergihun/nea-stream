import csv
import os
from tempfile import TemporaryDirectory
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
from PyQt5 import QtCore, QtWidgets

from app_ui import AppWindow
from instrument import SimulatedInstrument
from live_page import PLOT_COLUMN, LivePage, signal_name
from live_stream import CHANNELS
from raw_page import RawPage

RAW, LIVE = 0, 1


class ExclusiveUseTest(unittest.TestCase):
    """The raw and the live page must never be able to use the microscope at the same time."""

    @classmethod
    def setUpClass(cls):
        cls.folder = TemporaryDirectory()
        cls.addClassCleanup(cls.folder.cleanup)
        # Keep the test away from the user's settings.
        QtCore.QSettings.setDefaultFormat(QtCore.QSettings.IniFormat)
        QtCore.QSettings.setPath(QtCore.QSettings.IniFormat, QtCore.QSettings.UserScope, cls.folder.name)
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(["test"])
        cls.app.setOrganizationName("test")

    def setUp(self):
        self.window = AppWindow("test", SimulatedInstrument(), (RawPage, LivePage), "simulated")
        self.raw, self.live = self.window.pages
        self.window.show()
        self.addCleanup(self.close)
        self.window.connect_button.click()
        self.wait(lambda: not self.window.busy)

    def close(self):
        self.window.close()
        self.wait(lambda: not self.window.isVisible())

    def wait(self, condition):
        end = time.monotonic() + 10
        while not condition():
            self.assertLess(time.monotonic(), end, "timeout")
            self.app.processEvents()
            time.sleep(0.005)

    def assert_enabled(self, enabled, *buttons):
        self.assertEqual([button.isEnabled() for button in buttons], [enabled] * len(buttons))

    def test_live_signals_block_raw_data(self):
        raw_buttons = (self.raw.acquire_button, self.raw.live, self.raw.repeat)
        self.assert_enabled(True, *raw_buttons)
        self.window.tabs.setCurrentIndex(LIVE)
        self.live.live_button.click()
        self.wait(lambda: not self.window.busy)
        self.window.tabs.setCurrentIndex(RAW)
        self.assert_enabled(False, *raw_buttons)
        self.window.tabs.setCurrentIndex(LIVE)
        self.live.live_button.click()
        self.wait(lambda: not self.window.busy)
        self.window.tabs.setCurrentIndex(RAW)
        self.assert_enabled(True, *raw_buttons)

    def test_repeated_raw_data_blocks_live_signals(self):
        self.raw.duration.setValue(0.01)
        self.raw.repeat_folder.setText(self.folder.name)
        self.raw.repeat.click()
        self.wait(self.raw.repeat_timer.isActive)  # idle between two recordings
        self.window.tabs.setCurrentIndex(LIVE)
        self.assert_enabled(False, self.live.live_button, self.live.record_button, self.window.connect_button)
        self.window.tabs.setCurrentIndex(RAW)
        self.raw.repeat.click()
        self.window.tabs.setCurrentIndex(LIVE)
        self.assert_enabled(True, self.live.live_button, self.window.connect_button)

    def test_repeated_peaks_are_saved_with_their_time(self):
        self.raw.duration.setValue(0.01)
        self.raw.repeat_folder.setText(self.folder.name)
        self.raw.repeat_name.setText("peaks")
        self.raw.repeat_period.setValue(0.1)
        self.raw.repeat_peaks.setChecked(True)
        self.raw.repeat.click()
        self.wait(lambda: len(self.raw.peak_history.times) >= 3)
        self.raw.repeat.click()
        self.wait(lambda: not self.window.busy)
        with open(self.raw.saving_path, newline="", encoding="utf-8") as file:
            elapsed = [float(row["elapsed_s"]) for row in csv.DictReader(file)]
        self.assertEqual(elapsed, [round(value, 3) for value in self.raw.peak_history.times])
        self.assertEqual(elapsed, sorted(set(elapsed)))

    def test_live_signals_share_one_plot_per_kind(self):
        def select(*channels):
            for channel, item in self.live.channel_items.items():
                item.setCheckState(PLOT_COLUMN, QtCore.Qt.Checked if channel in channels else QtCore.Qt.Unchecked)
            return [(plot.getAxis("left").labelText, len(plot.listDataItems())) for plot in self.live.plots]

        def pens():
            return {channel: (curve.opts["pen"].color().name(), curve.opts["pen"].style())
                    for channel, curve in self.live.curves.items()}

        self.assertEqual(select("M1A", "O2A", "EA"), [("Amplitude (mV)", 3)])
        self.assertEqual(select("O2A", "O2P", "M1P", "AveragedZ"),
                         [("Amplitude (mV)", 1), ("Phase (rad)", 2), ("Position (µm)", 1)])
        before = pens()
        self.assertEqual(before["O2A"], before["O2P"])
        select("O2P", "O3P")
        self.assertEqual(pens()["O2P"], before["O2P"])  # other channels do not change the color
        self.assertEqual(select(), [])

        select(*CHANNELS)
        self.assertEqual(len(set(pens().values())), len({signal_name(channel) for channel in CHANNELS}))
        self.window.tabs.setCurrentIndex(LIVE)
        self.live.live_button.click()
        self.wait(lambda: self.window.instrument.history.total > 5)
        self.live.draw()
        times, values = self.window.instrument.history.window(30, CHANNELS)
        for channel, curve in self.live.curves.items():
            shown = curve.getOriginalDataset()[1]
            np.testing.assert_array_equal(shown, values[:len(shown), CHANNELS.index(channel)])


if __name__ == "__main__":
    unittest.main()
