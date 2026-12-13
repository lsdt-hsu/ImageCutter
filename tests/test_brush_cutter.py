import json
import os
import tempfile
import unittest
from unittest.mock import patch

from PyQt6.QtCore import QPoint, QPointF, Qt
from PyQt6.QtGui import QColor, QImage, QPainter, QPixmap

from src.constants import (
    BRUSH_MAX_SIZE,
    BRUSH_MIN_SIZE,
    BRUSH_SHAPE_ROUND,
    BRUSH_SHAPE_SQUARE,
    DEFAULT_BRUSH_SHAPE,
    DEFAULT_BRUSH_SIZE,
    DEFAULT_MASK_COLOR,
)
from src.cutters.brush_cutter import BrushCutter, BrushMaskItem, BrushStroke
from src.i18n import LANG_EN, LANG_ZH_TW, set_language, t
from src.settings_manager import SettingsManager
from tests.helpers import FakeCanvasContext, create_solid_image, ensure_qapp


class TestBrushCutter(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ensure_qapp()

    def test_brush_mask_item_solid_transparent_and_overlap_preview_uniformity(self):
        # 1. 單點與多點實色繪製（圓形與方形）
        img_solid = create_solid_image(60, 60, "#ff0000")
        mask = BrushMaskItem(
            strokes=(
                BrushStroke(points=((10, 10),), size=1, shape=BRUSH_SHAPE_ROUND),
                BrushStroke(points=((20, 20), (35, 35)), size=6, shape=BRUSH_SHAPE_SQUARE),
            ),
            image_size=(60, 60),
            transparent=False,
            color="#00ff00",
        )
        p = QPainter(img_solid)
        mask.draw(p)
        p.end()
        self.assertEqual(img_solid.pixelColor(10, 10).name(), "#00ff00")
        # 斜向方形筆畫中心線應完全連續無斷點
        for k in range(20, 36):
            self.assertEqual(img_solid.pixelColor(k, k).name(), "#00ff00")
        self.assertEqual(img_solid.pixelColor(55, 55).name(), "#ff0000")

        # 2. 透明遮罩（alpha=255 精準清除至 alpha=0；半透明預覽重疊不二次變深）
        strokes = (
            BrushStroke(points=((10, 20), (40, 20)), size=10, shape=BRUSH_SHAPE_ROUND),
            BrushStroke(points=((25, 10), (25, 35)), size=10, shape=BRUSH_SHAPE_ROUND),
        )
        t_mask = BrushMaskItem(strokes=strokes, image_size=(60, 60), transparent=True)
        img_clear = create_solid_image(60, 60, "#ff0000")
        p_clear = QPainter(img_clear)
        t_mask.draw(p_clear, alpha=255)
        p_clear.end()
        self.assertEqual(img_clear.pixelColor(25, 20).alpha(), 0)
        self.assertEqual(img_clear.pixelColor(12, 20).alpha(), 0)
        self.assertEqual(img_clear.pixelColor(25, 12).alpha(), 0)
        self.assertEqual(img_clear.pixelColor(55, 55).alpha(), 255)

        # 半透明預覽（alpha=178）：交叉重疊處與非交叉處應具有一致的剩餘 Alpha
        img_prev = create_solid_image(60, 60, "#ff0000")
        p_prev = QPainter(img_prev)
        t_mask.draw(p_prev, alpha=178)
        p_prev.end()
        alpha_overlap = img_prev.pixelColor(25, 20).alpha()
        alpha_arm1 = img_prev.pixelColor(12, 20).alpha()
        alpha_arm2 = img_prev.pixelColor(25, 12).alpha()
        self.assertTrue(0 < alpha_overlap < 255)
        self.assertEqual(alpha_overlap, alpha_arm1)
        self.assertEqual(alpha_overlap, alpha_arm2)

        # 3. 實色半透明預覽重疊處顏色一致（不產生二次混合色偏）
        s_mask = t_mask.with_style(transparent=False, color="#0000ff")
        self.assertNotEqual(t_mask.cache_key(), s_mask.cache_key())
        img_prev_solid = create_solid_image(60, 60, "#ff0000")
        p_ps = QPainter(img_prev_solid)
        s_mask.draw(p_ps, alpha=178)
        p_ps.end()
        self.assertEqual(img_prev_solid.pixelColor(25, 20), img_prev_solid.pixelColor(12, 20))
        self.assertEqual(img_prev_solid.pixelColor(25, 20), img_prev_solid.pixelColor(25, 12))

    def test_brush_mask_item_eraser_and_scale_margin_offset(self):
        # 塗抹實心區後用擦除筆畫挖空局部
        mask = BrushMaskItem(
            strokes=(
                BrushStroke(points=((20, 20), (40, 20)), size=12, shape=BRUSH_SHAPE_SQUARE),
                BrushStroke(points=((30, 20),), size=6, shape=BRUSH_SHAPE_ROUND, eraser=True),
            ),
            image_size=(60, 60),
            transparent=True,
        )
        img = create_solid_image(60, 60, "#ff0000")
        p = QPainter(img)
        mask.draw(p, alpha=255)
        p.end()
        self.assertEqual(img.pixelColor(20, 20).alpha(), 0)
        self.assertEqual(img.pixelColor(40, 20).alpha(), 0)
        # 被擦除處維持原圖不透明
        self.assertEqual(img.pixelColor(30, 20).alpha(), 255)

        # 全為擦除筆畫時不進行繪製
        eraser_only = BrushMaskItem(
            strokes=(BrushStroke(points=((10, 10),), size=8, eraser=True),),
            image_size=(40, 40),
            transparent=True,
        )
        img_untouched = create_solid_image(40, 40, "#ff0000")
        p_u = QPainter(img_untouched)
        eraser_only.draw(p_u)
        p_u.end()
        self.assertEqual(img_untouched.pixelColor(10, 10).alpha(), 255)

        # 縮放倍率 scale=2.0 與 margin_offset=8.0
        scaled_mask = BrushMaskItem(
            strokes=(BrushStroke(points=((5, 5),), size=4, shape=BRUSH_SHAPE_SQUARE),),
            image_size=(20, 20),
            transparent=False,
            color="#00ff00",
        )
        canvas = create_solid_image(60, 60, "#111111")
        p_s = QPainter(canvas)
        scaled_mask.draw(p_s, scale=2.0, margin_offset=8.0)
        p_s.end()
        # 中心在 8 + 5.5 * 2 = 19, 19
        self.assertEqual(canvas.pixelColor(19, 19).name(), "#00ff00")
        self.assertEqual(canvas.pixelColor(2, 2).name(), "#111111")

    def test_brush_cutter_interaction_undo_shortcuts_clear_and_commit(self):
        saved_settings: list[tuple[int, str]] = []
        cutter = BrushCutter(
            brush_size=12,
            brush_shape=BRUSH_SHAPE_ROUND,
            on_settings_changed=lambda sz, sh: saved_settings.append((sz, sh)),
        )
        ctx = FakeCanvasContext(width=120, height=120, scale_factor=1.0, margin=8.0)

        # 1. 進入工具立即顯示浮動參數面板，且重置為非擦除模式
        cutter.eraser_mode = True
        cutter.enter(ctx)
        self.assertFalse(cutter.eraser_mode)
        self.assertTrue(ctx.floating_panel_visible)
        self.assertIsNotNone(cutter._option_widget)
        self.assertFalse(cutter._option_widget.btn_clear.isEnabled())
        self.assertFalse(cutter._option_widget.btn_apply.isEnabled())

        # 2. 單點點擊與拖曳兩筆（一筆圓形塗抹、一筆方形擦除）
        self.assertTrue(cutter.on_mouse_press(ctx, QPointF(28, 28)))  # (20, 20)
        self.assertTrue(cutter.on_mouse_move(ctx, QPointF(48, 28), QPoint(40, 20)))
        self.assertTrue(cutter.on_mouse_move(ctx, QPointF(48, 28), QPoint(40, 20)))  # 重複座標不重複加入
        self.assertTrue(cutter.on_mouse_release(ctx, QPointF(48, 28)))

        self.assertTrue(cutter.has_strokes)
        self.assertTrue(cutter.has_positive_strokes)
        self.assertTrue(cutter._option_widget.btn_clear.isEnabled())
        self.assertTrue(cutter._option_widget.btn_apply.isEnabled())
        self.assertEqual(len(cutter._strokes), 1)
        self.assertEqual(cutter._strokes[0].points, ((20, 20), (40, 20)))

        # 切換為方形＋擦除並點一筆
        cutter.set_brush_shape(ctx, BRUSH_SHAPE_SQUARE)
        cutter.set_eraser_mode(ctx, True)
        self.assertEqual(saved_settings[-1], (12, BRUSH_SHAPE_SQUARE))
        self.assertTrue(cutter.on_mouse_press(ctx, QPointF(38, 28)))  # (30, 20)
        self.assertTrue(cutter.on_mouse_release(ctx, QPointF(38, 28)))
        self.assertEqual(len(cutter._strokes), 2)
        self.assertTrue(cutter._strokes[1].eraser)

        # 3. `[` / `]` 快捷鍵縮放筆刷尺寸（含邊界夾限）
        self.assertTrue(cutter.on_key_press(ctx, Qt.Key.Key_BracketRight))
        self.assertEqual(cutter.brush_size, 14)
        self.assertTrue(cutter.on_key_press(ctx, Qt.Key.Key_BracketLeft))
        self.assertEqual(cutter.brush_size, 12)
        cutter.set_brush_size(ctx, 999)
        self.assertEqual(cutter.brush_size, BRUSH_MAX_SIZE)
        cutter.set_brush_size(ctx, 0)
        self.assertEqual(cutter.brush_size, BRUSH_MIN_SIZE)
        cutter.set_brush_size(ctx, 10)

        # 4. 繪製中按右鍵／Esc 只取消正在繪製的那一筆，再按退回前一筆，空草稿時回傳 False 退出
        self.assertTrue(cutter.on_mouse_press(ctx, QPointF(58, 58)))
        self.assertTrue(cutter._is_drawing)
        self.assertTrue(cutter.on_back_or_cancel(ctx))  # 取消未完成筆畫
        self.assertFalse(cutter._is_drawing)
        self.assertEqual(len(cutter._strokes), 2)

        self.assertTrue(cutter.on_back_or_cancel(ctx))  # 退回第 2 筆（擦除筆畫）
        self.assertEqual(len(cutter._strokes), 1)
        self.assertTrue(cutter.on_back_or_cancel(ctx))  # 退回第 1 筆
        self.assertEqual(len(cutter._strokes), 0)
        self.assertFalse(cutter.on_back_or_cancel(ctx))  # 已空，退出

        # 5. Clear 按鈕清空草稿，以及 Enter 合併提交單一 BrushMaskItem
        cutter.on_mouse_press(ctx, QPointF(28, 28))
        cutter.on_mouse_release(ctx, QPointF(28, 28))
        self.assertTrue(cutter.has_strokes)
        cutter._option_widget.btn_clear.click()
        self.assertFalse(cutter.has_strokes)

        cutter.set_eraser_mode(ctx, False)
        cutter.on_mouse_press(ctx, QPointF(18, 18))
        cutter.on_mouse_release(ctx, QPointF(18, 18))
        cutter.set_brush_shape(ctx, BRUSH_SHAPE_ROUND)
        cutter.on_mouse_press(ctx, QPointF(38, 38))
        cutter.on_mouse_release(ctx, QPointF(38, 38))

        preview_mask, preview_alpha = cutter.get_preview_mask(ctx)
        self.assertIsInstance(preview_mask, BrushMaskItem)
        self.assertEqual(preview_alpha, 178)

        self.assertTrue(cutter.on_key_press(ctx, Qt.Key.Key_Return))
        self.assertEqual(len(ctx.committed_masks), 1)
        committed = ctx.committed_masks[0]
        self.assertIsInstance(committed, BrushMaskItem)
        self.assertEqual(len(committed.strokes), 2)
        self.assertEqual(committed.image_size, (120, 120))

        # 6. Offscreen 繪製 paint_overlay、draw_menu_icon 與語系切換
        ctx.set_hover_image_pos(QPoint(25, 25))
        ov_pm = QPixmap(140, 140)
        ov_pm.fill(Qt.GlobalColor.transparent)
        p_ov = QPainter(ov_pm)
        cutter.paint_overlay(p_ov, ctx)
        cutter.set_brush_size(ctx, 4)
        cutter.set_eraser_mode(ctx, True)
        cutter.paint_overlay(p_ov, ctx)
        cutter.draw_menu_icon(p_ov, 40.0, 40.0, QColor("#fbbf24"))
        p_ov.end()

        icon_img = QImage(40, 40, QImage.Format.Format_ARGB32)
        icon_img.fill(Qt.GlobalColor.transparent)
        p_icon = QPainter(icon_img)
        cutter.draw_menu_icon(p_icon, 20.0, 20.0, QColor("#e2e8f0"))
        p_icon.end()
        self.assertGreater(
            sum(1 for y in range(icon_img.height()) for x in range(icon_img.width()) if icon_img.pixelColor(x, y).alpha() > 0),
            0,
        )

        orig_lang = set_language(LANG_EN)
        try:
            cutter.retranslate_ui()
            self.assertEqual(cutter._option_widget.btn_round.text(), t("cutter.brush.round"))
            set_language(LANG_ZH_TW)
            cutter.retranslate_ui()
            self.assertEqual(cutter._option_widget.btn_round.text(), t("cutter.brush.round"))
        finally:
            set_language(orig_lang)

        cutter.exit(ctx)
        self.assertFalse(ctx.floating_panel_visible)

    def test_settings_manager_brush_normalization_and_persistence(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            cfg_path = os.path.join(tmpdir, "settings.json")
            with patch("src.settings_manager.SETTINGS_FILE", cfg_path):
                loaded_default = SettingsManager.load_settings()
                self.assertEqual(loaded_default["brush_size"], DEFAULT_BRUSH_SIZE)
                self.assertEqual(loaded_default["brush_shape"], DEFAULT_BRUSH_SHAPE)

                with open(cfg_path, "w", encoding="utf-8") as f:
                    json.dump(
                        {
                            "brush_size": True,
                            "brush_shape": "triangle",
                        },
                        f,
                    )
                loaded_bad = SettingsManager.load_settings()
                self.assertEqual(loaded_bad["brush_size"], DEFAULT_BRUSH_SIZE)
                self.assertEqual(loaded_bad["brush_shape"], DEFAULT_BRUSH_SHAPE)

                loaded_bad["brush_size"] = 999
                loaded_bad["brush_shape"] = BRUSH_SHAPE_SQUARE
                SettingsManager.save_settings(loaded_bad)
                reloaded = SettingsManager.load_settings()
                self.assertEqual(reloaded["brush_size"], BRUSH_MAX_SIZE)
                self.assertEqual(reloaded["brush_shape"], BRUSH_SHAPE_SQUARE)


if __name__ == "__main__":
    unittest.main()
