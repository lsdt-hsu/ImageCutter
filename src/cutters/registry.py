from __future__ import annotations

from typing import Optional

from src.cutters.base import Cutter


class CutterRegistry:
    """集中註冊並管理所有可用的裁切器，保留註冊順序。"""

    def __init__(self):
        self._cutters: dict[str, Cutter] = {}

    def register(self, cutter: Cutter) -> None:
        """註冊一個裁切器 Instance，並驗證 cutter_id 唯一且非空。"""
        if not isinstance(cutter, Cutter):
            raise TypeError(f"Expected Cutter instance, got {type(cutter).__name__}")
        cutter_id = (cutter.cutter_id or "").strip()
        if not cutter_id:
            raise ValueError("Cutter.cutter_id 不可為空。")
        if cutter_id in self._cutters:
            raise ValueError(f"重複註冊裁切器 cutter_id: {cutter_id!r}")
        self._cutters[cutter_id] = cutter

    def get(self, cutter_id: str) -> Optional[Cutter]:
        """依 cutter_id 取得對應裁切器，不存在時回傳 None。"""
        return self._cutters.get(cutter_id)

    def all_cutters(self) -> list[Cutter]:
        """依註冊順序回傳所有裁切器清單。"""
        return list(self._cutters.values())

    def cutter_ids(self) -> list[str]:
        """依註冊順序回傳所有裁切器 ID 清單。"""
        return list(self._cutters.keys())

    def __contains__(self, cutter_id: object) -> bool:
        return cutter_id in self._cutters

    def __len__(self) -> int:
        return len(self._cutters)
