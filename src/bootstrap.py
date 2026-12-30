from __future__ import annotations

import ctypes
from dataclasses import dataclass
import importlib
import importlib.metadata
import json
import os
import queue
import re
import site
import subprocess
import sys
import threading
from typing import Callable, Optional, Sequence

from src.constants import PROJECT_ROOT, SETTINGS_FILE
from src.i18n import t


OPENCV_DIST_FAMILY: tuple[str, ...] = (
    "opencv-python-headless",
    "opencv-python",
    "opencv-contrib-python-headless",
    "opencv-contrib-python",
)

ALTERNATIVE_DIST_NAMES: dict[str, tuple[str, ...]] = {
    dist: tuple(other for other in OPENCV_DIST_FAMILY if other != dist)
    for dist in OPENCV_DIST_FAMILY
}

INSTALLABLE_VARIANTS: dict[str, tuple[str, ...]] = {
    "opencv-python-headless": ("opencv-python-headless", "opencv-python"),
    "opencv-python": ("opencv-python", "opencv-python-headless"),
}

NUMPY_VERSION_SPECIFIER = ">=1.21.2,<3"
OPENCV_VERSION_SPECIFIER = ">=4.8.0,<6"

_PEP503_NORMALIZE_RE = re.compile(r"[-_.]+")
_REQUIREMENT_LINE_RE = re.compile(
    r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)\s*((?:==|!=|>=|<=|~=|>(?!=)|<(?!=)).*)?$"
)
_SPECIFIER_PART_RE = re.compile(r"^\s*(==|!=|>=|<=|~=|>(?!=)|<(?!=))\s*(.+?)\s*$")
_VERSION_SPLIT_RE = re.compile(
    r"^([0-9]+(?:\.[0-9]+)*)(?:[-._]?(dev|alpha|a|beta|b|rc|c|post)([0-9]*))?.*$",
    re.IGNORECASE,
)

_STAGE_RANK_MAP = {
    "dev": -4,
    "a": -3,
    "alpha": -3,
    "b": -2,
    "beta": -2,
    "c": -1,
    "rc": -1,
    "": 0,
    "post": 1,
}

_PERMISSION_ERROR_KEYWORDS = (
    "permissionerror",
    "access is denied",
    "winerror 5",
    "--user",
)


@dataclass(frozen=True)
class DependencySpec:
    """描述單一相依套件的名稱、版本限制與選用屬性。"""

    name: str
    specifier: str
    raw_spec: str
    optional: bool = False
    description: str = ""


@dataclass(frozen=True)
class DependencyStatus:
    """描述系統中單一相依套件的目前狀態。"""

    spec: DependencySpec
    status: str  # "ok" | "missing" | "incompatible"
    installed_version: Optional[str] = None
    resolved_dist: Optional[str] = None
    mismatch_reason: Optional[str] = None  # "too_old" | "too_new" | "mismatch" | None

    @property
    def is_satisfied(self) -> bool:
        return self.status == "ok"

    @property
    def is_missing(self) -> bool:
        return self.status == "missing"

    @property
    def is_incompatible(self) -> bool:
        return self.status == "incompatible"


@dataclass(frozen=True)
class PythonEnvironmentInfo:
    """描述目前執行 Python 環境類型。"""

    python_exe: str
    is_virtualenv: bool
    env_kind: str  # "project_venv" | "virtualenv" | "global"
    env_path: str


@dataclass(frozen=True)
class StartupCheckResult:
    """啟動前相依套件檢查的統一結果。"""

    should_launch: bool
    forced_required_mismatches: tuple[DependencyStatus, ...] = ()
    statuses: tuple[DependencyStatus, ...] = ()


DEFAULT_REQUIREMENTS: tuple[DependencySpec, ...] = (
    DependencySpec(
        name="PyQt6",
        specifier=">=6.4.0",
        raw_spec="PyQt6>=6.4.0",
        optional=False,
        description="",
    ),
    DependencySpec(
        name="numpy",
        specifier=NUMPY_VERSION_SPECIFIER,
        raw_spec=f"numpy{NUMPY_VERSION_SPECIFIER}",
        optional=True,
        description="近似色區域裁切加速與磁性套索裁切相依（亦相容 opencv-python）",
    ),
    DependencySpec(
        name="opencv-python-headless",
        specifier=OPENCV_VERSION_SPECIFIER,
        raw_spec=f"opencv-python-headless{OPENCV_VERSION_SPECIFIER}",
        optional=True,
        description="近似色區域裁切加速與磁性套索裁切相依（亦相容 opencv-python）",
    ),
)


def normalize_package_name(name: str) -> str:
    """依 PEP 503 正規化套件名稱。"""
    return _PEP503_NORMALIZE_RE.sub("-", name.strip()).lower()


def canonical_package_key(name: str) -> str:
    """回傳跨變體一致的套件鍵（OpenCV 家族統一對應為 'opencv-python'）。"""
    norm = normalize_package_name(name)
    if norm in OPENCV_DIST_FAMILY:
        return "opencv-python"
    return norm


def parse_requirements_text(text: str) -> list[DependencySpec]:
    """解析 requirements.txt 純文字內容，支援 [optional]/[required] 標記與行內註解。"""
    specs: list[DependencySpec] = []
    current_optional = False
    current_description = ""

    for raw_line in text.splitlines():
        stripped = raw_line.strip()
        if not stripped:
            continue

        if stripped.startswith("#"):
            comment_body = stripped.lstrip("#").strip()
            lower_comment = comment_body.lower()
            if "[optional]" in lower_comment:
                current_optional = True
                idx = lower_comment.index("[optional]") + len("[optional]")
                current_description = comment_body[idx:].strip(" :-：")
            elif "[required]" in lower_comment:
                current_optional = False
                idx = lower_comment.index("[required]") + len("[required]")
                current_description = comment_body[idx:].strip(" :-：")
            continue

        if stripped.startswith(("-r", "--")):
            continue

        code_part = stripped.split("#", 1)[0].strip()
        if not code_part:
            continue

        match = _REQUIREMENT_LINE_RE.match(code_part)
        if not match:
            continue

        name = match.group(1).strip()
        specifier = (match.group(2) or "").replace(" ", "").strip()
        raw_spec = f"{name}{specifier}" if specifier else name

        specs.append(
            DependencySpec(
                name=name,
                specifier=specifier,
                raw_spec=raw_spec,
                optional=current_optional,
                description=current_description if current_optional else "",
            )
        )

    return specs


def parse_requirements_file(path: str | None = None) -> list[DependencySpec]:
    """讀取並解析 requirements.txt；若檔案不存在則回傳內建預設規格清單。"""
    target_path = path or os.path.join(PROJECT_ROOT, "requirements.txt")
    if not os.path.exists(target_path):
        return list(DEFAULT_REQUIREMENTS)
    try:
        with open(target_path, "r", encoding="utf-8") as f:
            parsed = parse_requirements_text(f.read())
        return parsed if parsed else list(DEFAULT_REQUIREMENTS)
    except OSError:
        return list(DEFAULT_REQUIREMENTS)


def parse_version(ver_str: str) -> tuple[tuple[int, ...], int, int]:
    """將版本字串拆解為 (數字段 Tuple, 階段權重, 階段序號) 以進行比較。"""
    cleaned = ver_str.strip().split("+", 1)[0].strip()
    if not cleaned:
        return ((0,), 0, 0)

    match = _VERSION_SPLIT_RE.match(cleaned)
    if match:
        nums_part = match.group(1)
        stage_tag = (match.group(2) or "").lower()
        stage_num_str = match.group(3) or ""
        nums = tuple(int(p) for p in nums_part.split("."))
        stage_rank = _STAGE_RANK_MAP.get(stage_tag, 0)
        stage_num = int(stage_num_str) if stage_num_str else 0
        return (nums, stage_rank, stage_num)

    digits = [int(x) for x in re.findall(r"\d+", cleaned)]
    return (tuple(digits) if digits else (0,), 0, 0)


def compare_version(v1: str, v2: str) -> int:
    """比較兩個版本字串，回傳 -1 (v1 < v2)、0 (相等) 或 1 (v1 > v2)。"""
    n1, s1_rank, s1_num = parse_version(v1)
    n2, s2_rank, s2_num = parse_version(v2)

    max_len = max(len(n1), len(n2))
    padded_1 = n1 + (0,) * (max_len - len(n1))
    padded_2 = n2 + (0,) * (max_len - len(n2))

    if padded_1 < padded_2:
        return -1
    if padded_1 > padded_2:
        return 1

    if (s1_rank, s1_num) < (s2_rank, s2_num):
        return -1
    if (s1_rank, s1_num) > (s2_rank, s2_num):
        return 1
    return 0


def _upper_bound_for_compatible_release(req_ver: str) -> str:
    """依 PEP 440 ~= 語意計算相容版本的排他上限字串。"""
    nums, _, _ = parse_version(req_ver)
    if len(nums) <= 1:
        return str(nums[0] + 1)
    prefix = list(nums[:-1])
    prefix[-1] += 1
    return ".".join(str(x) for x in prefix)


def classify_specifier_mismatch(installed: str, specifier: str) -> Optional[str]:
    """檢查已安裝版本是否符合規格；相容回傳 None，否則回傳 'too_old' | 'too_new' | 'mismatch'。"""
    spec_text = (specifier or "").strip()
    if not spec_text:
        return None

    reasons: set[str] = set()
    for part in spec_text.split(","):
        part = part.strip()
        if not part:
            continue
        match = _SPECIFIER_PART_RE.match(part)
        if not match:
            continue
        op, req_ver = match.group(1), match.group(2)
        cmp_val = compare_version(installed, req_ver)

        if op == ">=":
            if cmp_val < 0:
                reasons.add("too_old")
        elif op == "<=":
            if cmp_val > 0:
                reasons.add("too_new")
        elif op == "==":
            if cmp_val < 0:
                reasons.add("too_old")
            elif cmp_val > 0:
                reasons.add("too_new")
        elif op == "!=":
            if cmp_val == 0:
                reasons.add("mismatch")
        elif op == ">":
            if cmp_val <= 0:
                reasons.add("too_old")
        elif op == "<":
            if cmp_val >= 0:
                reasons.add("too_new")
            else:
                # PEP 440：非預發行上限（如 <6）亦排除同一版本的預發行版（如 6.0.0a1）
                n_inst, s_inst_rank, _ = parse_version(installed)
                n_req, s_req_rank, _ = parse_version(req_ver)
                if s_req_rank == 0 and s_inst_rank < 0:
                    max_len = max(len(n_inst), len(n_req))
                    if n_inst + (0,) * (max_len - len(n_inst)) == n_req + (0,) * (max_len - len(n_req)):
                        reasons.add("too_new")
        elif op == "~=":
            if cmp_val < 0:
                reasons.add("too_old")
            else:
                upper = _upper_bound_for_compatible_release(req_ver)
                if compare_version(installed, upper) >= 0:
                    reasons.add("too_new")

    if not reasons:
        return None
    if reasons == {"too_old"}:
        return "too_old"
    if reasons == {"too_new"}:
        return "too_new"
    return "mismatch"


def satisfies_specifier(installed: str, specifier: str) -> bool:
    """判斷已安裝版本是否滿足逗號分隔的 PEP 440 版本條件字串。"""
    return classify_specifier_mismatch(installed, specifier) is None


def make_version_warning_fingerprint(status: DependencyStatus) -> str:
    """產生版本警告指紋，確保版本或規格變動時重新提醒。"""
    dist = status.resolved_dist or status.spec.name
    ver = status.installed_version or ""
    spec = status.spec.specifier or ""
    return f"{dist}=={ver}|{spec}"


def check_dependencies(
    specs: Sequence[DependencySpec] | None = None,
    version_getter: Callable[[str], str] | None = None,
) -> list[DependencyStatus]:
    """檢查所有套件的安裝狀態與版本需求，回傳 DependencyStatus 清單。"""
    target_specs = list(specs) if specs is not None else parse_requirements_file()
    getter = version_getter or importlib.metadata.version
    results: list[DependencyStatus] = []

    for spec in target_specs:
        norm_name = normalize_package_name(spec.name)
        candidates = (spec.name,) + ALTERNATIVE_DIST_NAMES.get(norm_name, ())
        found_version: Optional[str] = None
        found_dist: Optional[str] = None

        for dist_name in candidates:
            try:
                found_version = getter(dist_name)
                found_dist = dist_name
                break
            except importlib.metadata.PackageNotFoundError:
                continue

        if found_version is None:
            results.append(
                DependencyStatus(
                    spec=spec,
                    status="missing",
                    installed_version=None,
                    resolved_dist=None,
                    mismatch_reason=None,
                )
            )
            continue

        reason = classify_specifier_mismatch(found_version, spec.specifier)
        results.append(
            DependencyStatus(
                spec=spec,
                status="ok" if reason is None else "incompatible",
                installed_version=found_version,
                resolved_dist=found_dist,
                mismatch_reason=reason,
            )
        )

    return results


def is_opencv_version_compatible(
    version: str, specifier: str = OPENCV_VERSION_SPECIFIER
) -> bool:
    """檢查 opencv-python 系列版本是否符合指定版本範圍（預設 >=4.8.0,<6）。"""
    return satisfies_specifier(version, specifier or OPENCV_VERSION_SPECIFIER)


def check_opencv_version_bounds(
    specs: Sequence[DependencySpec] | None = None,
    version_getter: Callable[[str], str] | None = None,
    statuses: Sequence[DependencyStatus] | None = None,
) -> Optional[DependencyStatus]:
    """檢查已安裝的 opencv-python 系列套件是否超出上下界；未安裝或相容時回傳 None。"""
    target_spec: Optional[DependencySpec] = None
    installed_version: Optional[str] = None
    resolved_dist: Optional[str] = None

    if statuses is not None:
        for st in statuses:
            if canonical_package_key(st.spec.name) == "opencv-python":
                target_spec = st.spec
                installed_version = st.installed_version
                resolved_dist = st.resolved_dist
                break

    if target_spec is None and specs is not None:
        for spec in specs:
            if canonical_package_key(spec.name) == "opencv-python":
                target_spec = spec
                break

    if target_spec is None:
        target_spec = DependencySpec(
            name="opencv-python-headless",
            specifier=OPENCV_VERSION_SPECIFIER,
            raw_spec=f"opencv-python-headless{OPENCV_VERSION_SPECIFIER}",
            optional=True,
            description="",
        )

    if installed_version is None and statuses is None:
        getter = version_getter or importlib.metadata.version
        for dist_name in OPENCV_DIST_FAMILY:
            try:
                installed_version = getter(dist_name)
                resolved_dist = dist_name
                break
            except importlib.metadata.PackageNotFoundError:
                continue

    if installed_version is None:
        return None

    effective_specifier = target_spec.specifier or OPENCV_VERSION_SPECIFIER
    reason = classify_specifier_mismatch(installed_version, effective_specifier)
    if reason is None:
        return None

    return DependencyStatus(
        spec=target_spec,
        status="incompatible",
        installed_version=installed_version,
        resolved_dist=resolved_dist or target_spec.name,
        mismatch_reason=reason,
    )


def get_default_settings_path() -> str:
    """取得設定檔 settings.json 的絕對路徑（不依賴 PyQt6）。"""
    if os.path.isabs(SETTINGS_FILE):
        return SETTINGS_FILE
    return os.path.join(PROJECT_ROOT, SETTINGS_FILE)


def _read_settings_dict(settings_path: str | None = None) -> dict:
    """讀取 settings.json 為 dict；不存在或異常時回傳空 dict。"""
    target = settings_path or get_default_settings_path()
    if not os.path.exists(target):
        return {}
    try:
        with open(target, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _write_settings_updates(updates: dict, settings_path: str | None = None) -> None:
    """保留既有設定欄位並將 updates 合併寫入 settings.json。"""
    target = settings_path or get_default_settings_path()
    data = _read_settings_dict(target)
    data.update(updates)
    try:
        parent = os.path.dirname(target)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(target, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=4)
    except Exception as exc:
        print(f"Error saving bootstrap preference: {exc}")


def _read_bool_setting(key: str, settings_path: str | None = None) -> bool:
    val = _read_settings_dict(settings_path).get(key, False)
    return isinstance(val, bool) and val


def _write_bool_setting(
    key: str, value: bool, settings_path: str | None = None
) -> None:
    _write_settings_updates({key: bool(value)}, settings_path)


def read_suppress_optional_prompt(settings_path: str | None = None) -> bool:
    """讀取是否抑制選用套件未安裝提示之設定。"""
    return _read_bool_setting("suppress_optional_dep_prompt", settings_path)


def write_suppress_optional_prompt(
    value: bool, settings_path: str | None = None
) -> None:
    """寫入 suppress_optional_dep_prompt 至 settings.json。"""
    _write_bool_setting("suppress_optional_dep_prompt", value, settings_path)


def read_suppress_opencv_version_prompt(settings_path: str | None = None) -> bool:
    """讀取舊版 opencv-python 版本警告抑制旗標（相容保留）。"""
    return _read_bool_setting("suppress_opencv_version_prompt", settings_path)


def write_suppress_opencv_version_prompt(
    value: bool, settings_path: str | None = None
) -> None:
    """寫入舊版 opencv-python 版本警告抑制旗標（相容保留）。"""
    _write_bool_setting("suppress_opencv_version_prompt", value, settings_path)


def _normalize_suppressed_map(raw: object) -> dict[str, str]:
    if not isinstance(raw, dict):
        return {}
    result: dict[str, str] = {}
    for k, v in raw.items():
        if isinstance(k, str) and isinstance(v, str):
            nk = canonical_package_key(k)
            nv = v.strip()
            if nk and nv:
                result[nk] = nv
    return result


def read_suppressed_version_warnings(settings_path: str | None = None) -> dict[str, str]:
    """讀取各套件已抑制的版本警告指紋映射。"""
    data = _read_settings_dict(settings_path)
    return _normalize_suppressed_map(data.get("suppressed_version_warnings"))


def write_suppressed_version_warnings(
    mapping: dict[str, str], settings_path: str | None = None
) -> None:
    """寫入各套件已抑制的版本警告指紋映射。"""
    _write_settings_updates(
        {"suppressed_version_warnings": _normalize_suppressed_map(mapping)},
        settings_path,
    )


def record_suppressed_version_warnings(
    statuses: Sequence[DependencyStatus], settings_path: str | None = None
) -> None:
    """合併記錄指定不符套件的版本警告指紋至 settings.json。"""
    if not statuses:
        return
    current = read_suppressed_version_warnings(settings_path)
    for st in statuses:
        key = canonical_package_key(st.spec.name)
        current[key] = make_version_warning_fingerprint(st)
    write_suppressed_version_warnings(current, settings_path)


def is_version_warning_suppressed(
    status: DependencyStatus,
    suppressed_map: dict[str, str],
    legacy_opencv_suppressed: bool = False,
    has_new_field: bool = True,
) -> bool:
    """判斷單一套件的版本警告是否已被目前指紋（或舊版旗標）抑制。"""
    key = canonical_package_key(status.spec.name)
    fp = make_version_warning_fingerprint(status)
    if key in suppressed_map:
        return suppressed_map[key] == fp
    if not has_new_field and legacy_opencv_suppressed and key == "opencv-python":
        return True
    return False


def clear_all_bootstrap_suppressions(settings_path: str | None = None) -> None:
    """重設所有啟動套件檢查的不再提醒設定。"""
    _write_settings_updates(
        {
            "suppress_optional_dep_prompt": False,
            "suppress_opencv_version_prompt": False,
            "suppressed_version_warnings": {},
        },
        settings_path,
    )


def resolve_pip_python(executable: str | None = None) -> str:
    """若由 pythonw.exe 啟動，轉換為同目錄的 python.exe 以利安全執行 pip。"""
    exe = executable or sys.executable
    dirname, basename = os.path.split(exe)
    if basename.lower() == "pythonw.exe":
        candidate = os.path.join(dirname, "python.exe")
        if os.path.exists(candidate):
            return candidate
    return exe


def _is_virtualenv() -> bool:
    return sys.prefix != getattr(sys, "base_prefix", sys.prefix) or bool(
        os.environ.get("VIRTUAL_ENV") or os.environ.get("CONDA_PREFIX")
    )


def detect_python_environment(
    python_exe: str | None = None,
    project_root: str | None = None,
) -> PythonEnvironmentInfo:
    """偵測目前 Python 執行環境為專案 venv、一般虛擬環境或系統全域環境。"""
    exe = resolve_pip_python(python_exe)
    root = os.path.abspath(project_root or PROJECT_ROOT)
    in_venv = _is_virtualenv()
    env_path = os.path.abspath(sys.prefix) if in_venv else os.path.dirname(exe)

    if in_venv:
        try:
            if os.path.commonpath([env_path, root]) == root:
                return PythonEnvironmentInfo(
                    python_exe=exe,
                    is_virtualenv=True,
                    env_kind="project_venv",
                    env_path=env_path,
                )
        except ValueError:
            pass
        return PythonEnvironmentInfo(
            python_exe=exe,
            is_virtualenv=True,
            env_kind="virtualenv",
            env_path=env_path,
        )

    return PythonEnvironmentInfo(
        python_exe=exe,
        is_virtualenv=False,
        env_kind="global",
        env_path=env_path,
    )


def build_pip_command(
    specs: Sequence[DependencySpec],
    python_exe: str | None = None,
    user_install: bool = False,
) -> list[str]:
    """組裝 pip install 命令參數清單。"""
    exe = resolve_pip_python(python_exe)
    cmd = [exe, "-m", "pip", "install"]
    if user_install:
        cmd.append("--user")
    for spec in specs:
        cmd.append(spec.raw_spec)
    return cmd


def _format_cmd_token(token: str) -> str:
    return f'"{token}"' if any(ch in token for ch in "<>=!~ ") else token


def format_manual_command(
    specs: Sequence[DependencySpec],
    python_exe: str | None = None,
) -> str:
    """產生可直接複製貼上至終端機的手動安裝指令字串。"""
    exe = resolve_pip_python(python_exe)
    exe_token = f'"{exe}"' if " " in exe else exe
    pkg_tokens = [_format_cmd_token(s.raw_spec) for s in specs]
    if not pkg_tokens:
        return f"{exe_token} -m pip install -r requirements.txt"
    return f"{exe_token} -m pip install " + " ".join(pkg_tokens)


def format_manual_update_command(
    statuses: Sequence[DependencyStatus],
    python_exe: str | None = None,
) -> str:
    """針對實際安裝的發行版名稱 (resolved_dist) 產生手動版本調整指令。"""
    exe = resolve_pip_python(python_exe)
    exe_token = f'"{exe}"' if " " in exe else exe
    pkg_tokens: list[str] = []
    for st in statuses:
        dist = st.resolved_dist or st.spec.name
        raw = f"{dist}{st.spec.specifier}" if st.spec.specifier else dist
        pkg_tokens.append(_format_cmd_token(raw))
    if not pkg_tokens:
        return f"{exe_token} -m pip install -r requirements.txt"
    return f"{exe_token} -m pip install " + " ".join(pkg_tokens)


def format_venv_setup_commands(python_exe: str | None = None) -> str:
    """產生在專案目錄建立獨立 .venv 並安裝相依套件的建議指令（兩行）。"""
    exe = resolve_pip_python(python_exe)
    exe_token = f'"{exe}"' if " " in exe else exe
    venv_py = (
        r".venv\Scripts\python.exe"
        if os.name == "nt"
        else ".venv/bin/python"
    )
    return f"{exe_token} -m venv .venv\n{venv_py} -m pip install -r requirements.txt"


def _static_impact_fallback(
    specs: Sequence[DependencySpec],
    installed_statuses: Sequence[DependencyStatus] | None = None,
) -> list[tuple[str, str, str]]:
    """dry-run 失敗時的靜態備援檢查（例如安裝 opencv-python* 但已存在不符版 numpy）。"""
    if not installed_statuses:
        return []
    installing_cv = any(canonical_package_key(s.name) == "opencv-python" for s in specs)
    if not installing_cv:
        return []
    impacts: list[tuple[str, str, str]] = []
    for st in installed_statuses:
        if (
            canonical_package_key(st.spec.name) == "numpy"
            and st.is_incompatible
            and st.installed_version
        ):
            impacts.append(
                (st.resolved_dist or st.spec.name, st.installed_version, st.spec.specifier or "unknown")
            )
    return impacts


def inspect_pip_install_impact(
    specs: Sequence[DependencySpec],
    python_exe: str | None = None,
    version_getter: Callable[[str], str] | None = None,
    installed_statuses: Sequence[DependencyStatus] | None = None,
) -> list[tuple[str, str, str]]:
    """以 pip --dry-run --report - 預檢是否會連帶變更任何已安裝套件版本。

    回傳清單元素為 (dist_name, installed_version, target_version)。
    """
    if not specs:
        return []

    exe = resolve_pip_python(python_exe)
    cmd = [exe, "-m", "pip", "install", "--dry-run", "--quiet", "--report", "-"]
    for spec in specs:
        cmd.append(spec.raw_spec)

    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"
    env["PIP_DISABLE_PIP_VERSION_CHECK"] = "1"

    run_kwargs: dict = {
        "capture_output": True,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "env": env,
        "timeout": 45,
    }
    if os.name == "nt":
        run_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

    try:
        completed = subprocess.run(cmd, **run_kwargs)
    except Exception:
        return _static_impact_fallback(specs, installed_statuses)

    if completed.returncode != 0 or not (completed.stdout or "").strip():
        return _static_impact_fallback(specs, installed_statuses)

    try:
        report = json.loads(completed.stdout)
    except (json.JSONDecodeError, ValueError):
        return _static_impact_fallback(specs, installed_statuses)

    install_items = report.get("install") if isinstance(report, dict) else None
    if not isinstance(install_items, list):
        return _static_impact_fallback(specs, installed_statuses)

    getter = version_getter or importlib.metadata.version
    impacts: list[tuple[str, str, str]] = []
    seen_keys: set[str] = set()

    for item in install_items:
        if not isinstance(item, dict):
            continue
        meta = item.get("metadata")
        if not isinstance(meta, dict):
            continue
        name = meta.get("name")
        target_ver = meta.get("version")
        if not isinstance(name, str) or not isinstance(target_ver, str):
            continue

        norm_name = normalize_package_name(name)
        existing_ver: Optional[str] = None
        existing_dist: Optional[str] = None

        try:
            existing_ver = getter(name)
            existing_dist = name
        except importlib.metadata.PackageNotFoundError:
            pass

        if existing_ver is not None and compare_version(existing_ver, target_ver) != 0:
            key = f"{normalize_package_name(existing_dist or name)}->{norm_name}"
            if key not in seen_keys:
                seen_keys.add(key)
                impacts.append((existing_dist or name, existing_ver, target_ver))
            continue

        # 若目標屬於 OpenCV 家族且環境已安裝其他 OpenCV 變體，警示可能覆蓋 cv2/
        if norm_name in OPENCV_DIST_FAMILY:
            for alt in ALTERNATIVE_DIST_NAMES.get(norm_name, ()):
                try:
                    alt_ver = getter(alt)
                except importlib.metadata.PackageNotFoundError:
                    continue
                key = f"{alt}->{norm_name}"
                if key not in seen_keys:
                    seen_keys.add(key)
                    impacts.append((alt, alt_ver, f"{name} {target_ver}"))
                break

    return impacts


def refresh_import_paths() -> None:
    """補充使用者 site-packages 路徑並清除 importlib metadata 快取。"""
    try:
        user_site = site.getusersitepackages()
        if user_site and os.path.isdir(user_site) and user_site not in sys.path:
            site.addsitedir(user_site)
    except Exception:
        pass
    importlib.invalidate_caches()


def _execute_pip_subprocess(
    cmd: list[str],
    on_log: Callable[[str], None] | None = None,
    proc_holder: list | None = None,
) -> tuple[int, list[str]]:
    """執行單次 pip 子行程並即時回報每一行輸出。"""
    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"
    env["PIP_DISABLE_PIP_VERSION_CHECK"] = "1"

    popen_kwargs: dict = {
        "stdout": subprocess.PIPE,
        "stderr": subprocess.STDOUT,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "bufsize": 1,
        "env": env,
    }
    if os.name == "nt":
        popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

    lines: list[str] = []
    proc = subprocess.Popen(cmd, **popen_kwargs)
    if proc_holder is not None:
        proc_holder.clear()
        proc_holder.append(proc)

    try:
        if proc.stdout is not None:
            for line in proc.stdout:
                text_line = line.rstrip("\r\n")
                lines.append(text_line)
                if on_log is not None:
                    on_log(text_line)
        return_code = proc.wait()
    finally:
        if proc_holder is not None:
            proc_holder.clear()

    return return_code, lines


def run_pip_install(
    specs: Sequence[DependencySpec],
    on_log: Callable[[str], None] | None = None,
    proc_holder: list | None = None,
) -> tuple[bool, int]:
    """執行 pip install（僅應傳入 missing 套件），權限不足時自動以 --user 重試。"""
    if not specs:
        return True, 0

    cmd = build_pip_command(specs, user_install=False)
    if on_log is not None:
        on_log(f"> {' '.join(cmd)}")

    try:
        rc, lines = _execute_pip_subprocess(cmd, on_log=on_log, proc_holder=proc_holder)
    except OSError as exc:
        if on_log is not None:
            on_log(t("bootstrap.pip_spawn_error", error=exc))
        return False, -1

    joined_lower = "\n".join(lines).lower()
    if rc != 0 and not _is_virtualenv():
        if any(kw in joined_lower for kw in _PERMISSION_ERROR_KEYWORDS):
            if on_log is not None:
                on_log(t("bootstrap.pip_retry_user"))
            retry_cmd = build_pip_command(specs, user_install=True)
            if on_log is not None:
                on_log(f"> {' '.join(retry_cmd)}")
            try:
                rc, retry_lines = _execute_pip_subprocess(
                    retry_cmd, on_log=on_log, proc_holder=proc_holder
                )
                joined_lower = "\n".join(retry_lines).lower()
            except OSError as exc:
                if on_log is not None:
                    on_log(t("bootstrap.pip_retry_error", error=exc))
                return False, -1

    if rc != 0 and "no module named pip" in joined_lower:
        if on_log is not None:
            exe = resolve_pip_python()
            on_log(t("bootstrap.pip_missing_hint", exe=exe))

    if rc == 0:
        refresh_import_paths()
        return True, 0
    return False, rc


def _format_mismatch_reason_text(reason: Optional[str]) -> str:
    if reason == "too_old":
        return t("bootstrap.reason_too_old")
    if reason == "too_new":
        return t("bootstrap.reason_too_new")
    return t("bootstrap.reason_mismatch")


def _format_impact_lines(impacts: Sequence[tuple[str, str, str]]) -> str:
    return "\n".join(f"• {dist}: {old_ver} → {new_ver}" for dist, old_ver, new_ver in impacts)


def _format_env_banner(env_info: PythonEnvironmentInfo) -> str:
    if env_info.env_kind == "project_venv":
        return t("bootstrap.env_project_venv", path=env_info.env_path)
    if env_info.env_kind == "virtualenv":
        return t("bootstrap.env_virtualenv", path=env_info.env_path)
    return t("bootstrap.env_global", path=env_info.python_exe)


def _optional_dep_description(spec: DependencySpec) -> str:
    norm = canonical_package_key(spec.name)
    if norm in ("numpy", "opencv-python"):
        return t("bootstrap.optional_dep_desc")
    return spec.description


def _incompatible_dep_hint(status: DependencyStatus) -> str:
    if not status.spec.optional:
        return t("bootstrap.incompat_hint_required")
    norm = canonical_package_key(status.spec.name)
    if norm in ("numpy", "opencv-python"):
        return t("bootstrap.incompat_hint_optional_cv")
    return t("bootstrap.incompat_hint_optional")


class TkDependencyDialog:
    """基於 Python 內建 Tkinter 的統一啟動套件檢查視窗（方案 B：只裝不改）。"""

    BG_ROOT = "#0f172a"
    BG_CARD = "#1e293b"
    BG_INPUT = "#0b1220"
    BG_WARN_CARD = "#261c10"
    FG_PRIMARY = "#e2e8f0"
    FG_SECONDARY = "#94a3b8"
    ACCENT_PRIMARY = "#4f46e5"
    ACCENT_PRIMARY_HOVER = "#6366f1"
    BTN_SECONDARY = "#475569"
    BTN_WARNING = "#d97706"
    BTN_WARNING_HOVER = "#f59e0b"
    TAG_REQUIRED = "#ef4444"
    TAG_OPTIONAL = "#f59e0b"
    STATUS_OK = "#22c55e"
    BORDER_COLOR = "#334155"
    BORDER_WARN = "#78350f"

    def __init__(
        self,
        statuses: Sequence[DependencyStatus],
        all_specs: Sequence[DependencySpec],
        settings_path: str | None = None,
        version_getter: Callable[[str], str] | None = None,
        active_missing: Sequence[DependencyStatus] | None = None,
        active_mismatches: Sequence[DependencyStatus] | None = None,
        env_info: PythonEnvironmentInfo | None = None,
        auto_close_ms: int = 1200,
    ) -> None:
        import tkinter as tk
        from tkinter import messagebox, scrolledtext, ttk

        self._tk = tk
        self._ttk = ttk
        self._messagebox = messagebox
        self._scrolledtext = scrolledtext

        self._all_specs = list(all_specs)
        self._statuses = list(statuses)
        self._settings_path = settings_path
        self._version_getter = version_getter
        self._env_info = env_info or detect_python_environment()
        self._auto_close_ms = auto_close_ms

        self._active_missing: list[DependencyStatus] = (
            list(active_missing)
            if active_missing is not None
            else [s for s in self._statuses if s.is_missing]
        )
        self._active_mismatches: list[DependencyStatus] = (
            list(active_mismatches)
            if active_mismatches is not None
            else [s for s in self._statuses if s.is_incompatible]
        )

        self._has_req_missing = any(not s.spec.optional for s in self._active_missing)
        self._has_opt_missing = any(s.spec.optional for s in self._active_missing)
        self._has_req_mismatch = any(not s.spec.optional for s in self._active_mismatches)
        self._has_opt_mismatch = any(s.spec.optional for s in self._active_mismatches)

        self._should_launch = False
        self._is_installing = False
        self._install_completed_ok = False
        self._launch_after_install = False
        self._log_queue: queue.Queue[tuple[str, object]] = queue.Queue()
        self._proc_holder: list = []
        self._auto_close_after_id: Optional[str] = None

        self.root = tk.Tk()
        self.root.title(t("bootstrap.window_title"))
        self.root.configure(bg=self.BG_ROOT)
        self._apply_window_geometry()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.bind("<Escape>", lambda _e: self._on_close())

        ico_path = os.path.join(PROJECT_ROOT, "icons", "app_icon.ico")
        if os.path.exists(ico_path):
            try:
                self.root.iconbitmap(ico_path)
            except Exception:
                pass

        self._check_vars: dict[str, tk.BooleanVar] = {}
        self._variant_vars: dict[str, tk.StringVar] = {}
        self._row_checkbuttons: dict[str, tk.Checkbutton] = {}
        self._row_status_labels: dict[str, tk.Label] = {}
        self._suppress_opt_missing_var = tk.BooleanVar(value=False)
        self._suppress_version_var = tk.BooleanVar(value=False)
        self._manual_cmd_var = tk.StringVar(value="")
        self._venv_cmd_var = tk.StringVar(value=format_venv_setup_commands(self._env_info.python_exe))
        self._update_cmd_var = tk.StringVar(
            value=format_manual_update_command(self._active_mismatches, self._env_info.python_exe)
        )
        self._status_msg_var = tk.StringVar(value="")

        self._build_ui()
        self._update_manual_command()
        self._sync_buttons()
        self._center_window()

    def _apply_window_geometry(self) -> None:
        if self._active_missing and self._active_mismatches:
            self.root.geometry("760x720")
            self.root.minsize(680, 620)
        elif self._active_missing:
            self.root.geometry("720x610")
            self.root.minsize(640, 520)
        else:
            self.root.geometry("660x500")
            self.root.minsize(580, 420)

    def _center_window(self) -> None:
        self.root.update_idletasks()
        w = self.root.winfo_width()
        h = self.root.winfo_height()
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        x = max(0, (sw - w) // 2)
        y = max(0, (sh - h) // 2)
        self.root.geometry(f"{w}x{h}+{x}+{y}")

    def _header_texts(self) -> tuple[str, str]:
        if self._has_req_missing:
            return t("bootstrap.title_required"), t("bootstrap.subtitle_required")
        if self._has_req_mismatch:
            return t("bootstrap.title_req_mismatch"), t("bootstrap.subtitle_req_mismatch")
        if self._active_missing and self._active_mismatches:
            return t("bootstrap.title_opt_mixed"), t("bootstrap.subtitle_opt_mixed")
        if self._active_missing:
            return t("bootstrap.title_optional"), t("bootstrap.subtitle_optional")
        return t("bootstrap.title_opt_mismatch"), t("bootstrap.subtitle_opt_mismatch")

    def _build_ui(self) -> None:
        tk = self._tk
        ttk = self._ttk

        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure(
            "Dark.Horizontal.TProgressbar",
            troughcolor=self.BG_INPUT,
            background=self.ACCENT_PRIMARY,
            bordercolor=self.BORDER_COLOR,
            lightcolor=self.ACCENT_PRIMARY,
            darkcolor=self.ACCENT_PRIMARY,
        )
        style.configure(
            "Dark.TCombobox",
            fieldbackground=self.BG_INPUT,
            background=self.BTN_SECONDARY,
            foreground=self.FG_PRIMARY,
            bordercolor=self.BORDER_COLOR,
            arrowcolor=self.FG_PRIMARY,
        )

        container = tk.Frame(self.root, bg=self.BG_ROOT, padx=18, pady=14)
        container.pack(fill=tk.BOTH, expand=True)

        title_text, subtitle_text = self._header_texts()
        self._title_lbl = tk.Label(
            container,
            text=title_text,
            bg=self.BG_ROOT,
            fg=self.TAG_REQUIRED if (self._has_req_missing or self._has_req_mismatch) else self.FG_PRIMARY,
            font=("Microsoft JhengHei UI", 14, "bold"),
            anchor="w",
        )
        self._title_lbl.pack(fill=tk.X)

        self._subtitle_lbl = tk.Label(
            container,
            text=subtitle_text,
            bg=self.BG_ROOT,
            fg=self.FG_SECONDARY,
            font=("Microsoft JhengHei UI", 9),
            justify="left",
            wraplength=700,
            anchor="w",
            pady=3,
        )
        self._subtitle_lbl.pack(fill=tk.X, pady=(2, 8))

        self._progress_and_log_frame: Optional[tk.Frame] = None
        self._chk_suppress_opt_missing: Optional[tk.Checkbutton] = None
        self._chk_suppress_version: Optional[tk.Checkbutton] = None

        # --- 區塊 A：未安裝套件 ---
        if self._active_missing:
            self._build_missing_section(container)

        # --- 區塊 B：版本相容性警告（唯讀，絕不自動修改） ---
        if self._active_mismatches:
            self._build_mismatch_section(container)

        # --- 抑制選項 ---
        if not self._has_req_missing and self._has_opt_missing:
            self._chk_suppress_opt_missing = tk.Checkbutton(
                container,
                text=t("bootstrap.suppress_prompt"),
                variable=self._suppress_opt_missing_var,
                bg=self.BG_ROOT,
                fg=self.FG_SECONDARY,
                selectcolor=self.BG_INPUT,
                activebackground=self.BG_ROOT,
                activeforeground=self.FG_PRIMARY,
                font=("Microsoft JhengHei UI", 9),
                anchor="w",
            )
            self._chk_suppress_opt_missing.pack(fill=tk.X, pady=(6, 0))

        if self._active_mismatches:
            self._chk_suppress_version = tk.Checkbutton(
                container,
                text=t("bootstrap.suppress_version_prompt"),
                variable=self._suppress_version_var,
                bg=self.BG_ROOT,
                fg=self.FG_SECONDARY,
                selectcolor=self.BG_INPUT,
                activebackground=self.BG_ROOT,
                activeforeground=self.FG_PRIMARY,
                font=("Microsoft JhengHei UI", 9),
                anchor="w",
            )
            if self._has_req_missing:
                self._chk_suppress_version.configure(state=tk.DISABLED)
            self._chk_suppress_version.pack(fill=tk.X, pady=(4, 0))

        # --- 進度條與 Log（僅在有缺失套件區塊時建立） ---
        if self._active_missing:
            log_frame = tk.Frame(container, bg=self.BG_ROOT)
            log_frame.pack(fill=tk.BOTH, expand=True, pady=(8, 0))
            self._progress_and_log_frame = log_frame

            self._progressbar = ttk.Progressbar(
                log_frame,
                mode="indeterminate",
                style="Dark.Horizontal.TProgressbar",
            )
            self._progressbar.pack(fill=tk.X, pady=(0, 6))

            self._log_box = self._scrolledtext.ScrolledText(
                log_frame,
                height=7,
                bg=self.BG_INPUT,
                fg=self.FG_PRIMARY,
                insertbackground=self.FG_PRIMARY,
                relief=tk.FLAT,
                font=("Consolas", 9),
                state=tk.DISABLED,
            )
            self._log_box.pack(fill=tk.BOTH, expand=True)
        else:
            self._progressbar = None
            self._log_box = None

        # --- 底部狀態與按鈕列 ---
        footer = tk.Frame(container, bg=self.BG_ROOT, pady=10)
        footer.pack(fill=tk.X, side=tk.BOTTOM)

        self._status_lbl = tk.Label(
            footer,
            textvariable=self._status_msg_var,
            bg=self.BG_ROOT,
            fg=self.FG_SECONDARY,
            font=("Microsoft JhengHei UI", 9),
            anchor="w",
        )
        self._status_lbl.pack(side=tk.LEFT, fill=tk.X, expand=True)

        self._btn_frame = tk.Frame(footer, bg=self.BG_ROOT)
        self._btn_frame.pack(side=tk.RIGHT)

        self._btn_exit = tk.Button(
            self._btn_frame,
            text=t("bootstrap.btn_exit"),
            command=self._on_exit_clicked,
            bg=self.BTN_SECONDARY,
            fg=self.FG_PRIMARY,
            activebackground="#64748b",
            activeforeground=self.FG_PRIMARY,
            relief=tk.FLAT,
            padx=14,
            pady=6,
            font=("Microsoft JhengHei UI", 9),
            cursor="hand2",
        )
        self._btn_skip = tk.Button(
            self._btn_frame,
            text=t("bootstrap.btn_skip"),
            command=self._on_skip_or_try_clicked,
            bg=self.BTN_SECONDARY,
            fg=self.FG_PRIMARY,
            activebackground="#64748b",
            activeforeground=self.FG_PRIMARY,
            relief=tk.FLAT,
            padx=14,
            pady=6,
            font=("Microsoft JhengHei UI", 9),
            cursor="hand2",
        )
        self._btn_primary = tk.Button(
            self._btn_frame,
            text=t("bootstrap.btn_install"),
            command=self._on_install_clicked,
            bg=self.ACCENT_PRIMARY,
            fg="#ffffff",
            activebackground=self.ACCENT_PRIMARY_HOVER,
            activeforeground="#ffffff",
            disabledforeground="#cbd5e1",
            relief=tk.FLAT,
            padx=16,
            pady=6,
            font=("Microsoft JhengHei UI", 9, "bold"),
            cursor="hand2",
        )

    def _build_missing_section(self, parent) -> None:
        tk = self._tk
        ttk = self._ttk

        tk.Label(
            parent,
            text=t("bootstrap.section_missing"),
            bg=self.BG_ROOT,
            fg=self.FG_PRIMARY,
            font=("Microsoft JhengHei UI", 10, "bold"),
            anchor="w",
        ).pack(fill=tk.X, pady=(2, 3))

        list_card = tk.Frame(
            parent,
            bg=self.BG_CARD,
            highlightbackground=self.BORDER_COLOR,
            highlightthickness=1,
            padx=12,
            pady=8,
        )
        list_card.pack(fill=tk.X)

        for st in self._active_missing:
            spec = st.spec
            var = tk.BooleanVar(value=True)
            self._check_vars[spec.name] = var

            row = tk.Frame(list_card, bg=self.BG_CARD, pady=3)
            row.pack(fill=tk.X)

            chk = tk.Checkbutton(
                row,
                text=spec.raw_spec,
                variable=var,
                bg=self.BG_CARD,
                fg=self.FG_PRIMARY,
                selectcolor=self.BG_INPUT,
                activebackground=self.BG_CARD,
                activeforeground=self.FG_PRIMARY,
                disabledforeground=self.FG_PRIMARY,
                font=("Consolas", 10, "bold"),
                command=self._on_selection_changed,
            )
            if not spec.optional:
                chk.configure(state=tk.DISABLED)
            chk.pack(side=tk.LEFT)
            self._row_checkbuttons[spec.name] = chk

            norm_name = normalize_package_name(spec.name)
            if norm_name in INSTALLABLE_VARIANTS:
                variants = INSTALLABLE_VARIANTS[norm_name]
                v_var = tk.StringVar(value=variants[0])
                self._variant_vars[spec.name] = v_var
                combo = ttk.Combobox(
                    row,
                    textvariable=v_var,
                    values=list(variants),
                    state="readonly",
                    width=24,
                    style="Dark.TCombobox",
                )
                combo.bind("<<ComboboxSelected>>", lambda _e: self._on_selection_changed())
                combo.pack(side=tk.LEFT, padx=(8, 4))

            tag_text = t("bootstrap.tag_required") if not spec.optional else t("bootstrap.tag_optional")
            tag_color = self.TAG_REQUIRED if not spec.optional else self.TAG_OPTIONAL
            tk.Label(
                row,
                text=tag_text,
                bg=self.BG_CARD,
                fg=tag_color,
                font=("Microsoft JhengHei UI", 9, "bold"),
                padx=6,
            ).pack(side=tk.LEFT)

            status_lbl = tk.Label(
                row,
                text=t("bootstrap.status_missing"),
                bg=self.BG_CARD,
                fg=self.FG_SECONDARY,
                font=("Microsoft JhengHei UI", 9),
                anchor="e",
            )
            status_lbl.pack(side=tk.RIGHT)
            self._row_status_labels[spec.name] = status_lbl

            desc_text = _optional_dep_description(spec) if spec.optional else spec.description
            if desc_text:
                tk.Label(
                    list_card,
                    text=f"    {desc_text}",
                    bg=self.BG_CARD,
                    fg=self.FG_SECONDARY,
                    font=("Microsoft JhengHei UI", 8),
                    anchor="w",
                ).pack(fill=tk.X, pady=(0, 2))

        # 手動安裝指令列
        cmd_frame = tk.Frame(parent, bg=self.BG_ROOT, pady=6)
        cmd_frame.pack(fill=tk.X)

        tk.Label(
            cmd_frame,
            text=t("bootstrap.manual_cmd_label"),
            bg=self.BG_ROOT,
            fg=self.FG_SECONDARY,
            font=("Microsoft JhengHei UI", 9),
        ).pack(side=tk.LEFT)

        entry = tk.Entry(
            cmd_frame,
            textvariable=self._manual_cmd_var,
            state="readonly",
            readonlybackground=self.BG_INPUT,
            fg=self.FG_PRIMARY,
            relief=tk.FLAT,
            font=("Consolas", 9),
        )
        entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(4, 8), ipady=3)

        self._btn_copy_install = tk.Button(
            cmd_frame,
            text=t("bootstrap.copy_btn"),
            command=lambda: self._copy_text(self._manual_cmd_var.get(), self._btn_copy_install),
            bg=self.BTN_SECONDARY,
            fg=self.FG_PRIMARY,
            activebackground="#64748b",
            activeforeground=self.FG_PRIMARY,
            relief=tk.FLAT,
            padx=10,
            pady=3,
            font=("Microsoft JhengHei UI", 9),
            cursor="hand2",
        )
        self._btn_copy_install.pack(side=tk.RIGHT)

    def _build_mismatch_section(self, parent) -> None:
        tk = self._tk

        tk.Label(
            parent,
            text=t("bootstrap.section_incompatible"),
            bg=self.BG_ROOT,
            fg=self.TAG_REQUIRED if self._has_req_mismatch else self.TAG_OPTIONAL,
            font=("Microsoft JhengHei UI", 10, "bold"),
            anchor="w",
        ).pack(fill=tk.X, pady=(8, 2))

        card = tk.Frame(
            parent,
            bg=self.BG_WARN_CARD,
            highlightbackground=self.BORDER_WARN,
            highlightthickness=1,
            padx=12,
            pady=8,
        )
        card.pack(fill=tk.X)

        tk.Label(
            card,
            text=_format_env_banner(self._env_info),
            bg=self.BG_WARN_CARD,
            fg=self.FG_PRIMARY,
            font=("Microsoft JhengHei UI", 8, "bold"),
            anchor="w",
        ).pack(fill=tk.X)

        tk.Label(
            card,
            text=t("bootstrap.no_auto_modify_note"),
            bg=self.BG_WARN_CARD,
            fg=self.FG_SECONDARY,
            font=("Microsoft JhengHei UI", 8),
            justify="left",
            wraplength=680,
            anchor="w",
        ).pack(fill=tk.X, pady=(1, 6))

        for st in self._active_mismatches:
            row = tk.Frame(card, bg=self.BG_WARN_CARD, pady=2)
            row.pack(fill=tk.X)

            tag_key = "bootstrap.tag_req_incompat" if not st.spec.optional else "bootstrap.tag_opt_incompat"
            tag_color = self.TAG_REQUIRED if not st.spec.optional else self.TAG_OPTIONAL
            tk.Label(
                row,
                text=t(tag_key),
                bg=self.BG_WARN_CARD,
                fg=tag_color,
                font=("Microsoft JhengHei UI", 9, "bold"),
            ).pack(side=tk.LEFT)

            dist_name = st.resolved_dist or st.spec.name
            tk.Label(
                row,
                text=f" {dist_name} {st.installed_version}",
                bg=self.BG_WARN_CARD,
                fg=self.FG_PRIMARY,
                font=("Consolas", 9, "bold"),
            ).pack(side=tk.LEFT)

            tk.Label(
                row,
                text=t(
                    "bootstrap.status_incompatible",
                    reason=_format_mismatch_reason_text(st.mismatch_reason),
                    specifier=st.spec.specifier,
                ),
                bg=self.BG_WARN_CARD,
                fg=self.FG_SECONDARY,
                font=("Microsoft JhengHei UI", 8),
                anchor="e",
            ).pack(side=tk.RIGHT)

            tk.Label(
                card,
                text=f"    {_incompatible_dep_hint(st)}",
                bg=self.BG_WARN_CARD,
                fg=self.FG_SECONDARY,
                font=("Microsoft JhengHei UI", 8),
                anchor="w",
            ).pack(fill=tk.X, pady=(0, 3))

        # 手動指引 1：建立獨立 venv（建議）
        venv_box = tk.Frame(card, bg=self.BG_WARN_CARD, pady=3)
        venv_box.pack(fill=tk.X)

        venv_hdr = tk.Frame(venv_box, bg=self.BG_WARN_CARD)
        venv_hdr.pack(fill=tk.X)
        tk.Label(
            venv_hdr,
            text=t("bootstrap.venv_cmd_label"),
            bg=self.BG_WARN_CARD,
            fg=self.STATUS_OK,
            font=("Microsoft JhengHei UI", 8, "bold"),
            anchor="w",
        ).pack(side=tk.LEFT)
        self._btn_copy_venv = tk.Button(
            venv_hdr,
            text=t("bootstrap.copy_btn"),
            command=lambda: self._copy_text(self._venv_cmd_var.get(), self._btn_copy_venv),
            bg=self.BTN_SECONDARY,
            fg=self.FG_PRIMARY,
            activebackground="#64748b",
            activeforeground=self.FG_PRIMARY,
            relief=tk.FLAT,
            padx=8,
            pady=1,
            font=("Microsoft JhengHei UI", 8),
            cursor="hand2",
        )
        self._btn_copy_venv.pack(side=tk.RIGHT)

        venv_txt = tk.Text(
            venv_box,
            height=2,
            bg=self.BG_INPUT,
            fg=self.FG_PRIMARY,
            relief=tk.FLAT,
            font=("Consolas", 8),
            padx=6,
            pady=3,
        )
        venv_txt.insert("1.0", self._venv_cmd_var.get())
        venv_txt.configure(state=tk.DISABLED)
        venv_txt.pack(fill=tk.X, pady=(2, 0))

        # 手動指引 2：直接調整目前環境（使用 resolved_dist）
        upd_box = tk.Frame(card, bg=self.BG_WARN_CARD, pady=3)
        upd_box.pack(fill=tk.X)

        upd_hdr = tk.Frame(upd_box, bg=self.BG_WARN_CARD)
        upd_hdr.pack(fill=tk.X)
        tk.Label(
            upd_hdr,
            text=t("bootstrap.update_cmd_label"),
            bg=self.BG_WARN_CARD,
            fg=self.FG_SECONDARY,
            font=("Microsoft JhengHei UI", 8),
            anchor="w",
        ).pack(side=tk.LEFT)
        self._btn_copy_update = tk.Button(
            upd_hdr,
            text=t("bootstrap.copy_btn"),
            command=lambda: self._copy_text(self._update_cmd_var.get(), self._btn_copy_update),
            bg=self.BTN_SECONDARY,
            fg=self.FG_PRIMARY,
            activebackground="#64748b",
            activeforeground=self.FG_PRIMARY,
            relief=tk.FLAT,
            padx=8,
            pady=1,
            font=("Microsoft JhengHei UI", 8),
            cursor="hand2",
        )
        self._btn_copy_update.pack(side=tk.RIGHT)

        upd_entry = tk.Entry(
            upd_box,
            textvariable=self._update_cmd_var,
            state="readonly",
            readonlybackground=self.BG_INPUT,
            fg=self.FG_PRIMARY,
            relief=tk.FLAT,
            font=("Consolas", 8),
        )
        upd_entry.pack(fill=tk.X, pady=(2, 0), ipady=2)

    def _effective_spec_for_install(self, spec: DependencySpec) -> DependencySpec:
        v_var = self._variant_vars.get(spec.name)
        if v_var is None:
            return spec
        chosen_name = v_var.get().strip()
        if not chosen_name or chosen_name == spec.name:
            return spec
        raw = f"{chosen_name}{spec.specifier}" if spec.specifier else chosen_name
        return DependencySpec(
            name=chosen_name,
            specifier=spec.specifier,
            raw_spec=raw,
            optional=spec.optional,
            description=spec.description,
        )

    def _selected_specs(self) -> list[DependencySpec]:
        result: list[DependencySpec] = []
        for st in self._active_missing:
            var = self._check_vars.get(st.spec.name)
            if var is not None and var.get():
                result.append(self._effective_spec_for_install(st.spec))
        return result

    def _on_selection_changed(self) -> None:
        for st in self._active_missing:
            chk = self._row_checkbuttons.get(st.spec.name)
            if chk is not None and st.spec.name in self._variant_vars:
                chk.configure(text=self._effective_spec_for_install(st.spec).raw_spec)
        self._update_manual_command()
        self._sync_buttons()

    def _update_manual_command(self) -> None:
        selected = self._selected_specs()
        self._manual_cmd_var.set(format_manual_command(selected, self._env_info.python_exe))

    def _sync_buttons(self) -> None:
        tk = self._tk
        for widget in (self._btn_exit, self._btn_skip, self._btn_primary):
            widget.pack_forget()

        if self._chk_suppress_version is not None:
            self._chk_suppress_version.configure(
                state=self._tk.DISABLED if self._has_req_missing else self._tk.NORMAL
            )

        if self._install_completed_ok and not self._active_mismatches:
            self._btn_primary.configure(
                text=t("bootstrap.btn_launch"),
                state=self._tk.NORMAL,
                command=self._launch_now,
                bg=self.STATUS_OK,
            )
            self._btn_primary.pack(side=tk.RIGHT)
            return

        if self._is_installing:
            self._btn_primary.configure(
                text=t("bootstrap.btn_installing"),
                state=self._tk.DISABLED,
                bg=self.ACCENT_PRIMARY,
            )
            self._btn_exit.configure(state=self._tk.NORMAL)
            self._btn_exit.pack(side=tk.RIGHT, padx=(8, 0))
            self._btn_primary.pack(side=tk.RIGHT)
            return

        selected = self._selected_specs()
        has_selected = bool(selected) and not self._install_completed_ok

        # 模式 1：含必要未安裝
        if self._has_req_missing:
            self._btn_exit.configure(text=t("bootstrap.btn_exit"))
            self._btn_primary.configure(
                text=t("bootstrap.btn_install"),
                state=self._tk.NORMAL if has_selected else self._tk.DISABLED,
                command=self._on_install_clicked,
                bg=self.ACCENT_PRIMARY,
            )
            self._btn_exit.pack(side=tk.RIGHT, padx=(8, 0))
            self._btn_primary.pack(side=tk.RIGHT)
            return

        # 模式 2：無必要缺失，但含必要版本不符
        if self._has_req_mismatch:
            self._btn_exit.configure(text=t("bootstrap.btn_exit"))
            if has_selected:
                self._btn_skip.configure(
                    text=t("bootstrap.btn_skip_try_req"),
                    bg=self.BTN_WARNING,
                    activebackground=self.BTN_WARNING_HOVER,
                    fg="#ffffff",
                )
                self._btn_primary.configure(
                    text=t("bootstrap.btn_install_missing"),
                    state=self._tk.NORMAL,
                    command=self._on_install_clicked,
                    bg=self.ACCENT_PRIMARY,
                )
                self._btn_exit.pack(side=tk.RIGHT, padx=(8, 0))
                self._btn_skip.pack(side=tk.RIGHT, padx=(8, 0))
                self._btn_primary.pack(side=tk.RIGHT)
            else:
                self._btn_primary.configure(
                    text=t("bootstrap.btn_try_req"),
                    state=self._tk.NORMAL,
                    command=self._on_skip_or_try_clicked,
                    bg=self.BTN_WARNING,
                )
                self._btn_exit.pack(side=tk.RIGHT, padx=(8, 0))
                self._btn_primary.pack(side=tk.RIGHT)
                # 防止誤按 Enter 強制啟動不相容必要套件
                self._btn_exit.focus_set()
            return

        # 模式 3：僅選用未安裝
        if not self._active_mismatches:
            self._btn_skip.configure(
                text=t("bootstrap.btn_skip"),
                bg=self.BTN_SECONDARY,
                activebackground="#64748b",
                fg=self.FG_PRIMARY,
            )
            self._btn_primary.configure(
                text=t("bootstrap.btn_install"),
                state=self._tk.NORMAL if has_selected else self._tk.DISABLED,
                command=self._on_install_clicked,
                bg=self.ACCENT_PRIMARY,
            )
            self._btn_skip.pack(side=tk.RIGHT, padx=(8, 0))
            self._btn_primary.pack(side=tk.RIGHT)
            return

        # 模式 4：無必要異常，含選用版本不符
        self._btn_exit.configure(text=t("bootstrap.btn_exit"))
        if has_selected:
            self._btn_skip.configure(
                text=t("bootstrap.btn_skip_try_opt"),
                bg=self.BTN_SECONDARY,
                activebackground="#64748b",
                fg=self.FG_PRIMARY,
            )
            self._btn_primary.configure(
                text=t("bootstrap.btn_install_and_launch"),
                state=self._tk.NORMAL,
                command=self._on_install_clicked,
                bg=self.ACCENT_PRIMARY,
            )
            self._btn_exit.pack(side=tk.RIGHT, padx=(8, 0))
            self._btn_skip.pack(side=tk.RIGHT, padx=(8, 0))
            self._btn_primary.pack(side=tk.RIGHT)
        else:
            self._btn_primary.configure(
                text=t("bootstrap.btn_try_opt"),
                state=self._tk.NORMAL,
                command=self._on_skip_or_try_clicked,
                bg=self.ACCENT_PRIMARY,
            )
            self._btn_exit.pack(side=tk.RIGHT, padx=(8, 0))
            self._btn_primary.pack(side=tk.RIGHT)

    def _copy_text(self, text: str, button) -> None:
        if not text:
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        button.configure(text=t("bootstrap.copied_btn"))
        self.root.after(1500, lambda: button.configure(text=t("bootstrap.copy_btn")))

    def _append_log(self, text: str) -> None:
        if self._log_box is None:
            return
        self._log_box.configure(state=self._tk.NORMAL)
        self._log_box.insert(self._tk.END, text + "\n")
        self._log_box.see(self._tk.END)
        self._log_box.configure(state=self._tk.DISABLED)

    def _on_install_clicked(self) -> None:
        specs = self._selected_specs()
        if not specs or self._is_installing:
            return

        self._is_installing = True
        self._status_lbl.configure(fg=self.FG_SECONDARY)
        self._status_msg_var.set(t("bootstrap.status_checking_impact"))
        self._sync_buttons()
        if self._progressbar is not None:
            self._progressbar.start(12)

        def _precheck_worker() -> None:
            impacts = inspect_pip_install_impact(
                specs,
                python_exe=self._env_info.python_exe,
                version_getter=self._version_getter,
                installed_statuses=self._active_mismatches,
            )
            self._log_queue.put(("precheck_done", (specs, impacts)))

        threading.Thread(target=_precheck_worker, daemon=True).start()
        self.root.after(60, self._poll_install_queue)

    def _start_pip_worker(self, specs: list[DependencySpec]) -> None:
        self._status_lbl.configure(fg=self.FG_SECONDARY)
        self._status_msg_var.set(t("bootstrap.status_installing"))

        def _worker() -> None:
            ok, rc = run_pip_install(
                specs,
                on_log=lambda line: self._log_queue.put(("log", line)),
                proc_holder=self._proc_holder,
            )
            self._log_queue.put(("done", (ok, rc)))

        threading.Thread(target=_worker, daemon=True).start()
        self.root.after(60, self._poll_install_queue)

    def _poll_install_queue(self) -> None:
        while True:
            try:
                kind, payload = self._log_queue.get_nowait()
            except queue.Empty:
                break

            if kind == "precheck_done":
                specs, impacts = payload  # type: ignore[misc]
                if impacts:
                    detail = _format_impact_lines(impacts)
                    confirmed = self._messagebox.askyesno(
                        t("bootstrap.impact_confirm_title"),
                        t("bootstrap.impact_confirm_body", details=detail),
                        parent=self.root,
                    )
                    if not confirmed:
                        self._is_installing = False
                        if self._progressbar is not None:
                            self._progressbar.stop()
                        self._status_msg_var.set(t("bootstrap.status_install_cancelled"))
                        self._append_log(t("bootstrap.log_impact_cancelled"))
                        self._sync_buttons()
                        return
                    self._append_log(t("bootstrap.log_impact_confirmed", details=detail))
                self._start_pip_worker(specs)
                return
            if kind == "log":
                self._append_log(str(payload))
            elif kind == "done":
                ok, rc = payload  # type: ignore[misc]
                self._on_install_finished(bool(ok), int(rc))
                return

        if self._is_installing:
            self.root.after(60, self._poll_install_queue)

    def _on_install_finished(self, ok: bool, return_code: int) -> None:
        self._is_installing = False
        if self._progressbar is not None:
            self._progressbar.stop()

        updated_statuses = check_dependencies(
            self._all_specs, version_getter=self._version_getter
        )
        still_req_missing = any(st.is_missing and (not st.spec.optional) for st in updated_statuses)
        still_any_missing = any(st.is_missing for st in updated_statuses)

        for st in updated_statuses:
            lbl = self._row_status_labels.get(st.spec.name)
            if lbl is None:
                continue
            if st.is_satisfied:
                lbl.configure(
                    text=t("bootstrap.status_ok", installed=st.installed_version),
                    fg=self.STATUS_OK,
                )
            elif st.is_missing:
                lbl.configure(text=t("bootstrap.status_missing"), fg=self.FG_SECONDARY)
            else:
                lbl.configure(
                    text=t(
                        "bootstrap.status_incompatible",
                        reason=_format_mismatch_reason_text(st.mismatch_reason),
                        specifier=st.spec.specifier,
                    ),
                    fg=self.TAG_OPTIONAL,
                )

        if ok and not still_req_missing:
            self._install_completed_ok = True
            self._has_req_missing = False
            self._status_lbl.configure(fg=self.STATUS_OK)
            if self._active_mismatches:
                # 仍有未確認的版本相容性警告：不自動關閉，改切換至確認啟動模式
                self._status_msg_var.set(t("bootstrap.status_done_review_warning"))
                self._append_log(t("bootstrap.log_done_review_warning"))
                self._sync_buttons()
                return

            if not still_any_missing:
                self._status_msg_var.set(t("bootstrap.status_done_all"))
            else:
                self._status_msg_var.set(t("bootstrap.status_done_required"))
            self._append_log(t("bootstrap.log_done"))
            self._sync_buttons()
            self._auto_close_after_id = self.root.after(
                self._auto_close_ms, self._launch_now
            )
            return

        self._status_lbl.configure(fg=self.TAG_REQUIRED)
        if still_req_missing and ok:
            self._status_msg_var.set(t("bootstrap.status_req_mismatch"))
        else:
            self._status_msg_var.set(t("bootstrap.status_install_failed", rc=return_code))
        self._sync_buttons()
        self._btn_primary.configure(text=t("bootstrap.btn_retry"))

    def _persist_selected_suppressions_on_continue(self) -> None:
        if (
            not self._has_req_missing
            and self._has_opt_missing
            and self._suppress_opt_missing_var.get()
        ):
            write_suppress_optional_prompt(True, self._settings_path)
        if self._active_mismatches and self._suppress_version_var.get():
            record_suppressed_version_warnings(self._active_mismatches, self._settings_path)

    def _launch_now(self) -> None:
        if self._auto_close_after_id is not None:
            try:
                self.root.after_cancel(self._auto_close_after_id)
            except Exception:
                pass
            self._auto_close_after_id = None
        if self._active_mismatches and self._suppress_version_var.get():
            record_suppressed_version_warnings(self._active_mismatches, self._settings_path)
        self._should_launch = True
        self.root.destroy()

    def _on_skip_or_try_clicked(self) -> None:
        if self._has_req_missing:
            return
        self._persist_selected_suppressions_on_continue()
        self._should_launch = True
        self._terminate_active_proc()
        self.root.destroy()

    def _on_exit_clicked(self) -> None:
        self._should_launch = False
        self._terminate_active_proc()
        self.root.destroy()

    def _on_close(self) -> None:
        if self._auto_close_after_id is not None:
            try:
                self.root.after_cancel(self._auto_close_after_id)
            except Exception:
                pass
        self._terminate_active_proc()
        if not (self._install_completed_ok and not self._active_mismatches):
            self._should_launch = False
        self.root.destroy()

    def _terminate_active_proc(self) -> None:
        for proc in list(self._proc_holder):
            try:
                if proc.poll() is None:
                    proc.terminate()
            except Exception:
                pass

    def run(self) -> bool:
        self.root.mainloop()
        return self._should_launch


def _run_tk_dialog(
    statuses: Sequence[DependencyStatus],
    all_specs: Sequence[DependencySpec],
    settings_path: str | None = None,
    version_getter: Callable[[str], str] | None = None,
    active_missing: Sequence[DependencyStatus] | None = None,
    active_mismatches: Sequence[DependencyStatus] | None = None,
    env_info: PythonEnvironmentInfo | None = None,
) -> bool:
    dialog = TkDependencyDialog(
        statuses=statuses,
        all_specs=all_specs,
        settings_path=settings_path,
        version_getter=version_getter,
        active_missing=active_missing,
        active_mismatches=active_mismatches,
        env_info=env_info,
    )
    return dialog.run()


def _run_cli_prompt(
    statuses: Sequence[DependencyStatus],
    all_specs: Sequence[DependencySpec],
    settings_path: str | None = None,
    version_getter: Callable[[str], str] | None = None,
    active_missing: Sequence[DependencyStatus] | None = None,
    active_mismatches: Sequence[DependencyStatus] | None = None,
    env_info: PythonEnvironmentInfo | None = None,
) -> bool:
    """無 GUI 時透過互動式終端機引導（方案 B：僅安裝缺失，不自動修改現存套件）。"""
    missing = list(active_missing) if active_missing is not None else [s for s in statuses if s.is_missing]
    mismatches = (
        list(active_mismatches) if active_mismatches is not None else [s for s in statuses if s.is_incompatible]
    )
    env = env_info or detect_python_environment()
    has_req_missing = any(not s.spec.optional for s in missing)

    print(t("bootstrap.cli_header"))

    if missing:
        print(t("bootstrap.section_missing"))
        for st in missing:
            tag = t("bootstrap.cli_tag_required") if not st.spec.optional else t("bootstrap.cli_tag_optional")
            print(f"  - [{tag}] {st.spec.raw_spec} ({t('bootstrap.status_missing')})")

    if mismatches:
        print(t("bootstrap.section_incompatible"))
        print(f"  {_format_env_banner(env)}")
        print(f"  {t('bootstrap.no_auto_modify_note')}")
        for st in mismatches:
            tag = t("bootstrap.cli_tag_required") if not st.spec.optional else t("bootstrap.cli_tag_optional")
            dist = st.resolved_dist or st.spec.name
            print(
                f"  - [{tag}] {dist} {st.installed_version} "
                f"({t('bootstrap.cli_status_incompatible', reason=_format_mismatch_reason_text(st.mismatch_reason), specifier=st.spec.specifier)})"
            )
        print(f"\n  {t('bootstrap.venv_cmd_label')}\n{format_venv_setup_commands(env.python_exe)}")
        print(f"  {t('bootstrap.update_cmd_label')}\n  {format_manual_update_command(mismatches, env.python_exe)}")

    # 1. 先處理未安裝套件
    if missing:
        specs = [s.spec for s in missing]
        if has_req_missing:
            ans = input(t("bootstrap.cli_prompt_required")).strip().lower()
            if ans not in ("", "y", "yes"):
                print(t("bootstrap.cli_manual_hint", cmd=format_manual_command(specs, env.python_exe)))
                return False
            do_install = True
        else:
            ans = input(t("bootstrap.cli_prompt_optional")).strip().lower()
            if ans in ("", "s"):
                do_install = False
            elif ans == "n":
                write_suppress_optional_prompt(True, settings_path)
                do_install = False
            elif ans == "i":
                do_install = True
            else:
                return False

        if do_install:
            impacts = inspect_pip_install_impact(
                specs,
                python_exe=env.python_exe,
                version_getter=version_getter,
                installed_statuses=mismatches,
            )
            if impacts:
                print(t("bootstrap.impact_confirm_body", details=_format_impact_lines(impacts)))
                confirm = input(t("bootstrap.cli_confirm_impact")).strip().lower()
                if confirm not in ("y", "yes"):
                    print(t("bootstrap.status_install_cancelled"))
                    if has_req_missing:
                        return False
                else:
                    ok, _ = run_pip_install(specs, on_log=print)
                    if not ok and has_req_missing:
                        return False
            else:
                ok, _ = run_pip_install(specs, on_log=print)
                if not ok and has_req_missing:
                    return False

            rechecked = check_dependencies(all_specs, version_getter=version_getter)
            if any(s.is_missing and (not s.spec.optional) for s in rechecked):
                return False

    # 2. 再確認版本不符警告（絕不自動更新）
    if mismatches:
        ans = input(t("bootstrap.cli_prompt_incompatible")).strip().lower()
        if ans == "t":
            return True
        if ans == "n":
            record_suppressed_version_warnings(mismatches, settings_path)
            return True
        return False

    return True


def _run_windows_messagebox(
    statuses: Sequence[DependencyStatus],
    all_specs: Sequence[DependencySpec],
    settings_path: str | None = None,
    version_getter: Callable[[str], str] | None = None,
    active_missing: Sequence[DependencyStatus] | None = None,
    active_mismatches: Sequence[DependencyStatus] | None = None,
    env_info: PythonEnvironmentInfo | None = None,
) -> bool:
    """無 tkinter 且無終端機時（如 pythonw.exe），改用 Windows 原生 MessageBoxW（方案 B）。"""
    missing = list(active_missing) if active_missing is not None else [s for s in statuses if s.is_missing]
    mismatches = (
        list(active_mismatches) if active_mismatches is not None else [s for s in statuses if s.is_incompatible]
    )
    env = env_info or detect_python_environment()
    has_req_missing = any(not s.spec.optional for s in missing)
    user32 = ctypes.windll.user32

    if missing:
        specs = [s.spec for s in missing]
        lines = [t("bootstrap.win_msg_header")]
        for st in missing:
            tag = t("bootstrap.tag_required") if not st.spec.optional else t("bootstrap.tag_optional")
            lines.append(f"• {tag} {st.spec.raw_spec}")
        lines.append(t("bootstrap.win_msg_manual", cmd=format_manual_command(specs, env.python_exe)))
        if has_req_missing:
            lines.append(t("bootstrap.win_msg_ask_required"))
            flags = 0x00000004 | 0x00000030  # MB_YESNO | MB_ICONWARNING
        else:
            lines.append(t("bootstrap.win_msg_ask_optional"))
            flags = 0x00000003 | 0x00000040  # MB_YESNOCANCEL | MB_ICONINFORMATION

        choice = user32.MessageBoxW(0, "\n".join(lines), t("bootstrap.window_title"), flags)
        if choice == 6:  # IDYES
            impacts = inspect_pip_install_impact(
                specs,
                python_exe=env.python_exe,
                version_getter=version_getter,
                installed_statuses=mismatches,
            )
            proceed = True
            if impacts:
                confirm = user32.MessageBoxW(
                    0,
                    t("bootstrap.impact_confirm_body", details=_format_impact_lines(impacts)),
                    t("bootstrap.impact_confirm_title"),
                    0x00000004 | 0x00000030,
                )
                proceed = confirm == 6
            if not proceed:
                if has_req_missing:
                    return False
            else:
                ok, _ = run_pip_install(specs)
                rechecked = check_dependencies(all_specs, version_getter=version_getter)
                still_req = any(s.is_missing and (not s.spec.optional) for s in rechecked)
                if not ok or still_req:
                    user32.MessageBoxW(
                        0,
                        t(
                            "bootstrap.win_msg_fail_body",
                            cmd=format_manual_command(specs, env.python_exe),
                        ),
                        t("bootstrap.win_msg_fail_title"),
                        0x00000010,
                    )
                    if still_req:
                        return False
        elif choice == 7 and not has_req_missing:  # IDNO: 略過安裝
            pass
        else:
            return False

    if mismatches:
        lines = [t("bootstrap.no_auto_modify_note"), ""]
        for st in mismatches:
            tag = t("bootstrap.tag_req_incompat") if not st.spec.optional else t("bootstrap.tag_opt_incompat")
            dist = st.resolved_dist or st.spec.name
            lines.append(
                f"• {tag} {dist} {st.installed_version} "
                f"({_format_mismatch_reason_text(st.mismatch_reason)}, {st.spec.specifier})"
            )
        lines.append("")
        lines.append(t("bootstrap.update_cmd_label"))
        lines.append(format_manual_update_command(mismatches, env.python_exe))
        lines.append("")
        lines.append(t("bootstrap.win_msg_ask_incompatible"))

        choice = user32.MessageBoxW(
            0,
            "\n".join(lines),
            t("bootstrap.window_title"),
            0x00000003 | 0x00000030,  # MB_YESNOCANCEL | MB_ICONWARNING
        )
        if choice == 6:  # IDYES: 嘗試啟動
            return True
        if choice == 7:  # IDNO: 嘗試啟動且對此版本不再提醒
            record_suppressed_version_warnings(mismatches, settings_path)
            return True
        return False

    return True


def _default_ui_runner(
    statuses: Sequence[DependencyStatus],
    all_specs: Sequence[DependencySpec],
    settings_path: str | None = None,
    version_getter: Callable[[str], str] | None = None,
    active_missing: Sequence[DependencyStatus] | None = None,
    active_mismatches: Sequence[DependencyStatus] | None = None,
    env_info: PythonEnvironmentInfo | None = None,
) -> bool:
    """依序嘗試 Tkinter GUI -> 終端機互動 -> Windows MessageBoxW。"""
    try:
        return _run_tk_dialog(
            statuses=statuses,
            all_specs=all_specs,
            settings_path=settings_path,
            version_getter=version_getter,
            active_missing=active_missing,
            active_mismatches=active_mismatches,
            env_info=env_info,
        )
    except Exception:
        pass

    if (
        sys.stdin is not None
        and sys.stdout is not None
        and hasattr(sys.stdin, "isatty")
        and sys.stdin.isatty()
        and sys.stdout.isatty()
    ):
        return _run_cli_prompt(
            statuses=statuses,
            all_specs=all_specs,
            settings_path=settings_path,
            version_getter=version_getter,
            active_missing=active_missing,
            active_mismatches=active_mismatches,
            env_info=env_info,
        )

    if os.name == "nt":
        return _run_windows_messagebox(
            statuses=statuses,
            all_specs=all_specs,
            settings_path=settings_path,
            version_getter=version_getter,
            active_missing=active_missing,
            active_mismatches=active_mismatches,
            env_info=env_info,
        )

    has_req_missing = any(
        s.is_missing and (not s.spec.optional)
        for s in (active_missing if active_missing is not None else statuses)
    )
    return not has_req_missing


def run_startup_dependency_check(
    requirements_path: str | None = None,
    settings_path: str | None = None,
    version_getter: Callable[[str], str] | None = None,
    ui_runner: Callable[..., bool] | None = None,
) -> StartupCheckResult:
    """執行單次啟動前環境檢查，統一處理四類狀態與抑制過濾。"""
    specs = parse_requirements_file(requirements_path)
    statuses = check_dependencies(specs, version_getter=version_getter)
    env_info = detect_python_environment()

    raw_settings = _read_settings_dict(settings_path)
    has_new_field = "suppressed_version_warnings" in raw_settings
    suppressed_map = _normalize_suppressed_map(raw_settings.get("suppressed_version_warnings"))
    legacy_opencv_suppressed = (
        isinstance(raw_settings.get("suppress_opencv_version_prompt"), bool)
        and bool(raw_settings.get("suppress_opencv_version_prompt"))
    )
    suppress_opt_missing = (
        isinstance(raw_settings.get("suppress_optional_dep_prompt"), bool)
        and bool(raw_settings.get("suppress_optional_dep_prompt"))
    )

    req_missing = [s for s in statuses if s.is_missing and (not s.spec.optional)]
    opt_missing = [s for s in statuses if s.is_missing and s.spec.optional]
    all_req_mismatches = [s for s in statuses if s.is_incompatible and (not s.spec.optional)]
    all_opt_mismatches = [s for s in statuses if s.is_incompatible and s.spec.optional]

    active_mismatches = [
        s
        for s in (all_req_mismatches + all_opt_mismatches)
        if not is_version_warning_suppressed(
            s,
            suppressed_map,
            legacy_opencv_suppressed=legacy_opencv_suppressed,
            has_new_field=has_new_field,
        )
    ]

    if req_missing:
        active_missing = req_missing + opt_missing
    elif opt_missing and not suppress_opt_missing:
        active_missing = opt_missing
    else:
        active_missing = []

    if not active_missing and not active_mismatches:
        return StartupCheckResult(
            should_launch=True,
            forced_required_mismatches=tuple(all_req_mismatches),
            statuses=tuple(statuses),
        )

    runner = ui_runner or _default_ui_runner
    should_launch = bool(
        runner(
            statuses=statuses,
            all_specs=specs,
            settings_path=settings_path,
            version_getter=version_getter,
            active_missing=active_missing,
            active_mismatches=active_mismatches,
            env_info=env_info,
        )
    )
    return StartupCheckResult(
        should_launch=should_launch,
        forced_required_mismatches=tuple(all_req_mismatches) if should_launch else (),
        statuses=tuple(statuses),
    )


def ensure_dependencies(
    requirements_path: str | None = None,
    settings_path: str | None = None,
    version_getter: Callable[[str], str] | None = None,
    ui_runner: Callable[..., bool] | None = None,
) -> bool:
    """相容舊介面的啟動前套件檢查包裝函式。"""
    return run_startup_dependency_check(
        requirements_path=requirements_path,
        settings_path=settings_path,
        version_getter=version_getter,
        ui_runner=ui_runner,
    ).should_launch


def show_startup_incompatible_error(
    mismatches: Sequence[DependencyStatus],
    exc: BaseException,
) -> None:
    """使用者對必要套件版本警告選擇強制啟動但載入失敗時的友善錯誤提示。"""
    env = detect_python_environment()
    pkg_lines = "\n".join(
        f"• {st.resolved_dist or st.spec.name} {st.installed_version} ({st.spec.specifier})"
        for st in mismatches
    )
    body = t(
        "bootstrap.forced_launch_error_body",
        packages=pkg_lines,
        error=f"{type(exc).__name__}: {exc}",
        venv_cmd=format_venv_setup_commands(env.python_exe),
        update_cmd=format_manual_update_command(mismatches, env.python_exe),
    )
    title = t("bootstrap.forced_launch_error_title")

    try:
        import tkinter as tk
        from tkinter import messagebox

        root = tk.Tk()
        root.withdraw()
        try:
            messagebox.showerror(title, body, parent=root)
        finally:
            root.destroy()
        return
    except Exception:
        pass

    if os.name == "nt":
        try:
            ctypes.windll.user32.MessageBoxW(0, body, title, 0x00000010)
            return
        except Exception:
            pass

    print(f"\n=== {title} ===\n{body}", file=sys.stderr)
