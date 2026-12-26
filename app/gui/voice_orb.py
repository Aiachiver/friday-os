"""A light-weight Qt-painted orb. Microphone bars use measured RMS only."""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, QTimer, Qt
from PySide6.QtGui import QColor, QHideEvent, QPaintEvent, QPainter, QPen, QRadialGradient, QShowEvent
from PySide6.QtWidgets import QWidget

COLORS = {
    "idle": "#62dfcf",
    "listening": "#5addfa",
    "transcribing": "#f5c76a",
    "thinking": "#b5a1ff",
    "speaking": "#68e1a8",
    "disabled": "#8391a8",
}


class VoiceOrb(QWidget):
    def __init__(self, animated: bool = True) -> None:
        super().__init__()
        self.setMinimumSize(160, 150)
        self._phase = "idle"
        self._level = self._target = 0.0
        self._tick = 0.0
        self._animated = animated
        self._timer = QTimer(self)
        self._timer.setInterval(50)
        self._timer.timeout.connect(self._animate)
        self.setAccessibleName("Voice activity")

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        if self._animated:
            self._timer.start()

    def hideEvent(self, event: QHideEvent) -> None:
        self._timer.stop()
        super().hideEvent(event)

    def set_phase(self, phase: str) -> None:
        if phase != self._phase:
            self._phase = phase
            self._level = self._target = 0.0
            self.update()

    def set_level(self, level: float) -> None:
        self._target = max(0.0, min(1.0, level))
        if not self._animated:
            self._level = self._target
            self.update()

    def _animate(self) -> None:
        self._tick = (self._tick + 0.05) % (math.tau * 10)
        self._level += (self._target - self._level) * 0.38
        self._target *= 0.94
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        side = min(self.width(), self.height())
        p.translate(self.width() / 2, self.height() / 2)
        p.scale(side / 250, side / 250)
        color = QColor(COLORS[self._phase])

        def tint(alpha: int) -> QColor:
            result = QColor(color)
            result.setAlpha(alpha)
            return result

        pulse = (1 + math.sin(self._tick * 2.8)) / 2 if self._animated else 0.5
        if self._phase == "listening":
            pulse = self._level
        elif self._phase == "disabled":
            pulse = 0.0
        glow = QRadialGradient(QPointF(0, 0), 119)
        glow.setColorAt(0, tint(72))
        glow.setColorAt(0.52, tint(39))
        glow.setColorAt(1, tint(0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(glow)
        p.drawEllipse(QPointF(0, 0), 119, 119)
        p.setBrush(Qt.BrushStyle.NoBrush)
        for radius, opacity in [(105, 32), (92, 64), (76, 100)]:
            p.setPen(QPen(tint(opacity), 1.2))
            p.drawEllipse(QPointF(0, 0), radius, radius)
        if self._phase in {"thinking", "transcribing"}:
            p.setPen(QPen(color, 3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawArc(QRectF(-92, -92, 184, 184), int(-self._tick * 90 * 16), 105 * 16)
        elif self._phase != "disabled":
            p.setPen(QPen(tint(150), 2))
            p.drawEllipse(QPointF(0, 0), 80 + 8 * pulse, 80 + 8 * pulse)
        core = QRadialGradient(QPointF(-19, -24), 113)
        core.setColorAt(0, tint(185))
        core.setColorAt(0.62, tint(61))
        core.setColorAt(1, tint(18))
        p.setPen(QPen(tint(210), 1.5))
        p.setBrush(core)
        p.drawEllipse(QPointF(0, 0), 65, 65)
        p.setBrush(Qt.BrushStyle.NoBrush)
        for i in range(9):
            weight = 1.0 - abs(i - 4) * 0.14
            if self._phase == "listening":
                height = 4 + 39 * self._level * weight
            elif self._phase == "speaking":
                height = 5 + 32 * (0.4 + 0.6 * abs(math.sin(self._tick * 6 + i * 0.8))) * weight
            elif self._phase == "disabled":
                height = 3
            else:
                height = 5 + 7 * weight * pulse
            p.setPen(QPen(QColor("#edfaff"), 3.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            x = (i - 4) * 9
            p.drawLine(QPointF(x, -height / 2), QPointF(x, height / 2))
        p.end()
