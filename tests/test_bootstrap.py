from __future__ import annotations

import importlib.metadata
import json
import os
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from src.bootstrap import (
    DEFAULT_REQUIREMENTS,
    OPENCV_DIST_FAMILY,
    OPENCV_VERSION_SPECIFIER,
    DependencySpec,
    DependencyStatus,
    PythonEnvironmentInfo,
    StartupCheckResult,
    TkDependencyDialog,
    build_pip_command,
    canonical_package_key,
    check_dependencies,
    check_opencv_version_bounds,
    classify_specifier_mismatch,
    clear_all_bootstrap_suppressions,
    compare_version,
    detect_python_environment,
    ensure_dependencies,
    format_manual_command,
    format_manual_update_command,
    format_venv_setup_commands,
    inspect_pip_install_impact,
    is_opencv_version_compatible,
    is_version_warning_suppressed,
    make_version_warning_fingerprint,
    parse_requirements_file,
    parse_requirements_text,
    read_suppress_opencv_version_prompt,
    read_suppress_optional_prompt,
    read_suppressed_version_warnings,
    record_suppressed_version_warnings,
    resolve_pip_python,
    run_pip_install,
    run_startup_dependency_check,
    satisfies_specifier,
    write_suppress_opencv_version_prompt,
    write_suppress_optional_prompt,
    write_suppressed_version_warnings,
)
from src.constants import (
    DEFAULT_SUPPRESS_OPENCV_VERSION_PROMPT,
    DEFAULT_SUPPRESS_OPTIONAL_DEP_PROMPT,
    DEFAULT_SUPPRESSED_VERSION_WARNINGS,
    EXPORT_FORMAT_PNG,
)
from src.dialogs import SettingsDialog
from src.settings_manager import SettingsManager


def _make_version_getter(versions: dict[str, str]):
    def _getter(dist_name: str) -> str:
        if dist_name in versions:
            return versions[dist_name]
        raise importlib.metadata.PackageNotFoundError(dist_name)

    return _getter


def _write_temp_reqs(tmpdir: str, cv_pkg: str = "opencv-python-headless", cv_spec: str = OPENCV_VERSION_SPECIFIER) -> str:
    req_path = os.path.join(tmpdir, "requirements.txt")
    with open(req_path, "w", encoding="utf-8") as f:
        f.write(
            "PyQt6>=6.4.0\n"
            "# [optional] 近似色加速與磁性套索\n"
            "numpy>=1.21.2,<3\n"
            f"{cv_pkg}{cv_spec}\n"
        )
    return req_path


class TestRequirementsParsing(unittest.TestCase):
    def test_project_requirements_excludes_pillow_and_marks_optional(self):
        specs = parse_requirements_file()
        names = [s.name for s in specs]
        self.assertNotIn("pillow", [n.lower() for n in names])

        by_name = {s.name: s for s in specs}
        self.assertIn("PyQt6", by_name)
        self.assertFalse(by_name["PyQt6"].optional)
        self.assertEqual(by_name["PyQt6"].specifier, ">=6.4.0")

        self.assertIn("numpy", by_name)
        self.assertTrue(by_name["numpy"].optional)
        self.assertEqual(by_name["numpy"].specifier, ">=1.21.2,<3")
        self.assertIn("opencv-python-headless", by_name)
        self.assertTrue(by_name["opencv-python-headless"].optional)
        self.assertEqual(by_name["opencv-python-headless"].specifier, ">=4.8.0,<6")

        default_by_name = {s.name: s for s in DEFAULT_REQUIREMENTS}
        self.assertIn("numpy", default_by_name)
        self.assertTrue(default_by_name["numpy"].optional)
        self.assertEqual(default_by_name["numpy"].specifier, ">=1.21.2,<3")
        self.assertIn("opencv-python-headless", default_by_name)
        self.assertTrue(default_by_name["opencv-python-headless"].optional)
        self.assertEqual(default_by_name["opencv-python-headless"].specifier, ">=4.8.0,<6")

    def test_parse_requirements_text_supports_markers_comments_and_multi_spec(self):
        raw = """
        # 一般註解
        PyQt6>=6.4.0  # 行內註解
        -r other.txt
        --index-url https://example.com/simple

        # [optional] 加速相依說明
        numpy>=1.24.0, <2.0
        opencv-python-headless >= 4.8.0, < 6

        # [required]
        some-pkg==1.2.3
        """
        specs = parse_requirements_text(raw)
        self.assertEqual(
            [s.name for s in specs],
            ["PyQt6", "numpy", "opencv-python-headless", "some-pkg"],
        )
        self.assertFalse(specs[0].optional)
        self.assertTrue(specs[1].optional)
        self.assertEqual(specs[1].specifier, ">=1.24.0,<2.0")
        self.assertTrue(specs[2].optional)
        self.assertEqual(specs[2].specifier, ">=4.8.0,<6")
        self.assertFalse(specs[3].optional)

    def test_parse_requirements_file_missing_returns_default_fallback(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            missing_path = os.path.join(tmpdir, "nonexistent_requirements.txt")
            specs = parse_requirements_file(missing_path)
            self.assertEqual(specs, list(DEFAULT_REQUIREMENTS))


class TestVersionComparisonAndMismatchClassification(unittest.TestCase):
    def test_compare_version_basic_multi_segment_and_prerelease(self):
        self.assertEqual(compare_version("6.4.0", "6.4.0"), 0)
        self.assertEqual(compare_version("6.11.0", "6.4.0"), 1)
        self.assertEqual(compare_version("4.10.0.84", "4.8.0"), 1)
        self.assertEqual(compare_version("6.4.0rc1", "6.4.0"), -1)
        self.assertEqual(compare_version("6.4.0a1", "6.4.0b1"), -1)
        self.assertEqual(compare_version("6.4.0.post1", "6.4.0"), 1)
        self.assertEqual(compare_version("1.24", "1.24.0"), 0)

    def test_classify_specifier_mismatch_and_satisfies(self):
        self.assertIsNone(classify_specifier_mismatch("6.11.0", ">=6.4.0"))
        self.assertEqual(classify_specifier_mismatch("6.3.9", ">=6.4.0"), "too_old")
        self.assertEqual(classify_specifier_mismatch("6.4.0rc1", ">=6.4.0"), "too_old")
        self.assertIsNone(classify_specifier_mismatch("4.10.0.84", ">=4.8.0,<6"))
        self.assertEqual(classify_specifier_mismatch("4.7.0.72", ">=4.8.0,<6"), "too_old")
        self.assertEqual(classify_specifier_mismatch("6.0.0", ">=4.8.0,<6"), "too_new")
        self.assertEqual(classify_specifier_mismatch("6.0.0a1", ">=4.8.0,<6"), "too_new")
        self.assertEqual(classify_specifier_mismatch("6.0.0rc1", ">=4.8.0,<6"), "too_new")
        self.assertEqual(classify_specifier_mismatch("1.21.1", ">=1.21.2,<3"), "too_old")
        self.assertIsNone(classify_specifier_mismatch("1.21.2", ">=1.21.2,<3"))
        self.assertIsNone(classify_specifier_mismatch("2.5.0", ">=1.21.2,<3"))
        self.assertEqual(classify_specifier_mismatch("3.0.0a1", ">=1.21.2,<3"), "too_new")
        self.assertEqual(classify_specifier_mismatch("3.0.0", ">=1.21.2,<3"), "too_new")
        self.assertEqual(classify_specifier_mismatch("1.5.0", "!=1.5.0"), "mismatch")
        self.assertEqual(classify_specifier_mismatch("1.4.0", "~=1.4.2"), "too_old")
        self.assertEqual(classify_specifier_mismatch("1.5.0", "~=1.4.2"), "too_new")
        self.assertTrue(satisfies_specifier("5.9.9", ">=4.8.0,<6"))
        self.assertFalse(satisfies_specifier("6.0.0", ">=4.8.0,<6"))


class TestOpenCVFamilySymmetricSupport(unittest.TestCase):
    def test_canonical_package_key_groups_opencv_family(self):
        for pkg in OPENCV_DIST_FAMILY:
            self.assertEqual(canonical_package_key(pkg), "opencv-python")
        self.assertEqual(canonical_package_key("PyQt6"), "pyqt6")
        self.assertEqual(canonical_package_key("my_pkg.name"), "my-pkg-name")

    def test_check_dependencies_symmetric_headless_recognition(self):
        # requirements.txt 寫 opencv-python，本機裝 opencv-python-headless
        specs_gui = [
            DependencySpec("PyQt6", ">=6.4.0", "PyQt6>=6.4.0", optional=False),
            DependencySpec("opencv-python", OPENCV_VERSION_SPECIFIER, f"opencv-python{OPENCV_VERSION_SPECIFIER}", optional=True),
        ]
        st_gui = check_dependencies(
            specs_gui,
            version_getter=_make_version_getter({"PyQt6": "6.11.0", "opencv-python-headless": "4.10.0.84"}),
        )
        self.assertTrue(st_gui[1].is_satisfied)
        self.assertEqual(st_gui[1].resolved_dist, "opencv-python-headless")

        # requirements.txt 寫 opencv-python-headless，本機裝 opencv-python
        specs_hl = [
            DependencySpec("PyQt6", ">=6.4.0", "PyQt6>=6.4.0", optional=False),
            DependencySpec(
                "opencv-python-headless",
                OPENCV_VERSION_SPECIFIER,
                f"opencv-python-headless{OPENCV_VERSION_SPECIFIER}",
                optional=True,
            ),
        ]
        st_hl = check_dependencies(
            specs_hl,
            version_getter=_make_version_getter({"PyQt6": "6.11.0", "opencv-python": "4.10.0.84"}),
        )
        self.assertTrue(st_hl[1].is_satisfied)
        self.assertEqual(st_hl[1].resolved_dist, "opencv-python")

    def test_format_manual_update_command_uses_resolved_dist(self):
        st = DependencyStatus(
            spec=DependencySpec("opencv-python", ">=4.8.0,<6", "opencv-python>=4.8.0,<6", optional=True),
            status="incompatible",
            installed_version="6.0.0.88",
            resolved_dist="opencv-python-headless",
            mismatch_reason="too_new",
        )
        cmd = format_manual_update_command([st], python_exe="C:/Python/python.exe")
        self.assertEqual(
            cmd,
            'C:/Python/python.exe -m pip install "opencv-python-headless>=4.8.0,<6"',
        )

    def test_check_opencv_version_bounds_variants_and_missing(self):
        self.assertTrue(is_opencv_version_compatible("5.1.0.95"))
        self.assertFalse(is_opencv_version_compatible("6.0.0.88"))
        self.assertIsNone(check_opencv_version_bounds(version_getter=_make_version_getter({})))
        self.assertIsNone(
            check_opencv_version_bounds(version_getter=_make_version_getter({"opencv-python-headless": "5.1.0.95"}))
        )
        st = check_opencv_version_bounds(
            version_getter=_make_version_getter({"opencv-python-headless": "6.0.0.88"})
        )
        self.assertIsNotNone(st)
        self.assertEqual(st.status, "incompatible")
        self.assertEqual(st.mismatch_reason, "too_new")
        self.assertEqual(st.resolved_dist, "opencv-python-headless")


class TestStartupCheckMatrixAndFingerprints(unittest.TestCase):
    def test_all_satisfied_skips_ui(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            req_path = _write_temp_reqs(tmpdir)
            settings_path = os.path.join(tmpdir, "settings.json")
            for cv_dist in ("opencv-python-headless", "opencv-python"):
                called = []
                res = run_startup_dependency_check(
                    requirements_path=req_path,
                    settings_path=settings_path,
                    version_getter=_make_version_getter(
                        {"PyQt6": "6.11.0", "numpy": "1.26.4", cv_dist: "4.10.0.84"}
                    ),
                    ui_runner=lambda **kw: called.append(kw) or False,
                )
                self.assertTrue(res.should_launch)
                self.assertEqual(res.forced_required_mismatches, ())
                self.assertEqual(called, [])

    def test_four_categories_and_combined_single_window_dispatch(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            req_path = _write_temp_reqs(tmpdir)
            settings_path = os.path.join(tmpdir, "settings.json")
            write_suppress_optional_prompt(True, settings_path)

            # 必要缺 + 選用版本警告 -> 只呼叫一次 ui_runner，且忽略 optional suppress（同時包含缺失的 numpy）
            calls = []

            def _capture(**kw):
                calls.append(kw)
                return False

            res = run_startup_dependency_check(
                requirements_path=req_path,
                settings_path=settings_path,
                version_getter=_make_version_getter({"opencv-python": "6.0.0.88"}),
                ui_runner=_capture,
            )
            self.assertFalse(res.should_launch)
            self.assertEqual(len(calls), 1)
            missing_names = [s.spec.name for s in calls[0]["active_missing"]]
            mismatch_names = [s.spec.name for s in calls[0]["active_mismatches"]]
            self.assertEqual(missing_names, ["PyQt6", "numpy"])
            self.assertEqual(mismatch_names, ["opencv-python-headless"])
            self.assertEqual(calls[0]["active_mismatches"][0].resolved_dist, "opencv-python")

    def test_required_version_mismatch_sets_forced_list_on_launch(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            req_path = _write_temp_reqs(tmpdir)
            settings_path = os.path.join(tmpdir, "settings.json")

            res_cancel = run_startup_dependency_check(
                requirements_path=req_path,
                settings_path=settings_path,
                version_getter=_make_version_getter(
                    {"PyQt6": "6.2.0", "numpy": "1.26.4", "opencv-python": "4.10.0.84"}
                ),
                ui_runner=lambda **kw: False,
            )
            self.assertFalse(res_cancel.should_launch)
            self.assertEqual(res_cancel.forced_required_mismatches, ())

            res_try = run_startup_dependency_check(
                requirements_path=req_path,
                settings_path=settings_path,
                version_getter=_make_version_getter(
                    {"PyQt6": "6.2.0", "numpy": "1.26.4", "opencv-python": "4.10.0.84"}
                ),
                ui_runner=lambda **kw: True,
            )
            self.assertTrue(res_try.should_launch)
            self.assertEqual(len(res_try.forced_required_mismatches), 1)
            self.assertEqual(res_try.forced_required_mismatches[0].spec.name, "PyQt6")

    def test_version_warning_fingerprint_suppression_and_invalidation(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            req_path = _write_temp_reqs(tmpdir)
            settings_path = os.path.join(tmpdir, "settings.json")

            st_cv = DependencyStatus(
                spec=DependencySpec("opencv-python", ">=4.8.0,<6", "opencv-python>=4.8.0,<6", optional=True),
                status="incompatible",
                installed_version="6.0.0.88",
                resolved_dist="opencv-python-headless",
                mismatch_reason="too_new",
            )
            self.assertEqual(
                make_version_warning_fingerprint(st_cv),
                "opencv-python-headless==6.0.0.88|>=4.8.0,<6",
            )
            record_suppressed_version_warnings([st_cv], settings_path)

            # 同指紋 -> 靜默略過
            calls = []
            res_same = run_startup_dependency_check(
                requirements_path=req_path,
                settings_path=settings_path,
                version_getter=_make_version_getter(
                    {"PyQt6": "6.11.0", "numpy": "1.26.4", "opencv-python-headless": "6.0.0.88"}
                ),
                ui_runner=lambda **kw: calls.append(kw) or False,
            )
            self.assertTrue(res_same.should_launch)
            self.assertEqual(calls, [])

            # 版本升級成另一個不相容版本 -> 必須重新提醒
            res_changed = run_startup_dependency_check(
                requirements_path=req_path,
                settings_path=settings_path,
                version_getter=_make_version_getter(
                    {"PyQt6": "6.11.0", "numpy": "1.26.4", "opencv-python-headless": "7.0.0.1"}
                ),
                ui_runner=lambda **kw: calls.append(kw) or True,
            )
            self.assertTrue(res_changed.should_launch)
            self.assertEqual(len(calls), 1)

            # 必要套件版本指紋亦可抑制，且仍回報 forced_required_mismatches 供 main.py 錯誤捕獲
            st_qt = DependencyStatus(
                spec=DependencySpec("PyQt6", ">=6.4.0", "PyQt6>=6.4.0", optional=False),
                status="incompatible",
                installed_version="6.2.0",
                resolved_dist="PyQt6",
                mismatch_reason="too_old",
            )
            record_suppressed_version_warnings([st_qt], settings_path)
            calls_qt = []
            res_qt = run_startup_dependency_check(
                requirements_path=req_path,
                settings_path=settings_path,
                version_getter=_make_version_getter(
                    {"PyQt6": "6.2.0", "numpy": "1.26.4", "opencv-python-headless": "6.0.0.88"}
                ),
                ui_runner=lambda **kw: calls_qt.append(kw) or False,
            )
            self.assertTrue(res_qt.should_launch)
            self.assertEqual(calls_qt, [])
            self.assertEqual(len(res_qt.forced_required_mismatches), 1)

    def test_legacy_suppress_opencv_version_prompt_compat(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            req_path = _write_temp_reqs(tmpdir)
            settings_path = os.path.join(tmpdir, "settings.json")
            # 僅有舊欄位 suppress_opencv_version_prompt=True，無 suppressed_version_warnings
            with open(settings_path, "w", encoding="utf-8") as f:
                json.dump({"suppress_opencv_version_prompt": True}, f)

            calls = []
            res = run_startup_dependency_check(
                requirements_path=req_path,
                settings_path=settings_path,
                version_getter=_make_version_getter(
                    {"PyQt6": "6.11.0", "numpy": "1.26.4", "opencv-python": "6.0.0.88"}
                ),
                ui_runner=lambda **kw: calls.append(kw) or False,
            )
            self.assertTrue(res.should_launch)
            self.assertEqual(calls, [])

            # 一旦呼叫 clear_all_bootstrap_suppressions() -> 再次提醒
            clear_all_bootstrap_suppressions(settings_path)
            res_after = run_startup_dependency_check(
                requirements_path=req_path,
                settings_path=settings_path,
                version_getter=_make_version_getter(
                    {"PyQt6": "6.11.0", "numpy": "1.26.4", "opencv-python": "6.0.0.88"}
                ),
                ui_runner=lambda **kw: calls.append(kw) or True,
            )
            self.assertTrue(res_after.should_launch)
            self.assertEqual(len(calls), 1)

    def test_ensure_dependencies_wrapper_returns_bool(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            req_path = _write_temp_reqs(tmpdir)
            settings_path = os.path.join(tmpdir, "settings.json")
            self.assertTrue(
                ensure_dependencies(
                    requirements_path=req_path,
                    settings_path=settings_path,
                    version_getter=_make_version_getter(
                        {"PyQt6": "6.11.0", "numpy": "1.26.4", "opencv-python": "4.10.0.84"}
                    ),
                )
            )


class TestDryRunImpactPrecheck(unittest.TestCase):
    def test_inspect_pip_install_impact_detects_upgrade_and_pure_add(self):
        specs = [DependencySpec("opencv-python", ">=4.8.0,<6", "opencv-python>=4.8.0,<6", optional=True)]
        report_json = json.dumps(
            {
                "install": [
                    {"metadata": {"name": "opencv-python", "version": "4.10.0.84"}},
                    {"metadata": {"name": "numpy", "version": "2.0.1"}},
                ]
            }
        )
        fake_proc = subprocess.CompletedProcess(args=[], returncode=0, stdout=report_json, stderr="")

        # numpy 現存 1.23.5 -> 應回報會被連帶升級為 2.0.1
        with patch("src.bootstrap.subprocess.run", return_value=fake_proc):
            impacts = inspect_pip_install_impact(
                specs,
                python_exe="C:/Python/python.exe",
                version_getter=_make_version_getter({"numpy": "1.23.5"}),
            )
        self.assertEqual(impacts, [("numpy", "1.23.5", "2.0.1")])

        # 純新增（環境中皆未安裝）-> 空清單
        with patch("src.bootstrap.subprocess.run", return_value=fake_proc):
            impacts_clean = inspect_pip_install_impact(
                specs,
                python_exe="C:/Python/python.exe",
                version_getter=_make_version_getter({}),
            )
        self.assertEqual(impacts_clean, [])

    def test_inspect_pip_install_impact_fallback_on_old_pip_failure(self):
        specs = [DependencySpec("opencv-python", ">=4.8.0,<6", "opencv-python>=4.8.0,<6", optional=True)]
        np_incompat = DependencyStatus(
            spec=DependencySpec("numpy", ">=1.21.2,<3", "numpy>=1.21.2,<3", optional=True),
            status="incompatible",
            installed_version="1.20.3",
            resolved_dist="numpy",
            mismatch_reason="too_old",
        )
        fail_proc = subprocess.CompletedProcess(args=[], returncode=2, stdout="", stderr="no such option: --report")
        with patch("src.bootstrap.subprocess.run", return_value=fail_proc):
            impacts = inspect_pip_install_impact(
                specs,
                python_exe="C:/Python/python.exe",
                version_getter=_make_version_getter({"numpy": "1.20.3"}),
                installed_statuses=[np_incompat],
            )
        self.assertEqual(len(impacts), 1)
        self.assertEqual(impacts[0][0], "numpy")
        self.assertEqual(impacts[0][1], "1.20.3")


class TestTkDependencyDialogUnified(unittest.TestCase):
    def test_pure_version_warning_hides_log_and_respects_cancel_vs_try(self):
        st_cv = DependencyStatus(
            spec=DependencySpec("opencv-python", ">=4.8.0,<6", "opencv-python>=4.8.0,<6", optional=True),
            status="incompatible",
            installed_version="6.0.0.88",
            resolved_dist="opencv-python-headless",
            mismatch_reason="too_new",
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            # 取消不應寫入抑制指紋
            cancel_settings = os.path.join(tmpdir, "cancel.json")
            dlg_cancel = TkDependencyDialog(
                statuses=[st_cv],
                all_specs=[st_cv.spec],
                settings_path=cancel_settings,
            )
            dlg_cancel.root.withdraw()
            self.assertIsNone(dlg_cancel._progressbar)
            self.assertIsNone(dlg_cancel._log_box)
            self.assertIn("opencv-python-headless>=4.8.0,<6", dlg_cancel._update_cmd_var.get())
            dlg_cancel._suppress_version_var.set(True)
            dlg_cancel._on_exit_clicked()
            self.assertFalse(dlg_cancel._should_launch)
            self.assertEqual(read_suppressed_version_warnings(cancel_settings), {})

            # 嘗試啟動且勾選不再提醒 -> 寫入指紋
            try_settings = os.path.join(tmpdir, "try.json")
            dlg_try = TkDependencyDialog(
                statuses=[st_cv],
                all_specs=[st_cv.spec],
                settings_path=try_settings,
            )
            dlg_try.root.withdraw()
            dlg_try._suppress_version_var.set(True)
            dlg_try._on_skip_or_try_clicked()
            self.assertTrue(dlg_try._should_launch)
            self.assertEqual(
                read_suppressed_version_warnings(try_settings),
                {"opencv-python": "opencv-python-headless==6.0.0.88|>=4.8.0,<6"},
            )

    def test_opencv_variant_combobox_updates_manual_command_and_selected_specs(self):
        # 預設 opencv-python-headless 切換至 opencv-python
        st_cv_hl_missing = DependencyStatus(
            spec=DependencySpec("opencv-python-headless", ">=4.8.0,<6", "opencv-python-headless>=4.8.0,<6", optional=True),
            status="missing",
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            dlg = TkDependencyDialog(
                statuses=[st_cv_hl_missing],
                all_specs=[st_cv_hl_missing.spec],
                settings_path=os.path.join(tmpdir, "settings.json"),
            )
            try:
                dlg.root.withdraw()
                self.assertIn("opencv-python-headless>=4.8.0,<6", dlg._manual_cmd_var.get())
                self.assertEqual(
                    dlg._row_checkbuttons["opencv-python-headless"].cget("text"),
                    "opencv-python-headless>=4.8.0,<6",
                )
                dlg._variant_vars["opencv-python-headless"].set("opencv-python")
                dlg._on_selection_changed()
                self.assertIn("opencv-python>=4.8.0,<6", dlg._manual_cmd_var.get())
                self.assertEqual(dlg._selected_specs()[0].name, "opencv-python")
                self.assertEqual(
                    dlg._row_checkbuttons["opencv-python-headless"].cget("text"),
                    "opencv-python>=4.8.0,<6",
                )
            finally:
                dlg.root.destroy()

        # 反向：opencv-python 切換至 opencv-python-headless
        st_cv_missing = DependencyStatus(
            spec=DependencySpec("opencv-python", ">=4.8.0,<6", "opencv-python>=4.8.0,<6", optional=True),
            status="missing",
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            dlg = TkDependencyDialog(
                statuses=[st_cv_missing],
                all_specs=[st_cv_missing.spec],
                settings_path=os.path.join(tmpdir, "settings.json"),
            )
            try:
                dlg.root.withdraw()
                self.assertIn("opencv-python>=4.8.0,<6", dlg._manual_cmd_var.get())
                dlg._variant_vars["opencv-python"].set("opencv-python-headless")
                dlg._on_selection_changed()
                self.assertIn("opencv-python-headless>=4.8.0,<6", dlg._manual_cmd_var.get())
                self.assertEqual(dlg._selected_specs()[0].name, "opencv-python-headless")
                self.assertEqual(
                    dlg._row_checkbuttons["opencv-python"].cget("text"),
                    "opencv-python-headless>=4.8.0,<6",
                )
            finally:
                dlg.root.destroy()

    def test_required_missing_installed_transitions_to_warning_review_without_autoclose(self):
        st_qt = DependencyStatus(
            spec=DependencySpec("PyQt6", ">=6.4.0", "PyQt6>=6.4.0", optional=False),
            status="missing",
        )
        st_cv = DependencyStatus(
            spec=DependencySpec("opencv-python", ">=4.8.0,<6", "opencv-python>=4.8.0,<6", optional=True),
            status="incompatible",
            installed_version="6.0.0.88",
            resolved_dist="opencv-python",
            mismatch_reason="too_new",
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            dlg = TkDependencyDialog(
                statuses=[st_qt, st_cv],
                all_specs=[st_qt.spec, st_cv.spec],
                settings_path=os.path.join(tmpdir, "settings.json"),
                version_getter=_make_version_getter({"PyQt6": "6.11.0", "opencv-python": "6.0.0.88"}),
            )
            try:
                dlg.root.withdraw()
                self.assertTrue(dlg._has_req_missing)
                self.assertEqual(str(dlg._chk_suppress_version["state"]), "disabled")

                dlg._on_install_finished(True, 0)
                self.assertTrue(dlg._install_completed_ok)
                self.assertFalse(dlg._has_req_missing)
                self.assertIsNone(dlg._auto_close_after_id)
                self.assertEqual(str(dlg._chk_suppress_version["state"]), "normal")
            finally:
                dlg.root.destroy()


class TestPipHelpersAndSettingsReset(unittest.TestCase):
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

    def test_build_pip_command_and_format_commands(self):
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
        venv_cmd = format_venv_setup_commands("C:/Python/python.exe")
        self.assertIn("-m venv .venv", venv_cmd)
        self.assertIn("-m pip install -r requirements.txt", venv_cmd)

    def test_run_pip_install_retries_with_user_on_permission_error(self):
        specs = [DependencySpec(name="numpy", specifier=">=1.24.0", raw_spec="numpy>=1.24.0", optional=True)]
        calls: list[list[str]] = []

        def _fake_exec(cmd, on_log=None, proc_holder=None):
            calls.append(cmd)
            if len(calls) == 1:
                return 1, ["ERROR: Could not install packages due to an OSError: [WinError 5] Access is denied"]
            return 0, ["Successfully installed numpy-1.26.4"]

        with patch("src.bootstrap._is_virtualenv", return_value=False), patch(
            "src.bootstrap._execute_pip_subprocess", side_effect=_fake_exec
        ), patch("src.bootstrap.refresh_import_paths") as mock_refresh:
            ok, rc = run_pip_install(specs)

        self.assertTrue(ok)
        self.assertEqual(rc, 0)
        self.assertEqual(len(calls), 2)
        self.assertNotIn("--user", calls[0])
        self.assertIn("--user", calls[1])
        mock_refresh.assert_called_once()

    def test_detect_python_environment_returns_valid_info(self):
        info = detect_python_environment()
        self.assertIsInstance(info, PythonEnvironmentInfo)
        self.assertIn(info.env_kind, ("project_venv", "virtualenv", "global"))

    def test_settings_manager_normalizes_suppressed_version_warnings(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            fake_settings = os.path.join(tmpdir, "settings.json")
            with patch("src.settings_manager.SETTINGS_FILE", fake_settings):
                loaded_default = SettingsManager.load_settings()
                self.assertEqual(
                    loaded_default["suppressed_version_warnings"],
                    DEFAULT_SUPPRESSED_VERSION_WARNINGS,
                )
                self.assertEqual(
                    loaded_default["suppress_optional_dep_prompt"],
                    DEFAULT_SUPPRESS_OPTIONAL_DEP_PROMPT,
                )
                self.assertEqual(
                    loaded_default["suppress_opencv_version_prompt"],
                    DEFAULT_SUPPRESS_OPENCV_VERSION_PROMPT,
                )

                with open(fake_settings, "w", encoding="utf-8") as f:
                    json.dump(
                        {
                            "suppressed_version_warnings": {
                                " OpenCV-Python ": "opencv-python-headless==6.0.0.88|>=4.8.0,<6",
                                "bad_num": 123,
                                "": "x",
                            }
                        },
                        f,
                    )
                loaded = SettingsManager.load_settings()
                self.assertEqual(
                    loaded["suppressed_version_warnings"],
                    {"opencv-python": "opencv-python-headless==6.0.0.88|>=4.8.0,<6"},
                )

    def test_settings_dialog_and_main_window_reset_dep_prompts(self):
        from PyQt6.QtWidgets import QDialog
        from src.main_window import MainWindow
        from tests.helpers import ensure_qapp

        ensure_qapp()
        dlg_none = SettingsDialog(export_format=EXPORT_FORMAT_PNG, has_suppressed_dep_prompts=False)
        try:
            self.assertFalse(dlg_none.btn_reset_dep_prompts.isEnabled())
            self.assertFalse(dlg_none.should_reset_dep_prompts())
        finally:
            dlg_none.deleteLater()

        dlg_active = SettingsDialog(export_format=EXPORT_FORMAT_PNG, has_suppressed_dep_prompts=True)
        try:
            self.assertTrue(dlg_active.btn_reset_dep_prompts.isEnabled())
            dlg_active.btn_reset_dep_prompts.click()
            self.assertTrue(dlg_active.should_reset_dep_prompts())
            self.assertFalse(dlg_active.btn_reset_dep_prompts.isEnabled())
        finally:
            dlg_active.deleteLater()

        with tempfile.TemporaryDirectory() as tmpdir:
            fake_settings = os.path.join(tmpdir, "settings.json")
            with patch("src.settings_manager.SETTINGS_FILE", fake_settings):
                fake_loaded = SettingsManager.load_settings()
        fake_loaded["suppress_optional_dep_prompt"] = True
        fake_loaded["suppress_opencv_version_prompt"] = True
        fake_loaded["suppressed_version_warnings"] = {"opencv-python": "opencv-python==6.0.0.88|>=4.8.0,<6"}

        saved_payloads: list[dict] = []
        with patch("src.main_window.SettingsManager.load_settings", return_value=fake_loaded), \
             patch("src.main_window.SettingsManager.save_settings", side_effect=saved_payloads.append):
            win = MainWindow()
            try:
                # 取消對話框時保留原抑制設定
                with patch("src.main_window.SettingsDialog.exec", return_value=QDialog.DialogCode.Rejected), \
                     patch("src.main_window.SettingsDialog.should_reset_dep_prompts", return_value=True):
                    win.open_settings_dialog()
                self.assertTrue(win.suppress_optional_dep_prompt)
                self.assertTrue(win.suppressed_version_warnings)

                # 按確定且重設時清空全部抑制並持久化
                with patch("src.main_window.SettingsDialog.exec", return_value=QDialog.DialogCode.Accepted), \
                     patch("src.main_window.SettingsDialog.should_reset_dep_prompts", return_value=True):
                    win.open_settings_dialog()
                self.assertFalse(win.suppress_optional_dep_prompt)
                self.assertFalse(win.suppress_opencv_version_prompt)
                self.assertEqual(win.suppressed_version_warnings, {})
                self.assertEqual(saved_payloads[-1]["suppressed_version_warnings"], {})
                self.assertFalse(saved_payloads[-1]["suppress_optional_dep_prompt"])
                self.assertFalse(saved_payloads[-1]["suppress_opencv_version_prompt"])
            finally:
                win.close()


if __name__ == "__main__":
    unittest.main()
