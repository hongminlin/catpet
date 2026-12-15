@echo off
chcp 65001 >nul
python -m pip install PySide6-Essentials pynput
start "" pythonw cat_pet.py
