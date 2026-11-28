"""The Box Cover (project) and Pack Cover (encounter set) tabs: a live
preview of the Tabletop Simulator box texture beside its fields. See
shoggoth.tts_covers for what is stored and what is inherited."""
import threading
from io import BytesIO

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout, QLabel,
    QPushButton, QScrollArea, QSizePolicy, QSlider, QVBoxLayout, QWidget,
)

import shoggoth
from shoggoth import tts_covers, url_images
from shoggoth.i18n import tr
from shoggoth.ui.card_widgets import IllustrationPositionView
from shoggoth.ui.field_widgets import LabeledLineEdit

PREVIEW_WIDTH = 900


class _CoverIllustration(QGroupBox):
    """One cover illustration, laid out like a card's illustration widget:
    the drag/zoom placement view on the left, path, pan and scale on the
    right. Pan is absolute texture px like a card's; unset pan and scale
    centre and fill the area, as the cover renderer does."""

    changed = Signal()

    def __init__(self, title, key, kind, project, inherited=None):
        super().__init__(title)
        self.key = key
        self.project = project
        self.area = tts_covers.LAYOUTS[kind].areas[key]
        self.canvas = (0, 0, *tts_covers.LAYOUTS[kind].size)
        # () -> the path or URL shown when the field is empty
        self.inherited = inherited or (lambda: None)
        self._committing = False

        root = QHBoxLayout(self)
        root.setSpacing(14)

        self.position_view = IllustrationPositionView()
        self.position_view.pan_committed.connect(self._on_view_pan)
        self.position_view.scale_committed.connect(self._on_view_scale)
        self.position_view.reset_requested.connect(self._on_view_reset)
        root.addWidget(self.position_view, 3)

        right = QVBoxLayout()
        right.setSpacing(8)
        path_row = QHBoxLayout()
        self.path = LabeledLineEdit(tr("FIELD_IMAGE_PATH"), upper=False)
        path_row.addWidget(self.path)
        browse = QPushButton(tr("BTN_BROWSE"))
        browse.clicked.connect(self._browse)
        path_row.addWidget(browse, 0, Qt.AlignBottom)
        right.addLayout(path_row)

        row = QHBoxLayout()
        self.pan_x = LabeledLineEdit(tr("FIELD_PAN_X"), step=1, upper=False)
        self.pan_y = LabeledLineEdit(tr("FIELD_PAN_Y"), step=1, upper=False)
        self.scale = LabeledLineEdit(tr("FIELD_SCALE"), step=0.01, upper=False)
        for widget in (self.pan_x, self.pan_y, self.scale):
            row.addWidget(widget)
        row.addStretch(1)
        right.addLayout(row)
        right.addStretch(1)
        root.addLayout(right, 7)

        for widget in (self.path, self.pan_x, self.pan_y, self.scale):
            widget.input.textChanged.connect(self.changed)
            widget.input.textChanged.connect(self.sync_viewport)

    def _browse(self):
        current = self.path.text().strip()
        start = str(self.project.folder)
        if current and not url_images.is_url(current):
            folder = (self.project.folder / current).parent
            if folder.is_dir():
                start = str(folder)
        file_path, _ = QFileDialog.getOpenFileName(
            self, tr("DLG_SELECT_IMAGE"), start, tr("FILTER_IMAGES")
        )
        if file_path:
            self.path.setText(file_path)

    def fields(self):
        return {
            self.key: self.path,
            f'{self.key}_pan_x': self.pan_x,
            f'{self.key}_pan_y': self.pan_y,
            f'{self.key}_scale': self.scale,
        }

    @staticmethod
    def _float(field):
        try:
            return float(field.text().strip())
        except ValueError:
            return None

    def sync_viewport(self):
        if self._committing:
            return
        raw = self.path.text().strip() or self.inherited()
        path = self.project.find_file(raw) if raw else None
        x, y, width, height = self.area
        self.position_view.set_state(
            path=path,
            region={'x': x, 'y': y, 'width': width, 'height': height},
            pan_x=self._float(self.pan_x),
            pan_y=self._float(self.pan_y),
            scale=self._float(self.scale) or None,
            mirror=False, rotation=0,
            canvas=self.canvas, centre_unset=True,
        )
        self.position_view.setVisible(self.position_view.has_image())

    def _on_view_pan(self, pan_x, pan_y):
        self._committing = True
        try:
            self.pan_x.setText(str(int(round(pan_x))))
            self.pan_y.setText(str(int(round(pan_y))))
        finally:
            self._committing = False

    def _on_view_scale(self, scale):
        self._committing = True
        try:
            self.scale.setText(f"{scale:.3f}")
        finally:
            self._committing = False

    def _on_view_reset(self):
        self._committing = True
        try:
            for widget in (self.pan_x, self.pan_y, self.scale):
                widget.setText('')
        finally:
            self._committing = False
        self.sync_viewport()


class _TintFields(QGroupBox):
    """Hue / saturation / brightness, as Strange Eons' tint panel."""

    changed = Signal()

    def __init__(self, inherit_label=None):
        super().__init__(tr("GROUP_COVER_TINT"))
        layout = QVBoxLayout(self)

        self.inherit = None
        if inherit_label:
            self.inherit = QCheckBox(inherit_label)
            self.inherit.toggled.connect(self._on_inherit)
            layout.addWidget(self.inherit)

        form = QFormLayout()
        self.hue = self._slider(-180, 180)
        self.saturation = self._slider(0, 200)
        self.brightness = self._slider(0, 200)
        self._values = {}
        for label, slider, suffix in (
            (tr("FIELD_HUE"), self.hue, '°'),
            (tr("FIELD_SATURATION"), self.saturation, '%'),
            (tr("FIELD_BRIGHTNESS"), self.brightness, '%'),
        ):
            row = QHBoxLayout()
            row.addWidget(slider, 1)
            value = QLabel()
            value.setMinimumWidth(48)
            row.addWidget(value)
            self._values[slider] = (value, suffix)
            slider.valueChanged.connect(lambda v, s=slider: self._show_value(s))
            form.addRow(label, row)
        self.swatch = QLabel()
        self.swatch.setFixedHeight(16)
        form.addRow("", self.swatch)
        layout.addLayout(form)

        reset = QPushButton(tr("BTN_RESET_TINT"))
        reset.clicked.connect(lambda: self.set_tint(tts_covers.NO_TINT))
        layout.addWidget(reset, 0, Qt.AlignLeft)
        self._reset = reset

    def _slider(self, low, high):
        slider = QSlider(Qt.Horizontal)
        slider.setRange(low, high)
        slider.valueChanged.connect(self.changed)
        return slider

    def _show_value(self, slider):
        label, suffix = self._values[slider]
        label.setText(f'{slider.value()}{suffix}')
        self.swatch.setStyleSheet(
            f'background: {tts_covers.tint_color(self.tint())}; border-radius: 3px;'
        )

    def _on_inherit(self, checked):
        for widget in (self.hue, self.saturation, self.brightness, self._reset):
            widget.setEnabled(not checked)
        self.changed.emit()

    def tint(self):
        return [
            float(self.hue.value()),
            self.saturation.value() / 100,
            self.brightness.value() / 100,
        ]

    def set_tint(self, tint):
        hue, saturation, brightness = tts_covers.parse_tint(tint)
        self.hue.setValue(round(hue))
        self.saturation.setValue(round(saturation * 100))
        self.brightness.setValue(round(brightness * 100))
        for slider in self._values:
            self._show_value(slider)


class CoverEditor(QWidget):
    """Editor for `project.data['box_cover']` (kind 'box') or
    `encounter_set.data['pack_cover']` (kind 'pack')."""

    preview_ready = Signal(int, bytes)

    def __init__(self, kind, element, renderer=None):
        super().__init__()
        self.kind = kind
        self.element = element
        self.project = element if kind == 'box' else element.project
        self.key = 'box_cover' if kind == 'box' else 'pack_cover'
        self._renderer = renderer
        self._loading = False
        self._render_version = 0

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        outer.addWidget(scroll)
        content = QWidget()
        scroll.setWidget(content)
        root = QVBoxLayout(content)

        # Top: the preview
        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.preview.setMinimumHeight(160)
        root.addWidget(self.preview)
        hint = QLabel(tr("HELP_BOX_COVER" if kind == 'box' else "HELP_PACK_COVER"))
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #888; font-style: italic;")
        root.addWidget(hint)

        # Below: the fields
        self.title = LabeledLineEdit(tr("FIELD_COVER_TITLE"), upper=False)
        root.addWidget(self.title)

        self._fields = {'title': self.title}
        if kind == 'box':
            groups = [
                (tr("GROUP_COVER_ILLUSTRATION"), 'illustration',
                 lambda: self.project.get_meta('banner_url')),
                (tr("GROUP_COVER_BOTTOM"), 'illustration_bottom',
                 lambda: self._fields['illustration'].text().strip()
                 or self.project.get_meta('banner_url')),
            ]
        else:
            groups = [(tr("GROUP_COVER_ILLUSTRATION"), 'illustration', None)]
        self.illustrations = []
        for title, key, inherited in groups:
            group = _CoverIllustration(title, key, kind, self.project, inherited)
            self.illustrations.append(group)
            root.addWidget(group)
            self._fields.update(group.fields())
            group.changed.connect(self._on_changed)
        self.title.input.textChanged.connect(self._on_changed)
        if kind == 'box':
            # the bottom shows the top's image while it has none of its own
            self._fields['illustration'].input.textChanged.connect(
                self.illustrations[1].sync_viewport)

        self.tint = _TintFields(tr("CHECK_USE_BOX_TINT") if kind == 'pack' else None)
        self.tint.changed.connect(self._on_changed)
        root.addWidget(self.tint)
        root.addStretch(1)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(150)
        self._timer.timeout.connect(self._start_render)
        self.preview_ready.connect(self._show_preview)

        self.load_data()

    @property
    def renderer(self):
        # the window replaces its renderer on language changes: read it each time
        app = getattr(shoggoth, 'app', None)
        return getattr(app, 'card_renderer', None) or self._renderer

    # ------------------------------------------------------------------

    def _stored(self):
        return self.element.data.get(self.key) or {}

    def load_data(self):
        self._loading = True
        stored = self._stored()
        resolved = (
            tts_covers.box_cover(self.project) if self.kind == 'box'
            else tts_covers.pack_cover(self.element)
        )
        for key, widget in self._fields.items():
            value = stored.get(key)
            widget.setText('' if value is None else str(value))
        self.title.input.setPlaceholderText(self.element.name)
        if self.kind == 'box':
            banner = self.project.get_meta('banner_url') or ''
            self._fields['illustration'].input.setPlaceholderText(banner)
            self._fields['illustration_bottom'].input.setPlaceholderText(tr("PLACEHOLDER_SAME_AS_COVER"))
        if self.tint.inherit is not None:
            self.tint.inherit.setChecked(not stored.get('tint'))
        self.tint.set_tint(resolved['tint'])
        self.tint._on_inherit(bool(self.tint.inherit and self.tint.inherit.isChecked()))
        self._loading = False
        for group in self.illustrations:
            group.sync_viewport()

    def showEvent(self, event):
        super().showEvent(event)
        # the project's name, cover art or box tint may have changed elsewhere
        self.load_data()
        self._start_render()

    def _on_changed(self):
        if self._loading:
            return
        cover = {}
        for key, widget in self._fields.items():
            text = widget.text().strip()
            if not text:
                continue
            if key.endswith(('_pan_x', '_pan_y', '_scale')):
                try:
                    cover[key] = float(text)
                except ValueError:
                    continue
            else:
                cover[key] = text
        if not (self.tint.inherit and self.tint.inherit.isChecked()):
            tint = self.tint.tint()
            if self.kind == 'pack' or tint != tts_covers.NO_TINT:
                cover['tint'] = tint
        elif self.tint.inherit is not None:
            # show what is inherited
            self.tint.blockSignals(True)
            self.tint.set_tint(tts_covers.box_cover(self.project)['tint'])
            self.tint.blockSignals(False)

        old = self._stored()
        for key in ('illustration', 'illustration_bottom'):
            value = cover.get(key)
            if value and value != old.get(key) and url_images.is_url(value):
                app = getattr(shoggoth, 'app', None)
                if app is not None and hasattr(app, 'refresh_url_image'):
                    app.refresh_url_image(value)
                else:
                    url_images.refresh(value)

        if cover == old:
            return
        if cover:
            self.element.data[self.key] = cover
        else:
            self.element.data.pop(self.key, None)
        self.element.dirty = True
        self._timer.start()

    def _start_render(self):
        renderer = self.renderer
        if renderer is None:
            return
        if not tts_covers.available():
            self._pixmap = None
            self.preview.setText(tr("MSG_COVERS_NEED_ASSETS"))
            return
        self._render_version += 1
        version = self._render_version
        element, kind = self.element, self.kind

        def run():
            try:
                if kind == 'box':
                    image = tts_covers.render_box_cover(element, renderer)
                else:
                    image = tts_covers.render_pack_cover(element, renderer)
                height = round(image.height * PREVIEW_WIDTH / image.width)
                image = image.resize((PREVIEW_WIDTH, height))
                buffer = BytesIO()
                image.save(buffer, format='jpeg', quality=85)
            except Exception:
                import logging
                logging.getLogger('shoggoth').exception('Failed to render %s cover', kind)
                return
            try:
                self.preview_ready.emit(version, buffer.getvalue())
            except RuntimeError:
                pass  # the editor was closed meanwhile

        threading.Thread(target=run, daemon=True).start()

    def _show_preview(self, version, data):
        if version != self._render_version:
            return
        pixmap = QPixmap()
        pixmap.loadFromData(data)
        self._pixmap = pixmap
        self._fit_preview()

    def _fit_preview(self):
        pixmap = getattr(self, '_pixmap', None)
        if pixmap is None or pixmap.isNull():
            return
        width = max(200, min(PREVIEW_WIDTH, self.preview.width()))
        self.preview.setPixmap(pixmap.scaledToWidth(width, Qt.SmoothTransformation))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_preview()
