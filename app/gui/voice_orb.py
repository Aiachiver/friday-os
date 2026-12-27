"""FRIDAY's original animated holographic core, drawn directly with Qt.

Animation follows the actual voice state. Only the listening trace represents
measured microphone activity; the speaking animation is a visual status effect.
"""

from __future__ import annotations

import math
import time
from collections.abc import Iterable

from PySide6.QtCore import QPointF, QRectF, QTimer, Qt
from PySide6.QtGui import (
    QColor,
    QHideEvent,
    QPaintEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
    QRadialGradient,
    QShowEvent,
)
from PySide6.QtWidgets import QWidget

from app.gui.orb_motion import OrbMotion, polar

COLORS = {
    "idle": "#42dce8",
    "listening": "#57e8ff",
    "transcribing": "#f5c76a",
    "thinking": "#ad99ff",
    "speaking": "#65e9bc",
    "disabled": "#778ba3",
}

_BACKGROUND = QColor("#070f1d")


def _tint(color: QColor, alpha: int) -> QColor:
    result = QColor(color)
    result.setAlpha(max(0, min(255, alpha)))
    return result


def _point(radius: float, angle: float) -> QPointF:
    x, y = polar(radius, angle)
    return QPointF(x, y)


def _circle(radius: float) -> QRectF:
    return QRectF(-radius, -radius, radius * 2, radius * 2)


class VoiceOrb(QWidget):
    def __init__(self, animated: bool = True) -> None:
        super().__init__()
        self.setMinimumSize(180, 150)
        self._motion = OrbMotion()
        self._animated = animated
        self._cinematic = False
        self._last_time = time.monotonic()
        self._timer = QTimer(self)
        self._timer.setInterval(67)
        self._timer.timeout.connect(self._animate)
        self.setAccessibleName("FRIDAY voice activity")
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self._last_time = time.monotonic()
        self._refresh_timer()

    def hideEvent(self, event: QHideEvent) -> None:
        self._timer.stop()
        super().hideEvent(event)

    def _refresh_timer(self) -> None:
        if not self._animated or not self.isVisible() or self._motion.phase == "disabled":
            self._timer.stop()
            return
        self._timer.setInterval(67 if self._motion.phase == "idle" else 33)
        if not self._timer.isActive():
            self._last_time = time.monotonic()
            self._timer.start()

    def set_animated(self, enabled: bool) -> None:
        self._animated = enabled
        self._refresh_timer()
        self.update()

    def set_cinematic(self, cinematic: bool) -> None:
        self._cinematic = cinematic
        self.update()

    def set_phase(self, phase: str) -> None:
        previous = self._motion.phase
        self._motion.set_phase(phase)
        if previous != self._motion.phase:
            self._refresh_timer()
            self.update()

    def set_level(self, level: float, envelope: Iterable[float] = ()) -> None:
        self._motion.set_audio(level, envelope, immediate=not self._animated)
        if not self._animated:
            self.update()

    def _animate(self) -> None:
        now = time.monotonic()
        self._motion.advance(now - self._last_time)
        self._last_time = now
        self.update()

    def _paint_background(self, painter: QPainter, color: QColor) -> None:
        width, height = self.width(), self.height()
        painter.fillRect(self.rect(), _BACKGROUND)
        glow = QRadialGradient(QPointF(width / 2, height / 2), max(width, height) * 0.64)
        glow.setColorAt(0, _tint(color, 22))
        glow.setColorAt(0.65, _tint(color, 5))
        glow.setColorAt(1, _tint(color, 0))
        painter.fillRect(self.rect(), glow)
        # Subdued grid keeps the central glow readable even on large displays.
        painter.setPen(QPen(_tint(color, 15), 1))
        step = 42 if self._cinematic else 34
        cx, cy = width / 2, height / 2
        for x in range(int(cx) % step, width, step):
            painter.drawLine(QPointF(x, 0), QPointF(x, height))
        for y in range(int(cy) % step, height, step):
            painter.drawLine(QPointF(0, y), QPointF(width, y))
        if self._cinematic:
            painter.setPen(QPen(_tint(color, 100), 1.5))
            inset, length = 18, 29
            for x, y, dx, dy in (
                (inset, inset, 1, 1),
                (width - inset, inset, -1, 1),
                (inset, height - inset, 1, -1),
                (width - inset, height - inset, -1, -1),
            ):
                painter.drawLine(QPointF(x, y), QPointF(x + dx * length, y))
                painter.drawLine(QPointF(x, y), QPointF(x, y + dy * length))

    def _ring(self, p: QPainter, radius: float, color: QColor, alpha: int, width: float = 1.0) -> None:
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(_tint(color, alpha), width))
        p.drawEllipse(_circle(radius))

    def _arc(
        self, p: QPainter, radius: float, start: float, sweep: float,
        color: QColor, alpha: int, width: float,
    ) -> None:
        p.setBrush(Qt.BrushStyle.NoBrush)
        pen = QPen(_tint(color, alpha), width)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.drawArc(_circle(radius), round(-start * 16), round(-sweep * 16))

    def _node(self, p: QPainter, center: QPointF, radius: float, color: QColor, alpha: int) -> None:
        p.setPen(Qt.PenStyle.NoPen)
        glow = QRadialGradient(center, radius * 3)
        glow.setColorAt(0, _tint(color, alpha))
        glow.setColorAt(0.3, _tint(color, alpha // 2))
        glow.setColorAt(1, _tint(color, 0))
        p.setBrush(glow)
        p.drawEllipse(center, radius * 3, radius * 3)
        p.setBrush(_tint(color, alpha))
        p.drawEllipse(center, radius, radius)

    def _paint_core(self, p: QPainter, color: QColor) -> None:
        motion = self._motion
        phase = motion.phase
        pulse = (1 + math.sin(motion.t * 3.2)) / 2 if self._animated else 0.5
        if phase == "listening":
            pulse = motion.level
        elif phase == "disabled":
            pulse = 0

        # A luminous central atmosphere, with nested optical rings.
        p.setPen(Qt.PenStyle.NoPen)
        aura = QRadialGradient(QPointF(0, 0), 283)
        aura.setColorAt(0, _tint(color, 55))
        aura.setColorAt(0.47, _tint(color, 38))
        aura.setColorAt(0.76, _tint(color, 15))
        aura.setColorAt(1, _tint(color, 0))
        p.setBrush(aura)
        p.drawEllipse(_circle(283))

        for radius, opacity in ((256, 26), (242, 70), (218, 38), (194, 86), (173, 60), (135, 94)):
            self._ring(p, radius, color, opacity)

        # Instrument marks and genuine rotational movement from the state.
        for i in range(72):
            angle = i * 5 + motion.outer_angle
            major = i % 6 == 0
            p.setPen(QPen(_tint(color, 140 if major else 52), 1.8 if major else 0.8))
            p.drawLine(_point(251 if major else 254, angle), _point(264, angle))

        for angle, sweep in ((12, 53), (119, 30), (216, 72), (326, 15)):
            start = angle + motion.outer_angle
            self._arc(p, 239, start, sweep, color, 30, 8)
            self._arc(p, 239, start, sweep, color, 205, 2.6)
        for angle, sweep in ((8, 40), (134, 67), (263, 32)):
            self._arc(p, 198, angle + motion.inner_angle, sweep, color, 170, 3.0)
            self._arc(p, 186, angle + motion.inner_angle + 7, sweep / 2, color, 64, 1.0)

        # Orbital flecks, all deterministic; no allocation of particle objects.
        if phase != "disabled":
            for i in range(28):
                angle = i * 137.508 + motion.outer_angle * (0.4 + (i % 3) * 0.18)
                radius = 151 + (i * 37 % 86)
                radius += 3 * math.sin(motion.t * 1.4 + i)
                p.setPen(Qt.PenStyle.NoPen)
                opacity = 48 + int(90 * (0.5 + 0.5 * math.sin(motion.t * 1.2 + i)))
                p.setBrush(_tint(color, opacity))
                p.drawEllipse(_point(radius, angle), 1.1 + (i % 3) * 0.4, 1.1 + (i % 3) * 0.4)
            for i in range(3):
                angle = motion.inner_angle + i * 120
                self._node(p, _point(173, angle), 3.6, color, 230)

        # Phase-specific optical movement, outside the actual voice meter.
        if phase == "listening":
            self._ring(p, 143 + 22 * motion.level, color, 145, 2.5)
        elif phase == "thinking":
            for i in range(6):
                angle = motion.inner_angle + i * 60
                self._arc(p, 158, angle, 28, color, 190, 4)
                self._node(p, _point(158, angle + 28), 2.2, color, 205)
        elif phase == "transcribing":
            self._arc(p, 151, motion.outer_angle * 2, 93, color, 225, 3.5)
            self._arc(p, 144, -motion.inner_angle, 40, color, 110, 2)
        elif phase == "speaking":
            for i in range(3):
                self._ring(p, 137 + i * 12 + pulse * 7, color, 145 - i * 35, 2.0)
        elif phase == "idle":
            self._ring(p, 142 + 3 * pulse, color, 110, 1.5)

        # Dark glass centre with a directional highlight and crisp rim.
        core = QRadialGradient(QPointF(-30, -44), 211)
        core.setColorAt(0, QColor("#183949"))
        core.setColorAt(0.35, QColor("#0b2637"))
        core.setColorAt(0.68, QColor("#081727"))
        core.setColorAt(1, QColor("#040a14"))
        self._ring(p, 125, color, 24, 9.0)
        self._ring(p, 124, color, 62, 4.5)
        p.setBrush(core)
        p.setPen(QPen(_tint(color, 220), 2.1))
        p.drawEllipse(_circle(124))
        self._ring(p, 117, color, 65, 0.9)
        self._arc(p, 117, 208, 91, color, 125, 2.0)
        self._arc(p, 117, 28, 46, color, 75, 1.6)

        if phase == "listening":
            self._paint_envelope(p, color)
        elif phase == "thinking" or phase == "transcribing":
            self._paint_processing(p, color)
        elif phase == "speaking":
            self._paint_speaking(p, color, pulse)
        else:
            self._paint_mark(p, color, phase == "disabled")

    def _paint_envelope(self, p: QPainter, color: QColor) -> None:
        # Mirrored RMS envelope, not fabricated signed waveform samples.
        values = self._motion.envelope
        xs = [-88 + i * 176 / (len(values) - 1) for i in range(len(values))]
        top = [QPointF(x, -max(1.5, level * 54)) for x, level in zip(xs, values, strict=True)]
        bottom = [QPointF(x, -point.y()) for x, point in zip(xs, top, strict=True)]
        shape = QPolygonF(top + list(reversed(bottom)))
        p.setBrush(_tint(color, 58))
        p.setPen(QPen(_tint(color, 220), 1.6))
        p.drawPolygon(shape)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(_tint(color, 90), 1.0))
        p.drawLine(QPointF(-91, 0), QPointF(91, 0))

    def _paint_processing(self, p: QPainter, color: QColor) -> None:
        angle = self._motion.outer_angle * 2.5
        for radius in (26, 52, 78):
            self._ring(p, radius, color, 45)
            self._arc(p, radius, angle + radius, 96, color, 205, 2)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(_tint(color, 210))
        p.drawEllipse(QPointF(0, 0), 5, 5)

    def _paint_speaking(self, p: QPainter, color: QColor, pulse: float) -> None:
        # Intentionally decorative: no output PCM data is collected.
        for i in range(9):
            strength = (1 - abs(i - 4) * 0.15)
            wave = 0.45 + 0.55 * abs(math.sin(self._motion.t * 5.3 + i * 0.68))
            height = 12 + 58 * strength * wave * (0.6 + pulse * 0.4)
            pen = QPen(_tint(color, 235), 4.4)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            x = (i - 4) * 15
            p.drawLine(QPointF(x, -height / 2), QPointF(x, height / 2))

    def _paint_mark(self, p: QPainter, color: QColor, muted: bool) -> None:
        # Original angular F monogram. No external images or franchise assets.
        path = QPainterPath(QPointF(-37, 55))
        for x, y in ((-37, -53), (49, -53), (34, -30), (-11, -30),
                     (-11, -7), (28, -7), (13, 16), (-11, 16), (-11, 55)):
            path.lineTo(x, y)
        path.closeSubpath()
        p.setBrush(_tint(color, 33 if muted else 160))
        p.setPen(QPen(_tint(color, 100 if muted else 245), 1.5))
        p.drawPath(path)

    def paintEvent(self, event: QPaintEvent) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        try:
            color = QColor(COLORS[self._motion.phase])
            self._paint_background(p, color)
            extent = min(self.width(), self.height(), 850 if self._cinematic else 550)
            p.translate(self.width() / 2, self.height() / 2)
            scale = extent / 610.0
            p.scale(scale, scale)
            self._paint_core(p, color)
        finally:
            p.end()
