"""Fit a one-hop graph to the panel, with a column for each direction."""

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QColor
from pyrolyze_graph.mount import Mount
from pyrolyze_graph.qt6 import Canvas, attach
from pyrolyze_graph.scene import Scene, levels


def badge(count, palette):
    dark = QColor(palette.background).lightnessF() < .5
    if count is None:
        return "…", "#483b20" if dark else "#fff1c5", palette.text
    if isinstance(count, str):
        return "!", "#662e38" if dark else "#ffd9de", palette.text
    if count == 0:
        return "0", "#151b24" if dark else "#384555", "#d2dce7"
    return f"{count:,}", "#164538" if dark else "#d2f3df", "#d3ffea" if dark else "#104b32"


class CountPainter:
    """Decorate the graph's cards without changing layout, zoom or drag positions."""

    def __init__(self, painter, scene):
        self.line = painter.line
        self.painter = painter
        self.badges = {scene.screen(node.id): badge(scene.counts.get(node.id), scene.graph.palette)
                       for node in scene.graph.nodes}

    def card(self, center, width, height, fill, stroke, weight):
        self.painter.card(center, width, height, self.badges[center][1], stroke, weight)

    def text(self, center, label, color, size):
        count, _, ink = self.badges[center]
        self.painter.text(center, f"{label.rstrip()}  ·  {count}", ink, size)


class OntologyScene(Scene):
    orientation = "Left to right"

    def __init__(self):
        super().__init__()
        self.counts = {}
        self.names = {}
        self.watch = None

    def paint(self, painter):
        super().paint(CountPainter(painter, self))

    def fit(self):
        if self.orientation == "Top down" or not self.graph.nodes:
            super().fit()
            return
        self.zoom = 1.0
        self.press = None
        self.offset = (0.0, 0.0)
        size = self.graph.font_size
        self.width = max(96, max(len(n.label) for n in self.graph.nodes) * size * .64 + 22)
        self.height = max(34, size + 20)
        bands = levels(self.graph.nodes)
        w, h = self.size
        # Budget for vertical stacks, even in force mode. The stock row-based
        # fit makes a fan of eleven neighbours eleven cards wide before zoom.
        factor = max(1, (len(bands) * (self.width + 44)) / w,
                     max(map(len, bands)) * (self.height + 10) / h)
        self.world = w * factor, h * factor
        self.scale = 1 / factor
        width, height = self.world
        self.targets = {
            key: (width * (col + .5) / len(bands), height * (row + .5) / len(band))
            for col, band in enumerate(bands) for row, key in enumerate(band)
        }
        self.positions = dict(self.targets)
        self.velocity = dict.fromkeys(self.targets, (0.0, 0.0))
        self.wake()


class _WatchClick(QObject):
    """Keep the first hit because single-click navigation can move the graph."""

    def __init__(self, canvas):
        super().__init__(canvas)
        self.first = None
        canvas.installEventFilter(self)
        canvas.setToolTip("Click to explore · Double-click to watch · Drag to move · Scroll to zoom")

    def eventFilter(self, canvas, event):
        kind = event.type()
        if kind not in (QEvent.MouseButtonPress, QEvent.MouseButtonDblClick):
            return False
        if event.button() != Qt.LeftButton:
            return False
        scene = canvas.scene
        if kind == QEvent.MouseButtonPress:
            self.first = scene.names.get(scene.hit(*event.position().toTuple()))
            return False
        name = self.first or scene.names.get(scene.hit(*event.position().toTuple()))
        self.first = None
        if name and scene.watch:
            scene.watch(name)
            return True
        return False


class OntologyMount(Mount):
    def __init__(self):
        super().__init__(attach)
        self.scene = OntologyScene()

    def mount(self, parent):
        super().mount(parent)
        self.click = _WatchClick(parent.findChild(Canvas))

    def show(self, graph, select, orientation, counts, names, watch):
        self.scene.names = names
        self.scene.watch = watch
        self.scene.counts = counts
        self.scene.invalidate()
        changed = self.scene.orientation != orientation
        self.scene.orientation = orientation
        self.update(graph, select)
        if changed:
            self.scene.fit()
