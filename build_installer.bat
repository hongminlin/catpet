@echo off
chcp 65001 >nul
echo [1/3] 安裝套件...
python -m pip install --upgrade pip
python -m pip install PySide6-Essentials pynput pyinstaller
echo [2/3] 打包 CatPet.exe ...
python -m PyInstaller --noconfirm --onefile --noconsole --name CatPet --icon cat.ico --hidden-import cat_assets --hidden-import pynput.keyboard._win32 --hidden-import pynput.mouse._win32 --exclude-module tkinter cat_pet.py
echo [3/3] 製作安裝程式（需要 Inno Setup 6）...
set ISCC="%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if not exist %ISCC% set ISCC="%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not exist %ISCC% (
  echo 找不到 Inno Setup。請先安裝：https://jrsoftware.org/isdl.php  或直接用 dist\CatPet.exe
  pause & exit /b
)
%ISCC% installer.iss
echo 完成！安裝程式在 dist\CatPet-Setup.exe
pause
