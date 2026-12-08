"""나무위키 느낌의 색: 초록 머리띠, 흰 바탕, 회색 테두리, 파란 링크, 주황 강조."""

from PySide6.QtGui import QColor

BRAND = "#00A495"        # 나무위키 초록
BRAND_HOVER = "#00897C"
TEXT = "#373A3C"
DIM = "#888888"
LINE = "#CCCCCC"
SOFT = "#F5F5F5"
PAPER = "#FFFFFF"
BG = "#F0F0F0"
LINK = "#0275D8"
STAR = "#E69720"
DANGER = "#D9534F"

ACCENT = QColor(BRAND)

BUTTONS = f"""
QPushButton {{ color: {TEXT}; background: {PAPER}; border: 1px solid {LINE}; border-radius: 4px; padding: 6px 12px; }}
QPushButton:hover {{ background: {SOFT}; }}
QPushButton:disabled {{ color: #AAAAAA; }}
QPushButton#primary {{ color: white; background: {BRAND}; border: 1px solid {BRAND}; font-weight: 700; }}
QPushButton#primary:hover {{ background: {BRAND_HOVER}; }}
QPushButton#danger:hover {{ color: white; background: {DANGER}; border-color: {DANGER}; }}
QComboBox, QDoubleSpinBox {{ color: {TEXT}; background: {PAPER}; border: 1px solid {LINE}; border-radius: 4px;
                             padding: 4px 8px; }}
QComboBox QAbstractItemView {{ color: {TEXT}; background: {PAPER}; selection-background-color: #E6F6F4;
                               selection-color: {TEXT}; }}
QCheckBox {{ color: {TEXT}; }}
QToolTip {{ color: {TEXT}; background: {PAPER}; border: 1px solid {LINE}; }}
"""
