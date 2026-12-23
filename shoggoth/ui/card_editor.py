"""
Card editor widget for Shoggoth using PySide6
"""
import json
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout,
    QLineEdit, QPushButton, QLabel, QCheckBox,
    QScrollArea, QStackedWidget, QMessageBox, QSizePolicy, QDialog
)
from PySide6.QtCore import Signal

from shoggoth.ui.field_widgets import LabeledLineEdit, LabeledTextEdit, FieldWidget
from shoggoth.ui.editor_widgets import NoScrollComboBox
from shoggoth.ui.compact_widgets import Band, SegmentedToggle
from shoggoth.ui import compact_theme
from shoggoth.ui.text_editor import PlainJsonTextEdit
from shoggoth.ui.face_editor_factory import get_editor_for_face
from shoggoth.files import translation_dir
from shoggoth.i18n import get_available_languages_from_dir, tr
import shoggoth


# The Front / Back / Meta / Json tab last picked in a card editor. Session-only on
# purpose: the next card opens on the same tab until Shoggoth closes.
_session_view = 'front'


class CardEditor(QWidget):
    """Main card editor widget"""

    # Signal emitted when card data changes
    data_changed = Signal()

    def __init__(self, card):
        super().__init__()
        self.card = card

        # Main layout with scroll
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)

        content = QWidget()
        layout = QVBoxLayout()

        self.name_input = LabeledLineEdit(tr("FIELD_NAME"))
        layout.addWidget(self.name_input)

        # Basic info (collapsible band, collapsed by default — rarely touched; stays
        # unfolded across cards for the session once the user opens it)
        self.basic_info_band = Band(tr("BAND_BASIC_INFO"), collapsible=True,
                                    state_key='card_basic_info')

        self.copyright_input = LabeledLineEdit(tr("FIELD_COPYRIGHT"))
        self.basic_info_band.content_layout.addWidget(self.copyright_input)

        numbers_row = QHBoxLayout()
        numbers_row.setContentsMargins(0, 0, 0, 0)
        self.amount_input = LabeledLineEdit(tr("FIELD_AMOUNT_IN_SET"))
        self.collection_input = LabeledLineEdit(tr("FIELD_COLLECTION_NUM"))
        self.encounter_input = LabeledLineEdit(tr("FIELD_ENCOUNTER_SET_NUM"))
        numbers_row.addWidget(self.amount_input)
        numbers_row.addWidget(self.collection_input)
        numbers_row.addWidget(self.encounter_input)
        self.basic_info_band.content_layout.addLayout(numbers_row)

        # Automatic enumeration override
        enumerated_row = QHBoxLayout()
        enumerated_row.setContentsMargins(0, 0, 0, 0)
        enumerated_row.addWidget(QLabel(tr("FIELD_ENUMERATED")))
        self.enumerated_combo = NoScrollComboBox()
        self.enumerated_combo.addItem(tr("ENUM_MODE_DEFAULT"), '')
        self.enumerated_combo.addItem(tr("ENUM_MODE_IGNORED"), 'ignored')
        self.enumerated_combo.addItem(tr("ENUM_MODE_MANUAL"), 'manual')
        enumerated_row.addWidget(self.enumerated_combo, 1)
        self.basic_info_band.content_layout.addLayout(enumerated_row)

        self.investigator_input = LabeledLineEdit(tr("FIELD_INVESTIGATOR_LINK"))
        self.basic_info_band.content_layout.addWidget(self.investigator_input)

        # Per-card language override
        language_row = QHBoxLayout()
        language_row.setContentsMargins(0, 0, 0, 0)
        language_label = QLabel(tr("FIELD_CARD_LANGUAGE_OVERRIDE"))
        language_label.setToolTip(tr("HELP_CARD_LANGUAGE_OVERRIDE"))
        language_row.addWidget(language_label)
        self.language_combo = NoScrollComboBox()
        self.language_combo.setToolTip(tr("HELP_CARD_LANGUAGE_OVERRIDE"))
        self.language_combo.addItem(tr("OPT_LANGUAGE_PROJECT_DEFAULT"), "")
        for lang_code, lang_name in get_available_languages_from_dir(translation_dir).items():
            self.language_combo.addItem(lang_name, lang_code)
        language_row.addWidget(self.language_combo, 1)
        self.basic_info_band.content_layout.addLayout(language_row)
        self._loading_language = False
        self.language_combo.currentIndexChanged.connect(self.on_language_changed)

        self.id_input = LabeledLineEdit(tr("ID"))
        self.id_input.input.setReadOnly(True)
        self.basic_info_band.content_layout.addWidget(self.id_input)

        layout.addWidget(self.basic_info_band)

        # Header row: Front / Back / {} Json — one mutually-exclusive sliding toggle
        header_row = QHBoxLayout()
        header_row.setContentsMargins(0, 0, 0, 0)
        self.view_toggle = SegmentedToggle(
            [tr("TAB_FRONT"), tr("TAB_BACK"), tr("TAB_META"), tr("TAB_JSON")],
            values=['front', 'back', 'meta', 'json'],
        )
        self.view_toggle.valueChanged.connect(self._on_view_toggle_changed)
        header_row.addWidget(self.view_toggle)
        header_row.addStretch()
        header_widget = QWidget()
        header_widget.setLayout(header_row)
        layout.addWidget(header_widget)

        # Container for face editors (stacked front/back) or JSON editor. Expanding +
        # stretch=1 so it alone absorbs any leftover scroll-area height — without this,
        # Qt spreads surplus space evenly across every top-level Preferred-policy widget
        # in `layout` (name/basic-info/header included), which is harmless when the form
        # is tall enough to already fill the viewport but visibly shuffles everything
        # around for the comparatively short JSON view.
        self.editor_container = QWidget()
        self.editor_container.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)
        self.editor_layout = QVBoxLayout()
        self.editor_container.setLayout(self.editor_layout)
        layout.addWidget(self.editor_container, 1)

        # Track which "extra" (non front/back) view is showing, if any: None, 'json' or 'meta'
        self.extra_view = None
        self._loading_meta = False
        self.face_stack = None
        self.front_editor = None
        self.back_editor = None

        # Create initial editors (form view)
        self.create_form_editors()

        content.setLayout(layout)
        scroll.setWidget(content)

        # Main widget layout
        main_layout = QVBoxLayout()
        main_layout.addWidget(scroll)
        self.setLayout(main_layout)
        self.setStyleSheet(compact_theme.EDITOR_QSS)

        # Setup card field bindings
        self.fields = []
        self.setup_card_fields()
        self.load_card()

        # Open on the tab the previous card was left on. The preview keeps its own
        # side across cards, so it isn't flipped here.
        if _session_view != 'front':
            self.view_toggle.set_current_value(_session_view)
            self._set_view(_session_view)

    def create_form_editors(self):
        """Create the stacked front/back face editors"""
        # Clear container
        while self.editor_layout.count():
            item = self.editor_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        self.face_stack = QStackedWidget()
        self.front_editor = None
        self.back_editor = None
        self.create_front_editor()
        self.create_back_editor()
        self.editor_layout.addWidget(self.face_stack)
        self._show_face(self.view_toggle.current_value())

    def create_json_editor(self):
        """Create the JSON editor for entire card.

        The title/info text sit in a compact (never-stretches, see Band's docstring)
        header band, but the editor itself is added straight to editor_layout with a
        stretch factor — it's the main element here, so it should fill whatever space
        the (already-Expanding, see __init__) editor_container is given, not be clipped
        to its own small sizeHint the way Band's fixed-height content would clip it.
        """
        # Clear container
        while self.editor_layout.count():
            item = self.editor_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self.face_stack = None

        # Header: title + info text (compact, fixed height)
        json_group = Band(tr("CARD_DATA_JSON"))
        info = QLabel(tr("HELP_EDIT_CARD_JSON"))
        info.setWordWrap(True)
        json_group.content_layout.addWidget(info)
        self.editor_layout.addWidget(json_group)

        # JSON editor — the main element, expands to fill the rest of the pane
        self.json_editor = PlainJsonTextEdit(monospace=True)
        self.json_editor.textChanged.connect(self.on_json_changed)
        self.editor_layout.addWidget(self.json_editor, 1)

        # Status
        self.json_status = QLabel("")
        self.editor_layout.addWidget(self.json_status)

        # Buttons
        button_row = QHBoxLayout()
        format_btn = QPushButton(tr("BTN_FORMAT_JSON"))
        format_btn.clicked.connect(self.format_json)
        button_row.addWidget(format_btn)

        validate_btn = QPushButton(tr("BTN_VALIDATE"))
        validate_btn.clicked.connect(self.validate_json)
        button_row.addWidget(validate_btn)

        button_row.addStretch()
        button_widget = QWidget()
        button_widget.setLayout(button_row)
        self.editor_layout.addWidget(button_widget)

        # Load current card data
        self.load_json_data()

    def create_meta_editor(self):
        """Create the Meta tab: designer-facing metadata not used by rendering, stored
        under card.data['meta'] (bonded/set aside/description/notes/tags) and mainly
        consumed by exports and design-phase communication.
        """
        # Clear container
        while self.editor_layout.count():
            item = self.editor_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self.face_stack = None

        note = QLabel(tr("META_TAB_NOTE"))
        note.setWordWrap(True)
        note.setStyleSheet("color: #888; font-style: italic;")
        self.editor_layout.addWidget(note)

        meta_band = Band(tr("BAND_META"))
        content = meta_band.content_layout

        bonded_col = QVBoxLayout()
        bonded_col.setContentsMargins(0, 0, 0, 0)
        bonded_col.setSpacing(4)
        bonded_field_label = QLabel(tr("FIELD_BONDED_TO").upper())
        bonded_field_label.setProperty("role", "field-label")
        bonded_field_label.setToolTip(tr("HELP_BONDED_TO"))
        bonded_col.addWidget(bonded_field_label)

        bonded_row = QHBoxLayout()
        bonded_row.setContentsMargins(0, 0, 0, 0)
        bonded_row.setSpacing(8)
        self.bonded_value_label = QLabel()
        self.bonded_value_label.setToolTip(tr("HELP_BONDED_TO"))
        bonded_row.addWidget(self.bonded_value_label, 1)
        change_bonded_btn = QPushButton(tr("BTN_CHANGE"))
        change_bonded_btn.clicked.connect(self.on_change_bonded)
        bonded_row.addWidget(change_bonded_btn)
        self.clear_bonded_btn = QPushButton(tr("BTN_CLEAR"))
        self.clear_bonded_btn.clicked.connect(self.on_clear_bonded)
        bonded_row.addWidget(self.clear_bonded_btn)
        bonded_col.addLayout(bonded_row)

        bonded_widget = QWidget()
        bonded_widget.setLayout(bonded_col)
        content.addWidget(bonded_widget)

        self.set_aside_checkbox = QCheckBox(tr("FIELD_SET_ASIDE"))
        self.set_aside_checkbox.setToolTip(tr("HELP_SET_ASIDE"))
        self.set_aside_checkbox.toggled.connect(self.on_set_aside_changed)
        content.addWidget(self.set_aside_checkbox)

        self.tags_input = LabeledLineEdit(tr("FIELD_TAGS"))
        self.tags_input.setPlaceholderText(tr("PLACEHOLDER_TAGS"))
        self.tags_input.input.textChanged.connect(self.on_tags_changed)
        content.addWidget(self.tags_input)

        # Committed on Enter / focus loss rather than per keystroke: every
        # change moves the card in the folder view.
        self.folder_input = LabeledLineEdit(tr("FIELD_FOLDER"))
        self.folder_input.input.setToolTip(tr("HELP_FOLDER"))
        self.folder_input.input.editingFinished.connect(self.on_folder_changed)
        self.folder_input.setVisible(not self.card.project.is_modification)
        content.addWidget(self.folder_input)

        self.description_input = LabeledTextEdit(tr("FIELD_DESCRIPTION"))
        self.description_input.textChanged.connect(self.on_description_changed)
        content.addWidget(self.description_input)

        self.notes_input = LabeledTextEdit(tr("FIELD_NOTES"))
        self.notes_input.input.setToolTip(tr("HELP_NOTES"))
        self.notes_input.textChanged.connect(self.on_notes_changed)
        content.addWidget(self.notes_input)

        # JSON editor for TTS Metadata
        self.tts_metadata_label = QLabel(tr("FIELD_TTS_METADATA").upper())
        self.tts_metadata_label.setProperty("role", "field-label")
        content.addWidget(self.tts_metadata_label)

        self.tts_metadata_input = PlainJsonTextEdit(monospace=True)
        self.tts_metadata_input.setToolTip(tr("HELP_TTS_METADATA"))
        self.tts_metadata_input.setPlaceholderText('{\n    "key": "value"\n}')
        self.tts_metadata_input.textChanged.connect(self.on_tts_metadata_changed)
        content.addWidget(self.tts_metadata_input)

        self.tts_metadata_status = QLabel("")
        content.addWidget(self.tts_metadata_status)

        tts_metadata_buttons = QHBoxLayout()
        format_tts_metadata_btn = QPushButton(tr("BTN_FORMAT_JSON"))
        format_tts_metadata_btn.clicked.connect(self.format_tts_metadata)
        tts_metadata_buttons.addWidget(format_tts_metadata_btn)

        validate_tts_metadata_btn = QPushButton(tr("BTN_VALIDATE"))
        validate_tts_metadata_btn.clicked.connect(self.validate_tts_metadata)
        tts_metadata_buttons.addWidget(validate_tts_metadata_btn)

        tts_metadata_buttons.addStretch()
        content.addLayout(tts_metadata_buttons)

        self.editor_layout.addWidget(meta_band)
        self.editor_layout.addStretch(1)

        self.load_meta_data()

    def _refresh_bonded_label(self):
        bonded_id = self.card.get_meta('bonded')
        bonded_card = self.card.project.get_card(bonded_id) if bonded_id else None
        self.bonded_value_label.setText(bonded_card.name if bonded_card else tr("OPT_BONDED_NONE"))
        self.clear_bonded_btn.setEnabled(bonded_card is not None)

    def load_meta_data(self):
        """Load card.data['meta'] into the Meta tab fields"""
        self._loading_meta = True
        self._refresh_bonded_label()
        self.set_aside_checkbox.setChecked(bool(self.card.get_meta('set_aside', False)))
        self.tags_input.setText(', '.join(self.card.get_meta('tags') or []))
        self.folder_input.setText(self.card.folder)
        self.description_input.setPlainText(self.card.get_meta('description', '') or '')
        self.notes_input.setPlainText(self.card.get_meta('notes', '') or '')

        tts_metadata = self.card.get_meta('tts_metadata')
        if tts_metadata:
            self.tts_metadata_input.setPlainText(json.dumps(tts_metadata, indent=4, ensure_ascii=False))

        self._loading_meta = False

    def on_change_bonded(self):
        """Open the shared element picker (see element_selector.py), restricted to
        this project's cards minus this one, to choose the card this one is bonded to."""
        from shoggoth.ui.element_selector import ElementSelectorDialog, KIND_CARD

        dialog = ElementSelectorDialog(
            self.card.project,
            title=tr("DLG_SELECT_BONDED_CARD"),
            kinds=[KIND_CARD],
            exclude_ids=[self.card.id],
            instructions=tr("HELP_BONDED_TO"),
            parent=self,
        )
        chosen = {}
        dialog.element_chosen.connect(lambda entry: chosen.update(entry=entry))
        if dialog.exec() == QDialog.Accepted and 'entry' in chosen:
            self.card.set_meta('bonded', chosen['entry'].id)
            self._refresh_bonded_label()
            self.data_changed.emit()

    def on_clear_bonded(self):
        if self._loading_meta:
            return
        self.card.set_meta('bonded', None)
        self._refresh_bonded_label()
        self.data_changed.emit()

    def on_set_aside_changed(self, checked):
        if self._loading_meta:
            return
        self.card.set_meta('set_aside', checked)
        self.data_changed.emit()

    def on_tags_changed(self, text):
        if self._loading_meta:
            return
        tags = [t.strip() for t in text.split(',') if t.strip()]
        self.card.set_meta('tags', tags or None)
        self.data_changed.emit()

    def on_folder_changed(self):
        if self._loading_meta:
            return

        previous = self.card.folder
        self.card.folder = self.folder_input.text()
        # an emptied field falls back to (and shows) the default folder
        self.folder_input.setText(self.card.folder)
        if self.card.folder != previous:
            self.data_changed.emit()
            if shoggoth.app:
                shoggoth.app.refresh_tree()

    def on_description_changed(self):
        if self._loading_meta:
            return
        self.card.set_meta('description', self.description_input.toPlainText() or None)
        self.data_changed.emit()

    def on_notes_changed(self):
        if self._loading_meta:
            return
        self.card.set_meta('notes', self.notes_input.toPlainText() or None)
        self.data_changed.emit()

    def _on_view_toggle_changed(self, value):
        """Handle the Front / Back / Meta / {} Json toggle.

        Switching to Front or Back also flips the live preview to that side — one-way:
        the preview dock's own Front/Back tabs can still be clicked independently
        without moving this toggle back.
        """
        global _session_view
        _session_view = value
        self._set_view(value)

        if value in ('front', 'back'):
            preview = getattr(shoggoth.app, 'card_preview', None)
            if preview is not None:
                preview.show_front() if value == 'front' else preview.show_back()

    def _set_view(self, value):
        """Show the view the toggle is on ('front', 'back', 'meta' or 'json')"""
        if value in ('json', 'meta'):
            if self.extra_view != value:
                self.extra_view = value
                self.create_json_editor() if value == 'json' else self.create_meta_editor()
            return

        if self.extra_view is not None:
            self.extra_view = None
            self.create_form_editors()  # ends by showing view_toggle's current face
        else:
            self._show_face(value)

    def on_tts_metadata_changed(self):
        """Validate and store additional TTS metadata."""
        text = self.tts_metadata_input.toPlainText().strip()

        if not text:
            self.tts_metadata_status.clear()
            self.card.set_meta('tts_metadata', None)
            return

        try:
            data = json.loads(text)
            if not isinstance(data, dict):
                raise ValueError("TTS metadata must be a JSON object.")

        except (json.JSONDecodeError, ValueError) as exc:
            self.tts_metadata_status.setText(str(exc))
            return

        self.tts_metadata_status.setText("")
        self.card.set_meta('tts_metadata', data)

    def validate_tts_metadata(self):
        """Validate the TTS metadata JSON"""
        text = self.tts_metadata_input.toPlainText().strip()

        if not text:
            self.tts_metadata_status.setText("")
            return True

        try:
            data = json.loads(text)
            if not isinstance(data, dict):
                raise ValueError("TTS metadata must be a JSON object.")

        except (json.JSONDecodeError, ValueError) as exc:
            self.tts_metadata_status.setText(f"Invalid JSON: {exc}")
            return False

        self.tts_metadata_status.setText("Valid JSON")
        return True

    def format_tts_metadata(self):
        """Pretty-print the TTS metadata JSON"""
        try:
            data = json.loads(self.tts_metadata_input.toPlainText())
            if not isinstance(data, dict):
                raise ValueError("TTS metadata must be a JSON object.")

            self.tts_metadata_input.setPlainText(
                json.dumps(data, indent=4, ensure_ascii=False)
            )

        except (json.JSONDecodeError, ValueError) as exc:
            self.tts_metadata_status.setText(f"Invalid JSON: {exc}")

    def load_json_data(self):
        """Load card data into JSON editor"""
        try:
            json_text = json.dumps(self.card.data, indent=2)
            self.json_editor.setPlainText(json_text)
            self.json_status.setText(tr("STATUS_JSON_LOADED"))
            self.json_status.setStyleSheet("color: green;")
        except Exception as e:
            self.json_status.setText(tr("STATUS_LOAD_ERROR").format(error=e))
            self.json_status.setStyleSheet("color: red;")

    def on_json_changed(self):
        """Handle JSON editor changes"""
        if not hasattr(self, 'json_editor'):
            return

        try:
            text = self.json_editor.toPlainText()
            if not text.strip():
                return

            data = json.loads(text)

            # Update front/back face dicts in-place so that Face.data references
            # remain valid (the renderer and editors hold references to those dicts).
            for face_key, face in (('front', self.card.front), ('back', self.card.back)):
                if face_key in data and isinstance(data[face_key], dict):
                    face.data.clear()
                    face.data.update(data[face_key])

            # Sync all other top-level keys, including any custom properties the
            # user may have added.  Keys absent from the edited JSON are removed.
            incoming_top = {k: v for k, v in data.items() if k not in ('front', 'back')}
            for key in [k for k in list(self.card.data) if k not in ('front', 'back')]:
                if key not in incoming_top:
                    del self.card.data[key]
            self.card.data.update(incoming_top)

            self.card.dirty = True
            self.data_changed.emit()

            self.json_status.setText(tr("STATUS_JSON_SAVED"))
            self.json_status.setStyleSheet("color: green;")

        except json.JSONDecodeError as e:
            self.json_status.setText(tr("STATUS_JSON_INVALID").format(error=str(e)[:50]))
            self.json_status.setStyleSheet("color: red;")

    def format_json(self):
        """Format the JSON"""
        try:
            text = self.json_editor.toPlainText()
            if text.strip():
                data = json.loads(text)
                formatted = json.dumps(data, indent=2)
                self.json_editor.setPlainText(formatted)
                self.json_status.setText(tr("STATUS_JSON_FORMATTED"))
                self.json_status.setStyleSheet("color: green;")
        except json.JSONDecodeError as e:
            self.json_status.setText(tr("STATUS_JSON_INVALID").format(error=e))
            self.json_status.setStyleSheet("color: red;")

    def validate_json(self):
        """Validate the JSON"""
        try:
            text = self.json_editor.toPlainText()
            if text.strip():
                json.loads(text)
                self.json_status.setText(tr("STATUS_JSON_VALID"))
                self.json_status.setStyleSheet("color: green;")
            else:
                self.json_status.setText(tr("STATUS_JSON_EMPTY"))
                self.json_status.setStyleSheet("color: orange;")
        except json.JSONDecodeError as e:
            self.json_status.setText(tr("STATUS_JSON_INVALID").format(error=e))
            self.json_status.setStyleSheet("color: red;")

    def create_front_editor(self):
        """Create/recreate front face editor"""
        if self.front_editor:
            self.face_stack.removeWidget(self.front_editor)
            self.front_editor.setParent(None)
            self.front_editor.deleteLater()

        self.front_editor = get_editor_for_face(self.card.front)
        self.front_editor.type_changed.connect(lambda: self.on_type_changed('front'))
        self.face_stack.addWidget(self.front_editor)

    def create_back_editor(self):
        """Create/recreate back face editor"""
        if self.back_editor:
            self.face_stack.removeWidget(self.back_editor)
            self.back_editor.setParent(None)
            self.back_editor.deleteLater()

        self.back_editor = get_editor_for_face(self.card.back)
        self.back_editor.type_changed.connect(lambda: self.on_type_changed('back'))
        self.face_stack.addWidget(self.back_editor)

    def _show_face(self, value):
        """Switch the visible face in the stack ('front' or 'back')"""
        if not self.face_stack:
            return
        target = self.front_editor if value == 'front' else self.back_editor
        if target:
            self.face_stack.setCurrentWidget(target)

    def on_type_changed(self, which_face):
        """Handle face type change - recreate the appropriate editor"""
        if which_face == 'front':
            self.create_front_editor()
        else:
            self.create_back_editor()
        self._show_face(self.view_toggle.current_value())

    def setup_card_fields(self):
        """Setup bindings for card-level fields"""
        self._loading_enumerated = False
        self.fields = [
            FieldWidget(self.name_input.input, 'name'),
            FieldWidget(self.copyright_input.input, 'copyright'),
            FieldWidget(self.amount_input.input, 'amount', int),
            FieldWidget(self.collection_input.input, 'project_number'),
            FieldWidget(self.encounter_input.input, 'encounter_number'),
            FieldWidget(self.investigator_input.input, 'investigator'),
            FieldWidget(self.id_input.input, 'id'),
        ]

        # Connect signals
        for field in self.fields:
            widget = field.widget
            if isinstance(widget, QLineEdit):
                widget.textChanged.connect(lambda v, f=field: self.on_field_changed(f, v))

        self.enumerated_combo.currentIndexChanged.connect(self.on_enumerated_changed)

    def load_card(self):
        """Load card data into fields"""
        for field in self.fields:
            field.update_from_card(self.card)

        self._loading_enumerated = True
        mode = self.card.get('enumerated') or ''
        index = self.enumerated_combo.findData(mode)
        self.enumerated_combo.setCurrentIndex(index if index >= 0 else 0)
        self._loading_enumerated = False

        self._loading_language = True
        index = self.language_combo.findData(self.card.language)
        self.language_combo.setCurrentIndex(index if index >= 0 else 0)
        self._loading_language = False

    def refresh_numbers(self):
        """Show the card's current numbers, after they were assigned
        automatically (e.g. by saving)."""
        for field in self.fields:
            if field.card_key not in ('project_number', 'encounter_number'):
                continue
            # setText moves the cursor: leave a field being typed in alone
            if field.widget.text() != str(self.card.data.get(field.card_key) or ''):
                field.update_from_card(self.card)

    def on_field_changed(self, field, value):
        """Handle field value changes"""
        if field.update_card(self.card, value):
            if field.card_key in ('project_number', 'encounter_number'):
                self._set_enumerated_silently('manual')
            self.data_changed.emit()

    def _set_enumerated_silently(self, mode):
        """Update the numbering-mode dropdown/data without re-triggering its change handler."""
        self._loading_enumerated = True
        index = self.enumerated_combo.findData(mode)
        if index >= 0 and self.enumerated_combo.currentIndex() != index:
            self.enumerated_combo.setCurrentIndex(index)
        self._loading_enumerated = False
        if (self.card.get('enumerated') or '') != mode:
            self.card.set('enumerated', mode or None)

    def on_enumerated_changed(self, index):
        """Handle a change to the numbering-mode dropdown."""
        if self._loading_enumerated:
            return

        new_mode = self.enumerated_combo.currentData()
        old_mode = self.card.get('enumerated') or ''

        if old_mode == 'manual' and new_mode == '':
            reply = QMessageBox.warning(
                self, tr("DLG_WARNING"), tr("MSG_ENUM_MANUAL_TO_DEFAULT"),
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No
            )
            if reply != QMessageBox.Yes:
                self._set_enumerated_silently('manual')
                return

        self.card.set('enumerated', new_mode or None)
        self.data_changed.emit()

    def on_language_changed(self, index):
        """Handle a change to the per-card language override."""
        if self._loading_language:
            return

        self.card.language = self.language_combo.currentData() or ''
        if shoggoth.app and shoggoth.app.current_card is self.card:
            from shoggoth.ui.main_window.views import resolve_language
            effective = resolve_language(shoggoth.app, self.card.project, self.card)
            shoggoth.app.card_renderer.set_locale(effective)
        self.data_changed.emit()

    def cleanup(self):
        """Cleanup editor resources"""
        if self.front_editor and hasattr(self.front_editor, 'cleanup'):
            self.front_editor.cleanup()
        if self.back_editor and hasattr(self.back_editor, 'cleanup'):
            self.back_editor.cleanup()
