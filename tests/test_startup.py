from contextlib import ExitStack, nullcontext
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from one_tap import app, startup, windows_tools


@unittest.skipUnless(os.name == "nt", "Windows sign-in integration")
class StartupTests(unittest.TestCase):
    def setUp(self):
        # Only the two registry paths owned/read by the feature exist in this
        # in-memory registry. Never register a test process for real sign-in.
        self.keys = {}
        registry = startup.winreg
        def open_key(hive, path, reserved, access):
            self.assertEqual(hive, registry.HKEY_CURRENT_USER)
            if path not in self.keys:
                raise FileNotFoundError(path)
            return nullcontext(path)
        def create_key(hive, path, reserved, access):
            self.keys.setdefault(path, {})
            return open_key(hive, path, reserved, access)
        def read(path, name):
            if name not in self.keys[path]:
                raise FileNotFoundError(name)
            return self.keys[path][name]
        def write(path, name, reserved, kind, data):
            self.keys[path][name] = (data, kind)
        def delete(path, name):
            read(path, name)
            del self.keys[path][name]
        handlers = (("OpenKey", open_key), ("CreateKeyEx", create_key), ("QueryValueEx", read),
                    ("SetValueEx", write), ("DeleteValue", delete))
        for name, handler in handlers:
            replacement = patch.object(registry, name, side_effect=handler)
            replacement.start()
            self.addCleanup(replacement.stop)

    def test_first_launch_enrolls_once_and_external_removal_stays_off(self):
        self.assertFalse(startup.startup_enabled())
        startup.initialize_startup()
        self.assertTrue(startup.startup_enabled())
        args, _ = windows_tools.app_command(["--widget"])
        command, kind = self.keys[startup._RUN_KEY].pop("One Tap")
        self.assertEqual((command, kind), (subprocess.list2cmdline(args), startup.winreg.REG_SZ))
        startup.initialize_startup()
        self.assertFalse(startup.startup_enabled())
        self.assertNotIn("One Tap", self.keys[startup._RUN_KEY])

    def test_explicit_opt_out_survives_first_launch_and_preserves_other_entries(self):
        other = ("other.exe", startup.winreg.REG_SZ)
        self.keys[startup._RUN_KEY] = {"Other app": other}
        startup.set_startup_enabled(False)
        startup.initialize_startup()
        self.assertEqual(self.keys[startup._RUN_KEY], {"Other app": other})
        startup.set_startup_enabled(True)
        startup.set_startup_enabled(False)
        self.assertEqual(self.keys[startup._RUN_KEY], {"Other app": other})

    def test_migrated_registration_kept_and_explicit_enable_updates_to_current_exe(self):
        previous = '"C:\\Previous Path\\One Tap.exe" --widget'
        self.keys[startup._RUN_KEY] = {"One Tap": (previous, startup.winreg.REG_SZ)}
        startup.initialize_startup()
        self.assertIn("Previous Path", self.keys[startup._RUN_KEY]["One Tap"][0])
        exe = r"C:\新 目录\One Tap.exe"
        with patch.object(sys, "frozen", True, create=True), patch.object(sys, "executable", exe):
            startup.set_startup_enabled(True)
        self.assertEqual(self.keys[startup._RUN_KEY]["One Tap"][0], f'"{exe}" --widget')

    def test_registry_errors_propagate_and_registration_failure_is_not_repeated(self):
        with patch.object(startup.winreg, "OpenKey", side_effect=PermissionError("policy")):
            with self.assertRaises(PermissionError):
                startup.startup_enabled()
        too_long = (["X" * 270, "--widget"], Path("."))
        with patch.object(startup, "app_command", return_value=too_long):
            with self.assertRaisesRegex(OSError, "260"):
                startup.initialize_startup()
        startup.initialize_startup()
        self.assertFalse(startup.startup_enabled())

    def test_widget_mutex_excludes_another_process_and_releases_on_exit(self):
        code = """
import sys
from tests import SOURCE
from one_tap.startup import widget_instance
with widget_instance(sys.argv[1]) as first:
    print(first)
"""
        with tempfile.TemporaryDirectory() as profile:
            with startup.widget_instance(profile) as first:
                self.assertTrue(first)
                result = subprocess.check_output(
                    [sys.executable, "-c", code, profile], text=True,
                    cwd=Path(__file__).resolve().parents[1], timeout=10,
                )
                self.assertEqual(result.strip(), "False")
            with startup.widget_instance(profile) as first:
                self.assertTrue(first)


class EntryModeTests(unittest.TestCase):
    def test_widget_manager_and_scene_modes_and_safe_fallback(self):
        modes = (([], True, True), (["--widget"], True, False),
                 (["--manage"], False, False), (["--scene", "id 7"], False, False))
        for flags, widget, enroll in modes:
            with self.subTest(flags=flags), ExitStack() as patches:
                mocked = patches.enter_context
                mocked(patch.object(sys, "argv", ["one-tap", *flags]))
                mocked(patch.object(app, "Storage"))
                mocked(patch.object(app, "load_language"))
                mocked(patch.object(app, "enable_dpi_awareness"))
                mocked(patch.object(app, "get_window_dpi", return_value=96))
                mocked(patch.object(app, "open_storage", return_value=Mock()))
                tk_root = mocked(patch.object(app.tk, "Tk"))
                ctor = mocked(patch.object(app, "App"))
                gate = mocked(patch.object(
                    startup, "widget_instance", return_value=nullcontext(True)
                ))
                initialize = mocked(patch.object(
                    startup, "initialize_startup", side_effect=PermissionError("policy")
                ))
                warning = mocked(patch.object(app.messagebox, "showwarning"))
                app.main()
                self.assertEqual(gate.called, widget)
                self.assertEqual(ctor.call_args.kwargs["start_widget"], widget)
                self.assertEqual(ctor.call_args.args[2], "id 7" if "--scene" in flags else None)
                self.assertEqual(initialize.called, enroll)
                self.assertEqual(warning.called, enroll)
                tk_root.return_value.mainloop.assert_called_once_with()

    def test_duplicate_widget_exits_without_mapping_window_or_enrolling(self):
        with (
            patch.object(sys, "argv", ["one-tap"]), patch.object(app, "load_language"),
            patch.object(startup, "widget_instance", return_value=nullcontext(False)),
            patch.object(startup, "initialize_startup") as enroll,
            patch.object(app.tk, "Tk") as root,
        ):
            app.main()
            enroll.assert_not_called()
            root.assert_not_called()
