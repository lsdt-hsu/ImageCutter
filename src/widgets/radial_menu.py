import math
from typing import Optional
from PyQt6.QtWidgets import QWidget, QToolTip
from PyQt6.QtGui import QPainter, QPainterPath, QColor, QPen, QBrush, QCursor, QPolygonF, QFont
from PyQt6.QtCore import Qt, QEvent, QPoint, QPointF, QRectF, QTimer, pyqtSignal

from src.cutters import create_default_cutter_registry
from src.cutters.base import Cutter
from src.i18n import t


class RadialMenuWidget(QWidget):
    """
    點擊式動態環形選單（標準模式為雙圈環形選單，精簡模式為右鍵兩列浮動圖示工具列）：
    - 標準模式（中心 + 內圈 + 固定 8 格可換頁外圈）：
      - 中心圓：取消關閉
      - 內圈 3 鍵（各 120°）：正上「框選範圍 (`select_box`)」、左下「復原 (`undo`)」、右下「重做 (`redo`)」
      - 外圈固定 8 格（每頁最多 7 個裁切器 + 第 8 格固定為換頁鍵 `next_page`，支援 Tab 換頁；未滿格維持停用空位）
    - 精簡模式（兩列浮動圖示列）：
      - 上列：框選、復原、重做、右側關閉鈕
      - 下列：所有裁切器
    - 點擊 Undo / Redo 不關閉選單，並即時刷新按鈕可用狀態；Tooltip 短延遲顯示以減少穿越干擾。
    """
    action_selected = pyqtSignal(str)

    # 標準雙圈幾何常數
    CENTER_RADIUS = 20
    INNER_RADIUS = CENTER_RADIUS
    INNER_RING_OUTER = 60
    RING_GAP = 4
    OUTER_RING_INNER = 64
    OUTER_RING_OUTER = 110
    OUTER_RADIUS = OUTER_RING_OUTER
    PADDING = 10

    OUTER_SLOT_COUNT = 8
    CUTTERS_PER_PAGE = 7
    TOOLTIP_DELAY_MS = 160

    # 精簡模式兩列浮動工具列幾何常數
    TOOLBAR_BTN_SIZE = 30
    TOOLBAR_BTN_GAP = 4
    TOOLBAR_CARD_PAD = 7
    TOOLBAR_ROW_GAP = 8
    TOOLBAR_SHADOW_PAD = 6
    TOOLBAR_MAX_COLS = 7

    _INNER_COLOR = '#4f46e5'
    _PAGE_COLOR = '#0284c7'
    _OUTER_FALLBACK_COLOR = '#d97706'

    def __init__(self, cutters: Optional[list[Cutter]] = None, parent=None):
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.Popup
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.NoDropShadowWindowHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setMouseTracking(True)

        self._compact_mode = False
        self._center_radius = self.CENTER_RADIUS
        self._inner_radius = self.CENTER_RADIUS
        self._inner_ring_outer = self.INNER_RING_OUTER
        self._outer_ring_inner = self.OUTER_RING_INNER
        self._outer_radius = self.OUTER_RADIUS
        self._padding = self.PADDING
        self._icon_scale = 1.0

        self._cutters: list[Cutter] = []
        self._current_page = 0

        self._hovered_id: Optional[str] = None
        self._disabled_ids: dict[str, str] = {}
        self.inner_sectors: list[dict] = []
        self.outer_sectors: list[dict] = []
        self.sectors: list[dict] = []

        # 精簡模式兩列工具列快取幾何
        self._toolbar_items: list[dict] = []
        self._toolbar_card_rect = QRectF()
        self._toolbar_divider_y = 0.0

        self._tooltip_timer = QTimer(self)
        self._tooltip_timer.setSingleShot(True)
        self._tooltip_timer.setInterval(self.TOOLTIP_DELAY_MS)
        self._tooltip_timer.timeout.connect(self._show_pending_tooltip)

        self._apply_geometry_for_bounds(None)

        cutter_list = cutters if cutters is not None else create_default_cutter_registry().all_cutters()
        self.set_cutters(cutter_list)

    @property
    def is_toolbar_mode(self) -> bool:
        return self._compact_mode

    @property
    def page_count(self) -> int:
        return max(1, math.ceil(len(self._cutters) / self.CUTTERS_PER_PAGE))

    @property
    def current_page(self) -> int:
        return self._current_page

    def set_cutters(self, cutters: list[Cutter]):
        """依目前裁切器清單更新並重建內外圈扇區與工具列配置。"""
        self._cutters = list(cutters)
        if self._current_page >= self.page_count:
            self._current_page = 0
        self._rebuild_sectors()
        if self._compact_mode:
            self._rebuild_toolbar_layout(None)
        self._hovered_id = None
        self.update()

    def retranslate_ui(self) -> None:
        self._rebuild_sectors()
        if self._compact_mode:
            self._rebuild_toolbar_layout(None)
        self.update()

    def _rebuild_sectors(self) -> None:
        """重建雙圈固定幾何：內圈 3 鍵（120°）＋ 外圈固定 8 格（45°）。"""
        self.inner_sectors = [
            {
                'id': 'select_box',
                'label': t('radial.select_box'),
                'accent': QColor(self._INNER_COLOR),
                'cutter': None,
                'ring': 'inner',
                'slot_kind': 'action',
                'is_empty': False,
                'mid_deg': 90.0,
                'start_deg': 30.0,
                'span_deg': 120.0,
            },
            {
                'id': 'undo',
                'label': t('radial.undo'),
                'accent': QColor(self._INNER_COLOR),
                'cutter': None,
                'ring': 'inner',
                'slot_kind': 'action',
                'is_empty': False,
                'mid_deg': 210.0,
                'start_deg': 150.0,
                'span_deg': 120.0,
            },
            {
                'id': 'redo',
                'label': t('radial.redo'),
                'accent': QColor(self._INNER_COLOR),
                'cutter': None,
                'ring': 'inner',
                'slot_kind': 'action',
                'is_empty': False,
                'mid_deg': 330.0,
                'start_deg': 270.0,
                'span_deg': 120.0,
            },
        ]

        start_idx = self._current_page * self.CUTTERS_PER_PAGE
        page_cutters = self._cutters[start_idx : start_idx + self.CUTTERS_PER_PAGE]
        span_deg = 360.0 / self.OUTER_SLOT_COUNT

        outer: list[dict] = []
        for idx in range(self.OUTER_SLOT_COUNT):
            mid_deg = (157.5 - idx * span_deg) % 360.0
            start_deg = (mid_deg - span_deg / 2.0) % 360.0

            if idx < self.CUTTERS_PER_PAGE:
                if idx < len(page_cutters):
                    cutter = page_cutters[idx]
                    outer.append(
                        {
                            'id': cutter.cutter_id,
                            'label': cutter.display_name,
                            'accent': QColor(cutter.menu_accent_hex),
                            'cutter': cutter,
                            'ring': 'outer',
                            'slot_kind': 'cutter',
                            'is_empty': False,
                            'mid_deg': mid_deg,
                            'start_deg': start_deg,
                            'span_deg': span_deg,
                        }
                    )
                else:
                    outer.append(
                        {
                            'id': f'__empty_{idx}',
                            'label': '',
                            'accent': QColor(self._OUTER_FALLBACK_COLOR),
                            'cutter': None,
                            'ring': 'outer',
                            'slot_kind': 'empty',
                            'is_empty': True,
                            'mid_deg': mid_deg,
                            'start_deg': start_deg,
                            'span_deg': span_deg,
                        }
                    )
            else:
                total = self.page_count
                if total > 1:
                    page_label = t('radial.page_multi', current=self._current_page + 1, total=total)
                else:
                    page_label = t('radial.page_single')
                outer.append(
                    {
                        'id': 'next_page',
                        'label': page_label,
                        'accent': QColor(self._PAGE_COLOR),
                        'cutter': None,
                        'ring': 'outer',
                        'slot_kind': 'page',
                        'is_empty': False,
                        'mid_deg': mid_deg,
                        'start_deg': start_deg,
                        'span_deg': span_deg,
                    }
                )

        self.outer_sectors = outer
        self.sectors = self.inner_sectors + self.outer_sectors

    def _rebuild_toolbar_layout(self, bounds_rect) -> None:
        """依目前裁切器數量與視區寬度計算精簡模式兩列浮動工具列幾何。"""
        btn_size = self.TOOLBAR_BTN_SIZE
        btn_gap = self.TOOLBAR_BTN_GAP
        card_pad = self.TOOLBAR_CARD_PAD
        row_gap = self.TOOLBAR_ROW_GAP
        shadow_pad = self.TOOLBAR_SHADOW_PAD

        max_cols = self.TOOLBAR_MAX_COLS
        if bounds_rect is not None and bounds_rect.isValid():
            avail_w = bounds_rect.width() - 12 - 2 * shadow_pad - 2 * card_pad
            if avail_w > 0:
                fit_cols = int((avail_w + btn_gap) // (btn_size + btn_gap))
                max_cols = max(4, min(self.TOOLBAR_MAX_COLS, fit_cols))

        cutter_count = len(self._cutters)
        cutter_cols = min(max_cols, max(4, cutter_count)) if cutter_count > 0 else 4
        total_cols = max(4, cutter_cols)

        inner_w = total_cols * btn_size + (total_cols - 1) * btn_gap
        card_w = float(2 * card_pad + inner_w)

        top_y = float(shadow_pad + card_pad)
        left_x = float(shadow_pad + card_pad)

        items: list[dict] = []
        top_actions = [
            ('select_box', t('radial.select_box'), QColor(self._INNER_COLOR), None, 'action'),
            ('undo', t('radial.undo'), QColor(self._INNER_COLOR), None, 'action'),
            ('redo', t('radial.redo'), QColor(self._INNER_COLOR), None, 'action'),
        ]
        for col, (tid, label, accent, cutter, kind) in enumerate(top_actions):
            rx = left_x + col * (btn_size + btn_gap)
            items.append(
                {
                    'id': tid,
                    'label': label,
                    'accent': accent,
                    'cutter': cutter,
                    'slot_kind': kind,
                    'rect': QRectF(rx, top_y, btn_size, btn_size),
                }
            )

        close_x = left_x + inner_w - btn_size
        items.append(
            {
                'id': 'center',
                'label': t('radial.close_menu'),
                'accent': QColor('#475569'),
                'cutter': None,
                'slot_kind': 'close',
                'rect': QRectF(close_x, top_y, btn_size, btn_size),
            }
        )

        cutter_rows = math.ceil(cutter_count / cutter_cols) if cutter_count > 0 else 0
        self._toolbar_divider_y = top_y + btn_size + row_gap / 2.0
        bottom_start_y = top_y + btn_size + row_gap

        for idx, cutter in enumerate(self._cutters):
            row = idx // cutter_cols
            col = idx % cutter_cols
            rx = left_x + col * (btn_size + btn_gap)
            ry = bottom_start_y + row * (btn_size + btn_gap)
            items.append(
                {
                    'id': cutter.cutter_id,
                    'label': cutter.display_name,
                    'accent': QColor(cutter.menu_accent_hex),
                    'cutter': cutter,
                    'slot_kind': 'cutter',
                    'rect': QRectF(rx, ry, btn_size, btn_size),
                }
            )

        if cutter_rows > 0:
            card_h = float(2 * card_pad + btn_size + row_gap + cutter_rows * btn_size + (cutter_rows - 1) * btn_gap)
        else:
            card_h = float(2 * card_pad + btn_size)

        self._toolbar_items = items
        self._toolbar_card_rect = QRectF(float(shadow_pad), float(shadow_pad), card_w, card_h)

        total_w = int(round(card_w + 2 * shadow_pad))
        total_h = int(round(card_h + 2 * shadow_pad))
        self.setFixedSize(total_w, total_h)

    def set_compact_mode(self, compact: bool) -> None:
        self._compact_mode = bool(compact)
        self._tooltip_timer.stop()
        QToolTip.hideText()
        self._hovered_id = None
        self._apply_geometry_for_bounds(None)
        self.update()

    def _apply_geometry_for_bounds(self, bounds_rect) -> None:
        if self._compact_mode:
            self._icon_scale = 0.82
            self._rebuild_toolbar_layout(bounds_rect)
            return

        scale = 1.0
        self._center_radius = int(round(self.CENTER_RADIUS * scale))
        self._inner_radius = self._center_radius
        self._inner_ring_outer = int(round(self.INNER_RING_OUTER * scale))
        self._outer_ring_inner = int(round(self.OUTER_RING_INNER * scale))
        self._outer_radius = int(round(self.OUTER_RING_OUTER * scale))
        self._padding = int(round(self.PADDING * scale))
        self._icon_scale = scale

        size = (self._outer_radius + self._padding) * 2
        self.setFixedSize(size, size)

    def show_at(self, global_pos: QPoint, bounds_rect=None, disabled_ids=None):
        """在指定全域座標彈出選單，並確保不超出 bounds_rect。"""
        self._current_page = 0
        self._rebuild_sectors()
        self._apply_geometry_for_bounds(bounds_rect)
        self._disabled_ids = dict(disabled_ids) if disabled_ids else {}
        self._hovered_id = None
        self._tooltip_timer.stop()
        QToolTip.hideText()

        x = global_pos.x() - self.width() // 2
        y = global_pos.y() - self.height() // 2

        if bounds_rect is not None and bounds_rect.isValid():
            margin = 6
            min_x = bounds_rect.left() + margin
            max_x = bounds_rect.right() - self.width() - margin
            min_y = bounds_rect.top() + margin
            max_y = bounds_rect.bottom() - self.height() - margin
            if max_x >= min_x:
                x = max(min_x, min(x, max_x))
            if max_y >= min_y:
                y = max(min_y, min(y, max_y))

        self.move(x, y)
        self.show()
        self.raise_()
        self.activateWindow()
        self._update_hover(QPointF(self.mapFromGlobal(QCursor.pos())))

    def update_disabled_ids(self, disabled_ids: Optional[dict[str, str]]) -> None:
        """即時刷新按鈕停用狀態（例如點擊 Undo/Redo 後維持開啟時使用）。"""
        self._disabled_ids = dict(disabled_ids) if disabled_ids else {}
        self._tooltip_timer.stop()
        QToolTip.hideText()
        if self._hovered_id is not None:
            self._apply_hover_cursor(self._hovered_id)
            if self._get_tooltip_for(self._hovered_id):
                self._tooltip_timer.start()
        self.update()

    def next_page(self) -> bool:
        """切換外圈裁切器至下一頁；僅有 1 頁時回傳 False。"""
        if self.page_count <= 1:
            return False
        self._current_page = (self._current_page + 1) % self.page_count
        self._rebuild_sectors()
        self._tooltip_timer.stop()
        QToolTip.hideText()
        if self.isVisible():
            local_pos = self.mapFromGlobal(QCursor.pos())
            if self.rect().contains(local_pos):
                self._hovered_id = self._hit_test(QPointF(local_pos))
                self._apply_hover_cursor(self._hovered_id)
                if self._hovered_id is not None and self._get_tooltip_for(self._hovered_id):
                    self._tooltip_timer.start()
            else:
                self._hovered_id = None
                self.setCursor(Qt.CursorShape.ArrowCursor)
        self.update()
        return True

    def _find_target_item(self, target_id: Optional[str]) -> Optional[dict]:
        if target_id is None:
            return None
        items = self._toolbar_items if self._compact_mode else self.sectors
        for item in items:
            if item['id'] == target_id:
                return item
        return None

    def _is_empty_target(self, target_id: Optional[str]) -> bool:
        if target_id is None:
            return False
        if target_id.startswith('__empty_'):
            return True
        item = self._find_target_item(target_id)
        return bool(item and item.get('is_empty'))

    def _is_disabled_target(self, target_id: Optional[str]) -> bool:
        if target_id is None:
            return False
        if self._is_empty_target(target_id):
            return True
        if target_id == 'next_page' and self.page_count <= 1:
            return True
        return target_id in self._disabled_ids

    def _hit_test(self, pos: QPointF | QPoint) -> Optional[str]:
        pt = QPointF(pos)
        if self._compact_mode:
            for item in self._toolbar_items:
                if item['rect'].contains(pt):
                    return item['id']
            return None

        cx = self.width() / 2.0
        cy = self.height() / 2.0
        dx = pt.x() - cx
        dy = -(pt.y() - cy)  # 轉為標準數學座標系（Y 向上為正）
        dist = math.hypot(dx, dy)

        if dist <= self._center_radius:
            return 'center'
        if dist > self._outer_radius:
            return None

        angle = math.degrees(math.atan2(dy, dx))
        if angle < 0:
            angle += 360.0

        r_split = (self._inner_ring_outer + self._outer_ring_inner) / 2.0
        ring_sectors = self.inner_sectors if dist <= r_split else self.outer_sectors
        for sector in ring_sectors:
            rel = (angle - sector['start_deg']) % 360.0
            if rel < sector['span_deg']:
                return sector['id']
        return None

    def _get_tooltip_for(self, target_id: Optional[str]) -> str:
        if target_id is None or self._is_empty_target(target_id):
            return ''
        if target_id == 'center':
            return t('radial.close_menu')
        item = self._find_target_item(target_id)
        if item is None:
            return ''
        if target_id in self._disabled_ids:
            reason = self._disabled_ids[target_id]
            return f"{item['label']}（{reason}）" if reason else item['label']
        return item['label']

    def _apply_hover_cursor(self, target_id: Optional[str]) -> None:
        if target_id is None or self._is_empty_target(target_id) or self._is_disabled_target(target_id):
            self.setCursor(Qt.CursorShape.ArrowCursor)
        else:
            self.setCursor(Qt.CursorShape.PointingHandCursor)

    def _show_pending_tooltip(self) -> None:
        if not self.isVisible() or self._hovered_id is None:
            return
        tip = self._get_tooltip_for(self._hovered_id)
        if tip:
            QToolTip.showText(QCursor.pos(), tip, self)

    def _update_hover(self, pos: QPointF):
        new_hover = self._hit_test(pos)
        if new_hover != self._hovered_id:
            self._hovered_id = new_hover
            self._tooltip_timer.stop()
            QToolTip.hideText()
            self._apply_hover_cursor(new_hover)
            if new_hover is not None and self._get_tooltip_for(new_hover):
                self._tooltip_timer.start()
            self.update()

    def mouseMoveEvent(self, event):
        self._update_hover(event.position())
        event.accept()

    def leaveEvent(self, event):
        self._hovered_id = None
        self._tooltip_timer.stop()
        QToolTip.hideText()
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.update()
        super().leaveEvent(event)

    def _close_popup(self) -> None:
        self._tooltip_timer.stop()
        QToolTip.hideText()
        self.close()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.RightButton:
            self._close_popup()
            event.accept()
            return

        if event.button() == Qt.MouseButton.LeftButton:
            target = self._hit_test(event.position())
            if target is None:
                if self._compact_mode and self._toolbar_card_rect.contains(event.position()):
                    event.accept()
                    return
                self._close_popup()
                event.accept()
                return

            if target == 'center':
                self._close_popup()
                event.accept()
                return

            if self._is_empty_target(target) or self._is_disabled_target(target):
                event.accept()
                return

            if target == 'next_page':
                self.next_page()
                event.accept()
                return

            if target in ('undo', 'redo'):
                self._tooltip_timer.stop()
                QToolTip.hideText()
                self.action_selected.emit(target)
                event.accept()
                return

            self._close_popup()
            self.action_selected.emit(target)
            event.accept()
            return

        super().mousePressEvent(event)

    def event(self, event):
        if event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Tab:
            self.keyPressEvent(event)
            return True
        return super().event(event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self._close_popup()
            event.accept()
            return
        if (
            event.key() == Qt.Key.Key_Tab
            and not event.isAutoRepeat()
            and not self._compact_mode
        ):
            self.next_page()
            event.accept()
            return
        super().keyPressEvent(event)

    def hideEvent(self, event):
        self._tooltip_timer.stop()
        QToolTip.hideText()
        super().hideEvent(event)

    # --- Painting ---

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self._compact_mode:
            self._paint_compact_toolbar(painter)
        else:
            self._paint_dual_ring(painter)
        painter.end()

    def _paint_dual_ring(self, painter: QPainter) -> None:
        cx = self.width() / 2.0
        cy = self.height() / 2.0
        r_center = float(self._center_radius)
        r_in_out = float(self._inner_ring_outer)
        r_out_in = float(self._outer_ring_inner)
        r_out_out = float(self._outer_radius)

        # 外層柔和陰影圈
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(0, 0, 0, 95))
        painter.drawEllipse(QPointF(cx, cy + 2), r_out_out + 4, r_out_out + 4)

        # 內外圈間隙底環（提升亮圖上的層級對比）
        gap_path = QPainterPath()
        gap_path.addEllipse(QPointF(cx, cy), r_out_in + 0.5, r_out_in + 0.5)
        gap_hole = QPainterPath()
        gap_hole.addEllipse(QPointF(cx, cy), r_in_out - 0.5, r_in_out - 0.5)
        painter.setBrush(QColor(15, 23, 42, 220))
        painter.drawPath(gap_path.subtracted(gap_hole))

        self._paint_ring_sectors(painter, cx, cy, r_out_in, r_out_out, self.outer_sectors)
        self._paint_ring_sectors(painter, cx, cy, r_center, r_in_out, self.inner_sectors)

        # 繪製中心取消圓
        center_hover = (self._hovered_id == 'center')
        painter.setBrush(QColor(51, 65, 85, 245) if center_hover else QColor(15, 23, 42, 245))
        painter.setPen(QPen(QColor(148, 163, 184, 220) if center_hover else QColor(71, 85, 105, 220), 1.5))
        painter.drawEllipse(QPointF(cx, cy), r_center - 1.0, r_center - 1.0)

        # 中心 X 符號
        x_pen = QPen(
            QColor(248, 250, 252) if center_hover else QColor(148, 163, 184),
            2.0,
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.RoundCap,
        )
        painter.setPen(x_pen)
        d = 5.5 * self._icon_scale
        painter.drawLine(QPointF(cx - d, cy - d), QPointF(cx + d, cy + d))
        painter.drawLine(QPointF(cx + d, cy - d), QPointF(cx - d, cy + d))

    def _paint_ring_sectors(
        self,
        painter: QPainter,
        cx: float,
        cy: float,
        r_in: float,
        r_out: float,
        sectors: list[dict],
    ) -> None:
        outer_rect = QRectF(cx - r_out, cy - r_out, r_out * 2, r_out * 2)
        inner_rect = QRectF(cx - r_in, cy - r_in, r_in * 2, r_in * 2)

        for sector in sectors:
            sid = sector['id']
            is_empty = bool(sector.get('is_empty'))
            is_disabled = self._is_disabled_target(sid)
            is_hovered = (self._hovered_id == sid) and not is_disabled and not is_empty

            start = sector['start_deg']
            span = sector['span_deg']

            path = QPainterPath()
            start_rad = math.radians(start)
            end_rad = math.radians(start + span)
            path.moveTo(cx + r_in * math.cos(start_rad), cy - r_in * math.sin(start_rad))
            path.lineTo(cx + r_out * math.cos(start_rad), cy - r_out * math.sin(start_rad))
            path.arcTo(outer_rect, start, span)
            path.lineTo(cx + r_in * math.cos(end_rad), cy - r_in * math.sin(end_rad))
            path.arcTo(inner_rect, start + span, -span)
            path.closeSubpath()

            if is_empty:
                fill_color = QColor(15, 23, 42, 185)
                border_color = QColor(51, 65, 85, 130)
                icon_color = QColor(100, 116, 139, 120)
            elif is_disabled:
                fill_color = QColor(15, 23, 42, 230)
                border_color = QColor(51, 65, 85, 200)
                icon_color = QColor(100, 116, 139, 170)
            elif is_hovered:
                fill_color = QColor(sector['accent'])
                fill_color.setAlpha(245)
                border_color = QColor(226, 232, 240, 220)
                icon_color = QColor(255, 255, 255)
            else:
                fill_color = QColor(30, 41, 59, 238)
                border_color = QColor(71, 85, 105, 220)
                icon_color = QColor(226, 232, 240)

            painter.setBrush(QBrush(fill_color))
            painter.setPen(QPen(border_color, 1.5))
            painter.drawPath(path)

            if is_empty:
                continue

            mid_rad = math.radians(sector['mid_deg'])
            icon_r = (r_in + r_out) / 2.0
            ix = cx + icon_r * math.cos(mid_rad)
            iy = cy - icon_r * math.sin(mid_rad)
            painter.save()
            painter.translate(ix, iy)
            painter.scale(self._icon_scale, self._icon_scale)
            self._draw_sector_icon(painter, sector, 0.0, 0.0, icon_color)
            painter.restore()

    def _paint_compact_toolbar(self, painter: QPainter) -> None:
        card = self._toolbar_card_rect
        if not card.isValid():
            return

        # 卡片陰影
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(0, 0, 0, 95))
        painter.drawRoundedRect(card.translated(0, 2).adjusted(-2, -2, 2, 2), 11.0, 11.0)

        # 卡片主體
        painter.setBrush(QColor(15, 23, 42, 244))
        painter.setPen(QPen(QColor(71, 85, 105, 220), 1.5))
        painter.drawRoundedRect(card, 10.0, 10.0)

        # 上下列分隔線
        div_y = self._toolbar_divider_y
        painter.setPen(QPen(QColor(51, 65, 85, 220), 1.0))
        painter.drawLine(
            QPointF(card.left() + self.TOOLBAR_CARD_PAD, div_y),
            QPointF(card.right() - self.TOOLBAR_CARD_PAD, div_y),
        )

        # 各圖示按鈕
        for item in self._toolbar_items:
            tid = item['id']
            rect: QRectF = item['rect']
            is_close = (tid == 'center')
            is_disabled = (not is_close) and self._is_disabled_target(tid)
            is_hovered = (self._hovered_id == tid) and not is_disabled

            if is_disabled:
                fill = QColor(15, 23, 42, 220)
                border = QColor(51, 65, 85, 160)
                icon_color = QColor(100, 116, 139, 170)
            elif is_hovered:
                fill = QColor(51, 65, 85, 245) if is_close else QColor(item['accent'])
                if not is_close:
                    fill.setAlpha(245)
                border = QColor(226, 232, 240, 220)
                icon_color = QColor(255, 255, 255)
            else:
                fill = QColor(30, 41, 59, 238)
                border = QColor(71, 85, 105, 200)
                icon_color = QColor(148, 163, 184) if is_close else QColor(226, 232, 240)

            painter.setBrush(QBrush(fill))
            painter.setPen(QPen(border, 1.2))
            painter.drawRoundedRect(rect, 6.0, 6.0)

            center = rect.center()
            painter.save()
            painter.translate(center.x(), center.y())
            painter.scale(self._icon_scale, self._icon_scale)
            if is_close:
                x_pen = QPen(icon_color, 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
                painter.setPen(x_pen)
                d = 6.5
                painter.drawLine(QPointF(-d, -d), QPointF(d, d))
                painter.drawLine(QPointF(d, -d), QPointF(-d, d))
            else:
                self._draw_sector_icon(painter, item, 0.0, 0.0, icon_color)
            painter.restore()

    def _draw_sector_icon(self, painter: QPainter, sector: dict, cx: float, cy: float, color: QColor):
        cutter: Optional[Cutter] = sector.get('cutter')
        if cutter is not None:
            cutter.draw_menu_icon(painter, cx, cy, color)
            return

        sid = sector['id']
        painter.save()
        if sid == 'select_box':
            # 虛線方框
            pen = QPen(color, 2.2, Qt.PenStyle.DashLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
            pen.setDashPattern([3.5, 3.0])
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(QRectF(cx - 10, cy - 8, 20, 16))

        elif sid == 'redo':
            # 常見的 Redo 圖示（順時針彎曲前進箭頭，與 Undo 水平鏡像）
            pen = QPen(color, 2.3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)

            path = QPainterPath()
            path.moveTo(cx + 9.0, cy - 4.0)
            path.lineTo(cx - 2.0, cy - 4.0)
            arc_rect = QRectF(cx - 8.5, cy - 4.0, 12.0, 12.0)
            path.arcTo(arc_rect, 90, 180)
            path.lineTo(cx + 5.5, cy + 8.0)
            painter.drawPath(path)

            arrow = QPolygonF([
                QPointF(cx + 11.0, cy - 4.0),
                QPointF(cx + 5.0, cy - 8.7),
                QPointF(cx + 5.0, cy + 0.7),
            ])
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(color))
            painter.drawPolygon(arrow)

        elif sid == 'undo':
            # 常見的 Undo 圖示（逆時針彎曲返回箭頭）
            pen = QPen(color, 2.3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)

            path = QPainterPath()
            path.moveTo(cx - 9.0, cy - 4.0)
            path.lineTo(cx + 2.0, cy - 4.0)
            arc_rect = QRectF(cx - 3.5, cy - 4.0, 12.0, 12.0)
            path.arcTo(arc_rect, 90, -180)
            path.lineTo(cx - 5.5, cy + 8.0)
            painter.drawPath(path)

            arrow = QPolygonF([
                QPointF(cx - 11.0, cy - 4.0),
                QPointF(cx - 5.0, cy - 8.7),
                QPointF(cx - 5.0, cy + 0.7),
            ])
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(color))
            painter.drawPolygon(arrow)

        elif sid == 'next_page':
            self._draw_page_icon(painter, cx, cy, color)

        painter.restore()

    def _draw_page_icon(self, painter: QPainter, cx: float, cy: float, color: QColor) -> None:
        """繪製外圈換頁鍵圖示（雙向切換箭頭 + 多頁時附頁碼）。"""
        has_multi = self.page_count > 1
        y_off = -3.0 if has_multi else 0.0

        pen = QPen(color, 1.9, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)

        # 上方右指箭頭
        painter.drawLine(QPointF(cx - 8.5, cy + y_off - 3.0), QPointF(cx + 6.5, cy + y_off - 3.0))
        top_arrow = QPolygonF([
            QPointF(cx + 9.0, cy + y_off - 3.0),
            QPointF(cx + 4.0, cy + y_off - 6.5),
            QPointF(cx + 4.0, cy + y_off + 0.5),
        ])
        # 下方左指箭頭
        painter.drawLine(QPointF(cx + 8.5, cy + y_off + 3.5), QPointF(cx - 6.5, cy + y_off + 3.5))
        bot_arrow = QPolygonF([
            QPointF(cx - 9.0, cy + y_off + 3.5),
            QPointF(cx - 4.0, cy + y_off),
            QPointF(cx - 4.0, cy + y_off + 7.0),
        ])

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(color))
        painter.drawPolygon(top_arrow)
        painter.drawPolygon(bot_arrow)

        if has_multi:
            font = QFont(painter.font())
            font.setPointSizeF(7.0)
            font.setBold(True)
            painter.setFont(font)
            painter.setPen(color)
            painter.drawText(
                QRectF(cx - 14.0, cy + 2.0, 28.0, 12.0),
                Qt.AlignmentFlag.AlignCenter,
                f"{self._current_page + 1}/{self.page_count}",
            )
