import os

# --- 全域常數 ---

# 專案根目錄與資源目錄
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS_DIR = os.path.join(PROJECT_ROOT, "assets")
LOCALES_DIR = os.path.join(ASSETS_DIR, "locales")

# 多國語言設定
LANG_ZH_TW = "zh_TW"
LANG_ZH_CN = "zh_CN"
LANG_EN = "en"
LANG_JA = "ja"
LANG_KO = "ko"

SUPPORTED_LANGUAGES = (
    LANG_ZH_TW,
    LANG_ZH_CN,
    LANG_EN,
    LANG_JA,
    LANG_KO,
)
DEFAULT_LANGUAGE = LANG_EN

LANGUAGE_DISPLAY_NAMES = {
    LANG_ZH_TW: "繁體中文",
    LANG_ZH_CN: "简体中文",
    LANG_EN: "English",
    LANG_JA: "日本語",
    LANG_KO: "한국어",
}

# 支援的影像副檔名
VALID_IMAGE_EXTS = ('.png', '.jpg', '.jpeg', '.bmp', '.webp', '.gif')

# 輸出格式設定
EXPORT_FORMAT_PNG = "png"
EXPORT_FORMAT_ORIGINAL = "original"
VALID_EXPORT_FORMATS = (EXPORT_FORMAT_PNG, EXPORT_FORMAT_ORIGINAL)

# 預設輸出與遮罩底色設定（預設 PNG + 全透明，實色備援為白色）
DEFAULT_EXPORT_FORMAT = EXPORT_FORMAT_PNG
DEFAULT_MASK_TRANSPARENT = True
DEFAULT_MASK_COLOR = "#ffffff"

# 設定對話框預設常用色塊
MASK_COLOR_PRESETS = (
    ("#ffffff", "color.white"),
    ("#000000", "color.black"),
    ("#cbd5e1", "color.light_gray"),
    ("#334155", "color.dark_gray"),
)

# 副檔名對應 Qt 儲存格式與品質（GIF 由程式強制改以 PNG 輸出）
EXT_TO_QT_FORMAT = {
    ".png": ("PNG", -1),
    ".jpg": ("JPEG", 95),
    ".jpeg": ("JPEG", 95),
    ".bmp": ("BMP", -1),
    ".webp": ("WEBP", 95),
}

# 中央操作區圖片下方淺灰棋盤格設定
CHECKERBOARD_TILE_SIZE = 8
CHECKERBOARD_COLOR_LIGHT = "#e2e8f0"
CHECKERBOARD_COLOR_DARK = "#cbd5e1"

# 縮圖最大尺寸 (px)
THUMBNAIL_SIZE = 320

# 側邊欄縮圖虛擬化參數（每側 LRU 快取上限、可視區上下預載張數）
THUMBNAIL_CACHE_MAX_ITEMS = 250
THUMBNAIL_PREFETCH_MARGIN = 8

# 遮罩（Undo / Redo）上限（超過時將最舊遮罩合併至記憶體暫存圖片）
MAX_MASKS = 10

# 近似色區域裁切器（魔術棒）預設設定
MAGIC_WAND_MIN_TOLERANCE = 0
MAGIC_WAND_MAX_TOLERANCE = 255
DEFAULT_MAGIC_WAND_TOLERANCE = 28
DEFAULT_MAGIC_WAND_CONSIDER_ALPHA = False

# 區域裁切器（方塊／多邊形）調整階段操作模式設定
CUTTER_CONTROL_CURSOR = "cursor"
CUTTER_CONTROL_PANEL = "panel"
VALID_CUTTER_CONTROL_MODES = (CUTTER_CONTROL_CURSOR, CUTTER_CONTROL_PANEL)
DEFAULT_CUTTER_CONTROL_MODE = CUTTER_CONTROL_CURSOR

# 弧形裁切器曲線模式設定
ARC_CURVE_BEZIER = "bezier"
ARC_CURVE_CIRCULAR = "circular"
VALID_ARC_CURVE_MODES = (ARC_CURVE_BEZIER, ARC_CURVE_CIRCULAR)
DEFAULT_ARC_CURVE_MODE = ARC_CURVE_BEZIER

# 筆刷塗抹裁切器設定
BRUSH_MIN_SIZE = 1
BRUSH_MAX_SIZE = 200
DEFAULT_BRUSH_SIZE = 24
BRUSH_SHAPE_ROUND = "round"
BRUSH_SHAPE_SQUARE = "square"
VALID_BRUSH_SHAPES = (BRUSH_SHAPE_ROUND, BRUSH_SHAPE_SQUARE)
DEFAULT_BRUSH_SHAPE = BRUSH_SHAPE_ROUND

# 設定檔路徑
SETTINGS_FILE = "settings.json"

# 預設視窗幾何
DEFAULT_WIN_WIDTH = 1100
DEFAULT_WIN_HEIGHT = 750
DEFAULT_WIN_X = 100
DEFAULT_WIN_Y = 100

# 介面模式與低解析度提示設定
UI_MODE_STANDARD = "standard"
UI_MODE_COMPACT = "compact"
VALID_UI_MODES = (UI_MODE_STANDARD, UI_MODE_COMPACT)
DEFAULT_UI_MODE = UI_MODE_STANDARD
DEFAULT_SUPPRESS_LOW_RES_PROMPT = False
DEFAULT_SUPPRESS_OPTIONAL_DEP_PROMPT = False
LOW_RES_PROMPT_WIDTH_THRESHOLD = 1150
LOW_RES_PROMPT_HEIGHT_THRESHOLD = 680
