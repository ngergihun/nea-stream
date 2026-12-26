import os
from tempfile import TemporaryDirectory
import types
import unittest
from unittest import mock

from acquisition import Microscope
from instrument import SimulatedInstrument


class ConnectTest(unittest.TestCase):
    """Which SDK module is used, checked with stand-ins for nea_tools and neaspec."""

    def setUp(self):
        self.folder = TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        for name in ("neaspec.py", "Nea.Client.PythonSDK.dll"):
            open(os.path.join(self.folder.name, name), "w").close()
        self.context = mock.MagicMock()
        self.context.Database.ActiveController.Name = "nea"
        self.modules = {name: types.SimpleNamespace(connect=mock.AsyncMock(return_value=self.context))
                        for name in ("nea_tools", "neaspec")}
        shared = types.SimpleNamespace(Signal=None)
        client = types.SimpleNamespace(SharedDefinitions=shared)
        patch = mock.patch.dict("sys.modules", {
            **self.modules, "Nea": types.SimpleNamespace(Client=client), "Nea.Client": client,
            "Nea.Client.SharedDefinitions": shared})
        patch.start()
        self.addCleanup(patch.stop)

    def connect(self, sdk_python, fingerprint, dll_directory):
        self.assertEqual(Microscope().connect(sdk_python, "host", fingerprint, dll_directory), "nea")
        return {name: module.connect.await_args.args for name, module in self.modules.items()
                if module.connect.await_count}

    def test_finds_neascan_with_nea_tools(self):
        self.assertEqual(self.connect("unused default folder", "id", ""), {"nea_tools": ("host", "id", "")})

    def test_both_folders_use_neaspec(self):
        folder = self.folder.name
        self.assertEqual(self.connect(folder, "id", folder), {"neaspec": ("host", "id", folder)})

    def test_dll_folder_alone_uses_nea_tools(self):
        folder = self.folder.name
        self.assertEqual(self.connect("", "", folder), {"nea_tools": ("host", None, folder)})

    def test_rejects_incomplete_settings(self):
        folder = self.folder.name
        for arguments in (("", "", "id", ""), ("", "host", "id", "missing"),
                          ("missing", "host", "id", folder), (folder, "host", "", folder)):
            with self.subTest(arguments), self.assertRaises(ValueError):
                Microscope().connect(*arguments)


class ExclusiveUseTest(unittest.TestCase):
    def test_no_raw_data_while_live(self):
        instrument = SimulatedInstrument()
        instrument.start_live()
        with self.assertRaises(RuntimeError):
            instrument.acquire("M", 1e6, 0.01)
        instrument.stop_live()
        self.assertEqual(len(instrument.acquire("M", 1e6, 0.01).samples), 10_000)


if __name__ == "__main__":
    unittest.main()
