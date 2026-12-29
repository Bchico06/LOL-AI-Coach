"""Standalone PySide6 overlay and System Tray process fed by stdin JSON snapshots.

Running Qt in a dedicated child process guarantees ``QApplication`` executes
on the process main thread with zero GIL contention, zero DPI-context
conflicts with Win32, and instant clean shutdown. System Tray actions emit
JSON lines back on stdout so the parent process routes them through EventBus.
"""

from __future__ import annotations

import json
import sys
import threading
from typing import Any


def _emit_command(action: str) -> None:
    """Send a JSON user-control command to the parent process over stdout."""
    try:
        sys.stdout.write(json.dumps({"action": action}, separators=(",", ":")) + "\n")
        sys.stdout.flush()
    except OSError:
        pass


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
    """Launch the transparent click-through PySide6 overlay and System Tray."""
    try:
        from PySide6.QtCore import QRect, Qt, QTimer
        from PySide6.QtGui import QAction, QColor, QFont, QIcon, QPainter, QPen, QPixmap
        from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon, QWidget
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
    app.setQuitOnLastWindowClosed(False)

    def _build_tray_icon() -> QIcon:
        pixmap = QPixmap(64, 64)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(QPen(QColor("#38bdf8"), 4))
        painter.setBrush(QColor("#0f172a"))
        painter.drawEllipse(6, 6, 52, 52)
        painter.setPen(QColor("#f8fafc"))
        painter.setFont(QFont("Segoe UI", 24, QFont.Weight.Bold))
        painter.drawText(QRect(0, 0, 64, 64), Qt.AlignmentFlag.AlignCenter, "L")
        painter.end()
        return QIcon(pixmap)

    tray_icon: QSystemTrayIcon | None = None
    status_action: QAction | None = None
    overlay_action: QAction | None = None
    mute_action: QAction | None = None

    if QSystemTrayIcon.isSystemTrayAvailable():
        tray_icon = QSystemTrayIcon(_build_tray_icon(), app)
        tray_icon.setToolTip("LOL AI Coach")

        menu = QMenu()
        status_action = QAction("LOL AI Coach • WAITING_CLIENT", menu)
        status_action.setEnabled(False)
        menu.addAction(status_action)
        menu.addSeparator()

        overlay_action = QAction("Mostrar Overlay", menu)
        overlay_action.setCheckable(True)
        overlay_action.setChecked(True)
        overlay_action.triggered.connect(lambda: _emit_command("toggle_overlay"))
        menu.addAction(overlay_action)

        mute_action = QAction("Silenciar Voz (TTS)", menu)
        mute_action.setCheckable(True)
        mute_action.setChecked(False)
        mute_action.triggered.connect(lambda: _emit_command("toggle_tts"))
        menu.addAction(mute_action)

        menu.addSeparator()
        quit_action = QAction("Salir", menu)
        quit_action.triggered.connect(lambda: _emit_command("quit"))
        menu.addAction(quit_action)

        tray_icon.setContextMenu(menu)
        tray_icon.show()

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
                if tray_icon is not None:
                    tray_icon.hide()
                self.close()
                app.quit()
                return

            with lock:
                snap = state_box["snapshot"]

            self._snap = snap
            if isinstance(snap, dict):
                state_name = str(snap.get("coach_state", "BOOTING"))
                if status_action is not None:
                    status_action.setText(f"LOL AI Coach • {state_name}")
                if tray_icon is not None:
                    tray_icon.setToolTip(f"LOL AI Coach ({state_name})")
                if overlay_action is not None:
                    overlay_action.blockSignals(True)
                    overlay_action.setChecked(not bool(snap.get("user_hidden", False)))
                    overlay_action.blockSignals(False)
                if mute_action is not None:
                    mute_action.blockSignals(True)
                    mute_action.setChecked(bool(snap.get("tts_muted", False)))
                    mute_action.blockSignals(False)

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

            # 4. Minimap highlight ring & exact ward/ping target pin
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
                x_ratio = marker.get("x_ratio")
                y_ratio = marker.get("y_ratio")
                style = str(marker.get("marker_style", "border"))
                label = str(marker.get("label", "ALERT"))

                # Outer subtle minimap border
                painter.setPen(QPen(color, 2))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRoundedRect(rel_x + 2, rel_y + 2, w, h, 8, 8)

                if x_ratio is not None and y_ratio is not None:
                    px = rel_x + int(round(w * float(x_ratio)))
                    py = rel_y + int(round(h * float(y_ratio)))
                    radius = 18 if style == "ward_spot" else 20

                    glow = QColor(color)
                    glow.setAlpha(65)
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(glow)
                    painter.drawEllipse(
                        px - radius - 4,
                        py - radius - 4,
                        (radius + 4) * 2,
                        (radius + 4) * 2,
                    )

                    painter.setPen(QPen(color, 3))
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.drawEllipse(
                        px - radius,
                        py - radius,
                        radius * 2,
                        radius * 2,
                    )

                    if style == "ward_spot":
                        painter.setPen(QPen(QColor(255, 255, 255), 2))
                        painter.drawLine(px - 8, py, px + 8, py)
                        painter.drawLine(px, py - 8, px, py + 8)

                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(color)
                    painter.drawEllipse(px - 4, py - 4, 8, 8)

                    badge_w = max(64, len(label) * 8 + 16)
                    badge_x = max(
                        rel_x + 4, min(rel_x + w - badge_w, px - badge_w // 2)
                    )
                    badge_y = max(4, py - radius - 24)
                    painter.drawRoundedRect(badge_x, badge_y, badge_w, 20, 6, 6)
                    painter.setPen(QColor(255, 255, 255))
                    painter.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
                    painter.drawText(
                        QRect(badge_x, badge_y, badge_w, 20),
                        Qt.AlignmentFlag.AlignCenter,
                        label,
                    )
                else:
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(color)
                    painter.drawRoundedRect(rel_x + 8, max(2, rel_y - 22), 96, 20, 6, 6)
                    painter.setPen(QColor(255, 255, 255))
                    painter.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
                    painter.drawText(
                        QRect(rel_x + 8, max(2, rel_y - 22), 96, 20),
                        Qt.AlignmentFlag.AlignCenter,
                        label,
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
        if tray_icon is not None:
            tray_icon.hide()
        window.close()


if __name__ == "__main__":
    raise SystemExit(main())
