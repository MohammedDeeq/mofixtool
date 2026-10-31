"""Small reusable widgets in the workbench style."""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLabel,
                               QVBoxLayout, QWidget)

from . import theme


def label(text: str = "", name: str = "", wrap: bool = False) -> QLabel:
    lb = QLabel(text)
    if name:
        lb.setObjectName(name)
    lb.setWordWrap(wrap)
    return lb


def mono(text: str = "") -> QLabel:
    lb = QLabel(text)
    lb.setFont(theme.mono_font(9.5))
    lb.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return lb


def wrapped_check(text: str, color: str = "") -> tuple[QWidget, "QCheckBox"]:
    """QCheckBox can't wrap its text, so pair a bare box with a wrapping label."""
    from PySide6.QtWidgets import QCheckBox
    row = QWidget()
    lay = QHBoxLayout(row)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(10)
    box = QCheckBox()
    lb = label(text, wrap=True)
    lb.setBuddy(box)
    if color:
        lb.setStyleSheet(f"color: {color};")
    lb.mousePressEvent = lambda _e: box.toggle()
    lay.addWidget(box, 0, Qt.AlignmentFlag.AlignTop)
    lay.addWidget(lb, 1)
    return row, box


def rule() -> QFrame:
    f = QFrame()
    f.setObjectName("Rule")
    return f


class Panel(QFrame):
    """Rounded card with an optional header row (title + right-side widget)."""

    def __init__(self, title: str = "", right: QWidget | None = None,
                 padding: int = 18, name: str = "Panel") -> None:
        super().__init__()
        self.setObjectName(name)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.title: QLabel | None = None
        if title:
            head = QHBoxLayout()
            head.setContentsMargins(max(padding, 18), 12, max(padding, 14), 12)
            self.title = label(title, "H2")
            head.addWidget(self.title)
            head.addStretch(1)
            if right is not None:
                head.addWidget(right)
            outer.addLayout(head)
            outer.addWidget(rule())
        self.body = QVBoxLayout()
        self.body.setContentsMargins(padding, padding, padding, padding)
        self.body.setSpacing(12)
        outer.addLayout(self.body, 1)


class StatTile(QFrame):
    def __init__(self, caption: str, color: str = theme.TEXT) -> None:
        super().__init__()
        self.setObjectName("Panel")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(6)
        lay.addWidget(label(caption.upper(), "Eyebrow"))
        self.value = label("–", "Stat")
        self.value.setStyleSheet(f"color: {color};")
        lay.addWidget(self.value)

    def set(self, value: object) -> None:
        self.value.setText(str(value))


class KeyValueGrid(QWidget):
    """The 'Model / Serial / IMEI …' cell grid from the dashboard design."""

    def __init__(self, keys: list[tuple[str, str]], columns: int = 4) -> None:
        super().__init__()
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(8)
        self.values: dict[str, QLabel] = {}
        for i, (key, caption) in enumerate(keys):
            cell = QFrame()
            cell.setObjectName("Cell")
            v = QVBoxLayout(cell)
            v.setContentsMargins(12, 10, 12, 10)
            v.setSpacing(4)
            v.addWidget(label(caption.upper(), "Eyebrow"))
            val = mono("–")
            v.addWidget(val)
            self.values[key] = val
            grid.addWidget(cell, i // columns, i % columns)

    def set(self, key: str, value: object) -> None:
        self.values[key].setText(str(value) if value not in (None, "") else "–")


def dot_icon(color: str, size: int = 10) -> QIcon:
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(color))
    p.drawEllipse(0, 0, size, size)
    p.end()
    return QIcon(pm)


def phone_icon(dot: str) -> QIcon:
    """Phone outline with a status dot, used on the device cards."""
    w, h = 30, 48
    pm = QPixmap(w + 8, h)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(QPen(QColor("#3A424B"), 2))
    p.setBrush(QColor(theme.BG))
    p.drawRoundedRect(QRectF(1, 1, w - 2, h - 2), 6, 6)
    p.drawLine(w // 2 - 3, h - 7, w // 2 + 3, h - 7)
    p.setPen(QPen(QColor(theme.PANEL), 2))
    p.setBrush(QColor(dot))
    p.drawEllipse(QRectF(w - 6, 0, 12, 12))
    p.end()
    return QIcon(pm)
