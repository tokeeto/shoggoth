"""
Menu bar construction for the main window.

create_menus(window) builds every menu and wires actions to the handler
modules. Actions that need to be reachable later (toggles, the PDF action
group, language checkmarks) are stored as attributes on the window.
"""
from PySide6.QtGui import QAction, QActionGroup

from shoggoth.i18n import get_available_languages, tr
from shoggoth.ui.main_window import cloud, exports, help_dialogs, image_tools, projects
from shoggoth.ui import freeze_ui, snippet_loader, icon_browser


def create_menus(window):
    """Create the full menu bar"""
    menubar = window.menuBar()

    _create_file_menu(window, menubar)
    _create_edit_menu(window, menubar)
    _create_project_menu(window, menubar)
    _create_export_menu(window, menubar)
    _create_tools_menu(window, menubar)
    _create_cloud_menu(window, menubar)
    _create_help_menu(window, menubar)
    _create_view_menu(window, menubar)
    _create_language_menu(window, menubar)


def _add_action(window, menu, text, handler, shortcut=None):
    action = QAction(text, window)
    if shortcut:
        action.setShortcut(shortcut)
    action.triggered.connect(handler)
    menu.addAction(action)
    return action


def _create_file_menu(window, menubar):
    file_menu = menubar.addMenu(tr("MENU_FILE"))

    _add_action(window, file_menu, tr("MENU_OPEN_PROJECT"),
                lambda: projects.open_project_dialog(window), shortcut="Ctrl+O")
    _add_action(window, file_menu, tr("MENU_NEW_PROJECT"),
                lambda: projects.new_project_dialog(window))
    _add_action(window, file_menu, tr("MENU_CLOSE_PROJECT"),
                lambda: projects.close_project(window))

    file_menu.addSeparator()

    _add_action(window, file_menu, tr("MENU_SAVE"),
                lambda: projects.save_changes(window), shortcut="Ctrl+S")
    _add_action(window, file_menu, tr("MENU_SAVE_AS"),
                lambda: projects.save_project_as(window), shortcut="Ctrl+Shift+S")
    _add_action(window, file_menu, tr("MENU_NEW_CARD"),
                lambda: projects.new_card_dialog(window), shortcut="Ctrl+N")
    _add_action(window, file_menu, tr("MENU_GOTO_CARD"),
                window.show_goto_dialog, shortcut="Ctrl+R")

    file_menu.addSeparator()

    _add_action(window, file_menu, tr("MENU_GATHER_IMAGES"),
                lambda: projects.gather_images(window))
    _add_action(window, file_menu, tr("MENU_GATHER_UPDATE"),
                lambda: projects.gather_images(window, update=True))

    file_menu.addSeparator()

    _add_action(window, file_menu, tr("MENU_SETTINGS"), window.open_settings)

    file_menu.addSeparator()

    _add_action(window, file_menu, tr("MENU_EXIT"), window.close)


def _create_edit_menu(window, menubar):
    edit_menu = menubar.addMenu(tr("MENU_EDIT"))

    from shoggoth.ui.insert_link import insert_link_at_focus
    _add_action(window, edit_menu, tr("MENU_INSERT_LINK"),
                lambda: insert_link_at_focus(), shortcut="Ctrl+L")


def _create_project_menu(window, menubar):
    project_menu = menubar.addMenu(tr("MENU_PROJECT"))

    _add_action(window, project_menu, tr("MENU_AUTO_ENUMERATE"),
                lambda: projects.auto_enumerate(window), shortcut="Ctrl+M")
    _add_action(window, project_menu, tr("CTX_NEW_ENCOUNTER_SET"),
                lambda: projects.add_encounter_set(window))
    _add_action(window, project_menu, tr("MENU_ADD_GUIDE"),
                lambda: projects.add_guide(window))
    _add_action(window, project_menu, tr("MENU_ADD_SCENARIO"),
                lambda: projects.add_scenario_template(window))
    _add_action(window, project_menu, tr("MENU_ADD_CAMPAIGN"),
                lambda: projects.add_campaign_template(window))
    _add_action(window, project_menu, tr("MENU_ADD_INVESTIGATOR"),
                lambda: projects.add_investigator_template(window))
    _add_action(window, project_menu, tr("MENU_ADD_INV_PROJECT"),
                lambda: projects.add_investigator_project_template(window))

    project_menu.addSeparator()

    _add_action(window, project_menu, tr("MENU_TRANSFER_CARDS"),
                lambda: projects.open_transfer_cards_dialog(window))

    project_menu.addSeparator()

    _add_action(window, project_menu, tr("MENU_NEW_MODIFICATION"),
                lambda: projects.new_modification_dialog(window))
    _add_action(window, project_menu, tr("MENU_OPEN_MODIFICATION"),
                lambda: projects.open_modification_dialog(window))

    project_menu.addSeparator()

    _add_action(window, project_menu, tr("Freeze Project..."),
                lambda: freeze_ui.freeze_project(window))
    _add_action(window, project_menu, tr("Freeze a Copy..."),
                lambda: freeze_ui.freeze_copy_project(window))
    _add_action(window, project_menu, tr("Unfreeze Project..."),
                lambda: freeze_ui.unfreeze_project(window))


def _create_export_menu(window, menubar):
    export_menu = menubar.addMenu(tr("MENU_EXPORT"))

    _add_action(window, export_menu, tr("MENU_QUICK_EXPORT_CURRENT"),
                lambda: exports.export_current(window), shortcut="Ctrl+E")

    export_menu.addSeparator()

    _add_action(window, export_menu, tr("MENU_EXPORT_PROJECT"),
                lambda: exports.open_project_export_dialog(window), shortcut="Ctrl+Shift+E")
    _add_action(window, export_menu, tr("MENU_ONE_TIME_EXPORT"),
                lambda: exports.open_one_time_export_dialog(window))

    setups_menu = export_menu.addMenu(tr("MENU_EXPORT_SETUPS"))
    setups_menu.aboutToShow.connect(lambda: _populate_setups_menu(window, setups_menu))

    export_menu.addSeparator()

    _add_action(window, export_menu, tr("MENU_INSTALL_PRINCE"),
                lambda: exports.open_prince_installer(window))


def _populate_setups_menu(window, menu):
    """Rebuilt every time the Setups submenu is opened, so it always reflects
    the active project's current saved export profiles with no separate
    refresh plumbing needed."""
    menu.clear()
    project = window.active_project
    profiles = project.export_profiles if project else []
    if not profiles:
        action = menu.addAction(tr("MENU_NO_EXPORT_SETUPS"))
        action.setEnabled(False)
        return
    for profile in profiles:
        menu.addAction(
            profile.name,
            lambda checked=False, pid=profile.id: exports.run_export_profile(window, pid),
        )


def _create_tools_menu(window, menubar):
    tools_menu = menubar.addMenu(tr("MENU_TOOLS"))

    _add_action(window, tools_menu, tr("MENU_CHECK_UPDATES"),
                window.update_manager.check_for_updates_manual)
    _add_action(window, tools_menu, tr("MENU_RESET_ASSETS"),
                window.reset_assets_dialog)
    _add_action(window, tools_menu, tr("MENU_CLEAR_CACHE"),
                window.clear_cache)
    _add_action(window, tools_menu, tr("MENU_SHOW_SNIPPET_FOLDER"),
                lambda: snippet_loader.open_snippet_folder())
    _add_action(window, tools_menu, tr("MENU_SHOGGOTH_LOCATION"),
                lambda: help_dialogs.open_shoggoth_location(window))

    tools_menu.addSeparator()

    _add_action(window, tools_menu, tr("MENU_ICON_BROWSER"),
                lambda: icon_browser.open_icon_browser(window))
    _add_action(window, tools_menu, tr("MENU_ADD_FADED_EDGE"),
                lambda: image_tools.open_fade_edge_dialog(window))

def _create_cloud_menu(window, menubar):
    """Contents depend on sign-in state, re-read from window.config every
    time the menu is opened (aboutToShow), the same lazy-rebuild idiom the
    Export menu's Setups submenu uses -- sidesteps needing a dedicated
    sign-in-state signal entirely. Also populated once eagerly right after
    (not just on first open) so the command palette -- which walks
    menuBar().actions() without ever triggering aboutToShow -- sees its
    actions from the start."""
    cloud_menu = menubar.addMenu(tr("MENU_CLOUD"))
    cloud_menu.aboutToShow.connect(lambda: _populate_cloud_menu(window, cloud_menu))
    _populate_cloud_menu(window, cloud_menu)


def _populate_cloud_menu(window, menu):
    menu.clear()
    config = window.config
    token = config.get('Shoggoth', 'publish_token', '')

    if not token:
        _add_action(window, menu, tr("MENU_CLOUD_SIGN_IN"),
                    lambda: cloud.open_sign_in_dialog(window))
        return

    email = config.get('Shoggoth', 'publish_email', '')
    header = menu.addAction(tr("MENU_CLOUD_ACCOUNT").format(email=email))
    header.setEnabled(False)
    header.setObjectName("palette_skip")

    _add_action(window, menu, tr("MENU_CLOUD_MANAGE_ACCOUNT"),
                lambda: cloud.open_account_page(window))
    _add_action(window, menu, tr("MENU_CLOUD_OPEN_SHARED"),
                lambda: cloud.open_shared_project_dialog(window))

    menu.addSeparator()

    _add_action(window, menu, tr("MENU_CLOUD_NEW_PROJECT"),
                lambda: cloud.new_cloud_project(window))
    _add_action(window, menu, tr("MENU_CLOUD_SAVE_TO_CLOUD"),
                lambda: cloud.save_active_project_to_cloud(window))
    _add_action(window, menu, tr("MENU_CLOUD_UPLOAD_FILE"),
                lambda: cloud.upload_new_files(window))

    menu.addSeparator()
    _add_action(window, menu, tr("MENU_CLOUD_SIGN_OUT"), lambda: cloud.sign_out(window))


def _create_help_menu(window, menubar):
    help_menu = menubar.addMenu(tr("MENU_HELP"))

    _add_action(window, help_menu, tr("MENU_MANUAL"),
                lambda: help_dialogs.show_manual(window))

    help_menu.addSeparator()

    _add_action(window, help_menu, tr("MENU_TEXT_OPTIONS"),
                lambda: help_dialogs.show_text_options(window))
    _add_action(window, help_menu, tr("MENU_ABOUT"),
                lambda: help_dialogs.show_about(window))
    _add_action(window, help_menu, tr("MENU_ASSET_LOCATION"),
                lambda: help_dialogs.open_asset_location(window))


def _create_view_menu(window, menubar):
    view_menu = menubar.addMenu(tr("MENU_VIEW"))

    _add_action(window, view_menu, tr("MENU_COMMAND_PALETTE"),
                window.show_command_palette, shortcut="Ctrl+P")

    view_menu.addSeparator()

    # Toggle Preview
    window.toggle_preview_action = QAction(tr("MENU_SHOW_PREVIEW"), window)
    window.toggle_preview_action.setCheckable(True)
    window.toggle_preview_action.setChecked(False)
    window.toggle_preview_action.triggered.connect(window.toggle_preview)
    view_menu.addAction(window.toggle_preview_action)

    _add_action(window, view_menu, tr("New Preview Window"),
                window.preview.open_extra_window)

    # Toggle Project Tree
    window.toggle_tree_action = QAction("Show Project Tree", window)
    window.toggle_tree_action.setCheckable(True)
    window.toggle_tree_action.setChecked(True)
    window.toggle_tree_action.setShortcut("Ctrl+K")
    window.toggle_tree_action.triggered.connect(window.toggle_project_tree)
    view_menu.addAction(window.toggle_tree_action)

    # Sidebar view mode
    view_menu.addSeparator()
    sidebar_header = QAction(tr("MENU_SIDEBAR_VIEW"), window)
    sidebar_header.setEnabled(False)
    sidebar_header.setObjectName("palette_skip")
    view_menu.addAction(sidebar_header)

    sidebar_group = QActionGroup(window)
    sidebar_group.setExclusive(True)

    window.sidebar_tree_action = QAction(tr("MENU_SIDEBAR_TREE"), window)
    window.sidebar_tree_action.setCheckable(True)
    window.sidebar_tree_action.setChecked(True)
    sidebar_group.addAction(window.sidebar_tree_action)
    view_menu.addAction(window.sidebar_tree_action)

    window.sidebar_folders_action = QAction(tr("MENU_SIDEBAR_FOLDERS"), window)
    window.sidebar_folders_action.setCheckable(True)
    sidebar_group.addAction(window.sidebar_folders_action)
    view_menu.addAction(window.sidebar_folders_action)

    window.sidebar_list_action = QAction(tr("MENU_SIDEBAR_LIST"), window)
    window.sidebar_list_action.setCheckable(True)
    sidebar_group.addAction(window.sidebar_list_action)
    view_menu.addAction(window.sidebar_list_action)

    # How a modification project's cards are edited (see views.show_card)
    view_menu.addSeparator()
    modification_header = QAction(tr("MENU_MODIFICATION_CARDS"), window)
    modification_header.setEnabled(False)
    modification_header.setObjectName("palette_skip")
    view_menu.addAction(modification_header)

    modification_group = QActionGroup(window)
    modification_group.setExclusive(True)
    window.modification_view_actions = {}
    for mode, label in (('translation', tr("MENU_TRANSLATION_VIEW")),
                        ('modification', tr("MENU_MODIFICATION_VIEW"))):
        action = QAction(label, window)
        action.setCheckable(True)
        action.setChecked(window.modification_view == mode)
        action.triggered.connect(lambda checked, m=mode: window.set_modification_view(m))
        modification_group.addAction(action)
        view_menu.addAction(action)
        window.modification_view_actions[mode] = action


def _create_language_menu(window, menubar):
    language_menu = menubar.addMenu(tr("MENU_LANGUAGE"))
    window.language_actions = []

    # UI Language section header
    ui_lang_header = QAction(tr("MENU_UI_LANGUAGE"), window)
    ui_lang_header.setEnabled(False)
    ui_lang_header.setObjectName("palette_skip")
    language_menu.addAction(ui_lang_header)

    available_languages = get_available_languages()
    current_lang = window.config.get('Shoggoth', 'language', 'en')

    for lang_code, lang_name in available_languages.items():
        action = QAction(lang_name, window)
        action.setCheckable(True)
        action.setChecked(lang_code == current_lang)
        action.setData(lang_code)
        action.triggered.connect(lambda checked, code=lang_code: window.change_language(code))
        language_menu.addAction(action)
        window.language_actions.append(action)

    # Card language is set per-project (and optionally per-card) from the
    # Project view, not from a global menu -- see ui/project_editor.py.
