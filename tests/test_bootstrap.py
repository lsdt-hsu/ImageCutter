from __future__ import annotations

import importlib.metadata
import json
import os
import tempfile
import unittest
from unittest.mock import patch

from src.bootstrap import (
    DEFAULT_REQUIREMENTS,
    DependencySpec,
    build_pip_command,
    check_dependencies,
    compare_version,
    ensure_dependencies,
    format_manual_command,
    parse_requirements_file,
    parse_requirements_text,
    read_suppress_optional_prompt,
    resolve_pip_python,
    run_pip_install,
    satisfies_specifier,
    write_suppress_optional_prompt,
)
from src.constants import DEFAULT_SUPPRESS_OPTIONAL_DEP_PROMPT
from src.settings_manager import SettingsManager


def _make_version_getter(versions: dict[str, str]):
    def _getter(dist_name: str) -> str:
        if dist_name in versions:
            return versions[dist_name]
        raise importlib.metadata.PackageNotFoundError(dist_name)

    return _getter


class TestRequirementsParsing(unittest.TestCase):
    def test_project_requirements_excludes_pillow_and_marks_optional(self):
        specs = parse_requirements_file()
        names = [s.name for s in specs]
        self.assertNotIn("Pillow", names)
        self.assertNotIn("pillow", [n.lower() for n in names])

        by_name = {s.name: s for s in specs}
        self.assertIn("PyQt6", by_name)
        self.assertFalse(by_name["PyQt6"].optional)
        self.assertEqual(by_name["PyQt6"].specifier, ">=6.4.0")

        self.assertIn("numpy", by_name)
        self.assertTrue(by_name["numpy"].optional)
        self.assertIn("opencv-python", by_name)
        self.assertTrue(by_name["opencv-python"].optional)

    def test_parse_requirements_text_supports_markers_comments_and_multi_spec(self):
        raw = """
        # 一般註解
        PyQt6>=6.4.0  # 行內註解
        -r other.txt
        --index-url https://example.com/simple

        # [optional] 加速相依說明
        numpy>=1.24.0, <2.0
        opencv-python >= 4.8.0

        # [required]
        some-pkg==1.2.3
        """
        specs = parse_requirements_text(raw)
        self.assertEqual([s.name for s in specs], ["PyQt6", "numpy", "opencv-python", "some-pkg"])
        self.assertFalse(specs[0].optional)
        self.assertTrue(specs[1].optional)
        self.assertEqual(specs[1].specifier, ">=1.24.0,<2.0")
        self.assertEqual(specs[1].description, "加速相依說明")
        self.assertTrue(specs[2].optional)
        self.assertEqual(specs[2].specifier, ">=4.8.0")
        self.assertFalse(specs[3].optional)
        self.assertEqual(specs[3].description, "")

    def test_parse_requirements_file_missing_returns_default_fallback(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            missing_path = os.path.join(tmpdir, "nonexistent_requirements.txt")
            specs = parse_requirements_file(missing_path)
            self.assertEqual(specs, list(DEFAULT_REQUIREMENTS))


class TestVersionComparison(unittest.TestCase):
    def test_compare_version_basic_multi_segment_and_prerelease(self):
        self.assertEqual(compare_version("6.4.0", "6.4.0"), 0)
        self.assertEqual(compare_version("6.11.0", "6.4.0"), 1)
        self.assertEqual(compare_version("4.10.0.84", "4.8.0"), 1)
        self.assertEqual(compare_version("6.4.0rc1", "6.4.0"), -1)
        self.assertEqual(compare_version("6.4.0a1", "6.4.0b1"), -1)
        self.assertEqual(compare_version("6.4.0.post1", "6.4.0"), 1)
        self.assertEqual(compare_version("1.24", "1.24.0"), 0)

    def test_satisfies_specifier_operators(self):
        self.assertTrue(satisfies_specifier("6.11.0", ""))
        self.assertTrue(satisfies_specifier("6.11.0", ">=6.4.0"))
        self.assertFalse(satisfies_specifier("6.3.9", ">=6.4.0"))
        self.assertFalse(satisfies_specifier("6.4.0rc1", ">=6.4.0"))
        self.assertTrue(satisfies_specifier("1.26.4", ">=1.24.0,<2.0"))
        self.assertFalse(satisfies_specifier("2.0.0", ">=1.24.0,<2.0"))
        self.assertTrue(satisfies_specifier("1.5.0", "==1.5.0"))
        self.assertFalse(satisfies_specifier("1.5.0", "!=1.5.0"))
        self.assertTrue(satisfies_specifier("1.5.1", ">1.5.0,<=1.5.1"))
        self.assertTrue(satisfies_specifier("1.4.5", "~=1.4.2"))
        self.assertFalse(satisfies_specifier("1.5.0", "~=1.4.2"))


class TestCheckAndEnsureDependencies(unittest.TestCase):
    def _write_temp_reqs(self, tmpdir: str) -> str:
        req_path = os.path.join(tmpdir, "requirements.txt")
        with open(req_path, "w", encoding="utf-8") as f:
            f.write(
                "PyQt6>=6.4.0\n"
                "# [optional] 加速用\n"
                "numpy>=1.24.0\n"
                "opencv-python>=4.8.0\n"
            )
        return req_path

    def test_check_dependencies_all_satisfied_and_alternative_opencv(self):
        specs = list(DEFAULT_REQUIREMENTS)
        getter = _make_version_getter(
            {
                "PyQt6": "6.11.0",
                "numpy": "1.26.4",
                "opencv-python-headless": "4.10.0.84",
            }
        )
        statuses = check_dependencies(specs, version_getter=getter)
        self.assertTrue(all(st.is_satisfied for st in statuses))
        self.assertEqual(statuses[2].resolved_dist, "opencv-python-headless")

    def test_check_dependencies_missing_and_outdated(self):
        specs = list(DEFAULT_REQUIREMENTS)
        getter = _make_version_getter({"PyQt6": "6.2.0", "numpy": "1.26.4"})
        statuses = check_dependencies(specs, version_getter=getter)
        self.assertEqual(statuses[0].status, "outdated")
        self.assertEqual(statuses[0].installed_version, "6.2.0")
        self.assertEqual(statuses[1].status, "ok")
        self.assertEqual(statuses[2].status, "missing")

    def test_ensure_dependencies_all_ok_skips_ui(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            req_path = self._write_temp_reqs(tmpdir)
            settings_path = os.path.join(tmpdir, "settings.json")
            called = []
            result = ensure_dependencies(
                requirements_path=req_path,
                settings_path=settings_path,
                version_getter=_make_version_getter(
                    {"PyQt6": "6.11.0", "numpy": "1.26.4", "opencv-python": "4.10.0.84"}
                ),
                ui_runner=lambda **kw: called.append(kw) or False,
            )
            self.assertTrue(result)
            self.assertEqual(called, [])

    def test_ensure_dependencies_optional_only_suppressed_launches_silently(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            req_path = self._write_temp_reqs(tmpdir)
            settings_path = os.path.join(tmpdir, "settings.json")
            write_suppress_optional_prompt(True, settings_path)
            called = []
            result = ensure_dependencies(
                requirements_path=req_path,
                settings_path=settings_path,
                version_getter=_make_version_getter({"PyQt6": "6.11.0"}),
                ui_runner=lambda **kw: called.append(kw) or False,
            )
            self.assertTrue(result)
            self.assertEqual(called, [])

    def test_ensure_dependencies_optional_missing_triggers_ui_and_can_skip_persist(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            req_path = self._write_temp_reqs(tmpdir)
            settings_path = os.path.join(tmpdir, "settings.json")

            def _fake_ui(**kwargs):
                write_suppress_optional_prompt(True, kwargs["settings_path"])
                return True

            result = ensure_dependencies(
                requirements_path=req_path,
                settings_path=settings_path,
                version_getter=_make_version_getter({"PyQt6": "6.11.0"}),
                ui_runner=_fake_ui,
            )
            self.assertTrue(result)
            self.assertTrue(read_suppress_optional_prompt(settings_path))

    def test_ensure_dependencies_required_missing_ignores_suppress_and_respects_cancel(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            req_path = self._write_temp_reqs(tmpdir)
            settings_path = os.path.join(tmpdir, "settings.json")
            write_suppress_optional_prompt(True, settings_path)
            called = []

            def _cancel_ui(**kwargs):
                called.append(kwargs["statuses"])
                return False

            result = ensure_dependencies(
                requirements_path=req_path,
                settings_path=settings_path,
                version_getter=_make_version_getter({}),
                ui_runner=_cancel_ui,
            )
            self.assertFalse(result)
            self.assertEqual(len(called), 1)


class TestPipHelpersAndSettingsPersistence(unittest.TestCase):
    def test_resolve_pip_python_converts_pythonw_when_python_exists(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            python_exe = os.path.join(tmpdir, "python.exe")
            pythonw_exe = os.path.join(tmpdir, "pythonw.exe")
            with open(python_exe, "w", encoding="utf-8") as f:
                f.write("")
            with open(pythonw_exe, "w", encoding="utf-8") as f:
                f.write("")

            self.assertEqual(resolve_pip_python(pythonw_exe), python_exe)
            self.assertEqual(resolve_pip_python(python_exe), python_exe)

    def test_build_pip_command_and_format_manual_command(self):
        specs = [
            DependencySpec(name="PyQt6", specifier=">=6.4.0", raw_spec="PyQt6>=6.4.0"),
            DependencySpec(name="numpy", specifier=">=1.24.0", raw_spec="numpy>=1.24.0", optional=True),
        ]
        cmd = build_pip_command(specs, python_exe="C:/Python/python.exe", user_install=True)
        self.assertEqual(
            cmd,
            ["C:/Python/python.exe", "-m", "pip", "install", "--user", "PyQt6>=6.4.0", "numpy>=1.24.0"],
        )

        manual = format_manual_command(specs, python_exe="C:/Program Files/Python/python.exe")
        self.assertEqual(
            manual,
            '"C:/Program Files/Python/python.exe" -m pip install "PyQt6>=6.4.0" "numpy>=1.24.0"',
        )

    def test_run_pip_install_retries_with_user_on_permission_error(self):
        specs = [DependencySpec(name="numpy", specifier=">=1.24.0", raw_spec="numpy>=1.24.0", optional=True)]
        calls: list[list[str]] = []

        def _fake_exec(cmd, on_log=None, proc_holder=None):
            calls.append(cmd)
            if len(calls) == 1:
                return 1, ["ERROR: Could not install packages due to an OSError: [WinError 5] Access is denied"]
            return 0, ["Successfully installed numpy-1.26.4"]

        logs: list[str] = []
        with patch("src.bootstrap._is_virtualenv", return_value=False), patch(
            "src.bootstrap._execute_pip_subprocess", side_effect=_fake_exec
        ), patch("src.bootstrap.refresh_import_paths") as mock_refresh:
            ok, rc = run_pip_install(specs, on_log=logs.append)

        self.assertTrue(ok)
        self.assertEqual(rc, 0)
        self.assertEqual(len(calls), 2)
        self.assertNotIn("--user", calls[0])
        self.assertIn("--user", calls[1])
        mock_refresh.assert_called_once()

    def test_write_suppress_optional_prompt_preserves_existing_settings(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            settings_path = os.path.join(tmpdir, "settings.json")
            with open(settings_path, "w", encoding="utf-8") as f:
                json.dump({"width": 900, "ui_mode": "compact"}, f)

            write_suppress_optional_prompt(True, settings_path)
            with open(settings_path, "r", encoding="utf-8") as f:
                data = json.load(f)

            self.assertEqual(data["width"], 900)
            self.assertEqual(data["ui_mode"], "compact")
            self.assertTrue(data["suppress_optional_dep_prompt"])

    def test_settings_manager_normalizes_and_persists_suppress_optional_dep_prompt(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            fake_settings = os.path.join(tmpdir, "settings.json")
            with patch("src.settings_manager.SETTINGS_FILE", fake_settings):
                loaded_default = SettingsManager.load_settings()
                self.assertEqual(
                    loaded_default["suppress_optional_dep_prompt"],
                    DEFAULT_SUPPRESS_OPTIONAL_DEP_PROMPT,
                )

                with open(fake_settings, "w", encoding="utf-8") as f:
                    json.dump({"suppress_optional_dep_prompt": "invalid"}, f)
                loaded_bad = SettingsManager.load_settings()
                self.assertFalse(loaded_bad["suppress_optional_dep_prompt"])

                loaded_bad["suppress_optional_dep_prompt"] = True
                SettingsManager.save_settings(loaded_bad)
                reloaded = SettingsManager.load_settings()
                self.assertTrue(reloaded["suppress_optional_dep_prompt"])


if __name__ == "__main__":
    unittest.main()
