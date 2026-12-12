from __future__ import annotations

from collections import OrderedDict
from collections.abc import Hashable, Iterator
from typing import Optional

from PyQt6.QtCore import QRect
from PyQt6.QtGui import QImage

from src.constants import CANVAS_TILE_CACHE_MAX_BYTES, CANVAS_TILE_SIZE


class CanvasTileCache:
    """畫布分塊合成影像的有界 LRU 快取，嚴格限制記憶體總用量。"""

    def __init__(
        self,
        *,
        tile_size: int = CANVAS_TILE_SIZE,
        max_bytes: int = CANVAS_TILE_CACHE_MAX_BYTES,
    ) -> None:
        self._tile_size = max(1, int(tile_size))
        self._max_bytes = max(0, int(max_bytes))
        self._tiles: OrderedDict[tuple[int, int], QImage] = OrderedDict()
        self._generation_key: Optional[Hashable] = None
        self._total_bytes: int = 0
        self.hits: int = 0
        self.misses: int = 0
        self.evictions: int = 0

    @property
    def tile_size(self) -> int:
        return self._tile_size

    @property
    def max_bytes(self) -> int:
        return self._max_bytes

    @property
    def total_bytes(self) -> int:
        return self._total_bytes

    @property
    def tile_count(self) -> int:
        return len(self._tiles)

    def set_generation(self, key: Hashable) -> bool:
        """設定快取世代鍵；若與先前不同則清空舊快取並回傳 True。"""
        if key != self._generation_key:
            self.clear()
            self._generation_key = key
            return True
        return False

    def get(self, col: int, row: int) -> Optional[QImage]:
        """取得指定格塊快取；命中時更新 LRU 順序。"""
        coord = (int(col), int(row))
        tile = self._tiles.get(coord)
        if tile is None:
            self.misses += 1
            return None
        self._tiles.move_to_end(coord)
        self.hits += 1
        return tile

    def put(self, col: int, row: int, tile: QImage) -> None:
        """存入格塊快取；超過預算上限時依 LRU 順序逐出最舊格塊。"""
        if tile is None or tile.isNull():
            return
        tile_bytes = int(tile.sizeInBytes())
        if tile_bytes <= 0 or tile_bytes > self._max_bytes:
            return

        coord = (int(col), int(row))
        existing = self._tiles.pop(coord, None)
        if existing is not None:
            self._total_bytes -= int(existing.sizeInBytes())

        while self._tiles and (self._total_bytes + tile_bytes) > self._max_bytes:
            _, evicted = self._tiles.popitem(last=False)
            self._total_bytes -= int(evicted.sizeInBytes())
            self.evictions += 1

        self._tiles[coord] = tile
        self._total_bytes += tile_bytes

    def clear(self) -> None:
        """清空所有快取格塊並重設已用記憶體與世代鍵。"""
        self._tiles.clear()
        self._total_bytes = 0
        self._generation_key = None

    def iter_tile_rects(
        self,
        region: QRect,
        bounds_w: int,
        bounds_h: int,
    ) -> Iterator[tuple[int, int, QRect]]:
        """列舉與指定區域重疊的所有格塊 (col, row, tile_rect)。"""
        if bounds_w <= 0 or bounds_h <= 0:
            return
        clipped = region.intersected(QRect(0, 0, bounds_w, bounds_h))
        if clipped.isEmpty():
            return

        ts = self._tile_size
        col_start = clipped.left() // ts
        col_end = clipped.right() // ts
        row_start = clipped.top() // ts
        row_end = clipped.bottom() // ts

        for row in range(row_start, row_end + 1):
            y0 = row * ts
            y1 = min(bounds_h, y0 + ts)
            if y1 <= y0:
                continue
            for col in range(col_start, col_end + 1):
                x0 = col * ts
                x1 = min(bounds_w, x0 + ts)
                if x1 <= x0:
                    continue
                yield col, row, QRect(x0, y0, x1 - x0, y1 - y0)
