"""
Dialogs for creating new cards and projects
"""
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QFormLayout,
    QLineEdit, QPushButton, QComboBox, QLabel,
    QDialogButtonBox, QFileDialog, QMessageBox
)
from pathlib import Path
import json

import shoggoth
from shoggoth import telemetry
from shoggoth.card import Card, TEMPLATES
from shoggoth.project import Project
from shoggoth.i18n import tr


class NewCardDialog(QDialog):
    """Dialog for creating a new card"""
    
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("DLG_NEW_CARD"))
        self.setMinimumWidth(500)
        
        self.selected_template = 'asset'
        self.selected_encounter = None
        
        self.setup_ui()
        
        # Pre-fill from current context if available
        if shoggoth.app.current_card:
            card = shoggoth.app.current_card
            if card.encounter:
                self.selected_encounter = card.encounter
                self.encounter_combo.setCurrentText(card.encounter.name)
                self.template_combo.setCurrentText('treachery')
    
    def setup_ui(self):
        """Setup the UI"""
        layout = QVBoxLayout()
        
        # Form layout for inputs
        form = QFormLayout()
        
        # Card name
        self.name_input = QLineEdit()
        self.name_input.setPlaceholderText(tr("PLACEHOLDER_ENTER_CARD_NAME"))
        form.addRow(tr("FIELD_NAME"), self.name_input)
        
        # Template selection
        self.template_combo = QComboBox()
        templates = [
            'asset', 'event', 'skill', 'investigator',
            'enemy', 'treachery', 'location',
            'act', 'agenda', 'scenario', 'story'
        ]
        self.template_combo.addItems(templates)
        self.template_combo.currentTextChanged.connect(self.on_template_changed)
        form.addRow(tr("FIELD_TEMPLATE"), self.template_combo)
        
        # Encounter set selection
        self.encounter_combo = QComboBox()
        self.encounter_combo.addItem(tr("TYPE_PLAYER_CARD"), None)
        
        if shoggoth.app.current_project:
            for encounter in shoggoth.app.current_project.encounter_sets:
                self.encounter_combo.addItem(encounter.name, encounter)
        
        self.encounter_combo.currentIndexChanged.connect(self.on_encounter_changed)
        form.addRow(tr("FIELD_ENCOUNTER_SET"), self.encounter_combo)
        
        layout.addLayout(form)
        
        # Error label
        self.error_label = QLabel()
        self.error_label.setStyleSheet("color: red;")
        layout.addWidget(self.error_label)
        
        # Buttons
        button_box = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel
        )
        button_box.accepted.connect(self.create_card)
        button_box.rejected.connect(self.reject)
        layout.addWidget(button_box)
        
        self.setLayout(layout)
    
    def on_template_changed(self, template):
        """Handle template change"""
        self.selected_template = template
    
    def on_encounter_changed(self, index):
        """Handle encounter set change"""
        self.selected_encounter = self.encounter_combo.itemData(index)
    
    def create_card(self):
        """Create the card"""
        name = self.name_input.text().strip()
        
        if not name:
            self.error_label.setText(tr("MSG_ENTER_CARD_NAME"))
            return
        
        try:
            # Get template
            template = TEMPLATES.get(self.selected_template)
            template['name'] = name
            
            # Create card
            project = shoggoth.app.current_project
            new_card = Card(
                data=template,
                project=project,
                encounter=self.selected_encounter
            )
            
            # Add to project
            project.add_card(new_card)
            telemetry.record_card_created(self.selected_template)

            # Refresh tree and navigate to new card
            shoggoth.app.refresh_tree()
            shoggoth.app.show_card(new_card)
            shoggoth.app.select_item_in_tree(new_card.id)
            
            self.accept()
        except Exception as e:
            self.error_label.setText(tr("ERR_CREATING_CARD").format(error=e))


class NewGuideDialog(QDialog):
    """Dialog for adding a new guide to the project"""

    def __init__(self, project_folder: Path, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("DLG_NEW_GUIDE"))
        self.setMinimumWidth(450)
        self.project_folder = project_folder
        self.file_path = None
        self.setup_ui()

    def setup_ui(self):
        layout = QVBoxLayout()
        form = QFormLayout()

        self.name_input = QLineEdit()
        self.name_input.setPlaceholderText(tr("PLACEHOLDER_ENTER_GUIDE_NAME"))
        self.name_input.textChanged.connect(self._update_suggested_path)
        form.addRow(tr("FIELD_NAME"), self.name_input)

        file_layout = QHBoxLayout()
        self.file_display = QLineEdit()
        self.file_display.setReadOnly(True)
        self.file_display.setPlaceholderText(tr("PLACEHOLDER_NO_LOCATION"))
        file_layout.addWidget(self.file_display)

        file_btn = QPushButton(tr("BTN_BROWSE"))
        file_btn.clicked.connect(self.browse_file)
        file_layout.addWidget(file_btn)

        form.addRow(tr("FIELD_SAVE_LOCATION"), file_layout)
        layout.addLayout(form)

        self.error_label = QLabel()
        self.error_label.setStyleSheet("color: red;")
        layout.addWidget(self.error_label)

        button_box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        button_box.accepted.connect(self.accept_guide)
        button_box.rejected.connect(self.reject)
        layout.addWidget(button_box)

        self.setLayout(layout)
        self._update_suggested_path()

    def _update_suggested_path(self):
        name = self.name_input.text().strip() or "guide"
        slug = name.lower().replace(" ", "_")
        suggested = self.project_folder / f"{slug}.html"
        self.file_display.setText(str(suggested))
        self.file_path = suggested

    def browse_file(self):
        suggested = self.file_path or self.project_folder / "guide.html"
        file_path, _ = QFileDialog.getSaveFileName(
            self,
            tr("DLG_SAVE_GUIDE_AS"),
            str(suggested),
            tr("FILTER_HTML_FILES"),
        )
        if file_path:
            self.file_path = Path(file_path)
            self.file_display.setText(file_path)

    def accept_guide(self):
        name = self.name_input.text().strip()
        if not name:
            self.error_label.setText(tr("MSG_ENTER_GUIDE_NAME"))
            return
        if not self.file_path:
            self.error_label.setText(tr("MSG_SELECT_GUIDE_LOCATION"))
            return
        self.accept()

    def get_result(self):
        """Return (name, file_path) after the dialog is accepted."""
        return self.name_input.text().strip(), self.file_path


class NewProjectDialog(QDialog):
    """Dialog for creating a new project"""
    
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("DLG_NEW_PROJECT"))
        self.setMinimumWidth(500)
        
        self.file_path = None
        self.icon_path = None
        
        self.setup_ui()
    
    def setup_ui(self):
        """Setup the UI"""
        layout = QVBoxLayout()
        
        # Form layout
        form = QFormLayout()
        
        # Project code
        self.code_input = QLineEdit()
        self.code_input.setPlaceholderText(tr("PLACEHOLDER_ABC"))
        self.code_input.setMaxLength(5)
        form.addRow(tr("FIELD_ABBREVIATION"), self.code_input)
        
        # Project name
        self.name_input = QLineEdit()
        self.name_input.setPlaceholderText(tr("PLACEHOLDER_EXAMPLE_PROJECT"))
        form.addRow(tr("FIELD_NAME"), self.name_input)
        
        # Icon
        icon_layout = QHBoxLayout()
        self.icon_display = QLineEdit()
        self.icon_display.setReadOnly(True)
        self.icon_display.setPlaceholderText(tr("PLACEHOLDER_NO_ICON"))
        icon_layout.addWidget(self.icon_display)
        
        icon_btn = QPushButton(tr("BTN_BROWSE"))
        icon_btn.clicked.connect(self.browse_icon)
        icon_layout.addWidget(icon_btn)
        
        form.addRow(tr("FIELD_ICON"), icon_layout)
        
        # File location
        file_layout = QHBoxLayout()
        self.file_display = QLineEdit()
        self.file_display.setReadOnly(True)
        self.file_display.setPlaceholderText(tr("PLACEHOLDER_NO_LOCATION"))
        file_layout.addWidget(self.file_display)
        
        file_btn = QPushButton(tr("BTN_BROWSE"))
        file_btn.clicked.connect(self.browse_file)
        file_layout.addWidget(file_btn)
        
        form.addRow(tr("FIELD_SAVE_LOCATION"), file_layout)
        
        layout.addLayout(form)
        
        # Error label
        self.error_label = QLabel()
        self.error_label.setStyleSheet("color: red;")
        layout.addWidget(self.error_label)
        
        # Buttons
        button_box = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel
        )
        button_box.accepted.connect(self.create_project)
        button_box.rejected.connect(self.reject)
        layout.addWidget(button_box)
        
        self.setLayout(layout)
    
    def browse_icon(self):
        """Browse for icon file"""
        if self.icon_path and Path(self.icon_path).parent.exists():
            start_dir = str(Path(self.icon_path).parent)
        elif self.file_path and Path(self.file_path).parent.exists():
            start_dir = str(Path(self.file_path).parent)
        else:
            start_dir = str(Path.home())

        file_path, _ = QFileDialog.getOpenFileName(
            self,
            tr("DLG_SELECT_ICON"),
            start_dir,
            tr("FILTER_IMAGES")
        )
        if file_path:
            self.icon_path = file_path
            self.icon_display.setText(file_path)

    def browse_file(self):
        """Browse for save location"""
        suggested_name = self.name_input.text() or "project"
        if self.file_path and Path(self.file_path).parent.exists():
            start_dir = str(Path(self.file_path).parent)
        else:
            start_dir = str(Path.home())
        file_path, _ = QFileDialog.getSaveFileName(
            self,
            tr("DLG_SAVE_PROJECT_AS"),
            str(Path(start_dir) / f"{suggested_name}.json"),
            tr("FILTER_JSON_FILES")
        )
        if file_path:
            self.file_path = file_path
            self.file_display.setText(file_path)
    
    def create_project(self):
        """Create the project"""
        name = self.name_input.text().strip()
        code = self.code_input.text().strip()
        
        if not name:
            self.error_label.setText(tr("MSG_ENTER_PROJECT_NAME"))
            return
        
        if not code:
            self.error_label.setText(tr("MSG_ENTER_ABBREVIATION"))
            return
        
        if not self.file_path:
            self.error_label.setText(tr("MSG_SELECT_SAVE_LOCATION"))
            return
        
        try:
            # Create project data
            data = Project.new(
                name=name,
                code=code,
                icon=self.icon_path or ''
            )
            
            # Save to file
            with open(self.file_path, 'w', encoding='utf-8') as f:
                json.dump(data, f, indent=4)
            
            # Load project
            shoggoth.app.open_project(self.file_path)
            
            self.accept()
        except Exception as e:
            self.error_label.setText(tr("ERR_CREATING_PROJECT").format(error=e))

class NewModificationDialog(QDialog):
    """Dialog for creating a modification of a project: a translation (with a
    language) or any other modification. Nothing is written to the parent."""

    def __init__(self, parent_window, project):
        super().__init__(parent_window)
        self.setWindowTitle(tr("DLG_NEW_MODIFICATION"))
        self.setMinimumWidth(480)
        self.project = project
        self.file_path = None
        self._path_chosen = False

        from shoggoth.files import translation_dir
        from shoggoth.i18n import get_available_languages_from_dir

        layout = QVBoxLayout(self)
        info = QLabel(tr("HELP_NEW_MODIFICATION").format(name=project.name))
        info.setWordWrap(True)
        layout.addWidget(info)

        form = QFormLayout()
        self.kind_combo = QComboBox()
        self.kind_combo.addItem(tr("OPT_MODIFICATION_TRANSLATION"), 'translation')
        self.kind_combo.addItem(tr("OPT_MODIFICATION_OTHER"), 'other')
        form.addRow(tr("FIELD_MODIFICATION_KIND"), self.kind_combo)

        # Editable: card languages the asset pack knows, or any code
        self.language_combo = QComboBox()
        self.language_combo.setEditable(True)
        for code, name in get_available_languages_from_dir(translation_dir).items():
            self.language_combo.addItem(f"{code} — {name}", code)
        self.language_combo.setCurrentIndex(-1)
        self.language_combo.setEditText('')
        form.addRow(tr("FIELD_LANGUAGE"), self.language_combo)

        file_layout = QHBoxLayout()
        self.file_display = QLineEdit()
        self.file_display.setReadOnly(True)
        file_layout.addWidget(self.file_display)
        file_btn = QPushButton(tr("BTN_BROWSE"))
        file_btn.clicked.connect(self.browse_file)
        file_layout.addWidget(file_btn)
        form.addRow(tr("FIELD_SAVE_LOCATION"), file_layout)

        from shoggoth.modification import (
            POPULATE_NOTHING, POPULATE_IDS, POPULATE_STRINGS, POPULATE_EVERYTHING)
        self.populate_combo = QComboBox()
        self.populate_combo.addItem(tr("OPT_POPULATE_NOTHING"), POPULATE_NOTHING)
        self.populate_combo.addItem(tr("OPT_POPULATE_IDS"), POPULATE_IDS)
        self.populate_combo.addItem(tr("OPT_POPULATE_STRINGS"), POPULATE_STRINGS)
        self.populate_combo.addItem(tr("OPT_POPULATE_EVERYTHING"), POPULATE_EVERYTHING)
        self.populate_combo.setToolTip(tr("HELP_POPULATE_MODIFICATION"))
        form.addRow(tr("FIELD_POPULATE_MODIFICATION"), self.populate_combo)
        layout.addLayout(form)

        self.error_label = QLabel()
        self.error_label.setStyleSheet("color: red;")
        layout.addWidget(self.error_label)

        button_box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        button_box.accepted.connect(self.accept_modification)
        button_box.rejected.connect(self.reject)
        layout.addWidget(button_box)

        self.kind_combo.currentIndexChanged.connect(self._on_changed)
        self.language_combo.editTextChanged.connect(self._on_changed)
        self._on_changed()

    def language(self):
        if self.kind_combo.currentData() != 'translation':
            return ''
        text = self.language_combo.currentText().strip()
        index = self.language_combo.findText(text)
        if index >= 0:
            return self.language_combo.itemData(index)
        return text.split(' ')[0].lower()

    def _on_changed(self, *args):
        self.language_combo.setEnabled(self.kind_combo.currentData() == 'translation')
        if not self._path_chosen:
            stem = Path(self.project.file_path).stem
            suffix = self.language() or 'modification'
            self.file_path = Path(self.project.file_path).parent / f"{stem}_{suffix}.json"
            self.file_display.setText(str(self.file_path))

    def browse_file(self):
        file_path, _ = QFileDialog.getSaveFileName(
            self, tr("DLG_NEW_MODIFICATION"), str(self.file_path), tr("FILTER_SHOGGOTH_PROJECTS"))
        if file_path:
            if not Path(file_path).suffix:
                file_path += '.json'
            self._path_chosen = True
            self.file_path = Path(file_path)
            self.file_display.setText(file_path)

    def accept_modification(self):
        if self.kind_combo.currentData() == 'translation' and not self.language():
            self.error_label.setText(tr("MSG_MODIFICATION_NEEDS_LANGUAGE"))
            return
        if self.file_path.resolve() == Path(self.project.file_path).resolve():
            self.error_label.setText(tr("MSG_MODIFICATION_SAME_FILE"))
            return
        if self.file_path.exists():
            reply = QMessageBox.question(
                self, tr("DLG_NEW_MODIFICATION"), tr("CONFIRM_OVERWRITE_FILE").format(path=self.file_path),
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if reply != QMessageBox.Yes:
                return
        self.accept()

    def result_values(self):
        """(language, file_path, populate mode) after the dialog is accepted."""
        return self.language(), str(self.file_path), self.populate_combo.currentData()
