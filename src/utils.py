import sys
import os
import re
import ctypes
import math
from functools import cmp_to_key
from PyQt6.QtCore import QPointF

# --- 自然排序輔助函式 (與 Windows 檔案總管行為相同) ---
_win_sort_available = False
if sys.platform == 'win32':
    try:
        shlwapi = ctypes.windll.shlwapi
        _StrCmpLogicalW = shlwapi.StrCmpLogicalW
        _StrCmpLogicalW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p]
        _StrCmpLogicalW.restype = ctypes.c_int

        def win_cmp(path1, path2):
            return _StrCmpLogicalW(os.path.basename(path1), os.path.basename(path2))

        natural_sort_key_fn = cmp_to_key(win_cmp)
        _win_sort_available = True
    except Exception as e:
        print(f"Windows natural sort (StrCmpLogicalW) not available, falling back to Python: {e}")

if not _win_sort_available:
    def natural_sort_key_fallback(path):
        basename = os.path.basename(path)
        parts = []
        for text in re.split(r'(\d+)', basename):
            if text.isdigit():
                leading_zeros = len(text) - len(text.lstrip('0'))
                parts.append((1, int(text), -leading_zeros))
            else:
                parts.append((0, text.lower()))
        return parts, basename.lower()

    natural_sort_key_fn = natural_sort_key_fallback


def get_line_abc(p1, p2):
    x1, y1 = p1.x(), p1.y()
    x2, y2 = p2.x(), p2.y()
    if x1 == x2 and y1 == y2:
        y2 = y1 + 1
    A = y2 - y1
    B = x1 - x2
    C = x2 * y1 - x1 * y2
    return A, B, C


def get_line_intersections(A, B, C, W, H):
    points = []
    # 1. Top edge: y = 0 -> A x + C = 0 -> x = -C / A
    if A != 0:
        x = -C / A
        if 0 <= x <= W:
            points.append(QPointF(x, 0))
    # 2. Bottom edge: y = H -> A x + B H + C = 0 -> x = -(B H + C) / A
    if A != 0:
        x = -(B * H + C) / A
        if 0 <= x <= W:
            points.append(QPointF(x, H))
    # 3. Left edge: x = 0 -> B y + C = 0 -> y = -C / B
    if B != 0:
        y = -C / B
        if 0 <= y <= H:
            points.append(QPointF(0, y))
    # 4. Right edge: x = W -> A W + B y + C = 0 -> y = -(A W + C) / B
    if B != 0:
        y = -(A * W + C) / B
        if 0 <= y <= H:
            points.append(QPointF(W, y))

    unique_points = []
    for p in points:
        duplicate = False
        for up in unique_points:
            if abs(up.x() - p.x()) < 1e-5 and abs(up.y() - p.y()) < 1e-5:
                duplicate = True
                break
        if not duplicate:
            unique_points.append(p)
    return unique_points
