"""Application bootstrap: Qt app, theme, engine context, device scanner."""
from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication

from ..config import CONFIG
from . import theme
from .context import AppContext
from .window import MainWindow
from .workers import start_scanner


def main(argv: list[str] | None = None) -> int:
    app = QApplication(sys.argv if argv is None else argv)
    app.setApplicationName("Mofixtool")
    app.setStyle("Fusion")
    theme.load_fonts()
    app.setStyleSheet(theme.stylesheet())

    ctx = AppContext(CONFIG)
    window = MainWindow(ctx)

    thread, scanner = start_scanner(ctx.cfg, ctx.log, ctx.usb_lock)
    scanner.scanned.connect(ctx.update_devices)
    ctx.scan_requested.connect(scanner.scan_now)   # queued onto the scan thread

    def shutdown() -> None:
        thread.quit()
        thread.wait()
        ctx.close()

    app.aboutToQuit.connect(shutdown)
    window.show()
    return app.exec()
