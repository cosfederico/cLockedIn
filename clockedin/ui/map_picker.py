"""Pick a position on an OpenStreetMap map, or find it by address (OpenStreetMap Nominatim).

Map tiles and address searches come from openstreetmap.org, only while this window is open. Nothing about the user is
sent: the app name and version as User-Agent (their usage policy asks for it), the address typed, the map area shown.
"""
import json
import math

from PySide6.QtCore import QPointF, QRectF, Qt, QUrl, QUrlQuery, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QPushButton, QVBoxLayout, QWidget)

from clockedin import __version__

TILE = 256
TILES = 'https://tile.openstreetmap.org/{z}/{x}/{y}.png'
SEARCH = 'https://nominatim.openstreetmap.org/search'


def to_world(lat: float, lon: float, zoom: int) -> tuple[float, float]:
    """Web Mercator pixel coordinates of a position at a zoom level (the whole world is 256·2^zoom pixels wide)."""
    n = TILE * 2 ** zoom
    lat = max(-85.0511, min(85.0511, lat))
    return (lon + 180) / 360 * n, (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n


def to_latlon(x: float, y: float, zoom: int) -> tuple[float, float]:
    n = TILE * 2 ** zoom
    return math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * y / n)))), x / n * 360 - 180


def parse_results(data: bytes) -> list[tuple[str, float, float]]:
    """Nominatim's JSON answer -> (address, lat, lon)."""
    return [(r['display_name'], float(r['lat']), float(r['lon'])) for r in json.loads(data or b'[]')]


def _request(url: QUrl) -> QNetworkRequest:
    r = QNetworkRequest(url)
    r.setHeader(QNetworkRequest.UserAgentHeader, f'cLockedIn/{__version__}')
    return r


class TileMap(QWidget):
    """The map: drag to move, wheel to zoom, click to place the pin."""
    picked = Signal(float, float)

    def __init__(self, net: QNetworkAccessManager, lat: float | None = None, lon: float | None = None, parent=None):
        super().__init__(parent)
        self.net = net
        self.tiles: dict[tuple[int, int, int], QPixmap | None] = {}  # None: loading or failed
        self.pin = (lat, lon) if lat is not None and lon is not None else None
        self.zoom, self.center = 2, to_world(20, 0, 2)
        if self.pin:
            self.center_on(*self.pin, 16)
        self.press: QPointF | None = None
        self.moved = False
        self.setMinimumSize(560, 380)
        self.setCursor(Qt.OpenHandCursor)

    def center_on(self, lat: float, lon: float, zoom: int | None = None) -> None:
        self.zoom = zoom if zoom is not None else self.zoom
        self.center = to_world(lat, lon, self.zoom)
        self.update()

    def _origin(self) -> tuple[float, float]:
        """World pixel at the widget's top-left corner."""
        return self.center[0] - self.width() / 2, self.center[1] - self.height() / 2

    def at(self, pos: QPointF) -> tuple[float, float]:
        ox, oy = self._origin()
        return to_latlon(ox + pos.x(), oy + pos.y(), self.zoom)

    def paintEvent(self, _):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor('#E8E4DC'))
        ox, oy = self._origin()
        n = 2 ** self.zoom
        for ty in range(max(0, int(oy // TILE)), min(n, int((oy + self.height()) // TILE) + 1)):
            for tx in range(int(ox // TILE), int((ox + self.width()) // TILE) + 1):
                key = (self.zoom, tx % n, ty)
                if key not in self.tiles:
                    self._fetch(key)
                if pm := self.tiles.get(key):
                    p.drawPixmap(QPointF(tx * TILE - ox, ty * TILE - oy), pm)
        if self.pin:
            x, y = to_world(*self.pin, self.zoom)
            x, y = x - ox, y - oy
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(QPen(QColor('#FFFFFF'), 2))
            p.setBrush(QColor('#D83B01'))
            p.drawEllipse(QPointF(x, y), 7, 7)
        p.setPen(QColor('#333333'))  # attribution, as the tile usage policy requires
        p.fillRect(QRectF(self.width() - 190, self.height() - 18, 190, 18), QColor(255, 255, 255, 200))
        p.drawText(QRectF(self.width() - 186, self.height() - 18, 184, 18), Qt.AlignRight | Qt.AlignVCenter,
                   '© OpenStreetMap contributors')

    def _fetch(self, key):
        self.tiles[key] = None
        z, x, y = key
        reply = self.net.get(_request(QUrl(TILES.format(z=z, x=x, y=y))))
        reply.finished.connect(lambda: self._loaded(key, reply))

    def _loaded(self, key, reply: QNetworkReply):
        pm = QPixmap()
        if reply.error() == QNetworkReply.NoError and pm.loadFromData(reply.readAll()):
            self.tiles[key] = pm
            self.update()
        reply.deleteLater()  # a failed tile stays empty: no retry storm while painting

    def mousePressEvent(self, event):
        self.press, self.moved = event.position(), False
        self.setCursor(Qt.ClosedHandCursor)

    def mouseMoveEvent(self, event):
        if self.press is None:
            return
        d = event.position() - self.press
        if self.moved or abs(d.x()) + abs(d.y()) > 4:
            self.moved = True
            self.center = (self.center[0] - d.x(), self.center[1] - d.y())
            self.press = event.position()
            self.update()

    def mouseReleaseEvent(self, event):
        if self.press is not None and not self.moved:
            self.pin = self.at(event.position())
            self.picked.emit(*self.pin)
            self.update()
        self.press = None
        self.setCursor(Qt.OpenHandCursor)

    def wheelEvent(self, event):
        zoom = max(2, min(19, self.zoom + (1 if event.angleDelta().y() > 0 else -1)))
        if zoom != self.zoom:  # zoom around the point under the cursor
            lat, lon = self.at(event.position())
            self.zoom = zoom
            x, y = to_world(lat, lon, zoom)
            self.center = (x - event.position().x() + self.width() / 2, y - event.position().y() + self.height() / 2)
            self.update()


class MapPicker(QDialog):
    """Find an address or click the map; value() is the chosen (lat, lon)."""

    def __init__(self, lat: float | None = None, lon: float | None = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle(self.tr('Choose on the map'))
        self.net = QNetworkAccessManager(self)
        self.query = QLineEdit()
        self.query.setPlaceholderText(self.tr('Address or place, e.g. Via Roma 1, Milano'))
        self.query.returnPressed.connect(self.search)
        find = QPushButton(self.tr('Search'))
        find.clicked.connect(self.search)
        self.results = QListWidget()
        self.results.setMaximumHeight(110)
        self.results.hide()
        self.results.itemClicked.connect(self._chosen)
        self.status = QLabel(self.tr('Search an address, or click the map where your office is. Drag to move, '
                                     'scroll to zoom.'))
        self.status.setWordWrap(True)
        self.map = TileMap(self.net, lat, lon)
        self.map.picked.connect(lambda *_: self.ok.setEnabled(True))
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.ok = buttons.button(QDialogButtonBox.Ok)
        self.ok.setEnabled(self.map.pin is not None)
        top = QHBoxLayout()
        top.addWidget(self.query, 1)
        top.addWidget(find)
        lay = QVBoxLayout(self)
        lay.addLayout(top)
        lay.addWidget(self.results)
        lay.addWidget(self.status)
        lay.addWidget(self.map, 1)
        lay.addWidget(buttons)
        self.resize(760, 620)

    def search(self):
        text = self.query.text().strip()
        if not text:
            return
        url = QUrl(SEARCH)
        q = QUrlQuery()
        for k, v in (('q', text), ('format', 'jsonv2'), ('limit', '5')):
            q.addQueryItem(k, v)
        url.setQuery(q)
        self.status.setText(self.tr('Searching…'))
        reply = self.net.get(_request(url))
        reply.finished.connect(lambda: self._found(reply))

    def _found(self, reply: QNetworkReply):
        reply.deleteLater()
        try:
            if reply.error() != QNetworkReply.NoError:
                raise ValueError(reply.errorString())
            found = parse_results(bytes(reply.readAll()))
        except (ValueError, KeyError) as e:
            return self.status.setText(self.tr('Search failed: ') + str(e))
        self.show_results(found)

    def show_results(self, found: list[tuple[str, float, float]]):
        self.results.clear()
        for name, lat, lon in found:
            item = QListWidgetItem(name)
            item.setData(Qt.UserRole, (lat, lon))
            self.results.addItem(item)
        self.results.setVisible(bool(found))
        self.status.setText(self.tr('Choose the right address, then click the map to adjust.') if found else
                            self.tr('Nothing found: try with the city, or click the map.'))
        if len(found) == 1:
            self._chosen(self.results.item(0))

    def _chosen(self, item):
        lat, lon = item.data(Qt.UserRole)
        self.map.pin = (lat, lon)
        self.map.center_on(lat, lon, 17)
        self.ok.setEnabled(True)

    def value(self) -> tuple[float, float] | None:
        return self.map.pin
