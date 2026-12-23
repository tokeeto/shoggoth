"""
ImageSizeSelector: where the user picks an image size -- a preset for a
common use (which fills in everything), or a custom width, cut and bleed.
Shared by the export settings, the preview resolution and export setups. The
sizes and presets themselves are in shoggoth/image_sizes.py.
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
    """ Preset + width + cut (+ bleed when `with_bleed`, + format + quality
        when `with_format`).

        `changed` fires on any edit. `problem()` says why the current values
        can't be exported (too much bleed), or None; it is also shown in red
        under the fields. """
    changed = Signal()

    def __init__(self, with_format=True, with_trim=True, with_bleed=True, presets=None, parent=None):
        super().__init__(parent)
        self.with_format = with_format
        self.with_trim = with_trim
        self.with_bleed = with_bleed
        self._presets = list(presets or image_sizes.PRESETS)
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

        bleed_row = QHBoxLayout()
        self.bleed_x_spin = QSpinBox()
        self.bleed_y_spin = QSpinBox()
        for spin, tip in ((self.bleed_x_spin, tr("Bleed added left and right of the card.")),
                          (self.bleed_y_spin, tr("Bleed added above and below the card."))):
            spin.setRange(0, 9999)
            spin.setSuffix(" px")
            spin.setToolTip(tip)
            spin.valueChanged.connect(self._on_bleed_edit)
            bleed_row.addWidget(spin)
        bleed_row.addStretch(1)
        self.bleed_preset_combo = QComboBox()
        for key in image_sizes.BLEED_PRESETS:
            self.bleed_preset_combo.addItem(image_sizes.bleed_preset_label(key), key)
        self.bleed_preset_combo.addItem(tr("Custom"), image_sizes.CUSTOM)
        self.bleed_preset_combo.setToolTip(tr(
            "FFG: 3 mm, what Fantasy Flight's printer asks for. MPC: what MakePlayingCards and "
            "most print shops ask for. Shuffled Ink: 1/16 inch. Full: all the bleed the card template has. "
            "The pixels follow the width."))
        self.bleed_preset_combo.currentIndexChanged.connect(self._on_bleed_preset)
        if with_bleed:
            form.addRow(tr("Bleed:"), bleed_row)
            form.addRow(tr("Bleed preset:"), self.bleed_preset_combo)
        else:
            for widget in (self.bleed_x_spin, self.bleed_y_spin, self.bleed_preset_combo):
                widget.hide()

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

        self.error_label = QLabel()
        self.error_label.setWordWrap(True)
        self.error_label.setStyleSheet("color: #d33;")
        self.error_label.hide()
        form.addRow(self.error_label)

        self.set_spec(image_sizes.preset_spec(self._presets[0]))

    # ── values ────────────────────────────────────────────────────────

    def set_spec(self, spec):
        spec = image_sizes.normalize(spec, self._presets[0])
        self._loading = True
        try:
            self.width_spin.setValue(spec['width_px'])
            self.trim_combo.setCurrentIndex(max(0, self.trim_combo.findData(spec['trim'])))
            self._set_bleed(spec['bleed_preset'], spec['bleed'])
            self.format_combo.setCurrentText(spec['format'])
            self.quality_spin.setValue(spec['quality'])
            self._select(self.preset_combo, self._match())
        finally:
            self._loading = False
        self._update()

    def spec(self):
        spec = {'width_px': self.width_spin.value(), 'trim': self.trim_combo.currentData(),
                'bleed_preset': self.bleed_preset_combo.currentData(),
                'bleed': [self.bleed_x_spin.value(), self.bleed_y_spin.value()],
                'format': self.format_combo.currentText(), 'quality': self.quality_spin.value()}
        spec['preset'] = self.preset_combo.currentData()
        return spec

    def problem(self):
        """ Why the current values can't be exported, or None. """
        return image_sizes.problem(self.spec()) if self.with_bleed else None

    # ── behaviour ─────────────────────────────────────────────────────

    def _match(self):
        """ The preset the fields currently equal (bleed, format and quality
            only count when they are shown), or CUSTOM. """
        keys = ['width_px', 'trim']
        if self.with_bleed:
            keys.append('bleed_preset')
        if self.with_format:
            keys += ['format', 'quality']
        return image_sizes.matching_preset(self.spec(), keys)

    @staticmethod
    def _select(combo, key):
        combo.blockSignals(True)
        combo.setCurrentIndex(max(0, combo.findData(key)))
        combo.blockSignals(False)

    def _set_bleed(self, preset, bleed):
        """ Shows a bleed preset and its numbers, without reacting to it. """
        self._select(self.bleed_preset_combo, preset)
        for spin, value in ((self.bleed_x_spin, bleed[0]), (self.bleed_y_spin, bleed[1])):
            spin.blockSignals(True)
            spin.setValue(value)
            spin.blockSignals(False)

    def _refresh_bleed(self):
        """ A bleed preset's pixels follow the width and cut. """
        spec = self.spec()
        if spec['bleed_preset'] in image_sizes.BLEED_PRESETS:
            self._set_bleed(spec['bleed_preset'], image_sizes.bleed_px(spec))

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
            if self.with_bleed:
                self._set_bleed(spec['bleed_preset'], spec['bleed'])
            if self.with_format:
                self.format_combo.setCurrentText(spec['format'])
                self.quality_spin.setValue(spec['quality'])
        finally:
            self._loading = False
        self._update()
        self.changed.emit()

    def _on_bleed_preset(self):
        if self._loading:
            return
        self._refresh_bleed()
        self._on_edit()

    def _on_bleed_edit(self, *_):
        if self._loading:
            return
        # typed numbers: the preset that gives them, else custom
        self._select(self.bleed_preset_combo, image_sizes.matching_bleed_preset(self.spec()))
        self._on_edit()

    def _on_edit(self, *_):
        if self._loading:
            return
        self._refresh_bleed()
        self._select(self.preset_combo, self._match())
        self._update()
        self.changed.emit()

    def _update(self):
        self.quality_spin.setEnabled(self.format_combo.currentText() in ('jpeg', 'webp'))
        key = self.preset_combo.currentData()
        spec = self.spec()
        size = image_sizes.describe(spec, self.with_bleed)
        use = tr(image_sizes.PRESETS[key]['use']) if key in image_sizes.PRESETS else ''
        bleed = tr(" with bleed") if self.with_bleed and any(spec['bleed']) else ''
        self.info_label.setText(f"{size}{bleed}. {use}".strip())
        problem = self.problem()
        self.error_label.setText(problem or '')
        self.error_label.setVisible(bool(problem))
