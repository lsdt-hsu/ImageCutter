from src.cutters.arc_cutter import ArcCutter, ArcMaskItem
from src.cutters.base import CanvasContext, Cutter, MaskItem
from src.cutters.brush_cutter import BrushCutter, BrushMaskItem, BrushStroke
from src.cutters.ellipse_cutter import EllipseCutter, EllipseMaskItem
from src.cutters.magic_wand_cutter import MagicWandCutter, RegionMaskItem
from src.cutters.magnetic_lasso_cutter import LassoSegment, MagneticLassoCutter
from src.cutters.one_cut import CropConfirmDialog, OneCutCutter, OneCutMaskItem
from src.cutters.polygon_cutter import PolygonCutter, PolygonMaskItem
from src.cutters.rect_cutter import RectCutter, RectMaskItem
from src.cutters.registry import CutterRegistry


def create_default_cutter_registry() -> CutterRegistry:
    """建立並回傳內建裁切器的預設註冊表（依環形選單順時針順序註冊）。"""
    registry = CutterRegistry()
    registry.register(MagicWandCutter())
    registry.register(OneCutCutter())
    registry.register(PolygonCutter())
    registry.register(RectCutter())
    registry.register(EllipseCutter())
    registry.register(ArcCutter())
    registry.register(BrushCutter())
    registry.register(MagneticLassoCutter())
    return registry


__all__ = [
    "ArcCutter",
    "ArcMaskItem",
    "BrushCutter",
    "BrushMaskItem",
    "BrushStroke",
    "CanvasContext",
    "CropConfirmDialog",
    "Cutter",
    "CutterRegistry",
    "EllipseCutter",
    "EllipseMaskItem",
    "LassoSegment",
    "MagicWandCutter",
    "MagneticLassoCutter",
    "MaskItem",
    "OneCutCutter",
    "OneCutMaskItem",
    "PolygonCutter",
    "PolygonMaskItem",
    "RectCutter",
    "RectMaskItem",
    "RegionMaskItem",
    "create_default_cutter_registry",
]
