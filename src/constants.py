import os

# --- 全域常數 ---

# 專案根目錄與資源目錄
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS_DIR = os.path.join(PROJECT_ROOT, "assets")

# 支援的影像副檔名
VALID_IMAGE_EXTS = ('.png', '.jpg', '.jpeg', '.bmp', '.webp', '.gif')

# 縮圖最大尺寸 (px)
THUMBNAIL_SIZE = 320

# 側邊欄縮圖虛擬化參數（每側 LRU 快取上限、可視區上下預載張數）
THUMBNAIL_CACHE_MAX_ITEMS = 250
THUMBNAIL_PREFETCH_MARGIN = 8

# 遮罩上限
MAX_MASKS = 10

# 設定檔路徑
SETTINGS_FILE = "settings.json"

# 預設視窗幾何
DEFAULT_WIN_WIDTH = 1100
DEFAULT_WIN_HEIGHT = 750
DEFAULT_WIN_X = 100
DEFAULT_WIN_Y = 100
