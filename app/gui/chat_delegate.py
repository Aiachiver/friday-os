"""Width-aware message rows so long replies remain readable at any window size."""

from __future__ import annotations

import math

from PySide6.QtCore import QModelIndex, QRectF, QSize, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QPainter,
    QTextCharFormat,
    QTextCursor,
    QTextDocument,
    QTextOption,
)
from PySide6.QtWidgets import QListWidget, QStyle, QStyledItemDelegate, QStyleOptionViewItem

_COLORS = {
    "user": ("#142d40", "#caedff", "#7edff3"),
    "friday": ("#142137", "#e4efff", "#a8b8fc"),
    "error": ("#35212a", "#ffd9d2", "#f2aaaa"),
    "info": ("#151f2e", "#b6c4d7", "#99a9c2"),
}


class ChatMessageDelegate(QStyledItemDelegate):
    def __init__(self, view: QListWidget) -> None:
        super().__init__(view)
        self._view = view

    @staticmethod
    def _content(index: QModelIndex) -> tuple[str, str, str]:
        text = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        kind = str(index.data(Qt.ItemDataRole.UserRole) or "info")
        header, separator, body = text.partition("\n")
        return (header, body, kind) if separator and kind in {"user", "friday"} else ("", text, kind)

    def _document(self, body: str, font: QFont, width: float, color: str) -> QTextDocument:
        document = QTextDocument()
        document.setDocumentMargin(0)
        document.setDefaultFont(font)
        option = document.defaultTextOption()
        option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        document.setDefaultTextOption(option)
        document.setPlainText(body)
        cursor = QTextCursor(document)
        cursor.select(QTextCursor.SelectionType.Document)
        fmt = QTextCharFormat()
        fmt.setForeground(QColor(color))
        cursor.mergeCharFormat(fmt)
        document.setTextWidth(max(40.0, width))
        return document

    @staticmethod
    def _header_font(font: QFont) -> QFont:
        header = QFont(font)
        header.setPixelSize(11)
        header.setBold(True)
        return header

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:
        header, body, kind = self._content(index)
        width = max(100, self._view.viewport().width() - 2 * self._view.spacing() - 2)
        document = self._document(body, option.font, width - 46, _COLORS.get(kind, _COLORS["info"])[1])
        header_height = QFontMetrics(self._header_font(option.font)).height() + 6 if header else 0
        return QSize(width, math.ceil(document.size().height() + header_height + 28))

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        header, body, kind = self._content(index)
        bg, color, accent = _COLORS.get(kind, _COLORS["info"])
        painter.save()
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            box = QRectF(option.rect).adjusted(3, 2, -3, -2)
            if kind == "user":
                box.adjust(13, 0, 0, 0)
            else:
                box.adjust(0, 0, -13, 0)
            selected = bool(option.state & QStyle.StateFlag.State_Selected)
            painter.setPen(QColor(accent if selected else bg))
            painter.setBrush(QColor(bg))
            painter.drawRoundedRect(box, 9, 9)
            x, y = box.x() + 12, box.y() + 10
            width = max(40.0, box.width() - 24)
            if header:
                font = self._header_font(option.font)
                painter.setFont(font)
                painter.setPen(QColor(accent))
                metrics = QFontMetrics(font)
                title = metrics.elidedText(header, Qt.TextElideMode.ElideRight, int(width))
                painter.drawText(QRectF(x, y, width, metrics.height()), Qt.AlignmentFlag.AlignLeft, title)
                y += metrics.height() + 6
            document = self._document(body, option.font, width, color)
            painter.translate(x, y)
            document.drawContents(painter)
        finally:
            painter.restore()
