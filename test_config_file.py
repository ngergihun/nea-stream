import os
from tempfile import TemporaryDirectory
import time
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5 import QtCore, QtWidgets

import app_ui
from config_file import load_settings, save_settings
from instrument import SimulatedInstrument

VALUES = {"sdk_python": r"C:\100%\Python", "host": "test-host", "fingerprint": "test-id", "dll_directory": ""}


class ConfigTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = os.path.join(folder.name, "config.ini")

    def write(self, text):
        with open(self.path, "w", encoding="utf-8") as file:
            file.write(text)


class FileTest(ConfigTest):
    def test_round_trip(self):
        self.assertEqual(load_settings(self.path), {})
        save_settings(VALUES, self.path)
        self.assertEqual(load_settings(self.path), VALUES)

    def test_unreadable_file_is_reported(self):
        self.write("host = no section")
        with self.assertRaisesRegex(RuntimeError, "Cannot read"):
            load_settings(self.path)

    def test_template_has_no_values(self):
        template = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.example.ini")
        self.assertEqual(load_settings(template), {"host": "", "fingerprint": ""})


class WindowTest(ConfigTest):
    """The window with real connection settings, but a simulated instrument and a temporary config.ini."""

    @classmethod
    def setUpClass(cls):
        folder = TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        QtCore.QSettings.setDefaultFormat(QtCore.QSettings.IniFormat)
        QtCore.QSettings.setPath(QtCore.QSettings.IniFormat, QtCore.QSettings.UserScope, folder.name)
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(["test"])
        cls.app.setOrganizationName("test")

    def setUp(self):
        super().setUp()
        for name, function in (("load_settings", lambda: load_settings(self.path)),
                               ("save_settings", lambda settings: save_settings(settings, self.path))):
            patch = mock.patch.object(app_ui, name, function)
            patch.start()
            self.addCleanup(patch.stop)
        patch = mock.patch.object(QtWidgets.QMessageBox, "critical")
        self.popup = patch.start()
        self.addCleanup(patch.stop)

    def open_window(self):
        self.instrument = SimulatedInstrument()
        self.instrument.connect = mock.Mock(return_value="test controller")
        window = app_ui.AppWindow("test", self.instrument, (app_ui.Page,))
        window.show()
        self.addCleanup(self.close, window)
        return window

    def close(self, window):
        window.close()
        self.wait(lambda: not window.isVisible())

    def wait(self, condition):
        end = time.monotonic() + 10
        while not condition():
            self.assertLess(time.monotonic(), end, "timeout")
            self.app.processEvents()
            time.sleep(0.005)

    def connect(self, window):
        window.connect_button.click()
        self.wait(lambda: not window.busy)

    def test_missing_values_show_popup_and_do_not_connect(self):
        window = self.open_window()
        self.connect(window)
        message = self.popup.call_args.args[2]
        self.assertIn("Database host, Controller fingerprint", message)
        window.connection_fields[1].setText("test-host")
        self.connect(window)
        self.assertIn("Not set: Controller fingerprint.", self.popup.call_args.args[2])
        self.instrument.connect.assert_not_called()
        self.assertFalse(os.path.exists(self.path))

    def test_values_are_saved_once_connected_and_used_next_time(self):
        window = self.open_window()
        for field, value in zip(window.connection_fields, VALUES.values()):
            field.setText(value)
        self.connect(window)
        self.assertEqual(load_settings(self.path), VALUES)
        self.connect(self.open_window())
        self.instrument.connect.assert_called_once_with(*VALUES.values())
        self.popup.assert_not_called()

    def test_failed_connection_keeps_saved_values(self):
        save_settings(VALUES, self.path)
        window = self.open_window()
        self.instrument.connect.side_effect = ConnectionError("no answer")
        window.connection_fields[1].setText("typo")
        with mock.patch("traceback.print_exc"):
            self.connect(window)
        self.popup.assert_called_once()
        self.assertEqual(load_settings(self.path), VALUES)

    def test_unreadable_file_does_not_prevent_start(self):
        self.write("host = no section")
        window = self.open_window()
        self.assertIn("Cannot read", window.status.text())


if __name__ == "__main__":
    unittest.main()
