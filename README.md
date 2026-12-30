# ImageCutter

[繁體中文](#zh-tw) | [English](#en)

---

<a id="zh-tw"></a>
## 繁體中文

這就是一個用 Python（PyQt6）寫的桌面圖片裁切工具，用來瀏覽資料夾裡的圖片、把不需要的部分遮掉／切掉，再框出想要的範圍另外存出來。

---

### 關於這個專案

- 這個工具是軟體工程師在閒暇時間，指揮 **Antigravity** 實作完成的。
- 製作這個工具完全出於個人興趣，**不保證會持續新增功能、維護或修復 bug**。
- 如果你覺得有哪裡不合用、或想增加其他功能，非常歡迎直接複製（Clone / Fork）這份專案回去自行修改與開發。

---

### 設計邏輯：不修改、不覆蓋原檔

跟大部分影像編輯程式「開一張圖 → 編輯 → 存檔覆蓋（或每次手動另存新檔）」的做法不太一樣，ImageCutter 採用**來源與輸出分離**的工作方式：

- 視窗分為左（來源資料夾）、中（畫布編輯區）、右（輸出資料夾）三欄。
- 在左側挑選來源圖片、在中央畫布加上裁切遮罩與框選範圍後，按下「**導出**」，程式會把裁切結果**自動依序遞增編號**（例如 `001.png`、`002.png`，或接續目標資料夾裡最後一張圖片的編號往下編）存進右側指定的輸出資料夾。
- **全程不會修改或覆蓋來源圖片，也不會覆蓋輸出資料夾內既有的檔案。**

這樣在處理同一批素材圖，或想從同一張大圖反覆切出多張小圖時，可以放心一直切、一直存到同一個目標目錄裡，不用擔心手滑覆蓋掉原圖或之前的輸出。

---

### 使用方式

#### 基本流程

1. 點左側欄的 `📁 來源...`，選擇要瀏覽與裁切的圖片來源資料夾（支援 `.png`、`.jpg`、`.jpeg`、`.bmp`、`.webp`、`.gif`；其中 GIF 會以 PNG 處理，動態 GIF 僅載入首幀）。
2. 點右側欄的 `📤 輸出...`，選擇裁切結果要匯出的目標資料夾。
3. 在中央畫布按**右鍵**開啟環形選單（精簡模式下為兩列浮動工具列）：
   - **加上裁切遮罩（選用）**：先用各種裁切工具把不要的區域遮掉（預設會挖成全透明，也可在設定改成實色；支援疊加多層遮罩與復原／重做）。
   - **框選匯出範圍**：選擇「框選範圍」，點選兩個角畫出黃色選取框，決定最後要匯出的矩形區域。畫完後可直接拖曳黃框的邊線或角落微調大小，將游標移到黃框邊線或角落上按右鍵可移除框選。
4. 確認黃色框選範圍與輸出資料夾都就緒後，點擊上方工具列的「**導出**」，裁切後的圖片就會自動編號存進右側輸出資料夾，並立刻顯示在右側縮圖列。

#### 內建裁切工具

在中央畫布按右鍵叫出選單後，外圈（或工具列下排）提供多種裁切工具：

- **近似色裁切**：點擊圖片上的相近顏色區域（類似魔術棒），可透過旁側浮動面板調整容差門檻與是否考量透明度。
- **一刀切**：點選起點與切線方向拉出一條直線，直接切除其中一側。
- **多邊形裁切**：逐點描出多邊形（點滿 3 點以上後點擊起點或按 `Enter` 閉合），完成閉合後可拖曳頂點微調。
- **方塊裁切**：點選兩角畫出矩形遮罩，可拖曳邊線或角落微調。
- **圓形／橢圓裁切**：點選兩角畫出橢圓（按住 `Shift` 可鎖定為正圓），可拖曳外框或控制點微調。
- **弧形裁切**：設定直線起點與終點後拉出弧度；支援自由 Quadratic Bézier 弓型，也可按住 `Shift` 或透過控制面板切換為對稱圓弧，另一側副邊同樣可拉彎。
- **筆刷裁切**：按住左鍵自由塗抹（或點擊單點）建立遮罩；可於浮動面板調整筆刷大小（`[` / `]` 快捷調整）、圓形／方形筆頭與切換草稿擦除模式修正誤塗，最後按 `Enter` 或「套用」一次合併提交。

> 多邊形裁切、方塊裁切、圓形／橢圓裁切與弧形裁切在調整階段時，可以按 `Space`（或點擊工具列按鈕）在「**指哪切哪**」與「**浮動控制列**」兩種操作模式之間切換，方便決定要切內側或外側並套用遮罩。

#### 常用操作與快捷鍵

| 操作 / 快捷鍵 | 功能說明 |
| --- | --- |
| `滑鼠滾輪` | 以游標位置為中心放大／縮小畫布 |
| `左鍵拖曳` | 平移畫布 |
| `右鍵`（一般模式） | 開啟環形選單（若游標停在黃框邊線／角落上，按右鍵為移除框選） |
| `右鍵` 或 `Esc`（工具模式） | 退回上一步，或取消目前使用的工具 |
| `連按兩下 Esc`（一般模式） | 跳出確認視窗，清除目前圖片上的所有遮罩 |
| `←` / `→` | 切換上一張／下一張來源圖片 |
| `Ctrl+Z` | 復原上一個遮罩 |
| `Ctrl+Y` 或 `Ctrl+Shift+Z` | 重做遮罩 |
| `Space` | 在支援的裁切器調整階段切換「指哪切哪／控制列」模式 |

#### 設定說明

點擊工具列右上角的 `⚙ 設定`，可以調整以下項目：

- **輸出格式**：選擇統一以 PNG 輸出，或是照原圖格式輸出（GIF 固定以 PNG 輸出）。
- **裁切（遮罩）底色**：可設為全透明（僅 PNG 輸出可用），或指定實色（提供常用色塊與自訂選色）。
- **介面模式**：支援「標準模式」（雙圈環形選單，適合在大螢幕上輕鬆操作）與「精簡模式」（兩列浮動圖示工具列，會縮減介面佔用、釋放更多空間給中央編輯區；啟動時若偵測到較低解析度螢幕也會主動詢問是否切換）。
- **自動記憶狀態**：視窗大小位置、側邊欄顯示狀態與寬度、上次使用的來源／輸出資料夾等設定，會自動儲存在專案根目錄的 `settings.json`。

---

### 環境需求與啟動方式

- **Python 版本**：建議使用 Python 3.10 以上版本。

#### 直接啟動（會自動檢查並引導安裝套件）

```bash
python main.py
```

程式啟動時會檢查目前環境是否已安裝必要套件（`PyQt6`）與選用套件（`numpy`、`opencv-python-headless`，預設以避免與 PyQt6 衝突並縮小安裝體積，亦完整相容 `opencv-python`）：
- **只裝不改**：程式內一鍵安裝僅會處理「尚未安裝」的套件（並可選擇 `opencv-python-headless` 或 `opencv-python`）；若安裝預檢發現可能連帶更動既有套件，會跳出二次確認。
- **不自動覆寫既有套件**：凡已安裝但版本超出支援範圍的套件，為避免影響電腦上其他 Python 程式，不會自動升級或降級，改提供「建立獨立 `.venv`」與手動調整指令，並允許選擇嘗試啟動。
- `numpy` 與 `opencv-python-headless`（或 `opencv-python`）用於加速「近似色裁切」與啟用「磁性套索裁切」；若未安裝，程式仍可啟動，近似色裁切會自動降級為純 Python 執行。
- 可於「⚙ 設定」中點擊「重設提醒」，重新啟用被忽略的啟動環境檢查提示。

#### 手動安裝套件後啟動

```bash
pip install -r requirements.txt
python main.py
```

#### Windows 建立捷徑（選用）

```bash
python create_shortcut.py
```

執行後會在專案根目錄產生 `ImageCutter.lnk`（以 `pythonw.exe` 啟動主程式，不會跳出黑色命令列視窗），可自行複製或拖曳到桌面使用。

---

### 自行修改與測試

如果你複製了這份專案回去調整或擴充功能，可以執行現有的單元測試確認基本功能是否正常：

```bash
python -m unittest discover -s tests
```

---

<a id="en"></a>
## English

This is a simple desktop image cropping tool built with Python (PyQt6). You can use it to browse images in a folder, cut or mask out the parts you don't want, select the region you need, and save it out.

---

### About This Project

- This tool was built by a software engineer in their spare time by directing **Antigravity**.
- It is purely a hobby project. **There is no guarantee of ongoing feature additions, maintenance, or bug fixes.**
- If anything doesn't fit your needs or you'd like to add more features, feel free to clone or fork this repository and develop it yourself.

---

### Design Philosophy: Never Modify or Overwrite Originals

Unlike most image editors that follow an "open image -> edit -> save over the file (or manually Save As)" workflow, ImageCutter separates **source** and **export** directories:

- The window has three panes: left (source folder), center (canvas), and right (export folder).
- After picking a source image on the left, applying cut masks and drawing a crop box on the center canvas, clicking **導出** (Export) saves the result into the export folder on the right with **auto-incrementing filenames** (e.g., `001.png`, `002.png`, or continuing from the last numbered image already in the target folder).
- **Source images are never modified or overwritten, and existing files in the export folder are never overwritten either.**

This makes it handy when working through a batch of asset images or repeatedly cutting multiple pieces out of a single large image into one target folder without worrying about overwriting anything by mistake.

---

### How to Use

#### Basic Workflow

1. Click `📁 來源...` (Source) on the left sidebar to choose a folder of source images (supports `.png`, `.jpg`, `.jpeg`, `.bmp`, `.webp`, `.gif`; GIFs are handled as PNG, and animated GIFs only load the first frame).
2. Click `📤 輸出...` (Export) on the right sidebar to choose the destination folder for exported images.
3. **Right-click** on the center canvas to open the radial menu (or the two-row floating toolbar in Compact mode):
   - **Apply cut masks (optional)**: Use the cropping tools to mask out unwanted areas (transparent by default, or a solid color in Settings; multiple masks can be stacked, undone, and redone).
   - **Select export region**: Choose `框選範圍` (Select Box) and click two corners to draw a yellow selection box defining the rectangular area to export. Drag its edges or corners to adjust, or right-click on an edge/corner to remove the box.
4. Once both the yellow selection box and the export folder are ready, click **導出** (Export) on the top toolbar. The cropped image will be saved with the next sequential filename into the export folder and appear in the right sidebar thumbnails.

#### Built-in Cropping Tools

Right-clicking on the canvas opens the menu with several cropping tools in the outer ring (or bottom toolbar row):

- **近似色裁切 (Magic Wand)**: Click a color region to select similar colors; adjust tolerance and whether alpha is considered via the floating panel.
- **一刀切 (One Cut)**: Click a start point and direction to draw a straight cut line and remove one side.
- **多邊形裁切 (Polygon Cutter)**: Place vertices (3 or more points, then click the start point or press `Enter` to close), then drag vertices to fine-tune.
- **方塊裁切 (Rect Cutter)**: Click two corners to define a rectangular mask, then drag edges or corners to adjust.
- **圓形／橢圓裁切 (Ellipse Cutter)**: Click two corners to draw an ellipse (hold `Shift` to lock a circle), then drag the frame or handles to adjust.
- **弧形裁切 (Arc Cutter)**: Set start and end points, then pull out the curve; supports free Quadratic Bézier arcs or holding `Shift` (or using the panel) to switch to a symmetric circular arc, and the opposite edge can also be curved.
- **筆刷裁切 (Brush Cutter)**: Drag or click to freely paint a mask; adjust brush size (`[` / `]` shortcuts), round/square tip, and toggle eraser mode to refine the draft via the floating panel, then press `Enter` or Apply to commit as a single mask.

> During the adjustment phase of Polygon, Rect, Ellipse, and Arc cutters, you can press `Space` (or click the toolbar button) to toggle between **指哪切哪** (Point-and-Cut) and **控制列** (Floating Control Panel) modes to choose whether to cut inside or outside and apply the mask.

#### Controls & Shortcuts

| Action / Shortcut | Description |
| --- | --- |
| `Mouse Wheel` | Zoom canvas centered on the cursor |
| `Left-Drag` | Pan the canvas |
| `Right-Click` (Normal mode) | Open radial menu (or remove the yellow selection box if hovering its edge/corner) |
| `Right-Click` or `Esc` (Tool mode) | Step back or cancel the active tool |
| `Double-tap Esc` (Normal mode) | Prompt to clear all masks on the current image |
| `←` / `→` | Switch to previous / next source image |
| `Ctrl+Z` | Undo last mask |
| `Ctrl+Y` or `Ctrl+Shift+Z` | Redo mask |
| `Space` | Toggle Point-and-Cut / Control Panel mode during supported cutter adjustment |

#### Settings

Click `⚙ 設定` (Settings) on the top-right toolbar to configure:

- **Output Format**: Export everything as PNG, or keep the original image format (GIFs always export as PNG).
- **Mask Fill Color**: Transparent (available for PNG export only) or a solid color (presets or custom color picker).
- **UI Mode**: Supports **Standard Mode** (dual-ring radial menu, comfortable for casual operation on larger screens) and **Compact Mode** (two-row floating icon toolbar that reduces UI footprint and frees up more space for the center editing canvas; on startup, the app also prompts to switch if a lower-resolution screen is detected).
- **Remember State**: Window geometry, sidebar visibility and widths, last used folders, and other preferences are automatically saved to `settings.json` in the project root.

---

### Requirements & Running

- **Python**: Python 3.10 or later is recommended.

#### Launch Directly (with automatic dependency check & installer prompt)

```bash
python main.py
```

On startup, the app checks whether required (`PyQt6`) and optional packages (`numpy`, `opencv-python-headless` by default to avoid PyQt6 conflicts and reduce install size, also fully compatible with `opencv-python`) are installed:
- **Install-only policy**: One-click install only installs *missing* packages (with a choice between `opencv-python-headless` and `opencv-python`). A dry-run precheck asks for confirmation if installing would alter any existing package.
- **Never overwrite existing versions**: Incompatible installed packages are never automatically upgraded or downgraded, to avoid breaking other Python apps. Instead, the dialog offers isolated `.venv` setup commands, exact manual update commands, and an option to try launching anyway.
- `numpy` and `opencv-python-headless` (or `opencv-python`) speed up Magic Wand (`近似色裁切`) and enable Magnetic Lasso; if absent, Magic Wand automatically falls back to pure Python.
- You can reset suppressed startup reminders anytime from **Settings** (`⚙ 設定`).

#### Manual Installation

```bash
pip install -r requirements.txt
python main.py
```

#### Create a Windows Shortcut (Optional)

```bash
python create_shortcut.py
```

This creates `ImageCutter.lnk` in the project root (launching via `pythonw.exe` without a console window), which you can copy or drag to your desktop.

---

### Customization & Tests

If you clone this project to modify or extend it, you can run the existing unit tests to check core behavior:

```bash
python -m unittest discover -s tests
```
