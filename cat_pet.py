"""
桌面貓咪 CatPet v3  (PySide6 / Qt, 抗鋸齒 + 彈簧物理動畫)
- 打字：左手負責左半邊鍵、右手負責右半邊鍵，按到的那顆鍵會亮起並下沉
- 滑鼠：小滑鼠跟著你的游標滑動，貓咪伸手推；點擊會按下；眼睛與頭跟著游標
- 閒置 90 秒會睡著，一動就醒
- 左鍵拖曳移動｜滑鼠滾輪換裝｜右鍵或系統匣圖示開選單
"""
import base64
import collections
import datetime
import json
import math
import os
import random
import sys
import tempfile
import time

from PySide6.QtCore import QLockFile, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import (QAction, QActionGroup, QBrush, QColor, QFont, QIcon,
                           QPainter, QPainterPath, QPen, QPixmap, QPolygonF,
                           QRadialGradient)
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon, QWidget

try:  # 沒有顯示環境（測試用）時不讓程式崩潰
    from pynput import keyboard as pk
    from pynput import mouse as pm
except Exception:  # pragma: no cover
    pk = pm = None

try:  # 三花貓閒置貼圖（內嵌在 cat_assets.py）
    from cat_assets import STICKERS
except Exception:  # pragma: no cover
    STICKERS = {}

# 閒置動作：名稱 -> (最短秒, 最長秒, 抽中權重)
IDLE_ACTS = {"sit": (6, 10, 3), "lie": (8, 14, 3), "wave": (5, 8, 2), "wink": (4, 6, 2),
             "dizzy": (4, 6, 1), "grumpy": (4, 7, 1), "angry": (3, 5, 1)}
STK_SCALE = 0.86   # 貼圖縮放（讓貓咪大小一致）

W, H = 320, 300
FUR, RIM = "#17171d", "#4a4a5e"
PINK = "#e98aa3"
CFG = os.path.join(os.path.expanduser("~"), ".cat_pet.json")


# ============================== 小工具 ==============================
def clamp(v, a, b):
    return a if v < a else b if v > b else v


def style(p, fill=None, line=None, w=1.0):
    p.setBrush(QBrush(QColor(fill)) if fill else QBrush(Qt.BrushStyle.NoBrush))
    if line:
        pen = QPen(QColor(line), w)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
    else:
        p.setPen(Qt.PenStyle.NoPen)


def ell(p, x, y, rx, ry):
    p.drawEllipse(QPointF(x, y), rx, ry)


def poly(p, pts):
    p.drawPolygon(QPolygonF([QPointF(x, y) for x, y in pts]))


def rrect(p, x, y, w, h, r):
    p.drawRoundedRect(QRectF(x, y, w, h), r, r)


def path_of(start, *segs, close=False):
    """segs: ('l',x,y) | ('q',cx,cy,x,y) | ('c',x1,y1,x2,y2,x,y)"""
    pa = QPainterPath(QPointF(*start))
    for s in segs:
        if s[0] == "l":
            pa.lineTo(s[1], s[2])
        elif s[0] == "q":
            pa.quadTo(s[1], s[2], s[3], s[4])
        else:
            pa.cubicTo(*s[1:])
    if close:
        pa.closeSubpath()
    return pa


def stroke2(p, path, w, fill, rim, rim_w=3.0):
    """先畫外框再畫本體，得到有描邊的粗線"""
    for col, ww in ((rim, w + rim_w), (fill, w)):
        pen = QPen(QColor(col), ww)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.strokePath(path, pen)


def heart(p, x, y, s, fill, line=None):
    style(p, fill, line, 1.2)
    p.drawPath(path_of((x, y + 0.9 * s),
                       ("c", x - 1.25 * s, y + 0.05 * s, x - 0.75 * s, y - 0.9 * s, x, y - 0.35 * s),
                       ("c", x + 0.75 * s, y - 0.9 * s, x + 1.25 * s, y + 0.05 * s, x, y + 0.9 * s),
                       close=True))


def star4(p, x, y, r, fill, rot=0.0):
    pts = []
    for i in range(8):
        a = rot + i * math.pi / 4
        rr = r if i % 2 == 0 else r * 0.3
        pts.append((x + rr * math.sin(a), y - rr * math.cos(a)))
    style(p, fill)
    poly(p, pts)


# ============================== 彈簧 ==============================
class Spring:
    def __init__(self, x=0.0, k=300.0, z=0.7):
        self.x, self.v, self.t, self.k = x, 0.0, x, k
        self.c = 2 * z * math.sqrt(k)

    def step(self, dt):
        n = int(dt / 0.006) + 1
        h = dt / n
        for _ in range(n):
            self.v += (self.k * (self.t - self.x) - self.c * self.v) * h
            self.x += self.v * h


# ============================== 鍵盤版面 / 按鍵對應 ==============================
KX0, PITCH, KW, KH = 84.0, 20.2, 17.0, 10.0
ROW_Y = (240.0, 252.0, 264.0)
ROW_OFF = (0.0, 6.0, 16.0)
ROWS = ("QWERTYUIOP", "ASDFGHJKL", "ZXCVBNM")
SPACE = (130.0, 273.0, 120.0, 10.0)  # x, y, w, h


def letter_pos(row, col):
    return (KX0 + ROW_OFF[row] + col * PITCH + KW / 2, ROW_Y[row] + KH / 2)


def build_keys():
    keys = []
    for r, letters in enumerate(ROWS):
        for c, _ in enumerate(letters):
            x = KX0 + ROW_OFF[r] + c * PITCH
            keys.append((QRectF(x, ROW_Y[r], KW, KH), (r + c) % 5 == 0))
    keys.append((QRectF(*SPACE), False))
    return keys


KEYS = build_keys()


def key_info(key, alt=[0]):
    """pynput 按鍵 -> (x, y, paw)；paw 0=左手 1=右手"""
    vk = getattr(key, "vk", None)
    if vk is None and hasattr(key, "value"):
        vk = getattr(key.value, "vk", None)
    ch = getattr(key, "char", None)
    name = getattr(key, "name", None) or ""
    letter = None
    if isinstance(vk, int) and 65 <= vk <= 90:
        letter = chr(vk)
    elif isinstance(vk, int) and 97 <= vk <= 122:
        letter = chr(vk).upper()
    elif ch and len(ch) == 1 and ch.isascii() and ch.isalpha():
        letter = ch.upper()
    if letter:
        for r, letters in enumerate(ROWS):
            if letter in letters:
                x, y = letter_pos(r, letters.index(letter))
                return x, y, 0 if x < 160 else 1
    digit = None
    if isinstance(vk, int) and 48 <= vk <= 57:
        digit = vk - 48
    elif ch and len(ch) == 1 and ch.isascii() and ch.isdigit():
        digit = int(ch)
    if digit is not None:
        x, y = letter_pos(0, (digit - 1) % 10)
        return x, y, 0 if x < 160 else 1
    if name == "space":
        alt[0] = 1 - alt[0]
        return SPACE[0] + SPACE[2] / 2, SPACE[1] + 5, alt[0]
    if name in ("enter", "backspace", "delete"):
        return 284.0, 252.0 + 4, 1
    if name.startswith(("shift", "ctrl", "alt", "cmd", "tab", "caps", "esc")):
        return 94.0, 268.0, 0
    if name in ("up", "down", "left", "right"):
        return 272.0, 278.0, 1
    x, y = letter_pos(0, abs(hash(str(key))) % 10)
    return x, y, 0 if x < 160 else 1


# ============================== 節慶自動換裝 ==============================
CNY = {2026: (2, 17), 2027: (2, 6), 2028: (1, 26), 2029: (2, 13), 2030: (2, 3)}
MID = {2026: (9, 25), 2027: (9, 15), 2028: (10, 3), 2029: (9, 22), 2030: (9, 12)}
DRG = {2026: (6, 19), 2027: (6, 9), 2028: (5, 28), 2029: (6, 16), 2030: (6, 5)}
EAS = {2026: (4, 5), 2027: (3, 28), 2028: (4, 16), 2029: (4, 1), 2030: (4, 21)}


def near(table, d, before, after):
    if d.year not in table:
        return False
    m, dd = table[d.year]
    delta = (d - datetime.date(d.year, m, dd)).days
    return -before <= delta <= after


def auto_costume(d=None):
    d = d or datetime.date.today()
    if d.month == 2 and d.day in (13, 14):  # 情人節當天優先
        return "valentine"
    if near(CNY, d, 5, 10) or (d.month == 1 and d.day <= 3):
        return "newyear"
    if d.month == 2 and 8 <= d.day <= 14:
        return "valentine"
    if near(EAS, d, 5, 1):
        return "easter"
    if near(DRG, d, 5, 1):
        return "dragon"
    if near(MID, d, 5, 1):
        return "midautumn"
    if (d.month == 10 and d.day >= 22) or (d.month == 11 and d.day == 1):
        return "halloween"
    if d.month == 12 and d.day <= 26:
        return "christmas"
    return "none"


# ============================== 服裝繪製 ==============================
# 每套服裝 = (名稱, back(p,t), head(p,cat,t), front(p,cat,t))
def snow(p, t, col="#ffffff", n=18):
    for i in range(n):
        x = (i * 37.3 + 12 * math.sin(t * 0.8 + i)) % W
        y = (t * (24 + (i % 4) * 8) + i * 41) % (H + 20) - 10
        style(p, col)
        ell(p, x, y, 1.4 + (i % 3) * 0.7, 1.4 + (i % 3) * 0.7)


def petals(p, t):
    for i in range(16):
        x = (i * 23.7 + t * 14 + 14 * math.sin(t * 0.9 + i)) % W
        y = (t * (22 + (i % 3) * 7) + i * 37) % (H + 20) - 10
        p.save()
        p.translate(x, y)
        p.rotate(t * 60 + i * 40)
        style(p, "#ffb7c9")
        ell(p, 0, 0, 5, 2.6)
        p.restore()


def confetti(p, t):
    cols = ["#ff6b6b", "#ffd43b", "#51cf66", "#4dabf7", "#da77f2"]
    for i in range(22):
        x = (i * 29.3 + 10 * math.sin(t + i)) % W
        y = (t * (34 + (i % 4) * 8) + i * 43) % (H + 20) - 10
        p.save()
        p.translate(x, y)
        p.rotate(t * 120 + i * 50)
        style(p, cols[i % 5])
        p.drawRect(QRectF(-2.5, -1.5, 5, 3))
        p.restore()


def hearts_up(p, t):
    for i in range(7):
        ph = (t * 0.32 + i / 7.0) % 1.0
        x = 160 + math.sin(t * 1.6 + i * 1.9) * 62
        y = 120 - ph * 125
        a = int(255 * min(1, ph * 6) * (1 - ph) ** 0.6)
        heart(p, x, y, 5 + (i % 3) * 2.5, QColor(255, 107, 138, a).name(QColor.NameFormat.HexArgb))


def lantern(p, x, t):
    s = math.sin(t * 1.8 + x) * 3.5
    cx = x + s
    p.setPen(QPen(QColor("#a33"), 1.6))
    p.drawLine(QPointF(x, 0), QPointF(cx, 16))
    style(p, "#ffd24a")
    rrect(p, cx - 9, 13, 18, 6, 2)
    style(p, "#e0262b", "#ffd24a", 1.6)
    ell(p, cx, 38, 19, 21)
    style(p, None, "#b81a1f", 1.2)
    for k in (-9, 0, 9):
        p.drawArc(QRectF(cx + k - 5 if k else cx - 5, 17, 10, 42), 90 * 16, 180 * 16)
    style(p, "#ffd24a")
    rrect(p, cx - 9, 57, 18, 6, 2)
    p.setPen(QPen(QColor("#ffd24a"), 2))
    p.drawLine(QPointF(cx, 63), QPointF(cx + s * 0.3, 82))
    for k in (-3, 0, 3):
        p.drawLine(QPointF(cx + s * 0.3, 82), QPointF(cx + s * 0.3 + k, 90))


def coin(p, x, y, t):
    p.setPen(QPen(QColor("#a33"), 1.6))
    p.drawLine(QPointF(x, y - 22), QPointF(x, y - 10))
    style(p, "#ffd24a", "#c9962a", 1.5)
    ell(p, x, y, 11, 11)
    style(p, "#9a2b1d")
    p.drawRect(QRectF(x - 3.5, y - 3.5, 7, 7))
    p.setPen(QPen(QColor("#e0262b"), 2.2))
    p.drawLine(QPointF(x, y + 11), QPointF(x + math.sin(t * 2) * 1.5, y + 22))


def bat(p, x, y, flap, s=1.0):
    p.save()
    p.translate(x, y)
    p.scale(s, s)
    style(p, "#2a1b3d")
    w = 10 + flap * 5
    p.drawPath(path_of((0, 0), ("q", -6, -w, -18, -4), ("q", -12, 2, -16, 8), ("q", -8, -2, -8, 2),
                       ("q", -3, -1, 0, 5), close=True))
    p.drawPath(path_of((0, 0), ("q", 6, -w, 18, -4), ("q", 12, 2, 16, 8), ("q", 8, -2, 8, 2),
                       ("q", 3, -1, 0, 5), close=True))
    ell(p, 0, 2, 4.5, 5.5)
    style(p, "#ffd43b")
    ell(p, -1.6, 1, 1, 1)
    ell(p, 1.6, 1, 1, 1)
    p.restore()


def h_antlers(p, cat, t):
    for d in (-1, 1):
        a = path_of((160 + d * 15, 60), ("q", 160 + d * 27, 38, 160 + d * 31, 16))
        b = path_of((160 + d * 24, 40), ("q", 160 + d * 35, 37, 160 + d * 45, 29))
        c2 = path_of((160 + d * 28, 26), ("q", 160 + d * 33, 24, 160 + d * 38, 17))
        for pa, w in ((a, 6.5), (b, 5), (c2, 4)):
            stroke2(p, pa, w, "#a8793f", "#6b4a22", 2.4)


def h_santa(p, cat, t):
    hat = path_of((108, 70), ("c", 110, 40, 140, 22, 172, 24), ("c", 192, 25, 210, 34, 220, 52),
                  ("c", 206, 52, 204, 62, 212, 70), close=True)
    style(p, "#d93a3a", "#8c1f1f", 2.2)
    p.drawPath(hat)
    style(p, "#ffffff", "#d9d9e6", 1.6)
    rrect(p, 100, 62, 120, 16, 8)
    style(p, "#ffffff", "#d9d9e6", 1.6)
    ell(p, 222, 54 + math.sin(t * 2.2) * 1.5, 9, 9)


def f_snow(p, cat, t):
    snow(p, t)


def f_newyear(p, cat, t):
    lantern(p, 30, t)
    lantern(p, 290, t + 1.2)
    coin(p, 160, 176, t)


def f_valentine(p, cat, t):
    hearts_up(p, t)
    heart(p, 160, 176, 11 + math.sin(t * 5) * 1.2, "#ff5d7e", "#c93657")


def h_bunny(p, cat, t):
    for d in (-1, 1):
        p.save()
        p.translate(160 + d * 32, 64)
        p.rotate(d * (9 + math.sin(t * 1.3 + d) * 2))
        style(p, "#fbfbff", "#cfcfe0", 2)
        ell(p, 0, -26, 12.5, 30)
        style(p, "#ffc2d1")
        ell(p, 0, -24, 6.5, 22)
        p.restore()


def h_dragon(p, cat, t):
    band = path_of((105, 80), ("q", 160, 58, 215, 80))
    stroke2(p, band, 8, "#e0262b", "#8c1318", 2.4)
    style(p, "#ffd24a", "#c9962a", 1.4)
    ell(p, 160, 68, 7, 7)
    for k, off in ((0, 0), (1, 6)):
        rb = path_of((212, 80 + k * 3), ("q", 232 + math.sin(t * 3 + k) * 4, 88 + off, 244, 108 + off))
        stroke2(p, rb, 5, "#e0262b", "#8c1318", 1.8)


def f_dragon(p, cat, t):
    x, y = 36, 218
    style(p, "#6aa84f", "#3d6b2a", 2)
    p.drawPath(path_of((x, y - 24), ("q", x + 9, y - 10, x + 22, y + 14), ("q", x, y + 24, x - 22, y + 14),
                       ("q", x - 9, y - 10, x, y - 24), close=True))
    p.setPen(QPen(QColor("#c9a227"), 2))
    for k in (-4, 4, 12):
        p.drawLine(QPointF(x - 16 + abs(k) * 0.3, y + k), QPointF(x + 16 - abs(k) * 0.3, y + k))
    style(p, "#ffffff80")
    for i in range(3):
        ph = (t * 0.5 + i / 3) % 1
        ell(p, x - 4 + math.sin(t * 2 + i * 2) * 5, y - 30 - ph * 20, 3 + ph * 2, 3 + ph * 2)


def b_midautumn(p, t):
    g = QRadialGradient(QPointF(272, 54), 58)
    g.setColorAt(0, QColor(255, 240, 170, 150))
    g.setColorAt(1, QColor(255, 240, 170, 0))
    p.setBrush(QBrush(g))
    p.setPen(Qt.PenStyle.NoPen)
    ell(p, 272, 54, 58, 58)
    style(p, "#fff4b8", "#f2d46a", 2)
    ell(p, 272, 54, 32, 32)
    style(p, "#f0e29a")
    ell(p, 260, 44, 7, 6)
    ell(p, 284, 62, 9, 8)
    ell(p, 268, 70, 4, 4)


def f_midautumn(p, cat, t):
    x, y = 36, 222
    style(p, "#c98a3b", "#8a5a1c", 2)
    ell(p, x, y, 20, 14)
    style(p, None, "#8a5a1c", 1.4)
    ell(p, x, y, 12, 8)
    p.drawLine(QPointF(x - 20, y), QPointF(x + 20, y))
    star4(p, x, y - 24 + math.sin(t * 3) * 2, 5, "#ffe08a", t)


def h_witch(p, cat, t):
    style(p, "#3f2569", "#24143f", 2.2)
    ell(p, 160, 66, 64, 11)
    cone = path_of((122, 64), ("c", 130, 38, 150, 18, 176, 8), ("c", 186, 18, 194, 38, 198, 64), close=True)
    style(p, "#4b2a7a", "#24143f", 2.2)
    p.drawPath(cone)
    style(p, "#f58a1f")
    poly(p, [(125, 58), (195, 58), (194, 48), (128, 48)])
    style(p, "#ffd43b")
    rrect(p, 152, 46, 16, 13, 2)
    style(p, "#4b2a7a")
    rrect(p, 156, 49, 8, 7, 1)


def f_halloween(p, cat, t):
    x, y = 40, 220
    style(p, "#f58a1f", "#b85c00", 2)
    ell(p, x, y, 23, 18)
    style(p, "#f9a03f", "#b85c00", 1.4)
    ell(p, x - 11, y, 10, 17)
    ell(p, x + 11, y, 10, 17)
    style(p, "#f9a03f", "#b85c00", 1.4)
    ell(p, x, y, 8, 18)
    stroke2(p, path_of((x, y - 17), ("q", x + 1, y - 24, x + 5, y - 27)), 5, "#4c8a2b", "#2d5a18", 1.4)
    style(p, "#4a2000")
    poly(p, [(x - 12, y - 4), (x - 5, y - 4), (x - 9, y + 3)])
    poly(p, [(x + 5, y - 4), (x + 12, y - 4), (x + 9, y + 3)])
    p.drawPath(path_of((x - 12, y + 7), ("l", x - 6, y + 12), ("l", x, y + 8), ("l", x + 6, y + 12),
                       ("l", x + 12, y + 7), ("l", x + 8, y + 14), ("l", x - 8, y + 14), close=True))
    for k in range(2):
        bx = ((t * 26 + k * 190) % 400) - 40
        by = 36 + k * 30 + math.sin(t * 2 + k) * 8
        bat(p, bx, by, math.sin(t * 14 + k), 0.9)


def h_party(p, cat, t):
    cone = path_of((128, 68), ("l", 160, 8), ("l", 192, 68), close=True)
    p.save()
    p.setClipPath(cone)
    style(p, "#ff7eb6")
    p.drawRect(QRectF(120, 0, 80, 80))
    for k, col in enumerate(("#ffd43b", "#4dabf7", "#ffd43b", "#4dabf7")):
        style(p, col)
        poly(p, [(110, 70 - k * 15), (210, 40 - k * 15), (210, 48 - k * 15), (110, 78 - k * 15)])
    p.restore()
    style(p, None, "#c2417f", 2.2)
    p.drawPath(cone)
    style(p, "#ffd43b", "#e0a800", 1.4)
    ell(p, 160, 8, 7, 7)


def f_party(p, cat, t):
    confetti(p, t)
    for x, col, ph in ((22, "#ff6b6b", 0), (298, "#4dabf7", 1.7)):
        y = 82 + math.sin(t * 1.4 + ph) * 5
        p.setPen(QPen(QColor("#999"), 1.2))
        p.drawLine(QPointF(x, y + 22), QPointF(x + math.sin(t + ph) * 3, y + 78))
        style(p, col, None)
        ell(p, x, y, 14, 17)
        style(p, "#ffffff80")
        ell(p, x - 5, y - 6, 3, 5)


def b_summer(p, t):
    p.setPen(QPen(QColor("#ffd43b"), 3.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    for k in range(10):
        a = k * math.pi / 5 + t * 0.5
        p.drawLine(QPointF(268 + 28 * math.cos(a), 44 + 28 * math.sin(a)),
                   QPointF(268 + 38 * math.cos(a), 44 + 38 * math.sin(a)))
    style(p, "#ffd43b", "#f0a500", 2)
    ell(p, 268, 44, 21, 21)


def h_shades(p, cat, t):
    gx, gy = cat.gaze_x.x, cat.gaze_y.x
    for ex in (136, 184):
        style(p, "#0d0d14", "#ffffff", 2.2)
        rrect(p, ex - 18, 86, 36, 27, 10)
        style(p, "#7fb8ff80")
        p.drawPath(path_of((ex - 12, 94), ("l", ex - 4, 90), ("l", ex - 9, 100), close=True))
    p.setPen(QPen(QColor("#ffffff"), 3))
    p.drawLine(QPointF(154, 96), QPointF(166, 96))
    p.drawLine(QPointF(118, 94), QPointF(106, 90))
    p.drawLine(QPointF(202, 94), QPointF(214, 90))


def h_sakura(p, cat, t):
    x, y = 120, 54
    for k in range(5):
        a = k * 2 * math.pi / 5 - 1.57
        style(p, "#ffb7c9", "#ff8fa8", 1.2)
        ell(p, x + 7 * math.cos(a), y + 7 * math.sin(a), 6, 6)
    style(p, "#ffd43b")
    ell(p, x, y, 3.4, 3.4)


def f_petals(p, cat, t):
    petals(p, t)


COSTUMES = {
    "none": ("平常黑貓", None, None, None),
    "christmas": ("聖誕麋鹿（飄雪）", None, h_antlers, f_snow),
    "santa": ("聖誕帽", None, h_santa, f_snow),
    "newyear": ("新年（燈籠＋金幣）", None, None, f_newyear),
    "valentine": ("情人節", None, None, f_valentine),
    "easter": ("復活節兔耳", None, h_bunny, None),
    "dragon": ("端午節（粽子）", None, h_dragon, f_dragon),
    "midautumn": ("中秋節（月亮月餅）", b_midautumn, None, f_midautumn),
    "halloween": ("萬聖節（女巫帽＋蝙蝠）", None, h_witch, f_halloween),
    "birthday": ("生日派對", None, h_party, f_party),
    "summer": ("夏日墨鏡", b_summer, h_shades, None),
    "sakura": ("櫻花", None, h_sakura, f_petals),
}
ORDER = list(COSTUMES)
TWINKLES = [(34, 66, 0.0), (292, 98, 1.3), (22, 150, 2.1), (300, 190, 0.7), (60, 20, 1.9)]


# ============================== 設定 ==============================
def load_cfg():
    try:
        with open(CFG, "r", encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


# ============================== 主角 ==============================
class Cat(QWidget):
    def __init__(self, cfg, listeners=True):
        super().__init__()
        self.cfg = cfg
        self.choice = cfg.get("costume", "auto")
        self.scale = clamp(float(cfg.get("scale", 1.0)), 0.5, 2.0)
        self.opacity = clamp(float(cfg.get("opacity", 1.0)), 0.3, 1.0)
        self.fps30 = bool(cfg.get("fps30", False))
        self.autostart = bool(cfg.get("autostart", False))
        self.passthrough = False
        self.idle_cat = bool(cfg.get("idle_cat", True)) and bool(STICKERS)
        try:
            self.idle_sec = int(clamp(int(cfg.get("idle_sec", 20)), 5, 80))
        except Exception:
            self.idle_sec = 20
        self.setWindowTitle("CatPet")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFlags()
        self.apply_size()
        self.setWindowOpacity(self.opacity)
        scr = QApplication.primaryScreen().availableGeometry()
        x = clamp(int(cfg.get("x", scr.right() - self.width() - 40)), scr.left(), scr.right() - self.width())
        y = clamp(int(cfg.get("y", scr.bottom() - self.height() - 20)), scr.top(), scr.bottom() - self.height())
        self.move(x, y)

        # 狀態
        self.t = 0.0
        self.ev = collections.deque()
        self.held = {}
        self.last_input = 0.0
        self.last_key_t = [-9.0, -9.0]
        self.last_key_pos = [(125.0, 238.0), (195.0, 238.0)]
        self.mouse_t, self.mbtn, self.click_t = -9.0, False, -9.0
        self.cur_xy = (0, 0)
        self.paw_x = [Spring(118, 380, 0.62), Spring(202, 380, 0.62)]
        self.paw_y = [Spring(214, 650, 0.58), Spring(214, 650, 0.58)]
        self.mox, self.moy = Spring(0, 70, 0.5), Spring(0, 70, 0.5)
        self.mwheel = Spring(0, 200, 0.3)
        self.bounce = Spring(0, 420, 0.33)
        self.pop = Spring(0, 260, 0.3)
        self.gaze_x, self.gaze_y = Spring(0, 110, 0.85), Spring(0, 110, 0.85)
        self.tilt = Spring(0, 90, 0.7)
        self.act = 0.0
        self.tail_phase = 0.0
        self.sleep = 0.0
        self.calico = 0.0          # 三花貓顯示程度 0~1
        self.act_name, self.prev_name = None, None
        self.act_until, self.sw_t = 0.0, -9.0
        self.pix = {}
        for k, b64 in STICKERS.items():
            pm = QPixmap()
            if pm.loadFromData(base64.b64decode(b64)):
                self.pix[k] = pm
        self.next_blink = 2.0
        self.blink_t = -1.0
        self.next_twitch = 5.0
        self.twitch_t = -1.0
        self.sparks = []
        self.kdepth = [0.0] * len(KEYS)
        self.cur = "none"
        self.auto_cache = (0.0, "none")
        self.drag_off = None
        self.build_menu()
        self.build_tray()
        self.cur = self.current()

        self.last_tick = time.perf_counter()
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self.on_timer)
        self.timer.start(33 if self.fps30 else 16)

        self.listeners = []
        if listeners and pk and pm:
            try:
                kl = pk.Listener(on_press=self.k_down, on_release=self.k_up)
                ml = pm.Listener(on_move=self.m_move, on_click=self.m_click, on_scroll=self.m_scroll)
                for l in (kl, ml):
                    l.daemon = True
                    l.start()
                    self.listeners.append(l)
            except Exception:
                pass

    # ---------- 視窗屬性 ----------
    def setFlags(self):
        f = (Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint |
             Qt.WindowType.Tool | Qt.WindowType.WindowDoesNotAcceptFocus)
        if self.passthrough:
            f |= Qt.WindowType.WindowTransparentForInput
        self.setWindowFlags(f)

    def apply_size(self):
        self.setFixedSize(int(W * self.scale), int(H * self.scale))

    def save(self):
        try:
            with open(CFG, "w", encoding="utf-8") as f:
                json.dump({"costume": self.choice, "scale": self.scale, "opacity": self.opacity,
                           "fps30": self.fps30, "autostart": self.autostart,
                           "idle_cat": self.idle_cat, "idle_sec": self.idle_sec,
                           "x": self.x(), "y": self.y()}, f)
        except Exception:
            pass

    # ---------- 輸入事件（監聽執行緒 → 佇列） ----------
    def k_down(self, key):
        try:
            info = key_info(key)
            self.ev.append(("kd", str(key), info))
        except Exception:
            pass

    def k_up(self, key):
        self.ev.append(("ku", str(key), None))

    def m_move(self, x, y):
        self.ev.append(("mv", x, y))

    def m_click(self, x, y, button, pressed):
        self.ev.append(("md" if pressed else "mu", x, y))

    def m_scroll(self, x, y, dx, dy):
        self.ev.append(("sc", dy, 0))

    def handle(self, e):
        k, a, b = e
        t = self.t
        if k == "kd":
            kid, (x, y, paw) = a, b
            self.wake()
            if kid not in self.held:
                self.bounce.v += 34
                self.spark(x, y - 6)
            self.held[kid] = (x, y, paw)
        elif k == "ku":
            self.held.pop(a, None)
        elif k == "mv":
            if self.cur_xy != (0, 0):
                dx, dy = a - self.cur_xy[0], b - self.cur_xy[1]
                self.mox.x = clamp(self.mox.x + dx * 0.22, -16, 16)
                self.moy.x = clamp(self.moy.x + dy * 0.22, -12, 12)
            self.cur_xy = (a, b)
            self.mouse_t = t
            self.wake()
        elif k in ("md", "mu"):
            self.mbtn = k == "md"
            if self.mbtn:
                self.click_t = t
            self.cur_xy = (a, b)
            self.mouse_t = t
            self.wake()
        elif k == "sc":
            self.mwheel.v += clamp(a, -3, 3) * 60
            self.mouse_t = t
            self.wake()

    def wake(self):
        if self.sleep > 0.4:
            self.pop.v += 12
        self.last_input = self.t

    def idle_tick(self, t):
        """挑選下一個閒置動作（睡著時固定用睡覺貼圖）"""
        if self.sleep > 0.5 and "sleep" in self.pix:
            nxt = "sleep" if self.act_name != "sleep" else None
        elif self.act_name is None:
            nxt = "sit"
        elif self.act_name == "sleep" or t > self.act_until:
            names = [k for k in IDLE_ACTS if k in self.pix and k != self.act_name]
            nxt = random.choices(names, [IDLE_ACTS[k][2] for k in names])[0] if names else None
        else:
            nxt = None
        if nxt:
            self.prev_name, self.act_name, self.sw_t = self.act_name, nxt, t
            lo, hi, _ = IDLE_ACTS.get(nxt, (9999, 9999, 0))
            self.act_until = t + random.uniform(lo, hi)
            self.pop.v += 10

    def spark(self, x, y):
        for _ in range(2):
            if len(self.sparks) < 14:
                self.sparks.append([x + random.uniform(-6, 6), y, random.uniform(-14, 14),
                                    random.uniform(-38, -16), 0.0, random.uniform(0.45, 0.75),
                                    random.uniform(3, 5.5)])

    # ---------- 服裝 ----------
    def current(self):
        if self.choice == "auto":
            if time.time() - self.auto_cache[0] > 60:
                self.auto_cache = (time.time(), auto_costume())
            k = self.auto_cache[1]
        else:
            k = self.choice
        return k if k in COSTUMES else "none"

    def set_choice(self, key, save=True):
        self.choice = key
        new = self.current()
        if new != self.cur:
            self.cur = new
            self.pop.v += 16
        if save:
            self.save()

    # ---------- 時間推進 ----------
    def on_timer(self):
        now = time.perf_counter()
        dt = clamp(now - self.last_tick, 0.0, 0.05)
        self.last_tick = now
        self.step(dt)
        self.update()

    def step(self, dt):
        self.t += dt
        t = self.t
        while self.ev:
            self.handle(self.ev.popleft())
        idle = t - self.last_input
        self.sleep += ((1.0 if idle > 90 else 0.0) - self.sleep) * min(1.0, dt * 1.5)
        self.act += ((1.0 if idle < 1.2 else 0.0) - self.act) * min(1.0, dt * 3.0)
        self.tail_phase += dt * (1.6 + 3.2 * self.act) * (1 - 0.6 * self.sleep)

        # 閒置：黑貓淡出、三花貓淡入並輪流做動作
        want = self.idle_cat and idle > self.idle_sec
        self.calico += ((1.0 if want else 0.0) - self.calico) * min(1.0, dt * (2.0 if want else 7.0))
        if want:
            self.idle_tick(t)
        elif self.calico < 0.02:
            self.act_name = self.prev_name = None

        mouse_active = (t - self.mouse_t < 0.7) or self.mbtn
        mx, my = 40 + self.mox.x, 262 + self.moy.x
        rest = (118.0, 214.0), (202.0, 214.0)
        for i in (0, 1):
            mine = [v for v in self.held.values() if v[2] == i]
            if mine:
                x, y, _ = mine[-1]
                self.last_key_t[i] = t
                self.last_key_pos[i] = (x, y)
                tx, ty = x, y + 1
            elif i == 0 and mouse_active:
                tx, ty = mx + 1, my - 5 + (4 if self.mbtn else 0) + self.mwheel.x * 0.1
            elif t - self.last_key_t[i] < 0.8:
                lx, ly = self.last_key_pos[i]
                tx, ty = lx, ly - 17
            else:
                tx, ty = rest[i]
            self.paw_x[i].t, self.paw_y[i].t = tx, ty
            self.paw_x[i].step(dt)
            self.paw_y[i].step(dt)

        for s in (self.mox, self.moy):
            s.step(dt)
        for s in (self.mwheel, self.bounce, self.pop):
            s.step(dt)
        self.mwheel.x = clamp(self.mwheel.x, -30, 30)

        # 視線 / 頭傾斜 （游標相對視窗）
        cx = self.x() + self.width() / 2
        cy = self.y() + self.height() * 0.33
        gx = clamp((self.cur_xy[0] - cx) / 500.0, -1, 1)
        gy = clamp((self.cur_xy[1] - cy) / 400.0, -1, 1)
        far = 1 - self.sleep
        self.gaze_x.t, self.gaze_y.t = gx * far, gy * far
        self.tilt.t = gx * 3.5 * far
        for s in (self.gaze_x, self.gaze_y, self.tilt):
            s.step(dt)

        # 眨眼 / 耳朵抖動
        if self.blink_t < 0 and t > self.next_blink:
            self.blink_t = 0.0
        if self.blink_t >= 0:
            self.blink_t += dt
            if self.blink_t > 0.16:
                self.blink_t = -1.0
                self.next_blink = t + random.uniform(2.0, 6.0)
        if self.twitch_t < 0 and t > self.next_twitch:
            self.twitch_t = 0.0
        if self.twitch_t >= 0:
            self.twitch_t += dt
            if self.twitch_t > 0.32:
                self.twitch_t = -1.0
                self.next_twitch = t + random.uniform(4.0, 9.0)

        # 火花
        for s in self.sparks:
            s[4] += dt
            s[0] += s[2] * dt
            s[1] += s[3] * dt
        self.sparks = [s for s in self.sparks if s[4] < s[5]]

        # 節慶日期變更（跨日自動換）
        if self.choice == "auto":
            new = self.current()
            if new != self.cur:
                self.cur = new
                self.pop.v += 16

        # 按鍵下沉平滑
        held_pos = [(v[0], v[1]) for v in self.held.values()]
        for i, (r, _) in enumerate(KEYS):
            tgt = 1.0 if any(r.contains(QPointF(x, y)) for x, y in held_pos) else 0.0
            self.kdepth[i] += (tgt - self.kdepth[i]) * min(1.0, dt * 28)

    # ---------- 繪圖 ----------
    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing |
                         QPainter.RenderHint.SmoothPixmapTransform)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        p.fillRect(self.rect(), Qt.GlobalColor.transparent)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        p.scale(self.scale, self.scale)
        self.draw(p)
        p.end()

    def draw(self, p):
        ca = self.calico
        if ca < 0.98:
            p.save()
            if ca > 0.02:
                p.setOpacity(1.0 - ca)
            self.draw_typist(p)
            p.restore()
        if ca > 0.02:
            p.save()
            self.draw_calico(p, ca)
            p.restore()

    def draw_calico(self, p, ca):
        t = self.t
        s = 1 + 0.04 * self.pop.x
        p.translate(W / 2, H)
        p.scale(s, s)
        p.translate(-W / 2, -H)
        f = clamp((t - self.sw_t) / 0.35, 0.0, 1.0)
        layers = [(self.act_name, f)]
        if f < 1.0 and self.prev_name:
            layers.insert(0, (self.prev_name, 1.0 - f))
        since = t - self.sw_t
        hop = -16 * abs(math.sin(math.pi * since / 0.55)) * (1 - since / 0.55) if 0 <= since < 0.55 else 0.0
        for name, w in layers:
            pm = self.pix.get(name)
            if pm is None:
                continue
            rot = {"sit": 1.5 * math.sin(t * 1.4), "lie": 1.0 * math.sin(t * 1.2),
                   "wave": 3.2 * math.sin(t * 3.4), "wink": 2.4 * math.sin(t * 2.6),
                   "dizzy": 6.0 * math.sin(t * 4.6), "grumpy": 1.1 * math.sin(t * 15),
                   "angry": 1.6 * math.sin(t * 19), "sleep": 0.8 * math.sin(t * 1.0)}.get(name, 0.0)
            breath = 1 + (0.012 if name != "sleep" else 0.02) * math.sin(t * (2.2 if name != "sleep" else 1.3))
            pw, ph = pm.width() * STK_SCALE, pm.height() * STK_SCALE
            p.save()
            p.setOpacity(ca * w)
            p.translate(W / 2, H - 6 + hop)
            p.rotate(rot)
            p.scale(1.0, breath)
            p.drawPixmap(QRectF(-pw / 2, -ph, pw, ph), pm, QRectF(pm.rect()))
            p.restore()
        self.draw_sparks(p)
        if self.act_name == "sleep" and f >= 1.0:
            fnt = QFont("Arial", 13)
            fnt.setBold(True)
            p.setFont(fnt)
            for i in range(3):
                ph = (t * 0.4 + i / 3) % 1
                p.setPen(QColor(120, 130, 170, int(230 * (1 - ph)) ))
                p.drawText(QPointF(232 + ph * 24, 86 - ph * 42), "Z")

    def draw_typist(self, p):
        t = self.t
        s = 1 + 0.04 * self.pop.x
        p.translate(W / 2, H)
        p.scale(s, s)
        p.translate(-W / 2, -H)
        cost = COSTUMES.get(self.cur, COSTUMES["none"])
        for x, y, ph in TWINKLES:
            a = 0.5 + 0.5 * math.sin(t * 2.2 + ph)
            star4(p, x, y, 3 + 4 * a, QColor(255, 214, 102, int(70 + 140 * a)).name(QColor.NameFormat.HexArgb), t * 0.4)
        if cost[1]:
            cost[1](p, t)
        self.draw_tail(p)
        self.draw_body(p)
        self.draw_head(p, cost)
        self.draw_keyboard(p)
        self.draw_mouse(p)
        self.draw_arms(p)
        if cost[3]:
            cost[3](p, self, t)
        self.draw_sparks(p)
        if self.sleep > 0.85:
            self.draw_zzz(p)

    def draw_tail(self, p):
        w = math.sin(self.tail_phase * 2.0) * 12 + math.sin(self.tail_phase * 0.7) * 4
        tail = path_of((206, 222), ("c", 252, 232, 284 + w * 0.3, 198, 278 + w, 142))
        stroke2(p, tail, 14, FUR, RIM, 3)
        ex, ey = 278 + w, 142
        style(p, "#e2523f", "#a53323", 1.4)
        poly(p, [(ex, ey), (ex - 13, ey - 8), (ex - 13, ey + 8)])
        poly(p, [(ex, ey), (ex + 13, ey - 8), (ex + 13, ey + 8)])
        style(p, "#f06a55", "#a53323", 1.2)
        ell(p, ex, ey, 4.2, 4.2)

    def draw_body(self, p):
        br = math.sin(self.t * 1.9)
        sy = 1 + 0.012 * br - 0.012 * self.bounce.x
        sx = 1 - 0.006 * br + 0.006 * self.bounce.x
        p.save()
        p.translate(160, 244)
        p.scale(sx, sy)
        p.translate(-160, -244)
        style(p, FUR, RIM, 2.4)
        ell(p, 160, 186, 64, 58)
        p.restore()

    def head_offset(self):
        br = math.sin(self.t * 1.9)
        return (self.gaze_x.x * 2.2,
                self.bounce.x * 0.075 + br * 0.7 + self.sleep * 7 + self.gaze_y.x * 1.2)

    def draw_head(self, p, cost):
        t = self.t
        hx, hy = self.head_offset()
        p.save()
        p.translate(hx, hy)
        p.translate(160, 142)
        p.rotate(self.tilt.x + self.sleep * 5)
        p.translate(-160, -142)
        # 耳朵
        tw = 0.0
        if self.twitch_t >= 0:
            ph = self.twitch_t / 0.32
            tw = math.sin(ph * math.pi * 4) * 9 * (1 - ph)
        for d in (-1, 1):
            p.save()
            p.translate(160 + d * 32, 76)
            p.rotate((tw if d == 1 else 0.0) + d * 0)
            p.translate(-(160 + d * 32), -76)
            ear = path_of((160 + d * 54, 84), ("q", 160 + d * 60, 40, 160 + d * 46, 30),
                          ("q", 160 + d * 32, 36, 160 + d * 14, 56), close=True)
            style(p, FUR, RIM, 2.4)
            p.drawPath(ear)
            inner = path_of((160 + d * 46, 74), ("q", 160 + d * 49, 48, 160 + d * 43, 44),
                            ("q", 160 + d * 34, 48, 160 + d * 26, 60), close=True)
            style(p, "#6a3a4c")
            p.drawPath(inner)
            p.restore()
        # 頭
        style(p, FUR, RIM, 2.4)
        ell(p, 160, 100, 58, 49)
        # 腮紅
        style(p, "#50ff8ca0")
        ell(p, 117, 118, 9, 5.5)
        ell(p, 203, 118, 9, 5.5)
        self.draw_face(p)
        # 項圈 + 鈴鐺
        style(p, None)
        stroke2(p, path_of((116, 138), ("q", 160, 158, 204, 138)), 7, "#e2523f", "#9c2d20", 2)
        bell_y = 152 + self.bounce.x * 0.05
        style(p, "#f7bf2a", "#b98308", 1.6)
        ell(p, 160, bell_y, 8, 8)
        style(p, "#fff3b0")
        ell(p, 157.5, bell_y - 2.5, 2.2, 2.2)
        p.setPen(QPen(QColor("#b98308"), 1.2))
        p.drawLine(QPointF(153, bell_y + 2), QPointF(167, bell_y + 2))
        # 服裝（戴在頭上的部分）
        if cost[2]:
            cost[2](p, self, t)
        p.restore()

    def draw_face(self, p):
        gx, gy = self.gaze_x.x, self.gaze_y.x
        close = 1.0 if self.sleep > 0.6 else 0.0
        if self.blink_t >= 0:
            close = max(close, math.sin(self.blink_t / 0.16 * math.pi))
        for ex in (136, 184):
            if close > 0.8:
                p.setPen(QPen(QColor("#f6a82d"), 2.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawArc(QRectF(ex - 11, 96, 22, 12), 200 * 16, 140 * 16)
                continue
            p.save()
            p.translate(ex, 100)
            p.scale(1, 1 - close * 0.9)
            style(p, "#f6a82d", "#c27a10", 1.4)
            ell(p, 0, 0, 12.5, 14.5)
            style(p, "#101015")
            ell(p, gx * 3.2, gy * 3.0, 5.2, 9.6)
            style(p, "#ffffff")
            ell(p, gx * 3.2 - 2.2, gy * 3.0 - 4.4, 2.4, 2.4)
            ell(p, gx * 3.2 + 1.8, gy * 3.0 + 3.6, 1.2, 1.2)
            p.restore()
        # 鼻子 / 嘴
        style(p, PINK)
        poly(p, [(155, 112), (165, 112), (160, 118)])
        p.setPen(QPen(QColor("#a592b3"), 1.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path_of((160, 118), ("l", 160, 121)))
        p.drawPath(path_of((160, 121), ("q", 154, 128, 148, 121)))
        p.drawPath(path_of((160, 121), ("q", 166, 128, 172, 121)))
        # 鬍鬚
        p.setPen(QPen(QColor("#9a9aae"), 1.3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        for d in (-1, 1):
            p.drawPath(path_of((160 + d * 40, 114), ("q", 160 + d * 62, 106, 160 + d * 78, 108)))
            p.drawPath(path_of((160 + d * 40, 120), ("q", 160 + d * 62, 121, 160 + d * 78, 128)))

    def draw_keyboard(self, p):
        style(p, "#2f2a63")
        rrect(p, 74, 232, 234, 62, 9)
        style(p, "#5a50b0", "#8277d6", 1.4)
        rrect(p, 74, 228, 234, 62, 9)
        for i, (r, accent) in enumerate(KEYS):
            d = self.kdepth[i]
            col = "#ffe08a" if d > 0.5 else ("#c4b9f5" if accent else "#fdfcff")
            style(p, "#3d3586")
            rrect(p, r.x(), r.y() + 2.2, r.width(), r.height(), 2.6)
            style(p, col)
            rrect(p, r.x(), r.y() + 1.8 * d, r.width(), r.height(), 2.6)
            if d > 0.5:
                style(p, "#ffe08a60")
                rrect(p, r.x() - 2, r.y() - 1, r.width() + 4, r.height() + 4, 4)

    def draw_mouse(self, p):
        style(p, "#2f2a63cc")
        rrect(p, 6, 236, 66, 54, 10)
        mx, my = 40 + self.mox.x, 262 + self.moy.x
        style(p, "#00000040")
        rrect(p, mx - 12, my - 15, 24, 34, 12)
        style(p, "#fdfcff", "#c9c4ee", 1.4)
        rrect(p, mx - 12, my - 17, 24, 34, 12)
        if self.mbtn:
            style(p, "#ffe08a")
            rrect(p, mx - 11, my - 16, 11, 14, 5)
        p.setPen(QPen(QColor("#c9c4ee"), 1.3))
        p.drawLine(QPointF(mx, my - 17), QPointF(mx, my - 3))
        p.drawLine(QPointF(mx - 12, my - 3), QPointF(mx + 12, my - 3))
        style(p, "#b8aef0")
        rrect(p, mx - 2, my - 13 + self.mwheel.x * 0.05, 4, 7, 2)

    def draw_arms(self, p):
        bob = self.bounce.x * 0.04
        for i, (sx, side) in enumerate(((128, -1), (192, 1))):
            px, py = self.paw_x[i].x, self.paw_y[i].x
            sy = 178 + bob
            arm = path_of((sx, sy), ("q", (sx + px) / 2 + side * 14, (sy + py) / 2 - 6, px, py))
            stroke2(p, arm, 20, FUR, RIM, 3)
            style(p, FUR, RIM, 2.2)
            ell(p, px, py, 13, 11.5)
            style(p, PINK)
            ell(p, px, py + 3.2, 5, 3.6)
            for k in (-5.2, 0, 5.2):
                ell(p, px + k, py - 3.6 + abs(k) * 0.22, 2.1, 2.3)

    def draw_sparks(self, p):
        for x, y, vx, vy, age, life, size in self.sparks:
            a = 1 - age / life
            star4(p, x, y, size * (0.6 + 0.6 * a),
                  QColor(255, 224, 120, int(255 * a)).name(QColor.NameFormat.HexArgb), age * 6)

    def draw_zzz(self, p):
        f = QFont("Arial", 13)
        f.setBold(True)
        p.setFont(f)
        for i in range(3):
            ph = (self.t * 0.4 + i / 3) % 1
            p.setPen(QColor(220, 225, 255, int(230 * (1 - ph))))
            p.drawText(QPointF(205 + ph * 26, 70 - ph * 44), "Z")

    # ---------- 滑鼠互動 ----------
    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.drag_off = e.globalPosition().toPoint() - self.frameGeometry().topLeft()
            self.pop.v += 10
            self.spark(160, 80)
        elif e.button() == Qt.MouseButton.RightButton:
            self.menu.popup(e.globalPosition().toPoint())

    def mouseMoveEvent(self, e):
        if self.drag_off is not None:
            self.move(e.globalPosition().toPoint() - self.drag_off)

    def mouseReleaseEvent(self, e):
        if self.drag_off is not None:
            self.drag_off = None
            self.save()

    def wheelEvent(self, e):
        i = ORDER.index(self.cur)
        step = 1 if e.angleDelta().y() < 0 else -1
        self.set_choice(ORDER[(i + step) % len(ORDER)])

    # ---------- 選單 / 系統匣 ----------
    def build_menu(self):
        m = QMenu()
        self.menu = m
        g = QActionGroup(m)
        auto = QAction("自動（依節慶換裝）", m, checkable=True)
        g.addAction(auto)
        auto.triggered.connect(lambda: self.set_choice("auto"))
        m.addAction(auto)
        sub = m.addMenu("服裝")
        self.cost_actions = {"auto": auto}
        for k, v in COSTUMES.items():
            a = QAction(v[0], sub, checkable=True)
            g.addAction(a)
            a.triggered.connect(lambda _=False, key=k: self.set_choice(key))
            sub.addAction(a)
            self.cost_actions[k] = a
        self.cost_actions.get(self.choice, auto).setChecked(True)
        m.aboutToShow.connect(lambda: self.cost_actions.get(self.choice, auto).setChecked(True))
        sc = m.addMenu("大小")
        g2 = QActionGroup(sc)
        for label, val in (("小 75%", 0.75), ("標準 100%", 1.0), ("大 125%", 1.25), ("特大 150%", 1.5), ("超大 200%", 2.0)):
            a = QAction(label, sc, checkable=True)
            a.setChecked(abs(val - self.scale) < 0.01)
            g2.addAction(a)
            a.triggered.connect(lambda _=False, v=val: self.set_scale(v))
            sc.addAction(a)
        op = m.addMenu("透明度")
        g3 = QActionGroup(op)
        for label, val in (("100%", 1.0), ("80%", 0.8), ("60%", 0.6), ("40%", 0.4)):
            a = QAction(label, op, checkable=True)
            a.setChecked(abs(val - self.opacity) < 0.01)
            g3.addAction(a)
            a.triggered.connect(lambda _=False, v=val: self.set_opacity(v))
            op.addAction(a)
        if STICKERS:
            a = QAction("閒置時換成三花貓", m, checkable=True)
            a.setChecked(self.idle_cat)
            a.triggered.connect(self.set_idle_cat)
            m.addAction(a)
            iw = m.addMenu("閒置多久後出現三花貓")
            g4 = QActionGroup(iw)
            for sec in (10, 20, 30, 60):
                a = QAction(f"{sec} 秒", iw, checkable=True)
                a.setChecked(self.idle_sec == sec)
                g4.addAction(a)
                a.triggered.connect(lambda _=False, v=sec: self.set_idle_sec(v))
                iw.addAction(a)
        m.addSeparator()
        a = QAction("省電模式（30 FPS）", m, checkable=True)
        a.setChecked(self.fps30)
        a.triggered.connect(self.set_fps30)
        m.addAction(a)
        a = QAction("穿透模式（滑鼠可穿過貓咪，用系統匣圖示關閉）", m, checkable=True)
        a.triggered.connect(self.set_passthrough)
        m.addAction(a)
        self.pt_action = a
        a = QAction("開機自動啟動", m, checkable=True)
        a.setChecked(self.autostart)
        a.triggered.connect(self.set_autostart)
        m.addAction(a)
        m.addSeparator()
        m.addAction("結束貓咪", self.quit)

    def build_tray(self):
        pm_ = QPixmap(64, 64)
        pm_.fill(Qt.GlobalColor.transparent)
        q = QPainter(pm_)
        q.setRenderHint(QPainter.RenderHint.Antialiasing)
        style(q, FUR, "#8a8aa0", 2)
        poly(q, [(10, 30), (12, 6), (30, 16)])
        poly(q, [(54, 30), (52, 6), (34, 16)])
        ell(q, 32, 36, 24, 21)
        style(q, "#f6a82d")
        ell(q, 23, 34, 5.5, 6.5)
        ell(q, 41, 34, 5.5, 6.5)
        style(q, "#101015")
        ell(q, 23, 34, 2.2, 4.5)
        ell(q, 41, 34, 2.2, 4.5)
        q.end()
        self.tray = QSystemTrayIcon(QIcon(pm_), self)
        self.tray.setToolTip("CatPet 桌面貓咪")
        self.tray.setContextMenu(self.menu)
        self.tray.show()

    def set_scale(self, v):
        self.scale = v
        self.apply_size()
        scr = QApplication.primaryScreen().availableGeometry()
        self.move(clamp(self.x(), scr.left(), scr.right() - self.width()),
                  clamp(self.y(), scr.top(), scr.bottom() - self.height()))
        self.save()

    def set_opacity(self, v):
        self.opacity = v
        self.setWindowOpacity(v)
        self.save()

    def set_idle_cat(self, on):
        self.idle_cat = bool(on) and bool(STICKERS)
        self.save()

    def set_idle_sec(self, v):
        self.idle_sec = int(v)
        self.save()

    def set_fps30(self, on):
        self.fps30 = on
        self.timer.setInterval(33 if on else 16)
        self.save()

    def set_passthrough(self, on):
        self.passthrough = on
        pos = self.pos()
        self.setFlags()
        self.show()
        self.move(pos)

    def set_autostart(self, on):
        self.autostart = on
        try:
            import winreg
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run",
                                 0, winreg.KEY_SET_VALUE)
            if on:
                if getattr(sys, "frozen", False):
                    cmd = f'"{sys.executable}"'
                else:
                    pyw = sys.executable.replace("python.exe", "pythonw.exe")
                    cmd = f'"{pyw}" "{os.path.abspath(__file__)}"'
                winreg.SetValueEx(key, "CatPet", 0, winreg.REG_SZ, cmd)
            else:
                try:
                    winreg.DeleteValue(key, "CatPet")
                except FileNotFoundError:
                    pass
        except Exception:
            pass
        self.save()

    def quit(self):
        self.save()
        for l in self.listeners:
            try:
                l.stop()
            except Exception:
                pass
        self.tray.hide()
        QApplication.quit()


def main():
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    lock = QLockFile(os.path.join(tempfile.gettempdir(), "catpet.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(100):
        return 0  # 已經有一隻貓在跑了
    cat = Cat(load_cfg())
    cat.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
