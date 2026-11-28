"""
Field widgets for Shoggoth using PySide6

Compact style: every field is a small static uppercase label directly above its input
(no floating-label animation) — see compact_theme.py / the "Card Editor Style Guide" doc.
"""
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLineEdit, QTextEdit, QComboBox, QLabel, QPushButton
)
from PySide6.QtCore import Signal, Qt

from shoggoth.ui.text_editor import ArkhamTextEdit, ArkhamTextHighlighter, NbspTextEdit
from shoggoth.ui.compact_widgets import TagChipsField, ClassChipsField
from shoggoth.i18n import tr

# Known traits for autocomplete (loaded from highlighter)
KNOWN_TRAITS = sorted(ArkhamTextHighlighter(None).known_traits)


class FieldWidget:
    """Base class for field widgets that sync with card data"""

    def __init__(self, widget, card_key, converter=str, deconverter=str):
        self.widget = widget
        self.card_key = card_key
        self.converter = converter
        self.deconverter = deconverter
        self._updating = False

    def update_from_card(self, card_data):
        """Update widget from card data"""
        self._updating = True
        value = card_data.data.get(self.card_key)

        if value == '<copy>':
            self.set_widget_value(value)
        else:
            self.set_widget_value(self.deconverter(value) if value else '')
        self._updating = False

    def update_card(self, card_data, value):
        """Update card from widget value"""
        if self._updating:
            return False

        try:
            if value == '<copy>':
                card_data.set(self.card_key, value)
            else:
                card_data.set(self.card_key, self.converter(value) if value else None)
            return True
        except ValueError as e:
            print(f'Error updating card: {e}')
            return False

    def set_widget_value(self, value):
        """Set the widget's value - override in subclasses"""
        if isinstance(self.widget, QLineEdit):
            self.widget.setText(str(value))
        elif isinstance(self.widget, QTextEdit):
            self.widget.setPlainText(str(value))
        elif isinstance(self.widget, QComboBox):
            # For editable comboboxes, set the text directly
            if self.widget.isEditable():
                self.widget.setCurrentText(str(value))
            else:
                self.widget.setCurrentText(str(value))

    def get_widget_value(self):
        """Get the widget's current value"""
        if isinstance(self.widget, QLineEdit):
            return self.widget.text()
        elif isinstance(self.widget, QTextEdit):
            return self.widget.toPlainText()
        elif isinstance(self.widget, QComboBox):
            return self.widget.currentText()
        return ''


class CompactLabeledField(QWidget):
    """Base for the compact "small uppercase label above the field" wrapper widgets.

    Subclasses set self.input to the real editing widget and add it to the layout.
    Common marker class so FaceEditor can detect "this field has a label wrapper that
    supports placeholder-style fallback display" without knowing every concrete subclass.
    """

    def __init__(self, label_text, upper=True):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        self.label = QLabel(label_text.upper() if upper else label_text)
        self.label.setProperty("role", "field-label")
        layout.addWidget(self.label)

        self._field_layout = layout
        self._has_placeholder = False

    def _add_input(self, widget):
        self._field_layout.addWidget(widget)

    def insert_toolbar(self, widget):
        """Put a row of controls between the label and the input."""
        self._field_layout.insertWidget(1, widget)


class LabeledLineEdit(CompactLabeledField):
    """A labeled line edit widget with a compact static label"""

    textChanged = Signal(str)

    def __init__(self, label_text, step=None, upper=True):
        super().__init__(label_text, upper=upper)
        self.input = QLineEdit()
        self.input.textChanged.connect(self.textChanged.emit)
        self._add_input(self.input)

        if step is not None:
            self.input.keyPressEvent = self._create_increment_handler(step)

    def _create_increment_handler(self, step):
        def key_press_event(event):
            if event.key() in (Qt.Key_Up, Qt.Key_Down):
                direction = 1 if event.key() == Qt.Key_Up else -1
                multiplier = 10 if event.modifiers() & Qt.ControlModifier else 1

                try:
                    value = float(self.input.text())
                except ValueError:
                    value = 0

                value += direction * multiplier * step

                if value.is_integer():
                    self.input.setText(str(int(value)))
                else:
                    # Round to 4 decimal places
                    self.input.setText(str(round(value, 4)))

                self.input.selectAll()
                return

            QLineEdit.keyPressEvent(self.input, event)

        return key_press_event

    def text(self):
        return self.input.text()

    def setText(self, text):
        self.input.setText(text)

    def setPlaceholderText(self, text):
        self.input.setPlaceholderText(text)
        self._has_placeholder = bool(text)


UNIQUE_TAG = "<unique>"


class UniqueToggle(QPushButton):
    """Checkable star holding a "<name>_unique" field: "<unique>" when checked, "" when not.

    The defaults attach that field in front of the name (`attach_before`), so the name
    field itself stays free of the tag."""

    def __init__(self, parent=None):
        super().__init__("★", parent)
        self.setCheckable(True)
        self.setProperty("role", "unique-btn")
        self.setFixedSize(28, 28)
        self.setToolTip(tr("TOOLTIP_UNIQUE"))

    def value(self):
        return UNIQUE_TAG if self.isChecked() else ""

    def setValue(self, value):
        self.setChecked(value == UNIQUE_TAG)


class UniqueNameField(CompactLabeledField):
    """Name field with a toggleable "unique" star to its left.

    The star (`unique_btn`, a UniqueToggle) is a separate field — "name_unique" for the
    "name" field — so the name value is just the name; this wrapper's text() is the
    name text only.
    """

    textChanged = Signal(str)

    def __init__(self, label_text):
        super().__init__(label_text)

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)

        self.unique_btn = UniqueToggle()
        row.addWidget(self.unique_btn)

        self.input = QLineEdit()
        self.input.textChanged.connect(self.textChanged.emit)
        row.addWidget(self.input)

        row_widget = QWidget()
        row_widget.setLayout(row)
        self._add_input(row_widget)

    def text(self):
        return self.input.text()

    def setText(self, value):
        self.input.setText(value or "")

    def setPlaceholderText(self, text):
        self.input.setPlaceholderText(text or "")
        self._has_placeholder = bool(text)


class LabeledTraitEdit(CompactLabeledField):
    """A labeled trait chip editor with autocomplete and a compact static label."""

    textChanged = Signal(str)

    def __init__(self, label_text="Traits"):
        super().__init__(label_text)
        self.input = TagChipsField(add_label=f"+ {tr('FIELD_TRAITS').lower()}", completions=KNOWN_TRAITS)
        self.input.textChanged.connect(self.textChanged.emit)
        self._add_input(self.input)

    def text(self):
        return self.input.text()

    def setText(self, text):
        self.input.setText(text)

    def setPlaceholderText(self, text):
        self.input.set_placeholder(text)
        self._has_placeholder = bool(text)


class ClassSelectorWidget(QWidget):
    """Class selector: colored chips (semantic per-class colors) with a "+" suggestion
    popup offering Guardian/Seeker/Rogue/Survivor/Mystic/Neutral/Specialist/Weakness/
    Basic Weakness. See ClassChipsField (compact_widgets.py) for the chip/popup itself —
    this wrapper just adds the compact field label above it.
    """

    classesChanged = Signal()

    def __init__(self, parent=None, default_classes=None, special_classes=None):
        super().__init__(parent)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        label = QLabel(tr("FIELD_CLASSES").upper())
        label.setProperty("role", "field-label")
        layout.addWidget(label)

        self.chips = ClassChipsField(default_classes=default_classes, special_classes=special_classes)
        self.chips.changed.connect(self.classesChanged.emit)
        layout.addWidget(self.chips)

    def get_classes(self):
        return self.chips.get_classes()

    def set_classes(self, value):
        self.chips.set_classes(value)


class LabeledTextEdit(CompactLabeledField):
    """A labeled text edit widget with a compact static label"""

    textChanged = Signal()

    def __init__(self, label_text, use_arkham_editor=False):
        super().__init__(label_text)

        self.input = ArkhamTextEdit() if use_arkham_editor else NbspTextEdit()
        if use_arkham_editor:
            self.input.setMinimumHeight(136)
            self.input.setMaximumHeight(176)
        else:
            self.input.setMinimumHeight(60)
        self.input.textChanged.connect(self.textChanged.emit)
        self._add_input(self.input)

    def toPlainText(self):
        return self.input.toPlainText()

    def setPlainText(self, text):
        self.input.setPlainText(text)

    def setPlaceholderText(self, text):
        self.input.setPlaceholderText(text)
        self._has_placeholder = bool(text)
