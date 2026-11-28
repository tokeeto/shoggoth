"""The Box Cover (project) and Pack Cover (encounter set) tabs: a live
preview of the Tabletop Simulator box texture beside its fields. See
shoggoth.tts_covers for what is stored and what is inherited."""
import threading
from io import BytesIO

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout, QLabel,
    QPushButton, QSizePolicy, QSlider, QVBoxLayout, QWidget,
)

import shoggoth
from shoggoth import tts_covers, url_images
from shoggoth.i18n import tr
from shoggoth.ui.field_widgets import LabeledLineEdit

PREVIEW_WIDTH = 900


class _IllustrationFields(QGroupBox):
    """Path + browse, offset x/y and scale of one cover illustration."""

    changed = Signal()

    def __init__(self, title, key, project):
        super().__init__(title)
        self.key = key
        self.project = project
        layout = QVBoxLayout(self)

        path_row = QHBoxLayout()
        self.path = LabeledLineEdit(tr("FIELD_IMAGE_PATH"))
        path_row.addWidget(self.path)
        browse = QPushButton(tr("BTN_BROWSE"))
        browse.clicked.connect(self._browse)
        path_row.addWidget(browse)
        layout.addLayout(path_row)

        row = QHBoxLayout()
        self.pan_x = LabeledLineEdit(tr("FIELD_COVER_OFFSET_X"), step=1)
        self.pan_y = LabeledLineEdit(tr("FIELD_COVER_OFFSET_Y"), step=1)
        self.scale = LabeledLineEdit(tr("FIELD_SCALE"), step=0.01)
        for widget in (self.pan_x, self.pan_y, self.scale):
            row.addWidget(widget)
        layout.addLayout(row)

        for widget in (self.path, self.pan_x, self.pan_y, self.scale):
            widget.input.textChanged.connect(self.changed)

    def _browse(self):
        start = str(self.project.folder)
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

        root = QHBoxLayout(self)

        # Left: the preview
        left = QVBoxLayout()
        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.preview.setMinimumWidth(320)
        left.addWidget(self.preview)
        hint = QLabel(tr("HELP_BOX_COVER" if kind == 'box' else "HELP_PACK_COVER"))
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #888; font-style: italic;")
        left.addWidget(hint)
        left.addStretch(1)
        root.addLayout(left, 3)

        # Right: the fields
        right = QVBoxLayout()
        self.title = LabeledLineEdit(tr("FIELD_COVER_TITLE"))
        right.addWidget(self.title)

        self._fields = {'title': self.title}
        self.illustrations = [
            _IllustrationFields(tr("GROUP_COVER_ILLUSTRATION"), 'illustration', self.project)
        ]
        if kind == 'box':
            self.illustrations.append(
                _IllustrationFields(tr("GROUP_COVER_BOTTOM"), 'illustration_bottom', self.project)
            )
        for group in self.illustrations:
            right.addWidget(group)
            self._fields.update(group.fields())
            group.changed.connect(self._on_changed)
        self.title.input.textChanged.connect(self._on_changed)

        self.tint = _TintFields(tr("CHECK_USE_BOX_TINT") if kind == 'pack' else None)
        self.tint.changed.connect(self._on_changed)
        right.addWidget(self.tint)
        right.addStretch(1)
        root.addLayout(right, 2)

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
        width = max(200, self.preview.width())
        self.preview.setPixmap(pixmap.scaledToWidth(width, Qt.SmoothTransformation))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_preview()
