"""Moving, resizing and safely restoring windows that have no system frame."""

from PySide6.QtCore import QEvent, QObject, QRect, Qt
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QSizeGrip, QWidget

from gui.style import tokens

_EDGE = 8      # matches the margin around the content of both frameless windows
_CORNER = 24


class DragBar(QWidget):
    """Strip that moves its window. Buttons placed on it keep working."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setCursor(Qt.CursorShape.SizeAllCursor)
        self._offset = None

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return super().mousePressEvent(event)
        window = self.window()
        handle = window.windowHandle()
        self._offset = None
        if handle is None or not handle.startSystemMove():
            self._offset = event.globalPosition().toPoint() - window.pos()
        event.accept()

    def mouseMoveEvent(self, event):
        if self._offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.window().move(event.globalPosition().toPoint() - self._offset)

    def mouseReleaseEvent(self, event):
        self._offset = None


class _Grip(QSizeGrip):
    """Size grip drawn in the app's colours; the native one disappears on a dark window."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setFixedSize(18, 18)
        self.setToolTip("Drag to resize")
        self.setAccessibleName("Resize window")

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor(0, 0, 0, 1))  # keeps the gaps clickable when translucent
        end = self.width() - 3
        for color, width in (("#000000", 3.5), (tokens.TEXT, 1.5)):  # outline: readable over any stream
            painter.setPen(QPen(QColor(color), width))
            for length in (4, 9, 14):
                painter.drawLine(end - length, end, end, end - length)


class FramelessResizer(QObject):
    """Resizes a frameless window from the margin around ``body``, and shows a grip."""

    _enabled = False  # on the class: Qt still sends events while the window is being destroyed

    def __init__(self, window, body, enabled=True):
        super().__init__(window)
        self._window = window
        self._body = body
        self._drag = None
        self.grip = _Grip(body)
        body.setMouseTracking(True)
        body.installEventFilter(self)
        self.set_enabled(enabled)

    def set_enabled(self, enabled):
        self._enabled = enabled
        self._drag = None
        self.grip.setVisible(enabled)
        self._place_grip()
        if not enabled:
            self._body.unsetCursor()
            return
        # Children inherit the body's cursor, which changes while it is over an edge.
        for child in self._body.children():
            if isinstance(child, QWidget) and not child.testAttribute(Qt.WidgetAttribute.WA_SetCursor):
                child.setCursor(Qt.CursorShape.ArrowCursor)

    def edges_at(self, pos):
        x, y, width, height = pos.x(), pos.y(), self._body.width(), self._body.height()
        on_side = x < _EDGE or x >= width - _EDGE
        on_end = y < _EDGE or y >= height - _EDGE
        reach_x = _CORNER if on_end else _EDGE
        reach_y = _CORNER if on_side else _EDGE
        edges = Qt.Edge(0)
        if x < reach_x:
            edges |= Qt.Edge.LeftEdge
        elif x >= width - reach_x:
            edges |= Qt.Edge.RightEdge
        if y < reach_y:
            edges |= Qt.Edge.TopEdge
        elif y >= height - reach_y:
            edges |= Qt.Edge.BottomEdge
        return edges

    def eventFilter(self, body, event):
        if not self._enabled:
            return False
        kind = event.type()
        if kind == QEvent.Type.Resize:
            self._place_grip()
        elif kind == QEvent.Type.MouseMove:
            if self._drag and event.buttons() & Qt.MouseButton.LeftButton:
                self._resize_to(event.globalPosition().toPoint())
                return True
            self._show_cursor(self.edges_at(event.position().toPoint()))
        elif kind == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
            edges = self.edges_at(event.position().toPoint())
            if edges:
                handle = self._window.windowHandle()
                if handle is None or not handle.startSystemResize(edges):
                    self._drag = (edges, event.globalPosition().toPoint(), self._window.geometry())
                return True
        elif kind == QEvent.Type.MouseButtonRelease:
            self._drag = None
        return False

    def _resize_to(self, pos):
        edges, start, original = self._drag
        moved = pos - start
        smallest = self._window.minimumSize().expandedTo(self._window.minimumSizeHint())
        rect = QRect(original)
        if edges & Qt.Edge.LeftEdge:
            rect.setLeft(min(original.left() + moved.x(), original.right() + 1 - smallest.width()))
        elif edges & Qt.Edge.RightEdge:
            rect.setWidth(max(original.width() + moved.x(), smallest.width()))
        if edges & Qt.Edge.TopEdge:
            rect.setTop(min(original.top() + moved.y(), original.bottom() + 1 - smallest.height()))
        elif edges & Qt.Edge.BottomEdge:
            rect.setHeight(max(original.height() + moved.y(), smallest.height()))
        self._window.setGeometry(rect)

    def _show_cursor(self, edges):
        horizontal = bool(edges & (Qt.Edge.LeftEdge | Qt.Edge.RightEdge))
        vertical = bool(edges & (Qt.Edge.TopEdge | Qt.Edge.BottomEdge))
        if horizontal and vertical:
            falling = bool(edges & Qt.Edge.LeftEdge) == bool(edges & Qt.Edge.TopEdge)
            shape = Qt.CursorShape.SizeFDiagCursor if falling else Qt.CursorShape.SizeBDiagCursor
        elif horizontal:
            shape = Qt.CursorShape.SizeHorCursor
        elif vertical:
            shape = Qt.CursorShape.SizeVerCursor
        else:
            shape = Qt.CursorShape.ArrowCursor
        self._body.setCursor(shape)

    def _place_grip(self):
        self.grip.move(self._body.width() - self.grip.width() - 1, self._body.height() - self.grip.height() - 1)
        self.grip.raise_()


def reachable_geometry(rect, screens=None):
    """Return ``rect``, moved onto the main screen if its title strip is no longer on any screen."""
    if screens is None:
        primary = QGuiApplication.primaryScreen()
        others = [screen for screen in QGuiApplication.screens() if screen is not primary]
        screens = [screen.availableGeometry() for screen in ([primary] if primary else []) + others]
    if not screens:
        return QRect(rect)
    strip = QRect(rect.x(), rect.y(), rect.width(), 40)
    for screen in screens:
        seen = strip.intersected(screen)
        if seen.width() >= min(100, rect.width()) and seen.height() >= 20:
            return QRect(rect)
    home = screens[0]
    size = rect.size().boundedTo(home.size())
    moved = QRect(home.topLeft(), size)
    moved.moveCenter(home.center())
    return moved
