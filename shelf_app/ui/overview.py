"""The right pane when no card is selected: the whole shelf at a glance, as colour-coded bars you can click and short lists of
things worth another look. It only draws numbers `visuals.overview` worked out; clicking filters the gallery or opens a card."""
from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from .. import visuals
from ..theme import DARK, RADIUS, TEXT_SM, TEXT_XS, Palette, mix


class Row(QPushButton):
    """A flat clickable row: a colour-coded bar with a label and a count, or a card pick with a second line of detail."""

    def __init__(self, label: str, colour: str, *, count: int | None = None, fraction: float = 0.0, detail: str = "",
                 accessible: str = "", palette: Palette = DARK, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.label, self.detail, self.count, self.fraction, self.colour, self.p = label, detail, count, fraction, colour, palette
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName(accessible or (f"{label}, {count}" if count is not None else label))
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(46 if detail else 32)

    def sizeHint(self) -> QSize:
        return QSize(240, self.height())

    def paintEvent(self, _event) -> None:
        p, painter = self.p, QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        lit = self.underMouse() or self.hasFocus()
        shape = QPainterPath()
        shape.addRoundedRect(rect, RADIUS, RADIUS)
        painter.fillPath(shape, QColor(p.card_hover if lit else p.card))
        painter.setClipPath(shape)
        if self.fraction > 0:
            bar = QRectF(rect.x(), rect.y(), max(6.0, rect.width() * self.fraction), rect.height())
            painter.fillRect(bar, QColor(mix(self.colour, p.card, 30)))
        painter.fillRect(QRectF(rect.x(), rect.y(), 3, rect.height()), QColor(self.colour))
        painter.setClipping(False)
        painter.setPen(QPen(QColor(p.blue if self.hasFocus() else p.border), 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(rect, RADIUS, RADIUS)
        body = QFont(self.font())
        body.setPixelSize(TEXT_SM)
        small = QFont(self.font())
        small.setPixelSize(TEXT_XS)
        left, right = 14, int(rect.width()) - 10
        count_width = 0
        if self.count is not None:
            painter.setFont(body)
            painter.setPen(QColor(p.text))
            text = str(self.count)
            count_width = QFontMetrics(body).horizontalAdvance(text) + 8
            painter.drawText(QRectF(right - count_width, 0, count_width, 32),
                             Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, text)
        top = 4 if self.detail else 0
        height = 22 if self.detail else self.height()
        painter.setFont(body)
        painter.setPen(QColor(p.text))
        title = QFontMetrics(body).elidedText(self.label, Qt.TextElideMode.ElideRight, right - left - count_width)
        painter.drawText(QRectF(left, top, right - left - count_width, height), Qt.AlignmentFlag.AlignVCenter, title)
        if self.detail:
            painter.setFont(small)
            painter.setPen(QColor(p.text_secondary))
            line = QFontMetrics(small).elidedText(self.detail, Qt.TextElideMode.ElideRight, right - left)
            painter.drawText(QRectF(left, 24, right - left, 18), Qt.AlignmentFlag.AlignVCenter, line)
        painter.end()


class Overview(QWidget):
    family_chosen = Signal(str)  # a visuals family key
    age_chosen = Signal(str)  # a visuals age-bucket key
    card_chosen = Signal(str)  # a card id

    def __init__(self, palette: Palette = DARK, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.p = palette
        self._col = QVBoxLayout(self)
        self._col.setContentsMargins(0, 0, 0, 0)
        self._col.setSpacing(4)
        self.rows: list[Row] = []

    def _text(self, text: str, name: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName(name)
        label.setWordWrap(True)
        self._col.addWidget(label)
        return label

    def _clear(self) -> None:
        while self._col.count():
            item = self._col.takeAt(0)
            if widget := item.widget():
                widget.hide()  # deleteLater is deferred; until then the old row would still draw over the new one
                widget.setParent(None)
                widget.deleteLater()
        self.rows = []

    def _row(self, row: Row, signal=None, value: str = "") -> None:
        if signal is not None:
            row.clicked.connect(lambda _=False, v=value: signal.emit(v))
        self.rows.append(row)
        self._col.addWidget(row)

    def _picks(self, heading: str, picks: tuple[visuals.Pick, ...]) -> None:
        if not picks:
            return
        self._text(heading, "heading")
        for pick in picks:
            self._row(Row(pick.title, getattr(self.p, pick.token), detail=pick.line, palette=self.p,
                          accessible=f"{pick.title}. {pick.line}. Open this card."), self.card_chosen, pick.card_id)

    def set_data(self, data: visuals.Overview | None) -> None:
        self._clear()
        self._text("Your shelf at a glance", "appTitle")
        if data is None or data.total == 0:
            self._text("Nothing here yet. Add a folder and what is in it will show up here.", "muted")
            return
        self._text(f"{data.total} things. Click a bar to show only those; click a card to open it.", "muted")
        self._text("What kind of thing", "heading")
        biggest = max(c.count for c in data.families)
        for c in data.families:
            self._row(Row(c.label, getattr(self.p, c.token), count=c.count, fraction=c.count / biggest, palette=self.p,
                          accessible=f"{c.label}, {c.count}. Show only these."), self.family_chosen, c.key)
        self._text("When you last touched things", "heading")
        busiest = max((c.count for c in data.ages), default=0) or 1
        for c in data.ages:
            row = Row(c.label, getattr(self.p, c.token), count=c.count, fraction=c.count / busiest, palette=self.p,
                      accessible=f"{c.label}, {c.count}. Show only these.")
            row.setEnabled(c.count > 0)
            self._row(row, self.age_chosen, c.key)
        self._picks("Left half-done", data.unfinished)
        self._picks("Forgotten, but you know what they do", data.forgotten)
        self._picks("New arrivals", data.arrivals)
        self._col.addStretch(1)
