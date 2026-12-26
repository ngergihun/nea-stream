import csv
import os
from tempfile import TemporaryDirectory
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5 import QtCore, QtWidgets

from app_ui import AppWindow
from instrument import SimulatedInstrument
from live_page import LivePage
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


if __name__ == "__main__":
    unittest.main()
