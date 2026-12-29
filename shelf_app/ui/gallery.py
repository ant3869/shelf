"""The center pane: a model-driven grid with stable order, progressive covers and keyboard use."""
from __future__ import annotations

import time
from collections.abc import Callable

from PySide6.QtCore import QAbstractListModel, QModelIndex, QPoint, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QImage, QKeyEvent, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QAbstractItemView, QListView, QStyle, QStyledItemDelegate, QStyleOptionViewItem

from .. import visuals
from ..compose import CardView
from ..theme import DARK, RADIUS_LG, RADIUS_XL, TEXT_BADGE, TEXT_SM, TEXT_XS, Palette, mix

ViewRole = Qt.ItemDataRole.UserRole + 1
TILE = QSize(236, 236)
COVER_HEIGHT = 148


class _Colours:
    """The delegate's colours from the Nexco Dark tokens: cards are surface steps with a 1px border, no shadow."""

    def __init__(self, p: Palette) -> None:
        self.card, self.hover, self.border = QColor(p.card), QColor(p.card_hover), QColor(p.border)
        self.matte, self.text, self.secondary = QColor(p.base), QColor(p.text), QColor(p.text_secondary)
        self.focus, self.saved, self.warn = QColor(p.blue), QColor(p.blue), QColor(p.amber)
        self.warn_fill, self.warn_edge = QColor(mix(p.amber, p.card, 14)), QColor(mix(p.amber, p.card, 45))
        self.canvas = QColor(p.base)


class CardModel(QAbstractListModel):
    def __init__(self, cover_loader: Callable[[CardView], bytes], parent=None) -> None:
        super().__init__(parent)
        self._views: list[CardView] = []
        self._cover_loader = cover_loader
        self._pixmaps: dict[tuple, QPixmap] = {}

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: B008 - Qt's own signature
        return 0 if parent.isValid() else len(self._views)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        view = self._views[index.row()]
        if role == Qt.ItemDataRole.DisplayRole:
            return view.title
        if role == Qt.ItemDataRole.ToolTipRole:
            return str(view.abs_path)
        if role == Qt.ItemDataRole.AccessibleTextRole:
            return f"{view.title}. {view.kind_label}. {view.purpose or 'No description'}. {self.state_text(view)}"
        if role == ViewRole:
            return view
        return None

    @staticmethod
    def state_text(view: CardView) -> str:
        if view.status == "missing":
            return "File missing"
        return "Saved" if view.saved else "Available"

    def set_views(self, views: list[CardView]) -> bool:
        """Replace the cards. Returns True when the order was unchanged so selection and scroll stay put."""
        same_order = [v.id for v in views] == [v.id for v in self._views]
        if same_order:
            self._views = views
            if views:
                self.dataChanged.emit(self.index(0), self.index(len(views) - 1))
            return True
        self.beginResetModel()
        self._views = views
        keep = {v.cover_key for v in views}
        self._pixmaps = {k: p for k, p in self._pixmaps.items() if k in keep}
        self.endResetModel()
        return False

    def view_at(self, row: int) -> CardView | None:
        return self._views[row] if 0 <= row < len(self._views) else None

    def row_of(self, card_id: str) -> int:
        return next((i for i, v in enumerate(self._views) if v.id == card_id), -1)

    def pixmap(self, view: CardView) -> QPixmap:
        key = view.cover_key
        if key not in self._pixmaps:
            image = QImage.fromData(self._cover_loader(view), "PNG")  # covers are always PNG; never let Qt sniff
            self._pixmaps[key] = QPixmap.fromImage(image)
        return self._pixmaps[key]


class CardDelegate(QStyledItemDelegate):
    def __init__(self, theme: Palette = DARK, parent=None) -> None:
        super().__init__(parent)
        self.theme = theme
        self.c = _Colours(theme)

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:
        return TILE

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        c = self.c
        view: CardView = index.data(ViewRole)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        outer = QRectF(option.rect.adjusted(5, 5, -5, -5))
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        path = QPainterPath()
        path.addRoundedRect(outer, RADIUS_XL, RADIUS_XL)
        painter.fillPath(path, c.hover if selected or hovered else c.card)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(c.focus if selected else c.border, 1))
        painter.drawRoundedRect(outer.adjusted(0.5, 0.5, -0.5, -0.5), RADIUS_XL, RADIUS_XL)
        now = time.time()
        accent = QColor(getattr(self.theme, visuals.family_of(view.kind).token))  # one colour per family of file
        painter.save()
        painter.setClipPath(path)
        painter.fillRect(QRectF(outer.x(), outer.y(), outer.width(), 4), accent)
        painter.restore()

        cover = QRect(int(outer.x()) + 10, int(outer.y()) + 10, int(outer.width()) - 20, COVER_HEIGHT)
        matte = QPainterPath()
        matte.addRoundedRect(QRectF(cover), RADIUS_LG, RADIUS_LG)
        painter.fillPath(matte, c.matte)
        painter.setClipPath(matte)
        pm = index.model().pixmap(view)
        if not pm.isNull():
            scaled = pm.scaled(cover.size(), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            painter.drawPixmap(cover.x() + (cover.width() - scaled.width()) // 2,
                               cover.y() + (cover.height() - scaled.height()) // 2, scaled)
        painter.setClipping(False)

        badge = QFont(option.font)
        badge.setPixelSize(TEXT_BADGE)
        badge.setWeight(QFont.Weight.Medium)
        self._badge(painter, badge, cover.left() + 6, cover.bottom() - 24, view.cover_label)
        if view.cover_stale:
            self._badge(painter, badge, cover.left() + 6, cover.top() + 6, "Refreshing")
        if view.status == "missing":
            self._badge(painter, badge, cover.left() + 6, cover.top() + 6, "File missing", warn=True)
        if view.saved:
            painter.setPen(c.saved)
            painter.setFont(option.font)
            painter.drawText(QRect(cover.right() - 26, cover.top() + 4, 22, 22), Qt.AlignmentFlag.AlignCenter, "★")

        x, width = cover.left(), cover.width()
        title = QFont(option.font)
        title.setPixelSize(TEXT_SM)
        title.setWeight(QFont.Weight.DemiBold)  # the heaviest weight the spec allows
        meta = QFont(option.font)
        meta.setPixelSize(TEXT_XS)
        y = cover.bottom() + 8
        painter.setPen(c.text)
        painter.setFont(title)
        painter.drawText(QRect(x, y, width, 20), Qt.AlignmentFlag.AlignVCenter,
                         QFontMetrics(title).elidedText(view.title, Qt.TextElideMode.ElideRight, width))
        painter.setPen(c.secondary)
        painter.setFont(meta)
        line = view.summary_line
        painter.drawText(QRect(x, y + 21, width, 16), Qt.AlignmentFlag.AlignVCenter,
                         QFontMetrics(meta).elidedText(line, Qt.TextElideMode.ElideRight, width))
        extra = f" · {view.children or view.members} items" if view.kind in ("group", "pack", "project") else ""
        chip_end = self._kind_chip(painter, badge, x, y + 39, view.kind, accent)
        painter.setPen(c.secondary)
        painter.setFont(meta)
        age = visuals.short_age(view.touched, now)
        age_text = "" if not age else (age if age == "today" else f"{age} ago")
        age_width = QFontMetrics(meta).horizontalAdvance(age_text) + 2
        room = width - (chip_end - x) - 6 - age_width
        painter.drawText(QRect(chip_end + 6, y + 39, room, 16), Qt.AlignmentFlag.AlignVCenter,
                         QFontMetrics(meta).elidedText(view.kind_label + extra, Qt.TextElideMode.ElideRight, room))
        bucket = visuals.bucket_of(view.touched, now)
        if age_text and bucket:
            painter.setPen(QColor(getattr(self.theme, bucket.token)))  # fresh to old: green, teal, blue, amber, purple
            painter.drawText(QRect(x + width - age_width, y + 39, age_width, 16),
                             Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, age_text)

        if option.state & QStyle.StateFlag.State_HasFocus:  # keyboard focus ring, on top of the selection border
            painter.setPen(QPen(c.focus, 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(outer.adjusted(1, 1, -1, -1), RADIUS_XL, RADIUS_XL)
        painter.restore()

    def _kind_chip(self, painter: QPainter, font: QFont, x: int, y: int, kind: str, accent: QColor) -> int:
        """A short code for the kind (PY, PSD, ZIP...) in its family colour. Returns the x where the chip ends."""
        text = visuals.KIND_CODE.get(kind, visuals.KIND_CODE["file"])
        rect = QRect(x, y + 1, QFontMetrics(font).horizontalAdvance(text) + 12, 15)
        painter.setPen(QPen(accent, 1))
        painter.setBrush(QColor(mix(accent.name(), self.theme.card, 22)))
        painter.drawRoundedRect(rect, 5, 5)
        painter.setPen(accent)
        painter.setFont(font)
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)
        return rect.right() + 1

    def _badge(self, painter: QPainter, font: QFont, x: int, y: int, text: str | None, warn: bool = False) -> None:
        """A soft status badge: tinted fill, 1px tinted border, accent text. Neutral unless it warns."""
        if not text:
            return
        c = self.c
        rect = QRect(x, y, QFontMetrics(font).horizontalAdvance(text) + 14, 18)
        painter.setPen(QPen(c.warn_edge if warn else c.border, 1))
        painter.setBrush(c.warn_fill if warn else c.hover)
        painter.drawRoundedRect(rect, 6, 6)
        painter.setPen(c.warn if warn else c.secondary)
        painter.setFont(font)
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)


class GalleryView(QListView):
    activated_card = Signal(str)
    paste_requested = Signal()
    current_card_changed = Signal(object)

    def __init__(self, model: CardModel, theme: Palette = DARK, parent=None) -> None:
        super().__init__(parent)
        self.empty_text = ""
        self._empty_colour = QColor(theme.text_secondary)
        self.setObjectName("gallery")
        self.setModel(model)
        self.setViewMode(QListView.ViewMode.IconMode)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setMovement(QListView.Movement.Static)
        self.setUniformItemSizes(True)
        self.setSpacing(4)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setItemDelegate(CardDelegate(theme, self))
        self.setFrameShape(QListView.Shape.NoFrame)
        self.setAccessibleName("Library gallery")
        self.selectionModel().currentChanged.connect(self._current_changed)

    def _current_changed(self, current: QModelIndex, _previous: QModelIndex) -> None:
        self.current_card_changed.emit(current.data(ViewRole) if current.isValid() else None)

    def current_view(self) -> CardView | None:
        index = self.currentIndex()
        return index.data(ViewRole) if index.isValid() else None

    def select_row(self, row: int, scroll: bool = True) -> None:
        index = self.model().index(row)
        if index.isValid():
            self.setCurrentIndex(index)
            if scroll:
                self.scrollTo(index)

    def top_card_id(self) -> str | None:
        index = self.indexAt(QPoint(12, 12))
        view = index.data(ViewRole) if index.isValid() else None
        return view.id if view else None

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.current_view():
            self.activated_card.emit(self.current_view().id)
            return
        if event.key() == Qt.Key.Key_V and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.paste_requested.emit()
            return
        super().keyPressEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        index = self.indexAt(event.position().toPoint())
        if index.isValid():
            self.activated_card.emit(index.data(ViewRole).id)

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if self.model().rowCount() == 0 and self.empty_text:
            painter = QPainter(self.viewport())
            painter.setPen(self._empty_colour)
            painter.drawText(self.viewport().rect().adjusted(24, 24, -24, -24),
                             Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, self.empty_text)
