"""
ImageSizeSelector: where the user picks an image size -- a preset for a
common use (which fills in everything), or a custom width and cut. Shared by
the export settings, the preview resolution and export setups. The sizes and
presets themselves are in shoggoth/image_sizes.py.
"""
from PySide6.QtCore import Signal
from PySide6.QtWidgets import QComboBox, QFormLayout, QHBoxLayout, QLabel, QSpinBox, QWidget

from shoggoth import image_sizes
from shoggoth.i18n import tr

_TRIM_LABELS = {
    'ffg': 'FFG cut (61.5 × 88 mm)',
    'mtg': 'MTG / print shop cut (63.5 × 88 mm)',
    'full': 'Full template canvas',
}


class ImageSizeSelector(QWidget):
    """ Preset + width + cut (+ format + quality when `with_format`).

        `changed` fires on any edit; `preset_chosen(key)` when the user picks
        a preset, so the owner can apply what else it implies (bleed). """
    changed = Signal()
    preset_chosen = Signal(str)

    def __init__(self, with_format=True, with_trim=True, presets=None, parent=None):
        super().__init__(parent)
        self.with_format = with_format
        self.with_trim = with_trim
        self._presets = list(presets or image_sizes.PRESETS)
        self._bleed = True
        self._loading = False

        form = QFormLayout(self)
        form.setContentsMargins(0, 0, 0, 0)

        self.preset_combo = QComboBox()
        for key in self._presets:
            self.preset_combo.addItem(image_sizes.preset_label(key), key)
            self.preset_combo.setItemData(self.preset_combo.count() - 1,
                                          tr(image_sizes.PRESETS[key]['use']), 3)  # Qt.ToolTipRole
        self.preset_combo.addItem(tr("Custom"), image_sizes.CUSTOM)
        self.preset_combo.currentIndexChanged.connect(self._on_preset)
        form.addRow(tr("Use:"), self.preset_combo)

        size_row = QHBoxLayout()
        self.width_spin = QSpinBox()
        self.width_spin.setRange(image_sizes.MIN_WIDTH, image_sizes.MAX_WIDTH)
        self.width_spin.setSuffix(" px")
        self.width_spin.setToolTip(tr("Width of the cut card, without bleed. The height follows from the cut."))
        self.width_spin.valueChanged.connect(self._on_edit)
        size_row.addWidget(self.width_spin)
        self.trim_combo = QComboBox()
        for key in image_sizes.TRIMS:
            self.trim_combo.addItem(tr(_TRIM_LABELS[key]), key)
        self.trim_combo.currentIndexChanged.connect(self._on_edit)
        size_row.addWidget(self.trim_combo, 1)
        self.trim_combo.setVisible(with_trim)
        if not with_trim:
            size_row.addStretch(1)
        form.addRow(tr("Width:"), size_row)

        self.format_combo = QComboBox()
        self.format_combo.addItems(list(image_sizes.FORMATS))
        self.format_combo.currentTextChanged.connect(self._on_edit)
        self.quality_spin = QSpinBox()
        self.quality_spin.setRange(1, 100)
        self.quality_spin.setSuffix("%")
        self.quality_spin.valueChanged.connect(self._on_edit)
        if with_format:
            form.addRow(tr("LABEL_FORMAT"), self.format_combo)
            form.addRow(tr("LABEL_QUALITY"), self.quality_spin)
        else:
            self.format_combo.hide()
            self.quality_spin.hide()

        self.info_label = QLabel()
        self.info_label.setWordWrap(True)
        self.info_label.setStyleSheet("color: #888; font-style: italic;")
        form.addRow(self.info_label)

        self.set_spec(image_sizes.preset_spec(self._presets[0]))

    # ── values ────────────────────────────────────────────────────────

    def set_spec(self, spec):
        spec = image_sizes.normalize(spec, self._presets[0])
        self._loading = True
        try:
            self.width_spin.setValue(spec['width_px'])
            self.trim_combo.setCurrentIndex(max(0, self.trim_combo.findData(spec['trim'])))
            self.format_combo.setCurrentText(spec['format'])
            self.quality_spin.setValue(spec['quality'])
            self._select_preset(self._match())
        finally:
            self._loading = False
        self._update()

    def spec(self):
        spec = {'width_px': self.width_spin.value(), 'trim': self.trim_combo.currentData(),
                'format': self.format_combo.currentText(), 'quality': self.quality_spin.value()}
        spec['preset'] = self.preset_combo.currentData()
        return spec

    def set_bleed(self, bleed):
        """ Whether the export includes bleed (shown in the pixel size). """
        self._bleed = bool(bleed)
        self._update()

    # ── behaviour ─────────────────────────────────────────────────────

    def _match(self):
        """ The preset the fields currently equal (format and quality only
            count when they are shown), or CUSTOM. """
        keys = ('width_px', 'trim', 'format', 'quality') if self.with_format else ('width_px', 'trim')
        current = self.spec()
        for key in self._presets:
            expected = image_sizes.preset_spec(key)
            if all(current[k] == expected[k] for k in keys):
                return key
        return image_sizes.CUSTOM

    def _select_preset(self, key):
        self.preset_combo.blockSignals(True)
        self.preset_combo.setCurrentIndex(max(0, self.preset_combo.findData(key)))
        self.preset_combo.blockSignals(False)

    def _on_preset(self):
        key = self.preset_combo.currentData()
        if self._loading or key == image_sizes.CUSTOM:
            self._update()
            return
        spec = image_sizes.preset_spec(key)
        self._loading = True
        try:
            self.width_spin.setValue(spec['width_px'])
            self.trim_combo.setCurrentIndex(self.trim_combo.findData(spec['trim']))
            if self.with_format:
                self.format_combo.setCurrentText(spec['format'])
                self.quality_spin.setValue(spec['quality'])
        finally:
            self._loading = False
        self.preset_chosen.emit(key)
        self._update()
        self.changed.emit()

    def _on_edit(self, *_):
        if self._loading:
            return
        self._select_preset(self._match())
        self._update()
        self.changed.emit()

    def _update(self):
        self.quality_spin.setEnabled(self.format_combo.currentText() in ('jpeg', 'webp'))
        key = self.preset_combo.currentData()
        size = image_sizes.describe(self.spec(), self._bleed)
        use = tr(image_sizes.PRESETS[key]['use']) if key in image_sizes.PRESETS else ''
        bleed = tr(" with bleed") if self._bleed else ''
        self.info_label.setText(f"{size}{bleed}. {use}".strip())
