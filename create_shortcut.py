import os
import sys
import subprocess

def main():
    # 1. 取得專案根目錄與核心檔案的絕對路徑
    project_dir = os.path.dirname(os.path.abspath(__file__))
    main_py = os.path.join(project_dir, "main.py")
    icon_path = os.path.join(project_dir, "icons", "app_icon.ico")
    
    # 2. 尋找並設定 pythonw.exe (用於啟動 GUI 且不彈出命令提示字元視窗)
    python_exe = sys.executable
    pythonw_exe = python_exe.lower().replace("python.exe", "pythonw.exe")
    if not os.path.exists(pythonw_exe):
        pythonw_exe = python_exe
        
    print("正在偵測路徑設定...")
    print(f"  * 專案目錄: {project_dir}")
    print(f"  * 程式入口: {main_py}")
    print(f"  * 圖示路徑: {icon_path}")
    print(f"  * 執行環境: {pythonw_exe}")
    
    # 3. 檢查關鍵檔案是否存在
    if not os.path.exists(main_py):
        print("錯誤: 找不到 main.py 入口檔案！")
        return
    if not os.path.exists(icon_path):
        print("警告: 找不到圖示檔 icons/app_icon.ico，將建立無自訂圖示的捷徑。")
        icon_path = ""


    # 5. 構建 PowerShell 腳本以利用 Windows COM 元件在專案根目錄建立捷徑
    ps_script = f"""
    $WshShell = New-Object -ComObject WScript.Shell
    $ShortcutPath = Join-Path '{project_dir}' 'ImageCutter.lnk'
    $Shortcut = $WshShell.CreateShortcut($ShortcutPath)
    $Shortcut.TargetPath = '{pythonw_exe}'
    $Shortcut.Arguments = '"{main_py}"'
    $Shortcut.WorkingDirectory = '{project_dir}'
    """
    
    if icon_path:
        ps_script += f"\n    $Shortcut.IconLocation = '{icon_path}'"
        
    ps_script += "\n    $Shortcut.Save()"
    
    # 6. 執行 PowerShell 腳本
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_script],
            capture_output=True,
            text=True,
            check=True
        )
        print("\n[成功] 捷徑 'ImageCutter' 已建立於您的專案根目錄！")
        print("您可以手動將其複製或拖曳至桌面或任何您想要放置的位置。")
    except subprocess.CalledProcessError as e:
        print(f"\n[失敗] 無法建立捷徑。錯誤訊息：\n{e.stderr}")
    except Exception as e:
        print(f"\n[失敗] 執行捷徑建立程式時發生非預期錯誤：{e}")

if __name__ == "__main__":
    main()
