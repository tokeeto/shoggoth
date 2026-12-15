"""
Editor widgets (comboboxes, slots) for Shoggoth face editors
"""
from PySide6.QtWidgets import (
    QWidget, QHBoxLayout, QVBoxLayout, QGridLayout, QComboBox, QPushButton,
    QLabel, QLineEdit
)
from PySide6.QtCore import Qt, Signal, QSize
from PySide6.QtGui import QIcon

from shoggoth.files import overlay_dir
from shoggoth.i18n import tr


# Card types offered by the type picker, by group. Any other type name (a
# project's own defaults file, say) can still be typed into the picker.
PLAYER_CARD_TYPES = [
    'asset', 'event', 'skill',
    'investigator', 'investigator_back',
    'mini_investigator', 'mini_investigator_back',
    'customizable', 'player',
]
ENCOUNTER_CARD_TYPES = [
    'enemy', 'treachery', 'enemy_location',
    'location', 'location_back',
    'act', 'act_back', 'agenda', 'agenda_back',
    'act_agenda_full', 'act_agenda_full_back',
    'scenario', 'chaos', 'story',
    'concealed', 'concealed_decoy', 'concealed_back',
    'ultimatum', 'ultimatum_back',
    'encounter', 'enemy_deck',
]
ALL_CARD_TYPES = PLAYER_CARD_TYPES + ENCOUNTER_CARD_TYPES
FULLART_CARD_TYPES = [
    'fullart_asset',
    'fullart_event',
    'fullart_skill',
    'fullart_investigator',
    'fullart_enemy',
    'fullart_treachery',
    'fullart_location',
    'fullart_location_back',
    'fullart_scanning',
    'fullart_scanning_back',
    'fullart_encounter_with_connections',
]
# Chapter 2 templates are still in development: they come last in the picker
# until they're all ready to become the default.
CHAPTER2_CARD_TYPES = [
    'chapter_2/asset',
    'chapter_2/event',
    'chapter_2/skill',
    'chapter_2/enemy',
]
# (group title, prefix dropped from the button labels, types)
CARD_TYPE_GROUPS = [
    ('Player', '', PLAYER_CARD_TYPES),
    ('Encounter', '', ENCOUNTER_CARD_TYPES),
    ('Full Art', 'fullart_', FULLART_CARD_TYPES),
    ('Chapter 2', 'chapter_2/', CHAPTER2_CARD_TYPES),
]


class NoScrollComboBox(QComboBox):
    """ComboBox that ignores wheel events when not focused."""

    def wheelEvent(self, event):
        event.ignore()


def _discover_slots():
    """Slot type names, derived from the "slot_<name>.png" overlay assets."""
    if not overlay_dir.exists():
        return []
    return [f.stem[5:] for f in sorted(overlay_dir.glob('slot_*.png'))]


def _slot_icon(name):
    path = overlay_dir / f"slot_{name}.png"
    return QIcon(str(path)) if path.exists() else QIcon()


class _SlotSuggestionPopup(QWidget):
    """Popup grid of slot-icon suggestions, opened by the "+ slot" ghost chip."""

    def __init__(self, field):
        super().__init__(field, Qt.Popup)
        self.field = field
        layout = QGridLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        for i, name in enumerate(field.slot_names):
            btn = QPushButton(name.replace('_', ' ').title())
            btn.setIcon(_slot_icon(name))
            btn.setIconSize(QSize(20, 20))
            btn.clicked.connect(lambda _, v=name: self._pick(v))
            layout.addWidget(btn, i // 3, i % 3)

    def _pick(self, value):
        self.field._add(value)
        self.close()


class SlotChipsField(QWidget):
    """Chip editor for an asset's slot(s): most cards use 0 or 1 slot and only rarely 2
    (the game's actual max), so this starts as a single "+ slot" ghost chip and only
    grows to a second chip when a second slot is actually added — instead of always
    reserving width for two side-by-side comboboxes regardless of how many are used.

    Stores/returns the raw ordered slot-name list the renderer expects directly (index 0
    -> slot_1_region, index 1 -> slot_2_region — see renderer/card_renderer.py:render_slots); chip order
    is simply pick order, no positional relabeling.
    """

    slotsChanged = Signal(object)  # Emits list or None

    SLOT_MAX = 2

    def __init__(self, parent=None):
        super().__init__(parent)
        self._values = []
        self.slot_names = _discover_slots()

        self.flow = QHBoxLayout(self)
        self.flow.setContentsMargins(6, 4, 6, 4)
        self.flow.setSpacing(5)
        self.flow.addStretch(1)

        self.add_btn = QPushButton(f"+ {tr('FIELD_SLOT').lower()}")
        self.add_btn.setProperty("chip", "tag-add")
        self.add_btn.clicked.connect(self._show_suggestions)
        self.flow.insertWidget(0, self.add_btn)

    def _show_suggestions(self):
        popup = _SlotSuggestionPopup(self)
        pos = self.add_btn.mapToGlobal(self.add_btn.rect().bottomLeft())
        popup.move(pos)
        popup.show()

    def _add(self, value):
        if value not in self._values and len(self._values) < self.SLOT_MAX:
            self._values.append(value)
            self._rebuild()
            self.slotsChanged.emit(self.get_slots())

    def _remove(self, value):
        if value in self._values:
            self._values.remove(value)
            self._rebuild()
            self.slotsChanged.emit(self.get_slots())

    def _rebuild(self):
        for i in reversed(range(self.flow.count())):
            widget = self.flow.itemAt(i).widget()
            if widget is not None and widget is not self.add_btn:
                widget.setParent(None)
        insert_at = self.flow.indexOf(self.add_btn)
        for value in self._values:
            chip = QPushButton(f"{value.replace('_', ' ').title()} ×")
            chip.setIcon(_slot_icon(value))
            chip.setIconSize(QSize(16, 16))
            chip.setProperty("chip", "tag")
            chip.clicked.connect(lambda _, v=value: self._remove(v))
            self.flow.insertWidget(insert_at, chip)
            insert_at += 1
        self.add_btn.setVisible(len(self._values) < self.SLOT_MAX)

    def get_slots(self):
        """Get slots as an ordered list, or None if empty."""
        return list(self._values) if self._values else None

    def set_slots(self, slots):
        """Set slots from an ordered list (or None)."""
        self._values = [str(s) for s in slots][:self.SLOT_MAX] if slots else []
        self._rebuild()


class IconComboBox(NoScrollComboBox):
    """ComboBox that displays icons for connection symbols"""

    CONNECTION_SYMBOLS = [
        'None',
        'circle', 'circle_alt',
        'clover', 'clover_alt',
        'cross', 'cross_alt',
        'diamond', 'diamond_alt',
        'double_slash', 'double_slash_alt',
        'heart', 'heart_alt',
        'hourglass', 'hourglass_alt',
        'crescent', 'crescent_alt',
        'moon',
        'quote', 'quote_alt',
        'slash', 'slash_alt',
        'spade',
        'square', 'square_alt',
        'star', 'star_alt',
        'sun',
        't', 't_alt',
        'triangle', 'triangle_alt',
        'ying',
    ]

    def __init__(self, parent=None):
        super().__init__(parent)

        # Flat, borderless chrome — same "role" as the other icon dropdowns
        # (compact_theme.EDITOR_QSS), so all of these read as one family of controls.
        self.setProperty("role", "flat-combo")

        # Set fixed narrow width
        self.setFixedWidth(55)
        self.setIconSize(QSize(28, 28))

        # Add all symbols with icons
        from PySide6.QtGui import QIcon

        for symbol in self.CONNECTION_SYMBOLS:
            if symbol == 'None':
                # Empty option - show dash
                self.addItem('-', userData=None)
            else:
                icon_path = overlay_dir / 'svg' / f"connection_{symbol}.svg"
                if icon_path.exists():
                    icon = QIcon(str(icon_path))
                    self.addItem(icon, '', userData=symbol)
                else:
                    # Fallback to text if icon missing
                    self.addItem(symbol[:1].upper(), userData=symbol)

    def setCurrentSymbol(self, symbol):
        """Set current selection by symbol name"""
        if not symbol or symbol == 'None':
            self.setCurrentIndex(0)
        else:
            for i in range(self.count()):
                if self.itemData(i) == symbol:
                    self.setCurrentIndex(i)
                    break

    def currentSymbol(self):
        """Get current symbol name"""
        return self.itemData(self.currentIndex())


# The 32 real connection symbols split cleanly by naming convention into the
# original glyphs and their `_alt` variants (not every original has an alt) —
# used by ConnectionSymbolField (compact_widgets.py) as its two popover pages.
CONNECTION_ORIGINALS = [
    s for s in IconComboBox.CONNECTION_SYMBOLS if s != 'None' and not s.endswith('_alt')
]
CONNECTION_ALTS = [s for s in IconComboBox.CONNECTION_SYMBOLS if s.endswith('_alt')]


def connection_symbol_label(symbol):
    """Human-readable label for a connection symbol slug, e.g. 'double_slash_alt' -> 'Double Slash (Alt)'."""
    base = symbol[:-4] if symbol.endswith('_alt') else symbol
    label = base.replace('_', ' ').title()
    return f"{label} (Alt)" if symbol.endswith('_alt') else label


class _TypePickerPopup(QWidget):
    """The window opened by TypeSelector: one column of type buttons per group in
    CARD_TYPE_GROUPS, and a field on top that filters them as you type. Enter picks
    the only match left, or else takes the typed text as it is (a custom type)."""

    ROWS = 11  # buttons per sub-column

    def __init__(self, selector):
        super().__init__(selector, Qt.Popup)
        self.selector = selector
        self.buttons = []  # (type name, button)
        self.headers = []  # (header label, [buttons of its group])

        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 10, 10, 10)
        outer.setSpacing(8)

        self.filter = QLineEdit()
        self.filter.setPlaceholderText(tr("Filter, or type a custom type"))
        self.filter.setClearButtonEnabled(True)
        self.filter.textChanged.connect(self._apply_filter)
        self.filter.returnPressed.connect(self._commit_typed)
        outer.addWidget(self.filter)

        columns = QHBoxLayout()
        columns.setSpacing(14)
        outer.addLayout(columns)

        current = selector.text()
        for title, prefix, types in CARD_TYPE_GROUPS:
            col = QVBoxLayout()
            col.setSpacing(2)
            header = QLabel(tr(title).upper())
            header.setProperty("role", "field-label")
            col.addWidget(header)
            # long groups wrap into several sub-columns under one header
            grid = QGridLayout()
            grid.setHorizontalSpacing(4)
            grid.setVerticalSpacing(2)
            group_buttons = []
            for i, name in enumerate(types):
                label = name[len(prefix):] if prefix and name.startswith(prefix) else name
                btn = QPushButton(label.replace('_', ' '))
                btn.setToolTip(name)
                btn.setFlat(True)
                style = "text-align: left; padding: 3px 8px;"
                if name == current:
                    style += " font-weight: bold; text-decoration: underline;"
                btn.setStyleSheet(style)
                btn.clicked.connect(lambda _=False, v=name: self._pick(v))
                grid.addWidget(btn, i % self.ROWS, i // self.ROWS)
                self.buttons.append((name, btn))
                group_buttons.append(btn)
            col.addLayout(grid)
            col.addStretch(1)
            columns.addLayout(col)
            self.headers.append((header, group_buttons))

        self.filter.setFocus()

    def _visible(self):
        return [name for name, btn in self.buttons if not btn.isHidden()]

    def _apply_filter(self, text):
        needle = text.strip().lower()
        for name, btn in self.buttons:
            btn.setHidden(bool(needle) and needle not in name.lower()
                          and needle not in btn.text().lower())
        for header, group_buttons in self.headers:
            header.setHidden(all(b.isHidden() for b in group_buttons))

    def _commit_typed(self):
        text = self.filter.text().strip()
        if not text:
            return
        exact = [name for name, _ in self.buttons if name == text]
        visible = self._visible()
        if exact:
            self._pick(exact[0])
        elif len(visible) == 1:
            self._pick(visible[0])
        else:
            self._pick(text)

    def _pick(self, value):
        self.close()
        self.selector.choose(value)


class TypeSelector(QPushButton):
    """Shows a face's type; clicking it opens _TypePickerPopup.
    Emits type_chosen(str) when the user picks (or types) a type."""

    type_chosen = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._value = ''
        self.setStyleSheet("text-align: left; padding: 4px 8px;")
        self.clicked.connect(self.open_picker)

    def text(self):
        return self._value

    def setText(self, value):
        self._value = value or ''
        super().setText((self._value or '—') + '  ▾')
        self.setToolTip(self._value)

    def open_picker(self):
        popup = _TypePickerPopup(self)
        popup.adjustSize()
        pos = self.mapToGlobal(self.rect().bottomLeft())
        screen = self.screen().availableGeometry() if self.screen() else None
        if screen is not None:
            pos.setX(max(screen.left(), min(pos.x(), screen.right() - popup.width())))
            if pos.y() + popup.height() > screen.bottom():
                pos.setY(max(screen.top(), self.mapToGlobal(self.rect().topLeft()).y() - popup.height()))
        popup.move(pos)
        popup.show()
        popup.filter.setFocus()

    def choose(self, value):
        self.setText(value)
        self.type_chosen.emit(value)
