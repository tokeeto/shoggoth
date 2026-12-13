"""
Campaign card editors for Shoggoth (act, agenda, chaos, story, ultimatum)
"""
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLineEdit,
)
from PySide6.QtCore import Qt

from shoggoth.ui.face_editor import FaceEditor
from shoggoth.ui.compact_widgets import PLAYER_CLASSES, ULTIMATUM_CLASSES
from shoggoth.ui.tag_buttons import STORY_TAG_BUTTONS
from shoggoth.ui.text_editor import ArkhamTextEdit
from shoggoth.i18n import tr


class ActEditor(FaceEditor):
    """Editor for act cards (front side)"""

    def setup_ui(self):
        self.start_band(tr("BAND_IDENTITY"))
        self.add_name_field()
        self.add_labeled_line(tr("FIELD_INDEX"), "index")

        self.start_band(tr("BAND_NUMBERS"))
        self.add_numbers_panel([
            (tr("FIELD_CLUES"), "clues"),
        ])

        self.start_band(tr("BAND_RULES_TEXT"))
        self.add_rules_text_row(include_victory=False, flavor_above=True)

        self.start_band(tr("BAND_PRINT_CREDITS"))
        self.add_illustration_widget()
        self.add_footer_row()
        self.main_layout.addStretch()


class ActBackEditor(FaceEditor):
    """Editor for act cards (back side)"""

    def setup_ui(self):
        self.start_band(tr("BAND_IDENTITY"))
        self.add_name_field()
        self.add_labeled_line(tr("FIELD_INDEX"), "index")

        self.start_band(tr("BAND_RULES_TEXT"))
        self.add_rules_text_row(include_victory=False, include_flavor=False, text_lines=15,
                                tag_buttons=STORY_TAG_BUTTONS)

        self.start_band(tr("BAND_PRINT_CREDITS"))
        self.add_footer_row()
        self.main_layout.addStretch()


class AgendaEditor(FaceEditor):
    """Editor for agenda cards (front side)"""

    def setup_ui(self):
        self.start_band(tr("BAND_IDENTITY"))
        self.add_name_field()
        self.add_labeled_line(tr("FIELD_INDEX"), "index")

        self.start_band(tr("BAND_NUMBERS"))
        self.add_numbers_panel([
            (tr("FIELD_DOOM"), "doom"),
        ])

        self.start_band(tr("BAND_RULES_TEXT"))
        self.add_rules_text_row(include_victory=False, flavor_above=True)

        self.start_band(tr("BAND_PRINT_CREDITS"))
        self.add_illustration_widget()
        self.add_footer_row()
        self.main_layout.addStretch()


class AgendaBackEditor(FaceEditor):
    """Editor for agenda cards (back side)"""

    def setup_ui(self):
        self.start_band(tr("BAND_IDENTITY"))
        self.add_name_field()
        self.add_labeled_line(tr("FIELD_INDEX"), "index")

        self.start_band(tr("BAND_RULES_TEXT"))
        self.add_rules_text_row(include_victory=False, include_flavor=False, text_lines=15,
                                tag_buttons=STORY_TAG_BUTTONS)

        self.start_band(tr("BAND_PRINT_CREDITS"))
        self.add_footer_row()
        self.main_layout.addStretch()


class ChaosEditor(FaceEditor):
    """Editor for chaos bag reference cards"""

    NUM_ENTRIES = 4  # rows shown by default; "+ Add entry" / load_data add more

    def setup_ui(self):
        self.start_band(tr("BAND_IDENTITY"))
        self.add_labeled_line(tr("FIELD_DIFFICULTY"), "difficulty")

        # Entries section
        self.start_band(tr("GROUP_CHAOS_BAG_ENTRIES"))
        self._entries_layout = QVBoxLayout()
        self._entries_layout.setSpacing(6)
        self._entries_layout.setContentsMargins(0, 0, 0, 0)

        self.entry_widgets = []  # Store (token_input, text_input) pairs
        for _ in range(self.NUM_ENTRIES):
            self._add_entry_row()
        self._target_layout().addLayout(self._entries_layout)
        self.add_entry_button(self._add_entry_row)

        self.add_token_area_widget()

        self.start_band(tr("BAND_PRINT_CREDITS"))
        self.add_footer_row()
        self.main_layout.addStretch()

    def _add_entry_row(self):
        """Append one tokens + effect text entry row."""
        entry_widget = QWidget()
        entry_layout = QHBoxLayout()
        entry_layout.setContentsMargins(0, 0, 0, 0)

        # Token input (comma-separated list of tokens)
        token_input = QLineEdit()
        token_input.setPlaceholderText(tr("PLACEHOLDER_TOKENS"))
        token_input.setMaximumWidth(150)
        token_input.textChanged.connect(self.on_entries_changed)
        entry_layout.addWidget(token_input, 0, Qt.AlignTop)

        # Text input — grows to fit its text
        text_input = ArkhamTextEdit()
        text_input.setPlaceholderText(tr("PLACEHOLDER_EFFECT_TEXT"))
        text_input.fit_height_to_content()
        text_input.textChanged.connect(self.on_entries_changed)
        entry_layout.addWidget(text_input)

        entry_widget.setLayout(entry_layout)
        self._entries_layout.addWidget(entry_widget)

        self.entry_widgets.append((token_input, text_input))

    def load_data(self):
        """Load data from face into fields"""
        self.updating = True

        # Load regular fields
        for field_name, widget in self.fields.items():
            value = self.face.get(field_name, '')
            self.set_widget_value(widget, value)

        # Load entries — grow the row list if this card carries more entries than
        # we have rows for.
        entries = self.face.get('entries', []) or []
        while len(entries) > len(self.entry_widgets):
            self._add_entry_row()

        for i, (token_input, text_input) in enumerate(self.entry_widgets):
            if i < len(entries) and isinstance(entries[i], dict):
                # Token is a list, join with comma
                tokens = entries[i].get('token', [])
                if isinstance(tokens, list):
                    token_input.setText(', '.join(str(t) for t in tokens))
                else:
                    token_input.setText(str(tokens) if tokens else '')
                text_input.setPlainText(str(entries[i].get('text', '')))
            else:
                token_input.setText('')
                text_input.setPlainText('')

        self.load_token_area('chaos_extra_region', 'chaos_extra')

        self.updating = False

    def on_entries_changed(self):
        """Handle changes to entry fields"""
        if self.updating:
            return

        entries = []
        for token_input, text_input in self.entry_widgets:
            token_str = token_input.text().strip()
            text = text_input.toPlainText().strip()

            if token_str or text:
                # Parse tokens as comma-separated list
                tokens = [t.strip() for t in token_str.split(',') if t.strip()]
                entries.append({'token': tokens, 'text': text})

        if entries:
            self.face.set('entries', entries)
        else:
            self.face.set('entries', None)

        # Emit data_changed signal
        parent = self.parent()
        while parent:
            if hasattr(parent, 'data_changed'):
                parent.data_changed.emit()
                break
            parent = parent.parent()

    def on_token_area_changed(self):
        """Handle changes to token area fields"""
        if self.updating:
            return

        if self.token_area_enabled.isChecked():
            height = self.token_area_height.value()
            title = self.token_area_title.text().strip() or None

            self.face.set('chaos_extra_region', {
                'x': 248,
                'y': 1900 - height,
                'width': 1150,
                'height': height,
            })

            chaos_region = dict(self.face.get('chaos_region', {}))
            chaos_region['height'] = 1270 - 30 - height
            self.face.set('chaos_region', chaos_region)

            self.face.set('chaos_extra', title)
        else:
            self.face.set('chaos_extra_region', None)
            self.face.set('chaos_region', None)
            self.face.set('chaos_extra', None)

        parent = self.parent()
        while parent:
            if hasattr(parent, 'data_changed'):
                parent.data_changed.emit()
                break
            parent = parent.parent()


class StoryEditor(FaceEditor):
    """Editor for story cards"""

    def setup_ui(self):
        self.start_band(tr("BAND_IDENTITY"))
        self.add_name_field()
        self.add_class_field(default_classes=PLAYER_CLASSES)

        self.start_band(tr("BAND_RULES_TEXT"))
        self.add_rules_text_row(include_flavor=False, text_lines=15,
                                tag_buttons=STORY_TAG_BUTTONS)

        self.add_token_area_widget()

        self.start_band(tr("BAND_PRINT_CREDITS"))
        self.add_footer_row()
        self.main_layout.addStretch()

    def load_data(self):
        super().load_data()
        self.updating = True
        self.load_token_area('tracking_region', 'tracking')
        self.updating = False

    def on_token_area_changed(self):
        """Handle changes to token area fields — same layout logic as ChaosEditor's,
        shrinking text_region instead of chaos_region."""
        if self.updating:
            return

        if self.token_area_enabled.isChecked():
            height = self.token_area_height.value()
            title = self.token_area_title.text().strip() or None

            self.face.set('tracking_region', {
                'x': 230,
                'y': 1965 - height,
                'width': 1170,
                'height': height,
            })

            text_region = dict(self.face.get('text_region', {}))
            text_region['height'] = 1480 - 30 - height
            self.face.set('text_region', text_region)

            self.face.set('tracking', title)
        else:
            self.face.set('tracking_region', None)
            self.face.set('text_region', None)
            self.face.set('tracking', None)

        parent = self.parent()
        while parent:
            if hasattr(parent, 'data_changed'):
                parent.data_changed.emit()
                break
            parent = parent.parent()


class UltimatumEditor(FaceEditor):
    """Editor for ultimatum cards. The class picks the frame: none = Ultimatum,
    boon = Boon, refraction = Refraction (boon + refraction = Boon Refraction)."""

    def setup_ui(self):
        self.start_band(tr("BAND_IDENTITY"))
        self.add_identity_row()
        self.add_class_field(default_classes=ULTIMATUM_CLASSES)

        self.start_band(tr("BAND_RULES_TEXT"))
        self.add_rules_text_row(include_victory=False)

        self.start_band(tr("BAND_PRINT_CREDITS"))
        self.add_illustration_widget()
        self.add_footer_row()
        self.main_layout.addStretch()


class UltimatumBackEditor(FaceEditor):
    """Editor for ultimatum backs: only the class, which picks the Ultimatum/Boon back."""

    def setup_ui(self):
        self.start_band(tr("BAND_IDENTITY"))
        self.add_class_field(default_classes=ULTIMATUM_CLASSES)
        self.main_layout.addStretch()
