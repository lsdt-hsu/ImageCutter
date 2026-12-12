# ImageCutter「使用說明」頁面共通設計規範

本文件記錄 ImageCutter「使用說明」（Setup Wizard）的共通設計原則、視覺標準、動畫物理要求、響應式尺寸與多國語系規範，作為後續新增功能說明頁面的統一準則。

---

## 1. 整體定位與互動原則

- **入口位置與快捷鍵**
  - 主視窗中央工具列於「設定」按鈕右側配置 `?` 按鈕（`btn_help`），並提供 `F1` 快捷鍵呼叫。
  - 在裁切工具進行中仍可隨時開啟使用說明，關閉後維持原有工具狀態與編輯草稿不中斷。
  - 若開啟時正處於中鍵原點平移模式，應先安全退出平移模式再顯示說明視窗。
- **分頁式 Wizard 設計**
  - 採用 Setup Wizard 分頁形式（`HelpWizardDialog`），每頁聚焦介紹 1 個或一組高度相關的功能。
  - 若單項功能包含多種操作模式、擠在同頁會影響 `640×480` 可讀性時（例如平移三法），優先拆分為 2 頁呈現。
- **導覽與鍵盤支援**
  - 底部提供「上一頁」／「下一頁」（末頁顯示「開始使用」／`Done`）與可點擊的分頁進度點（Step Indicator Dots）。
  - 鍵盤支援：`Left`／`PageUp` 上一頁、`Right`／`PageDown` 下一頁、`Home`／`End` 跳至首尾頁、`Enter`／`Return` 下一頁或末頁關閉、`Escape` 隨時關閉。

---

## 2. 視覺與內容原則（以圖為主、極簡文字）

- **純向量圖解優先**
  - 所有說明圖統一以 `PyQt6` `QPainter` 向量繪製，不使用靜態截圖，確保在 `640×480`、1080p 與 4K／HiDPI 螢幕皆銳利清晰，且天然相容全語系。
- **高圖文佔比與極簡文案**
  - 中央圖解畫布應占對話框整體高度約 **75%～80%**，避免長段落說明文字。
  - 每頁底部僅保留 **2～3 個短詞圖例膠囊**（`#HelpWizardLegendBadge`），控制於一眼可掃讀的長度。
- **去雜訊與直覺視覺隱喻**
  - 畫面只保留與該頁核心功能直接相關的元素，移除非必要的輔助控制項（例如縮放示意頁不放多餘的 Slider 或百分比數值）。
  - 以直覺圖形表達因果關係（例如以剪刀與缺邊、缺角且透出透明棋盤格的縮圖表達「來源 → 裁切 → 輸出」）。
- **深色主題統一色票（對齊 `assets/style.qss`）**
  - 畫布／對話框背景：`#0b0f19`、`#0f172a`
  - 卡片底色與邊框：`#111827`、`#1e293b`、邊框 `#334155`
  - 主要強調色（來源／主按鈕）：Indigo `#4f46e5`／`#6366f1`
  - 導出／完成強調色：Emerald `#10b981`／`#34d399`
  - 滑鼠按鍵與焦點高亮：Amber `#f59e0b`／`#fbbf24`
  - 滾輪與中鍵原點平移高亮：Sky `#0284c7`／`#38bdf8`

---

## 3. 動態示意與物理真實性規範

- **必須忠實對應程式真實行為**
  - 動畫不可為了做效果而出現與實際操作相反或失真的移動：
    - **滾輪縮放**：須呈現「於 A 點 Zoom In → 游標移至 B 點 → 於 B 點 Zoom Out → 游標移回 A 點」的完整循環，縮放以游標座標為錨點並遵循視窗邊界夾限（對齊真實 `ImageScrollArea` 捲動條行為）。
    - **中鍵原點平移**：畫布位移須由「游標方向＋距離分級速度」對時間積分計算。游標位於原點靜止區時畫面完全不動；游標位於某側（例如右上方）時，即使往原點退回減速，視窗仍應持續朝該方向移動、絕不可倒退，唯有游標移至反側（例如左下方）時才朝反方向平移。
- **週期閉合與靜態關鍵幀**
  - 動畫以正規化相位 `phase ∈ [0.0, 1.0)` 驅動，首尾銜接必須連續無跳動。
  - `phase = 0.0` 本身須為清楚易懂的靜態關鍵幀（開啟瞬間即可看懂，亦利於自動化渲染測試）。
- **低耗能生命週期管理**
  - `QTimer`（約 30 FPS）僅於對話框可見且該頁為目前分頁時啟動；切換頁面、隱藏或關閉對話框時立即停止所有計時器。
- **可測試性**
  - 涉及複雜運動規律的圖解，應將狀態計算抽離為無狀態的純方法（例如 `sample_motion_at_cycle(t)`），方便撰寫單元測試驗證方向單調性、靜止區與週期閉合。

---

## 4. 自適應螢幕尺寸與 `640×480` 最小解析度

- **動態視窗尺寸（`HelpWizardDialog.compute_target_size`）**
  - 開啟時依據 `parent.screen()` → `self.screen()` → `QApplication.primaryScreen()` 之 `availableGeometry()`（已扣除工作列）自動計算尺寸並置中夾限。
  - 預留作業系統標題列與視窗邊框緩衝：
    - **小螢幕（`avail_w <= 720` 或 `avail_h <= 520`，含 `640×480`）**：水平預留 `24px`、垂直預留 `44px`，目標尺寸上限 `600×400`（`640×432` 可用區下為 `600×388`），`minimumSize` 不超過 `540×360`，保證整張視窗完整不溢位。
    - **中大螢幕**：依可用空間比例展開並夾限於 `900×620` 上限，同時限制長寬比避免過度扁平或細長。
- **雙密度響應（`compact` / `normal`）**
  - 對話框寬度 `< 640` 或高度 `< 440` 時自動切換 `density="compact"`，透過 Dynamic Property 與 QSS 縮減 Header／Footer 高度、內外邊距與字級，確保低解析度下圖解畫布仍保有充裕高度。
- **解析度無關的虛擬座標系**
  - 所有圖解繼承 `HelpIllustrationWidget`，統一於 `640 × 340` 虛擬畫布繪製，透過 Uniform Aspect-Fit 等比例置中縮放，不因視窗大小或 DPI 變更而變形或裁切。

---

## 5. 多國語系（i18n）規範

- 所有介面文字、分頁標題、圖例膠囊與圖內短標籤一律透過 `src.i18n.t(...)` 取得，禁止硬編碼。
- 翻頁按鈕語意統一採「分頁」用詞（而非安裝步驟）：
  - `zh_TW`：`← 上一頁` / `下一頁 →`
  - `zh_CN`：`← 上一页` / `下一页 →`
  - `en`：`← Previous` / `Next →`
  - `ja`：`← 前へ` / `次へ →`
  - `ko`：`← 이전` / `다음 →`
- 全部 5 個語系檔（`assets/locales/{zh_TW,zh_CN,en,ja,ko}.json`）之鍵值集合與 `{format}` 佔位符必須 100% 同步一致；移除介面元素時亦須同步清理不再使用的鍵值。

---

## 6. 新增說明分頁標準流程（Checklist）

1. **實作圖解元件（`src/widgets/help_illustrations.py`）**
   - 繼承 `HelpIllustrationWidget` 並實作 `draw_scene(painter, phase)`。
   - 優先複用既有共用繪圖原語：`draw_rounded_card`、`draw_step_circle`、`draw_keycap`、`draw_arrow`、`draw_mouse_diagram`、`draw_cursor_pointer`、`draw_hand_cursor`、`draw_pan_origin_ring`、`draw_scissors_icon`、`draw_mini_landscape_image`、`draw_cropped_landscape_thumbnail`。
2. **註冊分頁（`src/widgets/help_wizard.py`）**
   - 於 `create_default_help_pages()` 新增一筆 `HelpPageSpec(page_id, title_key, illustration_factory, badge_keys)`。
3. **補齊 5 國語系（`assets/locales/*.json`）**
   - 新增 `help.page.<page_id>.*` 全部鍵值（標題、圖內極簡標籤、底部短詞圖例）。
4. **補齊測試與驗證（`tests/test_help_wizard.py`）**
   - 更新分頁清單／頁數斷言；若含複雜動畫物理邏輯，補充對應確定性單元測試。
   - 執行：
     - `python -m unittest tests/test_help_wizard.py tests/test_localization.py -v`
     - `python -m unittest discover -s tests -v`
