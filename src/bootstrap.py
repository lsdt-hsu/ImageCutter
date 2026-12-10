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


ALTERNATIVE_DIST_NAMES: dict[str, tuple[str, ...]] = {
    "opencv-python": ("opencv-python-headless", "opencv-contrib-python"),
}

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
    status: str  # "ok" | "missing" | "outdated"
    installed_version: Optional[str] = None
    resolved_dist: Optional[str] = None

    @property
    def is_satisfied(self) -> bool:
        return self.status == "ok"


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
        specifier=">=1.24.0",
        raw_spec="numpy>=1.24.0",
        optional=True,
        description="近似色區域裁切加速相依（若未安裝將自動降級使用純 Python Fallback）",
    ),
    DependencySpec(
        name="opencv-python",
        specifier=">=4.8.0",
        raw_spec="opencv-python>=4.8.0",
        optional=True,
        description="近似色區域裁切加速相依（若未安裝將自動降級使用純 Python Fallback）",
    ),
)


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

        # 剝離行內註解（保留 # 前的套件規格）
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

    # Fallback：擷取所有連續數字片段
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


def satisfies_specifier(installed: str, specifier: str) -> bool:
    """判斷已安裝版本是否滿足逗號分隔的 PEP 440 版本條件字串。"""
    spec_text = (specifier or "").strip()
    if not spec_text:
        return True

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
                return False
        elif op == "<=":
            if cmp_val > 0:
                return False
        elif op == "==":
            if cmp_val != 0:
                return False
        elif op == "!=":
            if cmp_val == 0:
                return False
        elif op == ">":
            if cmp_val <= 0:
                return False
        elif op == "<":
            if cmp_val >= 0:
                return False
        elif op == "~=":
            if cmp_val < 0:
                return False
            upper = _upper_bound_for_compatible_release(req_ver)
            if compare_version(installed, upper) >= 0:
                return False

    return True


def check_dependencies(
    specs: Sequence[DependencySpec] | None = None,
    version_getter: Callable[[str], str] | None = None,
) -> list[DependencyStatus]:
    """檢查所有套件的安裝狀態與版本需求，回傳 DependencyStatus 清單。"""
    target_specs = list(specs) if specs is not None else parse_requirements_file()
    getter = version_getter or importlib.metadata.version
    results: list[DependencyStatus] = []

    for spec in target_specs:
        candidates = (spec.name,) + ALTERNATIVE_DIST_NAMES.get(spec.name.lower(), ())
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
                )
            )
            continue

        is_ok = satisfies_specifier(found_version, spec.specifier)
        results.append(
            DependencyStatus(
                spec=spec,
                status="ok" if is_ok else "outdated",
                installed_version=found_version,
                resolved_dist=found_dist,
            )
        )

    return results


def get_default_settings_path() -> str:
    """取得設定檔 settings.json 的絕對路徑（不依賴 PyQt6）。"""
    if os.path.isabs(SETTINGS_FILE):
        return SETTINGS_FILE
    return os.path.join(PROJECT_ROOT, SETTINGS_FILE)


def read_suppress_optional_prompt(settings_path: str | None = None) -> bool:
    """讀取是否抑制選用套件啟動提示之設定；檔案不存在或異常時回傳 False。"""
    target = settings_path or get_default_settings_path()
    if not os.path.exists(target):
        return False
    try:
        with open(target, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            val = data.get("suppress_optional_dep_prompt", False)
            return isinstance(val, bool) and val
    except Exception:
        return False
    return False


def write_suppress_optional_prompt(
    value: bool, settings_path: str | None = None
) -> None:
    """保留既有設定欄位並將 suppress_optional_dep_prompt 寫入 settings.json。"""
    target = settings_path or get_default_settings_path()
    data: dict = {}
    if os.path.exists(target):
        try:
            with open(target, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            if isinstance(loaded, dict):
                data = loaded
        except Exception:
            data = {}

    data["suppress_optional_dep_prompt"] = bool(value)
    try:
        parent = os.path.dirname(target)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(target, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=4)
    except Exception as exc:
        print(f"Error saving bootstrap preference: {exc}")


def resolve_pip_python(executable: str | None = None) -> str:
    """若由 pythonw.exe 啟動，轉換為同目錄的 python.exe 以利安全執行 pip。"""
    exe = executable or sys.executable
    dirname, basename = os.path.split(exe)
    if basename.lower() == "pythonw.exe":
        candidate = os.path.join(dirname, "python.exe")
        if os.path.exists(candidate):
            return candidate
    return exe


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


def format_manual_command(
    specs: Sequence[DependencySpec],
    python_exe: str | None = None,
) -> str:
    """產生可直接複製貼上至終端機的手動安裝指令字串。"""
    exe = resolve_pip_python(python_exe)
    exe_token = f'"{exe}"' if " " in exe else exe
    pkg_tokens = [
        f'"{s.raw_spec}"' if any(ch in s.raw_spec for ch in "<>=!~ ") else s.raw_spec
        for s in specs
    ]
    if not pkg_tokens:
        return f"{exe_token} -m pip install -r requirements.txt"
    return f"{exe_token} -m pip install " + " ".join(pkg_tokens)


def refresh_import_paths() -> None:
    """補充使用者 site-packages 路徑並清除 importlib metadata 快取。"""
    try:
        user_site = site.getusersitepackages()
        if user_site and os.path.isdir(user_site) and user_site not in sys.path:
            site.addsitedir(user_site)
    except Exception:
        pass
    importlib.invalidate_caches()


def _is_virtualenv() -> bool:
    return sys.prefix != getattr(sys, "base_prefix", sys.prefix)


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
    """執行 pip install，權限不足時自動以 --user 重試並刷新 import 路徑。"""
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


class TkDependencyDialog:
    """基於 Python 內建 Tkinter 的深色主題套件安裝引導視窗。"""

    BG_ROOT = "#0f172a"
    BG_CARD = "#1e293b"
    BG_INPUT = "#0b1220"
    FG_PRIMARY = "#e2e8f0"
    FG_SECONDARY = "#94a3b8"
    ACCENT_PRIMARY = "#4f46e5"
    ACCENT_PRIMARY_HOVER = "#6366f1"
    BTN_SECONDARY = "#475569"
    TAG_REQUIRED = "#ef4444"
    TAG_OPTIONAL = "#f59e0b"
    STATUS_OK = "#22c55e"
    BORDER_COLOR = "#334155"

    def __init__(
        self,
        statuses: Sequence[DependencyStatus],
        all_specs: Sequence[DependencySpec],
        settings_path: str | None = None,
        version_getter: Callable[[str], str] | None = None,
        auto_close_ms: int = 1200,
    ) -> None:
        import tkinter as tk
        from tkinter import scrolledtext, ttk

        self._tk = tk
        self._ttk = ttk
        self._scrolledtext = scrolledtext

        self._all_specs = list(all_specs)
        self._statuses = list(statuses)
        self._settings_path = settings_path
        self._version_getter = version_getter
        self._auto_close_ms = auto_close_ms

        self._missing_statuses = [s for s in self._statuses if not s.is_satisfied]
        self._has_required_missing = any(
            not s.spec.optional for s in self._missing_statuses
        )

        self._should_launch = False
        self._is_installing = False
        self._install_completed_ok = False
        self._log_queue: queue.Queue[tuple[str, object]] = queue.Queue()
        self._proc_holder: list = []
        self._auto_close_after_id: Optional[str] = None

        self.root = tk.Tk()
        self.root.title(t("bootstrap.window_title"))
        self.root.configure(bg=self.BG_ROOT)
        self.root.geometry("680x560")
        self.root.minsize(600, 480)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        ico_path = os.path.join(PROJECT_ROOT, "icons", "app_icon.ico")
        if os.path.exists(ico_path):
            try:
                self.root.iconbitmap(ico_path)
            except Exception:
                pass

        self._check_vars: dict[str, tk.BooleanVar] = {}
        self._suppress_var = tk.BooleanVar(value=False)
        self._manual_cmd_var = tk.StringVar(value="")
        self._status_msg_var = tk.StringVar(value="")

        self._build_ui()
        self._update_manual_command()
        self._sync_buttons()
        self._center_window()

    def _center_window(self) -> None:
        self.root.update_idletasks()
        w = self.root.winfo_width()
        h = self.root.winfo_height()
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        x = max(0, (sw - w) // 2)
        y = max(0, (sh - h) // 2)
        self.root.geometry(f"{w}x{h}+{x}+{y}")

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

        container = tk.Frame(self.root, bg=self.BG_ROOT, padx=18, pady=16)
        container.pack(fill=tk.BOTH, expand=True)

        # 標題區
        title_text = (
            t("bootstrap.title_required")
            if self._has_required_missing
            else t("bootstrap.title_optional")
        )
        subtitle_text = (
            t("bootstrap.subtitle_required")
            if self._has_required_missing
            else t("bootstrap.subtitle_optional")
        )

        tk.Label(
            container,
            text=title_text,
            bg=self.BG_ROOT,
            fg=self.FG_PRIMARY,
            font=("Microsoft JhengHei UI", 14, "bold"),
            anchor="w",
        ).pack(fill=tk.X)

        tk.Label(
            container,
            text=subtitle_text,
            bg=self.BG_ROOT,
            fg=self.FG_SECONDARY,
            font=("Microsoft JhengHei UI", 9),
            justify="left",
            wraplength=630,
            anchor="w",
            pady=4,
        ).pack(fill=tk.X, pady=(2, 10))

        # 套件清單卡片
        list_card = tk.Frame(
            container,
            bg=self.BG_CARD,
            highlightbackground=self.BORDER_COLOR,
            highlightthickness=1,
            padx=12,
            pady=10,
        )
        list_card.pack(fill=tk.X)

        self._row_status_labels: dict[str, tk.Label] = {}
        for st in self._missing_statuses:
            spec = st.spec
            var = tk.BooleanVar(value=True)
            self._check_vars[spec.name] = var

            row = tk.Frame(list_card, bg=self.BG_CARD, pady=4)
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

            if st.status == "missing":
                status_desc = t("bootstrap.status_missing")
            else:
                status_desc = t(
                    "bootstrap.status_outdated",
                    installed=st.installed_version,
                    specifier=spec.specifier,
                )

            status_lbl = tk.Label(
                row,
                text=status_desc,
                bg=self.BG_CARD,
                fg=self.FG_SECONDARY,
                font=("Microsoft JhengHei UI", 9),
                anchor="e",
            )
            status_lbl.pack(side=tk.RIGHT)
            self._row_status_labels[spec.name] = status_lbl

            if spec.description:
                desc_text = (
                    t("bootstrap.optional_dep_desc")
                    if spec.name.lower() in ("numpy", "opencv-python")
                    else spec.description
                )
                tk.Label(
                    list_card,
                    text=f"    {desc_text}",
                    bg=self.BG_CARD,
                    fg=self.FG_SECONDARY,
                    font=("Microsoft JhengHei UI", 8),
                    anchor="w",
                ).pack(fill=tk.X, pady=(0, 3))

        # 僅選用缺失時顯示「不再提醒」選項
        if not self._has_required_missing:
            tk.Checkbutton(
                container,
                text=t("bootstrap.suppress_prompt"),
                variable=self._suppress_var,
                bg=self.BG_ROOT,
                fg=self.FG_SECONDARY,
                selectcolor=self.BG_INPUT,
                activebackground=self.BG_ROOT,
                activeforeground=self.FG_PRIMARY,
                font=("Microsoft JhengHei UI", 9),
                anchor="w",
            ).pack(fill=tk.X, pady=(8, 0))

        # 手動安裝指令列
        cmd_frame = tk.Frame(container, bg=self.BG_ROOT, pady=8)
        cmd_frame.pack(fill=tk.X)

        tk.Label(
            cmd_frame,
            text=t("bootstrap.manual_cmd_label"),
            bg=self.BG_ROOT,
            fg=self.FG_SECONDARY,
            font=("Microsoft JhengHei UI", 9),
        ).pack(side=tk.LEFT)

        self._cmd_entry = tk.Entry(
            cmd_frame,
            textvariable=self._manual_cmd_var,
            state="readonly",
            readonlybackground=self.BG_INPUT,
            fg=self.FG_PRIMARY,
            relief=tk.FLAT,
            font=("Consolas", 9),
        )
        self._cmd_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(4, 8), ipady=4)

        self._btn_copy = tk.Button(
            cmd_frame,
            text=t("bootstrap.copy_btn"),
            command=self._copy_manual_command,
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
        self._btn_copy.pack(side=tk.RIGHT)

        # 進度條與 Log 區
        self._progressbar = ttk.Progressbar(
            container,
            mode="indeterminate",
            style="Dark.Horizontal.TProgressbar",
        )
        self._progressbar.pack(fill=tk.X, pady=(2, 6))

        self._log_box = self._scrolledtext.ScrolledText(
            container,
            height=9,
            bg=self.BG_INPUT,
            fg=self.FG_PRIMARY,
            insertbackground=self.FG_PRIMARY,
            relief=tk.FLAT,
            font=("Consolas", 9),
            state=tk.DISABLED,
        )
        self._log_box.pack(fill=tk.BOTH, expand=True)

        # 狀態列與底部按鈕
        footer = tk.Frame(container, bg=self.BG_ROOT, pady=10)
        footer.pack(fill=tk.X)

        self._status_lbl = tk.Label(
            footer,
            textvariable=self._status_msg_var,
            bg=self.BG_ROOT,
            fg=self.FG_SECONDARY,
            font=("Microsoft JhengHei UI", 9),
            anchor="w",
        )
        self._status_lbl.pack(side=tk.LEFT, fill=tk.X, expand=True)

        secondary_text = t("bootstrap.btn_skip") if not self._has_required_missing else t("bootstrap.btn_exit")
        self._btn_secondary = tk.Button(
            footer,
            text=secondary_text,
            command=self._on_secondary_clicked,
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
        self._btn_secondary.pack(side=tk.RIGHT, padx=(8, 0))

        self._btn_install = tk.Button(
            footer,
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
        self._btn_install.pack(side=tk.RIGHT)

    def _selected_specs(self) -> list[DependencySpec]:
        return [
            st.spec
            for st in self._missing_statuses
            if self._check_vars[st.spec.name].get()
        ]

    def _on_selection_changed(self) -> None:
        self._update_manual_command()
        self._sync_buttons()

    def _update_manual_command(self) -> None:
        selected = self._selected_specs()
        self._manual_cmd_var.set(format_manual_command(selected))

    def _sync_buttons(self) -> None:
        if self._install_completed_ok:
            self._btn_install.configure(
                text=t("bootstrap.btn_launch"),
                state=self._tk.NORMAL,
                command=self._launch_now,
                bg=self.STATUS_OK,
            )
            return

        if self._is_installing:
            self._btn_install.configure(text=t("bootstrap.btn_installing"), state=self._tk.DISABLED)
            return

        has_selected = bool(self._selected_specs())
        self._btn_install.configure(
            state=self._tk.NORMAL if has_selected else self._tk.DISABLED
        )

    def _copy_manual_command(self) -> None:
        cmd_text = self._manual_cmd_var.get()
        if not cmd_text:
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(cmd_text)
        self._btn_copy.configure(text=t("bootstrap.copied_btn"))
        self.root.after(1500, lambda: self._btn_copy.configure(text=t("bootstrap.copy_btn")))

    def _append_log(self, text: str) -> None:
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
        self._status_msg_var.set(t("bootstrap.status_installing"))
        self._btn_install.configure(text=t("bootstrap.btn_installing"), state=self._tk.DISABLED)
        self._progressbar.start(12)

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
        self._progressbar.stop()

        updated_statuses = check_dependencies(
            self._all_specs, version_getter=self._version_getter
        )
        still_required_missing = any(
            (not st.is_satisfied) and (not st.spec.optional)
            for st in updated_statuses
        )
        still_any_missing = any(not st.is_satisfied for st in updated_statuses)

        for st in updated_statuses:
            lbl = self._row_status_labels.get(st.spec.name)
            if lbl is None:
                continue
            if st.is_satisfied:
                lbl.configure(
                    text=t("bootstrap.status_ok", installed=st.installed_version),
                    fg=self.STATUS_OK,
                )
            elif st.status == "missing":
                lbl.configure(text=t("bootstrap.status_missing"), fg=self.FG_SECONDARY)
            else:
                lbl.configure(
                    text=t(
                        "bootstrap.status_outdated",
                        installed=st.installed_version,
                        specifier=st.spec.specifier,
                    ),
                    fg=self.FG_SECONDARY,
                )

        if ok and not still_required_missing:
            self._install_completed_ok = True
            self._has_required_missing = False
            self._status_lbl.configure(fg=self.STATUS_OK)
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
        if still_required_missing and ok:
            self._status_msg_var.set(t("bootstrap.status_req_mismatch"))
        else:
            self._status_msg_var.set(t("bootstrap.status_install_failed", rc=return_code))
        self._btn_install.configure(text=t("bootstrap.btn_retry"))
        self._sync_buttons()

    def _launch_now(self) -> None:
        if self._auto_close_after_id is not None:
            try:
                self.root.after_cancel(self._auto_close_after_id)
            except Exception:
                pass
            self._auto_close_after_id = None
        self._should_launch = True
        self.root.destroy()

    def _on_secondary_clicked(self) -> None:
        if not self._has_required_missing:
            if self._suppress_var.get():
                write_suppress_optional_prompt(True, self._settings_path)
            self._should_launch = True
        else:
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
        if not self._install_completed_ok:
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
) -> bool:
    dialog = TkDependencyDialog(
        statuses=statuses,
        all_specs=all_specs,
        settings_path=settings_path,
        version_getter=version_getter,
    )
    return dialog.run()


def _run_cli_prompt(
    statuses: Sequence[DependencyStatus],
    all_specs: Sequence[DependencySpec],
    settings_path: str | None = None,
    version_getter: Callable[[str], str] | None = None,
) -> bool:
    """無 GUI 時透過互動式終端機引導使用者安裝。"""
    missing = [s for s in statuses if not s.is_satisfied]
    has_required_missing = any(not s.spec.optional for s in missing)

    print(t("bootstrap.cli_header"))
    for st in missing:
        tag = t("bootstrap.cli_tag_required") if not st.spec.optional else t("bootstrap.cli_tag_optional")
        detail = (
            t("bootstrap.status_missing")
            if st.status == "missing"
            else t(
                "bootstrap.cli_status_outdated",
                installed=st.installed_version,
                specifier=st.spec.specifier,
            )
        )
        print(f"  - [{tag}] {st.spec.raw_spec} ({detail})")

    if has_required_missing:
        ans = input(t("bootstrap.cli_prompt_required")).strip().lower()
        if ans not in ("", "y", "yes"):
            print(t("bootstrap.cli_manual_hint", cmd=format_manual_command([s.spec for s in missing])))
            return False
    else:
        ans = input(t("bootstrap.cli_prompt_optional")).strip().lower()
        if ans in ("", "s"):
            return True
        if ans == "n":
            write_suppress_optional_prompt(True, settings_path)
            return True
        if ans != "i":
            return False

    ok, _ = run_pip_install([s.spec for s in missing], on_log=print)
    if not ok:
        return not has_required_missing

    rechecked = check_dependencies(all_specs, version_getter=version_getter)
    return not any((not s.is_satisfied) and (not s.spec.optional) for s in rechecked)


def _run_windows_messagebox(
    statuses: Sequence[DependencyStatus],
    all_specs: Sequence[DependencySpec],
    settings_path: str | None = None,
    version_getter: Callable[[str], str] | None = None,
) -> bool:
    """無 tkinter 且無終端機時（如 pythonw.exe），改用 Windows 原生 MessageBoxW 引導。"""
    missing = [s for s in statuses if not s.is_satisfied]
    has_required_missing = any(not s.spec.optional for s in missing)

    lines = [t("bootstrap.win_msg_header")]
    for st in missing:
        tag = t("bootstrap.tag_required") if not st.spec.optional else t("bootstrap.tag_optional")
        lines.append(f"• {tag} {st.spec.raw_spec}")
    lines.append(t("bootstrap.win_msg_manual", cmd=format_manual_command([s.spec for s in missing])))

    if has_required_missing:
        lines.append(t("bootstrap.win_msg_ask_required"))
        flags = 0x00000004 | 0x00000030  # MB_YESNO | MB_ICONWARNING
    else:
        lines.append(t("bootstrap.win_msg_ask_optional"))
        flags = 0x00000003 | 0x00000040  # MB_YESNOCANCEL | MB_ICONINFORMATION

    user32 = ctypes.windll.user32
    choice = user32.MessageBoxW(0, "\n".join(lines), t("bootstrap.window_title"), flags)

    if choice == 6:  # IDYES
        ok, _ = run_pip_install([s.spec for s in missing])
        rechecked = check_dependencies(all_specs, version_getter=version_getter)
        still_req = any((not s.is_satisfied) and (not s.spec.optional) for s in rechecked)
        if ok and not still_req:
            return True
        user32.MessageBoxW(
            0,
            t("bootstrap.win_msg_fail_body", cmd=format_manual_command([s.spec for s in missing])),
            t("bootstrap.win_msg_fail_title"),
            0x00000010,
        )
        return not still_req

    if choice == 7 and not has_required_missing:  # IDNO
        return True
    return False


def _default_ui_runner(
    statuses: Sequence[DependencyStatus],
    all_specs: Sequence[DependencySpec],
    settings_path: str | None = None,
    version_getter: Callable[[str], str] | None = None,
) -> bool:
    """依序嘗試 Tkinter GUI -> 終端機互動 -> Windows MessageBoxW。"""
    try:
        return _run_tk_dialog(
            statuses=statuses,
            all_specs=all_specs,
            settings_path=settings_path,
            version_getter=version_getter,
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
        )

    if os.name == "nt":
        return _run_windows_messagebox(
            statuses=statuses,
            all_specs=all_specs,
            settings_path=settings_path,
            version_getter=version_getter,
        )

    return not any((not s.is_satisfied) and (not s.spec.optional) for s in statuses)


def ensure_dependencies(
    requirements_path: str | None = None,
    settings_path: str | None = None,
    version_getter: Callable[[str], str] | None = None,
    ui_runner: Callable[..., bool] | None = None,
) -> bool:
    """啟動前檢查相依套件；若有缺漏則引導安裝或處理選用套件略過。"""
    specs = parse_requirements_file(requirements_path)
    statuses = check_dependencies(specs, version_getter=version_getter)
    missing = [s for s in statuses if not s.is_satisfied]

    if not missing:
        return True

    has_required_missing = any(not s.spec.optional for s in missing)
    if not has_required_missing and read_suppress_optional_prompt(settings_path):
        return True

    runner = ui_runner or _default_ui_runner
    return bool(
        runner(
            statuses=statuses,
            all_specs=specs,
            settings_path=settings_path,
            version_getter=version_getter,
        )
    )
