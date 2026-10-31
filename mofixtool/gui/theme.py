"""Dark workbench palette, fonts and the Qt stylesheet.

Colours mirror the Mofixtool UI design canvas. IBM Plex is used when it is
installed system-wide or dropped as .ttf/.otf files into `gui/fonts/`;
otherwise the platform UI / mono fonts are used.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QFont, QFontDatabase

from ..diagnostics.result import Status

# --- palette (from the design canvas) ---
BG = "#0E1114"
SIDEBAR = "#13171B"
PANEL = "#171B20"
RAISED = "#1E242A"
LOG_BG = "#0A0D10"
BORDER = "#252B31"
BORDER_STRONG = "#2A3138"
TEXT = "#E6E8EB"
TEXT_2 = "#B4BCC5"
MUTED = "#9AA3AD"
FAINT = "#7C8590"
ACCENT = "#38BDF8"
LINK = "#7DD3FC"
OK_DOT = "#4ADE80"
WARN_DOT = "#F5B544"

# status -> (chip background, foreground)
STATUS_COLORS: dict[Status, tuple[str, str]] = {
    Status.PASS: ("#12311F", "#6EE7A0"),
    Status.WARN: ("#3A2A0E", "#FBC96B"),
    Status.FAIL: ("#3A1616", "#FCA5A5"),
    Status.SKIP: ("#1F252B", "#B4BCC5"),
}

LOG_LEVEL_COLORS = {
    "USB": LINK, "ADB": "#6EE7A0", "iOS": "#FBC96B", "INFO": LINK,
    "JOB": LINK, "WARN": "#FBC96B", "ERROR": "#FCA5A5",
}

SANS = "IBM Plex Sans"
MONO = "IBM Plex Mono"
_FALLBACK_SANS = ["Segoe UI", "Helvetica Neue", "Arial"]
_FALLBACK_MONO = ["Cascadia Mono", "Consolas", "Menlo", "Courier New"]


def load_fonts() -> tuple[str, str]:
    """Register bundled fonts and return the (sans, mono) families in use."""
    global SANS, MONO
    fonts_dir = Path(__file__).with_name("fonts")
    if fonts_dir.is_dir():
        for f in sorted(fonts_dir.glob("*.[ot]tf")):
            QFontDatabase.addApplicationFont(str(f))
    families = set(QFontDatabase.families())

    def pick(preferred: str, fallbacks: list[str]) -> str:
        for fam in [preferred] + fallbacks:
            if fam in families:
                return fam
        return fallbacks[0]

    SANS = pick("IBM Plex Sans", _FALLBACK_SANS)
    MONO = pick("IBM Plex Mono", _FALLBACK_MONO)
    return SANS, MONO


def mono_font(size: float = 9) -> QFont:
    f = QFont(MONO)
    f.setPointSizeF(size)
    f.setStyleHint(QFont.StyleHint.Monospace)
    return f


def chip_html(text: str, status: Status) -> str:
    bg, fg = STATUS_COLORS[status]
    return (f'<span style="background:{bg};color:{fg};font-weight:600;">'
            f'&nbsp;{text}&nbsp;</span>')


def stylesheet() -> str:
    return f"""
* {{ font-family: "{SANS}"; font-size: 10pt; color: {TEXT}; }}
QMainWindow, QWidget#Page, QStackedWidget, QScrollArea > QWidget > QWidget {{ background: {BG}; }}
QWidget#Sidebar {{ background: {SIDEBAR}; border-right: 1px solid {BORDER}; }}
QLabel {{ background: transparent; }}
QLabel#Brand {{ font-size: 12pt; font-weight: 700; }}
QLabel#Muted {{ color: {MUTED}; font-size: 9pt; }}
QLabel#H1 {{ font-size: 17pt; font-weight: 600; }}
QLabel#H2 {{ font-size: 11.5pt; font-weight: 600; }}
QLabel#Eyebrow {{ color: {MUTED}; font-size: 8pt; letter-spacing: 1px; }}
QLabel#Mono {{ font-family: "{MONO}"; }}
QLabel#Stat {{ font-family: "{MONO}"; font-size: 20pt; font-weight: 600; }}
QLabel#Hint {{ color: {MUTED}; font-size: 9pt; }}
QLabel#WarnText {{ color: #FBD38D; }}

QFrame#Panel {{ background: {PANEL}; border: 1px solid {BORDER}; border-radius: 12px; }}
QFrame#LogPanel {{ background: {LOG_BG}; border: 1px solid {BORDER}; border-radius: 12px; }}
QFrame#Cell {{ background: {SIDEBAR}; border: 1px solid {BORDER}; border-radius: 8px; }}
QFrame#Services {{ border: 1px solid {BORDER}; border-radius: 10px; }}
QFrame#Rule {{ background: {BORDER}; max-height: 1px; min-height: 1px; border: 0; }}

QPushButton#Nav {{
    text-align: left; padding: 10px 12px; border: 0; border-radius: 8px;
    color: {TEXT_2}; background: transparent;
}}
QPushButton#Nav:hover {{ background: {RAISED}; }}
QPushButton#Nav:checked {{ background: {RAISED}; color: {TEXT}; font-weight: 600; }}

QPushButton {{
    min-height: 34px; padding: 0 14px; border-radius: 8px;
    border: 1px solid {BORDER_STRONG}; background: {RAISED};
}}
QPushButton:hover {{ border-color: #3A424B; }}
QPushButton#Primary {{ background: {ACCENT}; color: {BG}; border: 0; font-weight: 600; }}
QPushButton#Primary:hover {{ background: #5CCBFA; }}
QPushButton#Danger {{ background: {WARN_DOT}; color: #1A1206; border: 0; font-weight: 600; }}
QPushButton:disabled {{ background: {BORDER}; color: {MUTED}; border: 0; }}

QLineEdit, QComboBox, QPlainTextEdit#Input {{
    background: {PANEL}; border: 1px solid {BORDER_STRONG}; border-radius: 8px;
    padding: 6px 10px; selection-background-color: {ACCENT};
}}
QLineEdit:focus, QComboBox:focus, QPlainTextEdit#Input:focus {{ border-color: {ACCENT}; }}
QPlainTextEdit#Input {{ font-family: "{MONO}"; font-size: 9pt; }}
QComboBox QAbstractItemView {{ background: {PANEL}; border: 1px solid {BORDER_STRONG};
    selection-background-color: {RAISED}; }}
QCheckBox {{ spacing: 8px; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border-radius: 4px;
    border: 1px solid #3A424B; background: {PANEL}; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; }}

QListWidget {{ background: transparent; border: 0; outline: 0; }}
QListWidget::item {{
    background: {PANEL}; border: 1.5px solid {BORDER}; border-radius: 12px;
    padding: 10px 12px; margin: 0 0 8px 0; color: {TEXT};
}}
QListWidget::item:selected {{ border-color: {ACCENT}; background: #1A2026; }}
QListWidget::item:hover:!selected {{ border-color: #3A424B; }}

QTableWidget {{
    background: {PANEL}; border: 0; gridline-color: transparent; outline: 0;
    selection-background-color: #1A2026; selection-color: {TEXT};
}}
QHeaderView {{ background: {PANEL}; }}
QHeaderView::section {{
    background: {PANEL}; color: {MUTED}; border: 0; border-bottom: 1px solid {BORDER};
    padding: 8px 10px; font-size: 8pt;
}}
QTableWidget::item {{ padding: 4px 8px; border-top: 1px solid {BORDER}; }}
QTableCornerButton::section {{ background: {PANEL}; border: 0; }}

QPlainTextEdit#Log {{
    background: {LOG_BG}; border: 0; font-family: "{MONO}"; font-size: 9pt;
    color: {TEXT_2}; padding: 6px 10px;
}}
QTextBrowser#Detail {{ background: transparent; border: 0; color: {TEXT_2}; }}

QProgressBar {{ background: {BORDER}; border: 0; border-radius: 3px;
    max-height: 6px; min-height: 6px; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 3px; }}

QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {BORDER_STRONG}; border-radius: 4px; min-height: 30px; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {BORDER_STRONG}; border-radius: 4px; min-width: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QScrollArea {{ background: transparent; border: 0; }}
QToolTip {{ background: {RAISED}; color: {TEXT}; border: 1px solid {BORDER_STRONG}; }}
QMessageBox, QDialog {{ background: {PANEL}; }}
"""
