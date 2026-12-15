@echo off
chcp 65001 >nul
echo [1/3] 安裝套件（第一次需要幾分鐘）...
python -m pip install --upgrade pip
python -m pip install PySide6-Essentials pynput pyinstaller
echo [2/3] 打包成 CatPet.exe ...
python -m PyInstaller --noconfirm --onefile --noconsole --name CatPet --icon cat.ico --hidden-import cat_assets --hidden-import pynput.keyboard._win32 --hidden-import pynput.mouse._win32 --exclude-module tkinter cat_pet.py
echo [3/3] 完成！請到 dist 資料夾拿 CatPet.exe
pause
