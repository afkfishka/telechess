"""Launcher preflight checks that never start Telegram or a local model."""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock


WINDOWS = Path(__file__).resolve().parents[2]
LAUNCHER = WINDOWS / "build" / "launch_integrated_windows.py"
RELEASE = WINDOWS / "dist" / "brilliant_telegram_windows.plugin"
spec = importlib.util.spec_from_file_location("brilliant_integrated_launcher_test", LAUNCHER)
launcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(launcher)


class LauncherContractTests(unittest.TestCase):
    def test_preflight_refuses_incomplete_native_linker_placeholder(self):
        # A failed link.exe/lld-link.exe may leave an MZ file of only 2 MiB.
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            exe = root / "out" / "Release" / "Telegram.exe"
            exe.parent.mkdir(parents=True)
            exe.write_bytes(b"MZ" + b"\x00" * (2 * 1024 * 1024 - 2))
            with mock.patch.object(launcher, "BUILD_ROOT", root), \
                    mock.patch.object(launcher, "CLIENT_EXE", exe):
                with self.assertRaises(FileNotFoundError):
                    launcher._validate_resources("4B")

    def test_plugin_installs_into_actual_exdesktop_sdk_scan_directory(self):
        # Native host exd_plugins.cpp: DataPath() + "plugins".
        with tempfile.TemporaryDirectory() as temp:
            profile = Path(temp) / "isolated"
            with mock.patch.object(launcher, "TEST_PROFILE", profile):
                result = launcher._install_into_isolated_profile(RELEASE)
                self.assertEqual(result, profile / "tdata" / "plugins" / "plugins" / RELEASE.name)
                self.assertEqual(result.read_bytes(), RELEASE.read_bytes())
                self.assertFalse((profile / "tdata" / "plugins" / RELEASE.name).exists())
                launcher._validate_isolated_profile()

    def test_native_preflight_rejects_stale_binary_and_missing_sdk(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            native = root / "telegram-integration/windows"
            native.mkdir(parents=True)
            patch = native / "exdesktop-7.5.1.2-native.patch"
            header = native / "brilliant_shared_controller.h"
            patch.write_text("patch")
            header.write_text("header")
            exe = root / "Telegram.exe"
            data = bytearray(80)
            data[:2] = b"MZ"
            data[60:64] = (64).to_bytes(4, "little")
            data[64:70] = b"PE\x00\x00\x64\x86"
            exe.write_bytes(data)
            with mock.patch.object(launcher, "PROJECT_ROOT", root):
                os.utime(exe, (1, 1))
                with self.assertRaisesRegex(RuntimeError, "старее"):
                    launcher._validate_native_runtime(exe)
                os.utime(exe, (2_000_000_000, 2_000_000_000))
                with self.assertRaisesRegex(FileNotFoundError, "Python SDK runtime"):
                    launcher._validate_native_runtime(exe)

    def test_isolated_profile_can_restart_only_with_owned_marker(self):
        with tempfile.TemporaryDirectory() as temp:
            profile = Path(temp) / "isolated"
            with mock.patch.object(launcher, "TEST_PROFILE", profile):
                result = launcher._install_into_isolated_profile(RELEASE)
                marker = profile / launcher.PROFILE_MARKER_NAME
                self.assertTrue(marker.is_file())
                (profile / "tdata" / "key_data").write_text("synthetic", encoding="utf-8")
                launcher._validate_isolated_profile()  # Safe second start.
                self.assertEqual(launcher._install_into_isolated_profile(RELEASE), result)
                marker.write_text("unknown profile", encoding="utf-8")
                with self.assertRaisesRegex(RuntimeError, "маркер"):
                    launcher._validate_isolated_profile()

    def test_isolated_client_disables_auto_update_of_patched_binary(self):
        source = LAUNCHER.read_text(encoding="utf-8")
        self.assertIn('"-workdir", str(TEST_PROFILE), "-noupdate"', source)

    def test_explicit_update_preserves_isolated_profile_and_previous_plugin(self):
        with tempfile.TemporaryDirectory() as temp:
            profile = Path(temp) / "isolated"
            with mock.patch.object(launcher, "TEST_PROFILE", profile):
                installed = launcher._install_into_isolated_profile(RELEASE)
                installed.write_bytes(b"old synthetic plugin")
                previous = launcher._sha(installed)
                login_marker = profile / "tdata" / "synthetic_account"
                login_marker.write_bytes(b"preserve")
                with self.assertRaisesRegex(RuntimeError, "--update-plugin-from"):
                    launcher._install_into_isolated_profile(RELEASE)
                with self.assertRaises(RuntimeError):
                    launcher._install_into_isolated_profile(RELEASE, "0" * 64)
                self.assertEqual(launcher._install_into_isolated_profile(RELEASE, previous), installed)
                self.assertEqual(installed.read_bytes(), RELEASE.read_bytes())
                self.assertEqual(login_marker.read_bytes(), b"preserve")
                backup = profile / ".brilliant-plugin-backups" / (RELEASE.name + "." + previous + ".bak")
                self.assertEqual(backup.read_bytes(), b"old synthetic plugin")

    def test_refuse_duplicate_test_client_but_not_ordinary_telegram(self):
        with tempfile.TemporaryDirectory() as temp:
            exe = Path(temp) / "test" / "Telegram.exe"
            ordinary = Path(temp) / "normal" / "Telegram.exe"
            with mock.patch.object(launcher.subprocess, "run") as run:
                run.return_value.stdout = str(ordinary) + "\n"
                launcher._assert_test_client_stopped(exe)
                run.return_value.stdout = str(ordinary) + "\n" + str(exe) + "\n"
                with self.assertRaisesRegex(RuntimeError, "Закрой только тестовый"):
                    launcher._assert_test_client_stopped(exe)

    def test_release_is_valid_for_sdk_1_4_6_5_with_minimal_permissions(self):
        launcher._validate_plugin_artifact(RELEASE)

    def test_launcher_rejects_replaced_permissions_or_missing_runtime(self):
        source = RELEASE.read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "untrusted.plugin"
            path.write_text(source.replace('__permissions__ = ["messages.read"]',
                                           '__permissions__ = ["network"]', 1), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Метаданные"):
                launcher._validate_plugin_artifact(path)
            path.write_text(source.replace(
                "_RUNTIME_SOURCE = {", "_RUNTIME_SOURCE = {'unexpected.py': 'x', ", 1
            ), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "manifest"):
                launcher._validate_plugin_artifact(path)

    def test_isolated_profile_refuses_existing_telegram_state(self):
        with tempfile.TemporaryDirectory() as temp:
            profile = Path(temp) / "isolated"
            with mock.patch.object(launcher, "TEST_PROFILE", profile):
                launcher._validate_isolated_profile()
                (profile / "tdata" / "plugins").mkdir(parents=True)
                launcher._validate_isolated_profile()
                (profile / "tdata" / "key_data").write_text("synthetic", encoding="utf-8")
                with self.assertRaisesRegex(RuntimeError, "уже содержит"):
                    launcher._validate_isolated_profile()

    def test_synthetic_mode_bypasses_exe_model_and_profile_checks(self):
        with mock.patch.object(sys, "argv", [str(LAUNCHER), "--synthetic"]), \
                mock.patch.object(launcher, "_validate_resources", side_effect=AssertionError), \
                mock.patch.object(launcher, "_run_synthetic_regressions", return_value=0) as run:
            self.assertEqual(launcher.main(), 0)
            run.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
