"""
Settings system for Shoggoth using QSettings
"""
from PySide6.QtCore import QSettings, QLocale
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QFormLayout,
    QLineEdit, QPushButton, QCheckBox, QLabel,
    QFileDialog, QTabWidget, QWidget, QDialogButtonBox,
    QGroupBox, QComboBox, QSpinBox,
    QMessageBox, QRadioButton, QButtonGroup,
)
from PySide6.QtCore import Qt
from pathlib import Path
from shoggoth.cloud import auth as cloud_auth
from shoggoth.cloud import client as publish_client
from shoggoth.i18n import tr, get_available_languages


def apply_appearance(color_scheme: str, ui_style: str):
    """
    Apply the Qt style and color scheme.

    color_scheme: 'system' | 'light' | 'dark'
    ui_style:     'system' | any QStyleFactory key (e.g. 'Fusion', 'Breeze')
    """
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    if not app:
        return

    # Apply Qt widget style
    if ui_style != 'system':
        app.setStyle(ui_style)

    # Apply color scheme via Qt's platform-level API (Qt 6.5+).
    # This works with all styles including Breeze/Kvantum/KDE.
    hints = app.styleHints()
    if color_scheme == 'dark':
        hints.setColorScheme(Qt.ColorScheme.Dark)
    elif color_scheme == 'light':
        hints.setColorScheme(Qt.ColorScheme.Light)
    else:
        hints.unsetColorScheme()

# Available export sizes: (display label, size dict). 'width' is the render
# resolution driver render_card_side expects (it derives the true trimmed
# pixel size internally, see TRIM_SIZES/trim_dimensions in
# renderer/card_renderer.py); the
# labels below show that true size. FFG trim (61.5x88mm) is narrower than the
# MTG trim (63.5x88mm, the convention most third-party print vendors use) --
# see TRIM_SIZES in renderer/card_renderer.py. Neither is a valid Tabletop Simulator card
# image size (TTS wants the untrimmed canvas at an exact multiple of
# 750x1050 -- see tts_lib.TTS_IMAGE_SIZE, which the dedicated TTS export
# section uses instead of this list).
EXPORT_SIZES = [
    ('FFG 1453×2079 px', {'width': 1500, 'height': 2079, 'bleed': 71, 'trim': 'ffg'}),
    ('FFG 726×1039 px (Default)', {'width': 750, 'height': 1039, 'bleed': 36, 'trim': 'ffg'}),
    ('FFG 363×519 px', {'width': 375, 'height': 519, 'bleed': 18, 'trim': 'ffg'}),
    ('MTG 1500×2079 px', {'width': 1500, 'height': 2079, 'bleed': 71, 'trim': 'mtg'}),
    ('MTG 750×1039 px', {'width': 750, 'height': 1039, 'bleed': 36, 'trim': 'mtg'}),
    ('MTG 375×519 px', {'width': 375, 'height': 519, 'bleed': 18, 'trim': 'mtg'}),
]


def detect_system_language() -> str:
    """
    Detect the system language and return the language code if available.
    
    Returns:
        Language code (e.g., 'es', 'en') or 'en' as fallback.
    """
    try:
        # Get system locale using Qt
        system_locale = QLocale.system()
        # Get the language code (e.g., 'es', 'en', 'fr')
        lang_code = system_locale.name().split('_')[0].lower()
        
        # Check if this language is available in our translations
        available = get_available_languages()
        if lang_code in available:
            return lang_code
        
        # Fallback to English
        return 'en'
    except Exception:
        # Any error, fallback to English
        return 'en'


class SettingsManager:
    """Manages application settings using QSettings"""
    
    def __init__(self):
        # QSettings automatically handles platform-specific storage:
        # - Windows: Registry
        # - macOS: plist file
        # - Linux: ~/.config/Shoggoth/Shoggoth.conf
        self.settings = QSettings("Shoggoth", "Shoggoth")
        
        # Set default values if not already set
        self._set_defaults()
    
    def _set_defaults(self):
        """Set default values for settings"""
        defaults = {
            'prince_cmd': 'prince',
            'prince_dir': '',
            'cmyk_profile': '',
            'show_bleed': True,
            'show_rounded': False,
            'show_regions': False,
            'preview_resolution': 0,
            'enable_ligatures': True,
            'tag_brackets': '<',
            # Appearance
            'color_scheme': 'system',
            'ui_style': 'Fusion',
            # Export settings
            'export_size': 1,
            'export_format': 'png',
            'export_quality': 95,
            'export_bleed': True,
            'export_rounded': False,
            'export_separate_versions': False,
            'export_include_backs': False,
            # Update settings
            'auto_check_updates': True,
            'skipped_version': '',
            # Language settings - detect from system
            'language': detect_system_language(),
            'card_language': 'en',
            # Sidebar view
            'sidebar_view': 'tree',
            'card_sort_order': 'project_number',
            # Publishing (Library of Celaeno / Shoggoth Cloud)
            'publish_base_url': 'https://celaeno.cards',
            'publish_email': '',
            'publish_token': '',
            'publish_has_access': False,
            # Opt-in usage data collection (see shoggoth/telemetry.py). Off
            # unless the user explicitly turns it on in Settings -> Privacy.
            'telemetry_level': 'off',  # off | basic | extended | personal
            'telemetry_notice_shown': False,
        }
        
        for key, value in defaults.items():
            if not self.settings.contains(key):
                self.settings.setValue(key, value)
    
    def get(self, section, key, default=''):
        """
        Get a setting value
        
        Args:
            section: Section name (for compatibility with Kivy config)
            key: Setting key
            default: Default value if not found
        
        Returns:
            Setting value
        """
        # Ignore section for now, just use key
        # This maintains compatibility with old code: config.get('Shoggoth', 'prince_cmd')
        return self.settings.value(key, default)
    
    def getint(self, section, key, default=0):
        """Get setting as integer"""
        value = self.settings.value(key, default)
        try:
            return int(value)
        except (ValueError, TypeError):
            return default
    
    def getboolean(self, section, key, default=False):
        """Get setting as boolean"""
        value = self.settings.value(key, default)
        # QSettings returns strings for some types
        if isinstance(value, str):
            return value.lower() in ('true', '1', 'yes')
        return bool(value)
    
    def set(self, section, key, value):
        """Set a setting value"""
        self.settings.setValue(key, value)
    
    def save(self):
        """Save settings (QSettings auto-saves, but explicit is good)"""
        self.settings.sync()


class SettingsDialog(QDialog):
    """Settings dialog for configuring Shoggoth"""
    
    def __init__(self, settings_manager, parent=None):
        super().__init__(parent)
        self.settings = settings_manager
        self.setWindowTitle(tr("DLG_SETTINGS"))
        self.setMinimumWidth(600)
        self.setMinimumHeight(400)
        
        self.setup_ui()
        self.load_settings()
    
    def setup_ui(self):
        """Setup the UI"""
        layout = QVBoxLayout()
        
        # Tab widget for different setting categories
        tabs = QTabWidget()
        
        # External Applications tab
        apps_tab = self.create_apps_tab()
        tabs.addTab(apps_tab, tr("TAB_EXTERNAL_APPS"))

        # Display tab
        display_tab = self.create_display_tab()
        tabs.addTab(display_tab, tr("TAB_DISPLAY"))

        # Export tab
        export_tab = self.create_export_tab()
        tabs.addTab(export_tab, tr("TAB_EXPORT"))

        # Updates tab
        updates_tab = self.create_updates_tab()
        tabs.addTab(updates_tab, tr("TAB_UPDATES"))

        # Publishing tab
        publishing_tab = self.create_publishing_tab()
        tabs.addTab(publishing_tab, tr("TAB_PUBLISHING"))

        # Privacy tab
        privacy_tab = self.create_privacy_tab()
        tabs.addTab(privacy_tab, tr("TAB_PRIVACY"))

        layout.addWidget(tabs)
        
        # Dialog buttons
        button_box = QDialogButtonBox(
            QDialogButtonBox.Save | QDialogButtonBox.Cancel
        )
        button_box.accepted.connect(self.save_settings)
        button_box.rejected.connect(self.reject)
        layout.addWidget(button_box)
        
        self.setLayout(layout)
    
    def create_apps_tab(self):
        """Create external applications settings tab"""
        widget = QWidget()
        layout = QVBoxLayout()
        
        # Prince XML group
        prince_group = QGroupBox(tr("GROUP_PRINCE_XML"))
        prince_layout = QFormLayout()
        
        # Prince command
        prince_cmd_layout = QHBoxLayout()
        self.prince_cmd_input = QLineEdit()
        self.prince_cmd_input.setPlaceholderText(tr("PLACEHOLDER_PRINCE"))
        prince_cmd_layout.addWidget(self.prince_cmd_input)
        
        prince_cmd_label = QLabel(tr("HELP_PRINCE_COMMAND"))  # noqa: F841 -- never added to the layout; TODO show it or drop it
        prince_layout.addRow(tr("LABEL_PRINCE_COMMAND"), prince_cmd_layout)
        prince_layout.addRow("", QLabel(tr("EXAMPLE_PRINCE_PATH")))
        
        # Prince directory
        prince_dir_layout = QHBoxLayout()
        self.prince_dir_input = QLineEdit()
        self.prince_dir_input.setPlaceholderText(tr("PLACEHOLDER_PRINCE_DIR"))
        prince_dir_layout.addWidget(self.prince_dir_input)
        
        browse_prince_btn = QPushButton(tr("BTN_BROWSE"))
        browse_prince_btn.clicked.connect(self.browse_prince_dir)
        prince_dir_layout.addWidget(browse_prince_btn)
        
        prince_layout.addRow(tr("LABEL_PRINCE_DIRECTORY"), prince_dir_layout)
        prince_layout.addRow("", QLabel(tr("HELP_PRINCE_DIRECTORY")))

        # CMYK output-intent profile (used for PDF/X press-ready output; see
        # pdf_exporter._color_management_args). Left blank, PDFs stay plain
        # sRGB, which is what home printer drivers expect.
        cmyk_profile_layout = QHBoxLayout()
        self.cmyk_profile_input = QLineEdit()
        self.cmyk_profile_input.setPlaceholderText(tr("PLACEHOLDER_CMYK_PROFILE"))
        cmyk_profile_layout.addWidget(self.cmyk_profile_input)

        browse_cmyk_btn = QPushButton(tr("BTN_BROWSE"))
        browse_cmyk_btn.clicked.connect(self.browse_cmyk_profile)
        cmyk_profile_layout.addWidget(browse_cmyk_btn)

        prince_layout.addRow(tr("LABEL_CMYK_PROFILE"), cmyk_profile_layout)
        prince_layout.addRow("", QLabel(tr("HELP_CMYK_PROFILE")))

        prince_group.setLayout(prince_layout)
        layout.addWidget(prince_group)

        layout.addStretch()
        widget.setLayout(layout)
        return widget
    
    def create_display_tab(self):
        """Create display settings tab"""
        widget = QWidget()
        layout = QVBoxLayout()

        # Appearance group
        theme_group = QGroupBox(tr("GROUP_THEME_SETTINGS"))
        theme_layout = QFormLayout()

        # Qt style selector
        from PySide6.QtWidgets import QStyleFactory
        self.style_combo = QComboBox()
        self.style_combo.addItem(tr("STYLE_SYSTEM"), "system")
        for style_name in QStyleFactory.keys():
            self.style_combo.addItem(style_name, style_name)
        theme_layout.addRow(tr("LABEL_QT_STYLE"), self.style_combo)

        # Color scheme selector
        self.color_scheme_combo = QComboBox()
        self.color_scheme_combo.addItem(tr("THEME_SYSTEM"), "system")
        self.color_scheme_combo.addItem(tr("THEME_LIGHT"),  "light")
        self.color_scheme_combo.addItem(tr("THEME_DARK"),   "dark")
        theme_layout.addRow(tr("LABEL_COLOR_SCHEME"), self.color_scheme_combo)

        theme_group.setLayout(theme_layout)
        layout.addWidget(theme_group)

        # Preview group
        preview_group = QGroupBox(tr("GROUP_PREVIEW_SETTINGS"))
        preview_layout = QFormLayout()

        # Preview resolution dropdown
        self.preview_resolution_combo = QComboBox()
        self.preview_resolution_combo.addItems([label for label, _ in EXPORT_SIZES])
        self.preview_resolution_combo.setToolTip(tr("HELP_PREVIEW_RESOLUTION"))
        preview_layout.addRow(tr("LABEL_PREVIEW_RESOLUTION"), self.preview_resolution_combo)

        # Show bleed checkbox
        self.show_bleed_checkbox = QCheckBox(tr("OPT_SHOW_BLEED"))
        self.show_bleed_checkbox.setToolTip(
            tr("HELP_BLEED_AREA")
        )
        preview_layout.addRow(tr("LABEL_BLEED_DISPLAY"), self.show_bleed_checkbox)

        # Show rounded corners checkbox
        self.show_rounded_checkbox = QCheckBox(tr("OPT_SHOW_ROUNDED"))
        self.show_rounded_checkbox.setToolTip(
            tr("HELP_ROUNDED_CORNERS")
        )
        preview_layout.addRow(tr("LABEL_ROUNDED_CORNERS"), self.show_rounded_checkbox)

        # Show regions checkbox (debug)
        self.show_regions_checkbox = QCheckBox(tr("OPT_SHOW_REGIONS"))
        self.show_regions_checkbox.setToolTip(tr("HELP_SHOW_REGIONS"))
        preview_layout.addRow(tr("LABEL_SHOW_REGIONS"), self.show_regions_checkbox)

        preview_group.setLayout(preview_layout)
        layout.addWidget(preview_group)

        # Text editor group
        editor_group = QGroupBox(tr("GROUP_TEXT_EDITOR"))
        editor_layout = QFormLayout()

        self.enable_ligatures_checkbox = QCheckBox(tr("OPT_ENABLE_LIGATURES"))
        self.enable_ligatures_checkbox.setToolTip(tr("HELP_ENABLE_LIGATURES"))
        editor_layout.addRow(tr("LABEL_ENABLE_LIGATURES"), self.enable_ligatures_checkbox)

        # How tags are typed and shown; they are always stored as <tag>
        self.tag_brackets_combo = QComboBox()
        self.tag_brackets_combo.addItem(tr("<b>bold</b>  (angle brackets)"), '<')
        self.tag_brackets_combo.addItem(tr("[b]bold[/b]  (square brackets)"), '[')
        self.tag_brackets_combo.setToolTip(tr(
            "How text tags are shown and typed in the editor. Cards are always saved with "
            "<angle brackets>, so the project file reads the same either way. Takes effect "
            "for editors opened after the change."))
        editor_layout.addRow(tr("Tag brackets:"), self.tag_brackets_combo)

        editor_group.setLayout(editor_layout)
        layout.addWidget(editor_group)

        layout.addStretch()
        widget.setLayout(layout)
        return widget

    def create_export_tab(self):
        """Create export settings tab"""
        widget = QWidget()
        layout = QVBoxLayout()

        # Format group
        format_group = QGroupBox(tr("GROUP_EXPORT_FORMAT"))
        format_layout = QFormLayout()

        # Size dropdown
        self.export_size_combo = QComboBox()
        self.export_size_combo.addItems([label for label, _ in EXPORT_SIZES])
        self.export_size_combo.setToolTip(tr("HELP_EXPORT_SIZE"))
        format_layout.addRow(tr("LABEL_EXPORT_SIZE"), self.export_size_combo)

        # Format dropdown
        self.export_format_combo = QComboBox()
        self.export_format_combo.addItems(['png', 'jpeg', 'webp'])
        self.export_format_combo.setToolTip(
            tr("HELP_FORMAT_OPTIONS")
        )
        self.export_format_combo.currentTextChanged.connect(self._on_format_changed)
        format_layout.addRow(tr("LABEL_FORMAT"), self.export_format_combo)

        # Quality spinbox
        quality_layout = QHBoxLayout()
        self.export_quality_spin = QSpinBox()
        self.export_quality_spin.setRange(1, 100)
        self.export_quality_spin.setValue(95)
        self.export_quality_spin.setSuffix("%")
        self.export_quality_spin.setToolTip(
            tr("HELP_QUALITY")
        )
        quality_layout.addWidget(self.export_quality_spin)
        quality_layout.addStretch()
        format_layout.addRow(tr("LABEL_QUALITY"), quality_layout)

        format_group.setLayout(format_layout)
        layout.addWidget(format_group)

        # Options group
        options_group = QGroupBox(tr("GROUP_EXPORT_OPTIONS"))
        options_layout = QFormLayout()

        # Include bleed checkbox
        self.export_bleed_checkbox = QCheckBox(tr("OPT_INCLUDE_BLEED"))
        self.export_bleed_checkbox.setToolTip(
            tr("HELP_INCLUDE_BLEED")
        )
        options_layout.addRow(tr("LABEL_INCLUDE_BLEED"), self.export_bleed_checkbox)

        # Rounded corners checkbox
        self.export_rounded_checkbox = QCheckBox(tr("OPT_ROUNDED_CORNERS"))
        self.export_rounded_checkbox.setToolTip(
            tr("HELP_ROUNDED_CORNERS")
        )
        options_layout.addRow(tr("LABEL_ROUNDED_CORNERS"), self.export_rounded_checkbox)

        # Separate versions checkbox
        self.export_separate_versions_checkbox = QCheckBox(tr("OPT_SEPARATE_VERSIONS"))
        self.export_separate_versions_checkbox.setToolTip(
            tr("HELP_SEPARATE_VERSIONS")
        )
        options_layout.addRow(tr("LABEL_SEPARATE_VERSIONS"), self.export_separate_versions_checkbox)

        # Include backs checkbox
        self.export_include_backs_checkbox = QCheckBox(tr("OPT_INCLUDE_BACKS"))
        self.export_include_backs_checkbox.setToolTip(
            tr("HELP_INCLUDE_BACKS")
        )
        options_layout.addRow(tr("LABEL_INCLUDE_BACKS"), self.export_include_backs_checkbox)

        options_group.setLayout(options_layout)
        layout.addWidget(options_group)

        layout.addStretch()
        widget.setLayout(layout)
        return widget

    def create_updates_tab(self):
        """Create updates settings tab"""
        widget = QWidget()
        layout = QVBoxLayout()

        # Auto-update group
        update_group = QGroupBox(tr("GROUP_AUTO_UPDATES"))
        update_layout = QFormLayout()

        # Auto-check checkbox
        self.auto_check_updates_checkbox = QCheckBox(tr("OPT_CHECK_UPDATES_STARTUP"))
        self.auto_check_updates_checkbox.setToolTip(
            tr("HELP_AUTO_CHECK")
        )
        update_layout.addRow(tr("LABEL_AUTO_CHECK"), self.auto_check_updates_checkbox)

        # Current version display
        from shoggoth.updater import get_current_version, detect_installation_type
        version_text = get_current_version()
        install_type = detect_installation_type()
        version_label = QLabel(f"{version_text} ({install_type.value})")
        version_label.setStyleSheet("color: #666;")
        update_layout.addRow(tr("LABEL_CURRENT_VERSION"), version_label)

        # Manual check button
        check_now_btn = QPushButton(tr("BTN_CHECK_UPDATES_NOW"))
        check_now_btn.clicked.connect(self._check_for_updates_now)
        update_layout.addRow("", check_now_btn)

        update_group.setLayout(update_layout)
        layout.addWidget(update_group)

        layout.addStretch()
        widget.setLayout(layout)
        return widget

    def create_publishing_tab(self):
        """Create the Shoggoth Cloud publishing settings tab"""
        widget = QWidget()
        layout = QVBoxLayout()

        intro = QLabel(tr("MSG_PUBLISHING_TAB_INTRO"))
        intro.setWordWrap(True)
        intro.setStyleSheet("color: #888;")
        layout.addWidget(intro)

        # Cloud connection group
        conn_group = QGroupBox(tr("GROUP_CLOUD_CONNECTION"))
        conn_layout = QFormLayout()
        self.publish_base_url_input = QLineEdit()
        conn_layout.addRow(tr("LABEL_CLOUD_BASE_URL"), self.publish_base_url_input)
        conn_group.setLayout(conn_layout)
        layout.addWidget(conn_group)

        # Login group
        login_group = QGroupBox(tr("GROUP_CLOUD_LOGIN"))
        login_layout = QVBoxLayout()

        password_layout = QFormLayout()
        self.publish_email_input = QLineEdit()
        password_layout.addRow(tr("LABEL_CLOUD_EMAIL"), self.publish_email_input)
        self.publish_password_input = QLineEdit()
        self.publish_password_input.setEchoMode(QLineEdit.Password)
        password_layout.addRow(tr("LABEL_CLOUD_PASSWORD"), self.publish_password_input)
        login_btn = QPushButton(tr("BTN_CLOUD_LOG_IN"))
        login_btn.clicked.connect(self._log_in_with_password)
        password_layout.addRow("", login_btn)
        login_layout.addLayout(password_layout)

        self._publish_status_label = QLabel()
        login_layout.addWidget(self._publish_status_label)

        logout_btn = QPushButton(tr("BTN_CLOUD_LOG_OUT"))
        logout_btn.clicked.connect(self._log_out_of_cloud)
        login_layout.addWidget(logout_btn)

        login_group.setLayout(login_layout)
        layout.addWidget(login_group)

        layout.addStretch()
        widget.setLayout(layout)
        return widget

    def create_privacy_tab(self):
        """Opt-in usage data collection (see shoggoth/telemetry.py). Off by
        default; nothing is gathered or sent unless a level below is picked."""
        widget = QWidget()
        layout = QVBoxLayout()

        intro = QLabel(tr("MSG_TELEMETRY_TAB_INTRO"))
        intro.setWordWrap(True)
        intro.setStyleSheet("color: #888;")
        layout.addWidget(intro)

        group = QGroupBox(tr("GROUP_TELEMETRY"))
        group_layout = QVBoxLayout()

        self._telemetry_group = QButtonGroup(widget)
        self._telemetry_radios = {}
        for level, opt_key, help_key in (
            ('off', 'OPT_TELEMETRY_OFF', 'HELP_TELEMETRY_OFF'),
            ('basic', 'OPT_TELEMETRY_BASIC', 'HELP_TELEMETRY_BASIC'),
            ('extended', 'OPT_TELEMETRY_EXTENDED', 'HELP_TELEMETRY_EXTENDED'),
            ('personal', 'OPT_TELEMETRY_PERSONAL', 'HELP_TELEMETRY_PERSONAL'),
        ):
            radio = QRadioButton(tr(opt_key))
            self._telemetry_group.addButton(radio)
            self._telemetry_radios[level] = radio
            group_layout.addWidget(radio)

            help_label = QLabel(tr(help_key))
            help_label.setWordWrap(True)
            help_label.setStyleSheet("color: #888; margin-left: 20px;")
            group_layout.addWidget(help_label)

        group.setLayout(group_layout)
        layout.addWidget(group)

        layout.addStretch()
        widget.setLayout(layout)
        return widget

    def _refresh_publish_status(self):
        """Update the publishing status label from the currently stored settings."""
        token = self.settings.get('Shoggoth', 'publish_token', '')
        email = self.settings.get('Shoggoth', 'publish_email', '')
        has_access = self.settings.getboolean('Shoggoth', 'publish_has_access', False)
        if not token:
            self._publish_status_label.setText(tr("STATUS_NOT_LOGGED_IN"))
            self._publish_status_label.setStyleSheet("color: #888;")
        elif has_access:
            self._publish_status_label.setText(tr("STATUS_LOGGED_IN_WITH_ACCESS", email=email))
            self._publish_status_label.setStyleSheet("color: #2e7d32;")
        else:
            self._publish_status_label.setText(tr("STATUS_LOGGED_IN_NO_ACCESS", email=email))
            self._publish_status_label.setStyleSheet("color: #b26a00;")

    def _store_login(self, token, email, has_access):
        self.settings.set('Shoggoth', 'publish_token', token)
        self.settings.set('Shoggoth', 'publish_email', email)
        self.settings.set('Shoggoth', 'publish_has_access', has_access)
        self.settings.save()
        self._refresh_publish_status()

    def _log_in_with_password(self):
        base_url = self.publish_base_url_input.text().strip()
        email = self.publish_email_input.text().strip()
        password = self.publish_password_input.text()
        try:
            token, user = cloud_auth.login(base_url, email, password)
        except publish_client.PublishError as exc:
            QMessageBox.warning(self, tr("DLG_SETTINGS"), str(exc))
            return
        except Exception as exc:
            QMessageBox.warning(self, tr("DLG_SETTINGS"), str(exc))
            return
        self._store_login(token, user.get('email') or email, bool(user.get('has_access')))
        QMessageBox.information(self, tr("DLG_SETTINGS"), tr("MSG_LOGIN_SUCCESS"))

    def _log_out_of_cloud(self):
        self._store_login('', '', False)
        self.publish_password_input.clear()

    def _check_for_updates_now(self):
        """Trigger manual update check from settings"""
        import shoggoth
        if hasattr(shoggoth, 'app') and shoggoth.app:
            if hasattr(shoggoth.app, 'update_manager'):
                shoggoth.app.update_manager.check_for_updates_manual()

    def _on_format_changed(self, format_text):
        """Handle format change - enable/disable quality based on format"""
        # PNG is lossless, so quality doesn't apply
        is_lossy = format_text.lower() in ('jpeg', 'webp')
        self.export_quality_spin.setEnabled(is_lossy)
    
    def browse_prince_dir(self):
        """Browse for Prince directory"""
        directory = QFileDialog.getExistingDirectory(
            self,
            tr("DLG_SELECT_PRINCE_DIR"),
            str(Path.home())
        )
        if directory:
            self.prince_dir_input.setText(directory)

    def browse_cmyk_profile(self):
        """Browse for a CMYK output-intent ICC profile"""
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            tr("DLG_SELECT_CMYK_PROFILE"),
            str(Path.home()),
            "ICC Profiles (*.icc *.icm);;All Files (*)"
        )
        if file_path:
            self.cmyk_profile_input.setText(file_path)

    def load_settings(self):
        """Load current settings into the dialog"""
        self.prince_cmd_input.setText(
            self.settings.get('Shoggoth', 'prince_cmd', 'prince')
        )
        self.prince_dir_input.setText(
            self.settings.get('Shoggoth', 'prince_dir', '')
        )
        self.cmyk_profile_input.setText(
            self.settings.get('Shoggoth', 'cmyk_profile', '')
        )
        self.preview_resolution_combo.setCurrentIndex(
            self.settings.getint('Shoggoth', 'preview_resolution', 0)
        )
        self.show_bleed_checkbox.setChecked(
            self.settings.getboolean('Shoggoth', 'show_bleed', True)
        )
        self.show_rounded_checkbox.setChecked(
            self.settings.getboolean('Shoggoth', 'show_rounded', False)
        )
        self.show_regions_checkbox.setChecked(
            self.settings.getboolean('Shoggoth', 'show_regions', False)
        )
        self.enable_ligatures_checkbox.setChecked(
            self.settings.getboolean('Shoggoth', 'enable_ligatures', True)
        )
        index = self.tag_brackets_combo.findData(self.settings.get('Shoggoth', 'tag_brackets', '<'))
        self.tag_brackets_combo.setCurrentIndex(max(index, 0))

        # Appearance settings
        saved_style = self.settings.get('Shoggoth', 'ui_style', 'Fusion')
        idx = self.style_combo.findData(saved_style)
        self.style_combo.setCurrentIndex(idx if idx >= 0 else 0)

        saved_scheme = self.settings.get('Shoggoth', 'color_scheme', 'system')
        idx = self.color_scheme_combo.findData(saved_scheme)
        self.color_scheme_combo.setCurrentIndex(idx if idx >= 0 else 0)

        # Export settings
        self.export_size_combo.setCurrentIndex(
            self.settings.getint('Shoggoth', 'export_size', 1)
        )

        export_format = self.settings.get('Shoggoth', 'export_format', 'png')
        index = self.export_format_combo.findText(export_format)
        if index >= 0:
            self.export_format_combo.setCurrentIndex(index)
        self._on_format_changed(export_format)  # Update quality spinbox state

        self.export_quality_spin.setValue(
            self.settings.getint('Shoggoth', 'export_quality', 95)
        )
        self.export_bleed_checkbox.setChecked(
            self.settings.getboolean('Shoggoth', 'export_bleed', True)
        )
        self.export_rounded_checkbox.setChecked(
            self.settings.getboolean('Shoggoth', 'export_rounded', False)
        )
        self.export_separate_versions_checkbox.setChecked(
            self.settings.getboolean('Shoggoth', 'export_separate_versions', False)
        )
        self.export_include_backs_checkbox.setChecked(
            self.settings.getboolean('Shoggoth', 'export_include_backs', False)
        )

        # Update settings
        self.auto_check_updates_checkbox.setChecked(
            self.settings.getboolean('Shoggoth', 'auto_check_updates', True)
        )

        # Publishing settings
        self.publish_base_url_input.setText(
            self.settings.get('Shoggoth', 'publish_base_url', 'https://celaeno.cards')
        )
        self.publish_email_input.setText(self.settings.get('Shoggoth', 'publish_email', ''))
        self._refresh_publish_status()

        # Privacy settings
        level = self.settings.get('Shoggoth', 'telemetry_level', 'off')
        self._telemetry_radios.get(level, self._telemetry_radios['off']).setChecked(True)

    def save_settings(self):
        """Save settings and close dialog"""
        self.settings.set('Shoggoth', 'prince_cmd', self.prince_cmd_input.text())
        self.settings.set('Shoggoth', 'prince_dir', self.prince_dir_input.text())
        self.settings.set('Shoggoth', 'cmyk_profile', self.cmyk_profile_input.text())
        self.settings.set('Shoggoth', 'preview_resolution', self.preview_resolution_combo.currentIndex())
        self.settings.set('Shoggoth', 'show_bleed', self.show_bleed_checkbox.isChecked())
        self.settings.set('Shoggoth', 'show_rounded', self.show_rounded_checkbox.isChecked())
        self.settings.set('Shoggoth', 'show_regions', self.show_regions_checkbox.isChecked())
        self.settings.set('Shoggoth', 'enable_ligatures', self.enable_ligatures_checkbox.isChecked())
        self.settings.set('Shoggoth', 'tag_brackets', self.tag_brackets_combo.currentData())

        from shoggoth.ui.text_editor import refresh_ligature_setting
        refresh_ligature_setting()

        # Appearance
        ui_style = self.style_combo.currentData()
        color_scheme = self.color_scheme_combo.currentData()
        self.settings.set('Shoggoth', 'ui_style', ui_style)
        self.settings.set('Shoggoth', 'color_scheme', color_scheme)
        apply_appearance(color_scheme, ui_style)

        # Refresh tree icons so encounter icons pick up the new light/dark setting
        main_window = self.parent()
        if main_window and hasattr(main_window, 'refresh_tree'):
            main_window.refresh_tree()

        # Re-render the preview at the (possibly new) preview resolution
        if main_window and hasattr(main_window, 'preview'):
            main_window.preview.rerender_now()

        # Export settings
        self.settings.set('Shoggoth', 'export_size', self.export_size_combo.currentIndex())
        self.settings.set('Shoggoth', 'export_format', self.export_format_combo.currentText())
        self.settings.set('Shoggoth', 'export_quality', self.export_quality_spin.value())
        self.settings.set('Shoggoth', 'export_bleed', self.export_bleed_checkbox.isChecked())
        self.settings.set('Shoggoth', 'export_rounded', self.export_rounded_checkbox.isChecked())
        self.settings.set('Shoggoth', 'export_separate_versions', self.export_separate_versions_checkbox.isChecked())
        self.settings.set('Shoggoth', 'export_include_backs', self.export_include_backs_checkbox.isChecked())

        # Update settings
        self.settings.set('Shoggoth', 'auto_check_updates', self.auto_check_updates_checkbox.isChecked())

        # Publishing settings (token/email/has_access are persisted immediately
        # by the login/logout button handlers, not staged here)
        self.settings.set('Shoggoth', 'publish_base_url', self.publish_base_url_input.text().strip())

        # Privacy settings. Any change here starts a fresh telemetry session
        # (new random session GUID, freshly re-rolled OS/UI-language noise)
        # rather than mutating whatever session might already be running --
        # see telemetry.start_session's docstring for why.
        for level, radio in self._telemetry_radios.items():
            if radio.isChecked():
                self.settings.set('Shoggoth', 'telemetry_level', level)
                break

        self.settings.save()

        from shoggoth import telemetry
        telemetry.start_session(self.settings)

        self.accept()