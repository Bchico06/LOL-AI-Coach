"""Standalone PySide6 overlay renderer process fed by stdin JSON snapshots.

Running Qt in a dedicated child process guarantees ``QApplication`` executes
on the process main thread with zero GIL contention, zero DPI-context
conflicts with Win32, and instant clean shutdown.
"""

from __future__ import annotations

import json
import sys
import threading
from typing import Any


def _start_stdin_reader(
    state_box: dict[str, Any],
    lock: threading.Lock,
    stop_event: threading.Event,
) -> None:
    """Read newline-delimited JSON overlay snapshots from stdin."""
    try:
        for raw_line in sys.stdin:
            line = raw_line.strip()
            if not line:
                continue
            try:
                payload = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(payload, dict):
                if payload.get("command") == "quit":
                    stop_event.set()
                    break
                with lock:
                    state_box["snapshot"] = payload
    finally:
        stop_event.set()


def main() -> int:
    """Launch the transparent click-through PySide6 overlay window."""
    try:
        from PySide6.QtCore import QRect, Qt, QTimer
        from PySide6.QtGui import QColor, QFont, QPainter, QPen
        from PySide6.QtWidgets import QApplication, QWidget
    except ImportError:
        return 0

    state_box: dict[str, Any] = {"snapshot": None}
    lock = threading.Lock()
    stop_event = threading.Event()

    reader_thread = threading.Thread(
        target=_start_stdin_reader,
        args=(state_box, lock, stop_event),
        name="OverlayStdinReader",
        daemon=True,
    )
    reader_thread.start()

    app = QApplication(sys.argv)

    class _OverlayWindow(QWidget):
        def __init__(self) -> None:
            super().__init__()
            self._snap: dict[str, Any] | None = None
            self.setWindowFlags(
                Qt.WindowType.FramelessWindowHint
                | Qt.WindowType.WindowStaysOnTopHint
                | Qt.WindowType.Tool
                | Qt.WindowType.WindowTransparentForInput
            )
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
            self.setAttribute(
                Qt.WidgetAttribute.WA_TransparentForMouseEvents,
                True,
            )
            self.setAttribute(
                Qt.WidgetAttribute.WA_ShowWithoutActivating,
                True,
            )

        def sync(self) -> None:
            if stop_event.is_set():
                self.close()
                app.quit()
                return

            with lock:
                snap = state_box["snapshot"]

            self._snap = snap
            if not isinstance(snap, dict) or not snap.get("visible"):
                if self.isVisible():
                    self.hide()
                return

            target = snap.get("target_rect")
            if not isinstance(target, dict):
                if self.isVisible():
                    self.hide()
                return

            opacity = float(snap.get("opacity", 0.9))
            self.setWindowOpacity(opacity)
            self.setGeometry(
                int(target["left"]),
                int(target["top"]),
                int(target["width"]),
                int(target["height"]),
            )
            if not self.isVisible():
                self.show()
            self.update()

        def paintEvent(self, _event: Any) -> None:
            snap = self._snap
            if not isinstance(snap, dict) or not snap.get("visible"):
                return

            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

            # 1. Coach state pill (top-right)
            state_name = str(snap.get("coach_state", "BOOTING"))
            state_color = QColor(str(snap.get("state_color", "#38bdf8")))
            pill_w, pill_h = 230, 30
            pill_x = max(12, self.width() - pill_w - 16)
            pill_y = 14
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(15, 23, 42, 200))
            painter.drawRoundedRect(pill_x, pill_y, pill_w, pill_h, 8, 8)
            painter.setBrush(state_color)
            painter.drawEllipse(pill_x + 12, pill_y + 10, 10, 10)
            painter.setPen(QColor(241, 245, 249))
            painter.setFont(QFont("Segoe UI", 9, QFont.Weight.DemiBold))
            painter.drawText(
                QRect(pill_x + 28, pill_y, pill_w - 34, pill_h),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                f"LOL AI Coach • {state_name}",
            )

            # 2. Live tactical indicators strip (top-left)
            ind = snap.get("indicators")
            if snap.get("show_indicators", True) and isinstance(ind, dict):
                timers_parts: list[str] = []
                if ind.get("next_dragon_s") is not None:
                    timers_parts.append(f"Drag {int(ind['next_dragon_s'])}s")
                if ind.get("next_baron_s") is not None:
                    timers_parts.append(f"Baron {int(ind['next_baron_s'])}s")
                timers = " | ".join(timers_parts)
                hud_text = (
                    f"{ind.get('champion', '')}  {ind.get('game_time', '')}  |  "
                    f"KDA {ind.get('kda', '')}  |  CS {ind.get('cs', 0)}  |  "
                    f"{ind.get('gold', 0)}g" + (f"  |  {timers}" if timers else "")
                )
                box_w = min(self.width() - 280, 620)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(15, 23, 42, 195))
                painter.drawRoundedRect(16, 14, box_w, 30, 8, 8)
                painter.setPen(QColor(226, 232, 240))
                painter.setFont(QFont("Segoe UI", 9))
                painter.drawText(
                    QRect(26, 14, box_w - 20, 30),
                    Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                    hud_text,
                )

            # 3. Coaching alert cards (top-center)
            card_w = min(560, max(320, self.width() // 3))
            card_x = (self.width() - card_w) // 2
            card_y = 60
            for alert in snap.get("alerts", []):
                if not isinstance(alert, dict):
                    continue
                card_h = 48
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(15, 23, 42, 220))
                painter.drawRoundedRect(card_x, card_y, card_w, card_h, 10, 10)
                painter.setBrush(QColor(str(alert.get("color", "#38bdf8"))))
                painter.drawRoundedRect(card_x, card_y, 6, card_h, 3, 3)
                painter.setPen(QColor(248, 250, 252))
                painter.setFont(QFont("Segoe UI", 10, QFont.Weight.DemiBold))
                painter.drawText(
                    QRect(card_x + 18, card_y, card_w - 28, card_h),
                    Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                    str(alert.get("text", "")),
                )
                card_y += card_h + 10

            # 4. Minimap highlight ring
            marker = snap.get("minimap_marker")
            target = snap.get("target_rect")
            if (
                snap.get("show_minimap_alerts", True)
                and isinstance(marker, dict)
                and isinstance(target, dict)
            ):
                region = marker.get("region", {})
                rel_x = int(region.get("left", 0)) - int(target.get("left", 0))
                rel_y = int(region.get("top", 0)) - int(target.get("top", 0))
                w = max(10, int(region.get("width", 10)) - 4)
                h = max(10, int(region.get("height", 10)) - 4)
                color = QColor(str(marker.get("color", "#ef4444")))
                painter.setPen(QPen(color, 3))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRoundedRect(rel_x + 2, rel_y + 2, w, h, 8, 8)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(color)
                painter.drawRoundedRect(rel_x + 8, max(2, rel_y - 22), 86, 20, 6, 6)
                painter.setPen(QColor(255, 255, 255))
                painter.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
                painter.drawText(
                    QRect(rel_x + 8, max(2, rel_y - 22), 86, 20),
                    Qt.AlignmentFlag.AlignCenter,
                    str(marker.get("label", "ALERT")),
                )

            painter.end()

    window = _OverlayWindow()
    timer = QTimer()
    timer.setInterval(50)
    timer.timeout.connect(window.sync)
    timer.start()

    try:
        return int(app.exec())
    finally:
        timer.stop()
        window.close()


if __name__ == "__main__":
    raise SystemExit(main())
