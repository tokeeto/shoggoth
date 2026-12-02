"""
Project lifecycle actions: open/close/save, modification projects, and the
Project-menu template generators.
"""
import html
import logging
from pathlib import Path

from PySide6.QtWidgets import QFileDialog, QInputDialog, QMessageBox

from shoggoth import telemetry
from shoggoth.files import path_key
from shoggoth.i18n import tr
from shoggoth.ui import freeze_ui
from shoggoth.project import (
    Project,
    has_legacy_collection_fields, migrate_legacy_collection_fields,
)


logger = logging.getLogger('shoggoth')


def open_project_dialog(window):
    """Show dialog to open a project"""
    if window.active_project:
        start_dir = str(window.active_project.folder)
    else:
        start_dir = str(Path.home())
    file_path, _ = QFileDialog.getOpenFileName(
        window,
        tr("DLG_OPEN_PROJECT"),
        start_dir,
        tr("FILTER_SHOGGOTH_PROJECTS")
    )
    if file_path:
        open_project(window, file_path)


def open_project(window, file_path):
    """Open a project file"""
    try:
        # Check if project is already open
        for project in window.open_projects:
            if project.file_path == file_path:
                # Already open - just make it active
                window.file_browser.set_active_project(project)
                window.status_bar.showMessage(tr("STATUS_SWITCHED_TO").format(name=project['name']))
                return

        # Load new project (an older format is only converted if the user agrees)
        project = Project.load(file_path, upgrade=False)
        if project.needs_upgrade and not ask_to_upgrade(window, project):
            return

        # never in the way of opening: just leave a trace for bug reports
        problems = [problem for problem in project.problems() if problem.kind == 'type']
        for problem in problems[:25]:
            logger.warning('%s: %s', project.name, problem)

        if project.is_newer_format:
            QMessageBox.warning(
                window, tr("Newer project format"),
                tr("This project was saved by a newer version of Shoggoth. It may not "
                   "look right here, and it can't be saved from this version. "
                   "Update Shoggoth to work on it."))

        # (a modification would record the migration as its own change)
        if not project.is_modification and has_legacy_collection_fields(project.data):
            reply = QMessageBox.question(
                window, tr("DLG_MIGRATE_COLLECTION_TITLE"),
                tr("CONFIRM_MIGRATE_COLLECTION"),
                QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes
            )
            if reply == QMessageBox.Yes:
                count = migrate_legacy_collection_fields(project.data)
                project.save()
                window.status_bar.showMessage(tr("STATUS_MIGRATED_COLLECTION").format(count=count))

        window.open_projects.append(project)
        window.active_project = project
        window.file_browser.add_project(project)
        window.watch_project_file(project)
        window.session.save_session()
        # Clear navigation history for new project
        window.nav.clear()
        window.status_bar.showMessage(tr("STATUS_OPENED").format(name=project['name']))
        # A project living in the cloud folder syncs in the background --
        # opening it above was purely local, so this never delays the open.
        window.cloud.attach(project)
        freeze_ui.notice_on_open(window, project)
    except Exception as e:
        QMessageBox.critical(window, tr("DLG_ERROR"), tr("ERR_OPEN_PROJECT").format(error=e))


def ask_to_upgrade(window, project):
    """Asks what to do with a project saved in an older format: Upgrade
    (convert it and save it right away, keeping a backup of the old file, so
    the question never comes up again for this file), Ignore (open it as it
    is, and save it in its old format) or Cancel (don't open it). Returns
    False for Cancel."""
    from shoggoth import version_upgrades
    box = QMessageBox(window)
    box.setIcon(QMessageBox.Question)
    box.setWindowTitle(tr("Older project format"))
    box.setText(tr("“{name}” was saved in an older project format (version {old}). "
                   "This version of Shoggoth uses version {new}.").format(
        name=project.name, old=project.version, new=version_upgrades.CURRENT_VERSION))
    box.setInformativeText(
        format_steps_html(project.version) + '<p>' + html.escape(tr(
            "Upgrade converts and saves it now, keeping the old file as a backup. "
            "Ignore opens it unchanged, which may not look or work right. "
            "Cancel closes it again.")) + '</p>')  # starts with a tag: Qt shows it as rich text
    upgrade = box.addButton(tr("Upgrade"), QMessageBox.AcceptRole)
    ignore = box.addButton(tr("Ignore"), QMessageBox.DestructiveRole)
    box.addButton(QMessageBox.Cancel)
    box.setDefaultButton(upgrade)
    box.exec()
    clicked = box.clickedButton()
    if clicked is upgrade:
        project.apply_upgrades()
        # Saved right away: an upgrade that only lived in memory would be
        # asked about again every time the project is opened (e.g. on every
        # start, from the session) until the user happened to save.
        try:
            project.save_all()
        except Exception as e:
            logger.exception('%s: saving the upgraded project failed', project.name)
            QMessageBox.warning(window, tr("Older project format"), tr(
                "The project was upgraded, but saving it failed: {error}\n\n"
                "It's open in the new format; save it to keep the upgrade.").format(error=e))
        return True
    if clicked is ignore:
        logger.warning('%s: opened in format %s without upgrading', project.name, project.version)
        return True
    return False


def format_steps_html(from_version):
    """ The project formats from `from_version` to the current one, each with
        the Shoggoth version that introduced it and what changed, as an HTML
        list for the upgrade dialog. """
    from shoggoth import version_upgrades
    items = []
    for step in version_upgrades.format_steps(from_version):
        release = step.get('release')
        introduced = (tr("Shoggoth {release}").format(release=release) if release
                      else tr("this version of Shoggoth"))
        items.append('<li><b>{label}</b> ({introduced}): {description}</li>'.format(
            label=html.escape(tr("Version {version}").format(version=step['version'])),
            introduced=html.escape(introduced),
            description=html.escape(tr(step.get('description') or ''))))
    return f'<ul>{"".join(items)}</ul>' if items else ''


def close_project(window, project=None):
    """Close a project"""
    if project is None:
        project = window.active_project
    if project is None:
        return

    # Check for unsaved changes in this project
    if project.has_unsaved_changes():
        msg_box = QMessageBox(window)
        msg_box.setWindowTitle(tr("DLG_UNSAVED_CHANGES"))
        msg_box.setText(tr("CONFIRM_SAVE_BEFORE_CLOSE").format(name=project['name']))
        msg_box.setIcon(QMessageBox.Question)
        save_btn = msg_box.addButton(tr("DLG_SAVE"), QMessageBox.AcceptRole)
        msg_box.addButton(tr("DLG_DISCARD"), QMessageBox.DestructiveRole)
        cancel_btn = msg_box.addButton(tr("DLG_CANCEL"), QMessageBox.RejectRole)
        msg_box.setDefaultButton(save_btn)
        msg_box.exec()

        if msg_box.clickedButton() == save_btn:
            project.save()
        elif msg_box.clickedButton() == cancel_btn:
            return

    window.cloud.detach(project)
    window.unwatch_project_file(project)

    # Remove from open projects
    if project in window.open_projects:
        window.open_projects.remove(project)

    # Update file browser
    window.file_browser.remove_project(project)
    # Preview windows pinned to one of its cards follow the current card again
    window.preview.on_project_closed(project)

    # Update active project
    if window.active_project == project:
        window.active_project = window.open_projects[0] if window.open_projects else None

    window.session.save_session()
    window.status_bar.showMessage(tr("STATUS_CLOSED").format(name=project['name']))


def new_project_dialog(window):
    """Show dialog to create a new project"""
    from shoggoth.ui.dialogs import NewProjectDialog
    dialog = NewProjectDialog(window)
    dialog.exec()


def new_card_dialog(window):
    """Show dialog to create a new card"""
    if not _require_structural_project(window):
        return

    from shoggoth.ui.dialogs import NewCardDialog
    dialog = NewCardDialog(window)
    dialog.exec()


def save_changes(window, project=None):
    """Save the entire project (the active one, unless given)"""
    project = project or window.active_project
    if not project:
        return

    try:
        project.save()
        _after_save(window, project)
        window.status_bar.showMessage(tr("STATUS_SAVED"), 3000)
    except Exception as e:
        QMessageBox.critical(window, tr("DLG_SAVE_ERROR"), tr("ERR_SAVE_PROJECT").format(error=e))


def _after_save(window, project):
    """Mark everything in a just-saved project clean and refresh the tree."""
    for card in project.get_all_cards():
        card.dirty = False
        if hasattr(card, 'front') and hasattr(card.front, 'dirty'):
            card.front.dirty = False
        if hasattr(card, 'back') and hasattr(card.back, 'dirty'):
            card.back.dirty = False

    # Update tree to remove dirty indicators
    window.file_browser.refresh()


def save_project_as(window, project=None):
    """Save a project (the active one, unless given) to a new file, and keep
    working on it there. Returns whether it was saved."""
    project = project or window.active_project
    if not project:
        QMessageBox.warning(window, tr("DLG_ERROR"), tr("MSG_NO_PROJECT_OPEN"))
        return False
    if not project.is_file_backed:
        QMessageBox.information(window, tr("DLG_SAVE_PROJECT_AS"), tr("MSG_SAVE_AS_UNSUPPORTED"))
        return False

    file_path, _ = QFileDialog.getSaveFileName(
        window, tr("DLG_SAVE_PROJECT_AS"), str(project.file_path), tr("FILTER_SHOGGOTH_PROJECTS"))
    if not file_path:
        return False
    if not Path(file_path).suffix:
        file_path += '.json'

    if path_key(file_path) == path_key(project.file_path):
        # Same file: an ordinary save (which is also what "overwrite" means
        # when the file was changed outside)
        save_changes(window, project)
        return True
    for other in window.open_projects:
        if other is not project and path_key(other.file_path) == path_key(file_path):
            QMessageBox.warning(window, tr("DLG_ERROR"), tr("MSG_SAVE_AS_ALREADY_OPEN").format(path=file_path))
            return False

    old_path = project.file_path
    try:
        project.save_as(file_path)
    except Exception as e:
        QMessageBox.critical(window, tr("DLG_SAVE_ERROR"), tr("ERR_SAVE_AS").format(path=file_path, error=e))
        return False

    window.file_watcher.unwatch_file(old_path)
    window.watch_project_file(project)
    _after_save(window, project)
    # Tree nodes are keyed by the project's file path
    window.file_browser.rebuild()
    window.session.save_session()
    window.status_bar.showMessage(tr("STATUS_SAVED_AS").format(path=file_path), 5000)
    QMessageBox.information(
        window, tr("DLG_SAVED_AS_TITLE"), tr("MSG_SAVED_AS_RELATIVE_FILES").format(path=file_path))
    return True


# ── The project file changed outside Shoggoth ─────────────────────────────

_prompting = set()  # id()s of projects with a "file changed" dialog open


def check_external_change(window, project):
    """Called when a watched project file changed on disk. Does nothing unless
    the content really changed (our own saves, `touch`, reformatting don't
    count); otherwise asks the user what to do about it."""
    if id(project) in _prompting or not any(p is project for p in window.open_projects):
        return
    if not project.has_external_changes():
        return
    _prompting.add(id(project))
    try:
        _resolve_external_change(window, project)
    finally:
        _prompting.discard(id(project))


def _resolve_external_change(window, project):
    while True:
        unsaved = project.dirty or project.has_unsaved_changes()
        box = QMessageBox(window)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle(tr("DLG_PROJECT_FILE_CHANGED"))
        box.setText(tr("MSG_PROJECT_FILE_CHANGED_UNSAVED" if unsaved else "MSG_PROJECT_FILE_CHANGED")
                    .format(name=project['name'], path=project.file_path))
        # A cloud project lives in the cloud folder: it can't be saved elsewhere
        save_as_btn = box.addButton(tr("BTN_SAVE_AS"), QMessageBox.AcceptRole) if project.is_file_backed else None
        reload_btn = box.addButton(tr("BTN_RELOAD_FROM_DISK"), QMessageBox.DestructiveRole)
        keep_btn = box.addButton(tr("BTN_KEEP_MY_VERSION"), QMessageBox.RejectRole)
        box.setDefaultButton(save_as_btn if unsaved and save_as_btn else reload_btn)
        box.setEscapeButton(keep_btn)
        box.exec()

        clicked = box.clickedButton()
        if clicked == reload_btn:
            reload_project(window, project)
            return
        if save_as_btn is not None and clicked == save_as_btn:
            if save_project_as(window, project):
                return
            continue  # cancelled the file dialog: ask again
        try:
            project.acknowledge_external_changes()
        except OSError:
            pass
        window.status_bar.showMessage(tr("STATUS_KEPT_OWN_VERSION").format(name=project['name']), 5000)
        return


def reload_project(window, project):
    """Replace a project's in-memory state with what's in its file, losing any
    unsaved changes."""
    _discard_guide_edits(window, project)
    try:
        project.reload()
    except Exception as e:
        QMessageBox.critical(window, tr("DLG_ERROR"), tr("ERR_RELOAD_PROJECT").format(error=e))
        return

    window.watch_project_file(project)  # its guide files may be others now
    _rebuild_views(window, project)
    # A cloud project sends what was changed in the file
    window.cloud.resync(project)
    window.status_bar.showMessage(tr("STATUS_RELOADED").format(name=project['name']), 5000)


def _shown_guide_editor(window, project, guide_id=None):
    """The editor of the guide being shown, if it belongs to `project` (and
    is guide `guide_id`, when given)."""
    guide = getattr(window, 'current_guide', None)
    editor = getattr(window, 'current_guide_editor', None)
    if guide is None or editor is None or guide.project is not project:
        return None
    if guide_id is not None and guide.id != guide_id:
        return None
    return editor


def _discard_guide_edits(window, project, guide_id=None):
    """Before content is replaced from disk: typed text the guide editor
    hasn't saved yet must not be written over it when the view closes."""
    editor = _shown_guide_editor(window, project, guide_id)
    if editor is not None:
        editor.discard_pending()


_prompting_guides = set()  # (id(project), guide id) with a "guide file changed" dialog open


def check_guide_change(window, project, guide_id):
    """Called when a watched guide file changed on disk. Unless its content
    really changed, nothing happens. Otherwise the guide is reloaded from it,
    after asking only if there are edits here that reloading would lose."""
    key = (id(project), guide_id)
    if key in _prompting_guides or not any(p is project for p in window.open_projects):
        return
    if guide_id not in project.changed_guide_files():
        return
    editor = _shown_guide_editor(window, project, guide_id)
    unsaved = project.is_dirty(guide_id) or (editor is not None and editor.has_pending_edits())
    guide = project.get_guide(guide_id)
    name = guide.name if guide else guide_id
    if unsaved:
        _prompting_guides.add(key)
        try:
            box = QMessageBox(window)
            box.setIcon(QMessageBox.Warning)
            box.setWindowTitle(tr("DLG_GUIDE_FILE_CHANGED"))
            box.setText(tr("MSG_GUIDE_FILE_CHANGED_UNSAVED").format(
                name=name, path=project.guide_file_paths().get(guide_id, '')))
            reload_btn = box.addButton(tr("BTN_RELOAD_FROM_DISK"), QMessageBox.DestructiveRole)
            keep_btn = box.addButton(tr("BTN_KEEP_MY_VERSION"), QMessageBox.RejectRole)
            box.setDefaultButton(keep_btn)
            box.setEscapeButton(keep_btn)
            box.exec()
            if box.clickedButton() is not reload_btn:
                try:
                    project.acknowledge_guide_file(guide_id)
                except OSError:
                    pass
                window.status_bar.showMessage(tr("STATUS_KEPT_OWN_VERSION").format(name=name), 5000)
                return
        finally:
            _prompting_guides.discard(key)

    _discard_guide_edits(window, project, guide_id)
    project.reload_guide(guide_id)
    window.file_browser.refresh()
    if editor is not None:
        window.nav.refresh_current()
    window.cloud.element_saved(project, 'guides', guide_id)
    window.status_bar.showMessage(tr("STATUS_GUIDE_RELOADED").format(name=name), 5000)


def _rebuild_views(window, project, full=True):
    """Editors and the preview hold cards from before a project's data was
    replaced, which now belong to no project: put fresh ones in their place.
    `full` rebuilds the tree from scratch (collapsing it); otherwise it's
    synced in place, which works when the project's node ids didn't change."""
    showing = window.active_project is project
    if showing:
        from shoggoth.ui.main_window import views
        window.file_watcher.clear_files()
        views.clear_editor(window)
        window.current_card = None
        window.current_editor = None
        window.current_guide = None
        window.current_guide_editor = None
    if full:
        window.file_browser.rebuild()
    else:
        window.file_browser.refresh()
    if showing:
        window.nav.refresh_current()


def parent_changed(window, project):
    """The project a modification applies to changed on disk (e.g. it was
    saved in its own tab): apply the modification, unsaved changes included,
    to the new version of it. Events that don't change its content (e.g.
    saving the parent without edits) are ignored."""
    if not (project.parent.has_external_changes() or project.parent.changed_guide_files()):
        return
    try:
        project.refresh_parent()
    except Exception as e:
        # e.g. a half-written file; the next change event retries
        print(f"Could not re-read {project.parent_path}: {e}")
        return
    _rebuild_views(window, project, full=False)
    window.status_bar.showMessage(tr("STATUS_PARENT_UPDATED").format(name=project['name']), 5000)


def save_current(window):
    """Save only the current card"""
    if not window.current_card:
        return

    try:
        window.current_card.save()
        # Note: Card.save() already clears dirty flags and updates tree node
        window.status_bar.showMessage(tr("STATUS_SAVED_NAME").format(name=window.current_card.name), 3000)
    except Exception as e:
        QMessageBox.critical(window, tr("DLG_SAVE_ERROR"), tr("ERR_SAVE_CARD").format(error=e))


def gather_images(window, update=False):
    """Gather all images from the project"""
    if not window.active_project:
        QMessageBox.warning(window, tr("DLG_ERROR"), tr("MSG_NO_PROJECT_OPEN"))
        return

    try:
        window.active_project.gather_images(update=update)
        if update:
            # the open editor still holds the old paths
            window.refresh_tree()
            window.nav.refresh_current()
        action = tr("ACTION_GATHERED_UPDATED") if update else tr("ACTION_GATHERED")
        window.status_bar.showMessage(tr("STATUS_IMAGES_ACTION").format(action=action))
        QMessageBox.information(window, tr("DLG_SUCCESS"), tr("MSG_IMAGES_SUCCESS").format(action=action))
    except Exception as e:
        QMessageBox.critical(window, tr("DLG_ERROR"), tr("ERR_GATHER_IMAGES").format(error=e))


# ── Project menu template actions ─────────────────────────────────────────

def _require_project(window):
    """Warn and return None if no project is open; else return the active project."""
    if not window.active_project:
        QMessageBox.warning(window, tr("DLG_ERROR"), tr("MSG_NO_PROJECT_OPEN"))
        return None
    return window.active_project


def _require_structural_project(window):
    """Like _require_project, for actions that add or remove cards, sets or
    guides -- which a modification can't do (it only changes what its parent
    has)."""
    project = _require_project(window)
    if project is not None and project.is_modification:
        QMessageBox.information(window, tr("DLG_MODIFICATION"), tr("MSG_MODIFICATION_NO_STRUCTURE"))
        return None
    return project


def _get_text_input(window, title, label, default=""):
    text, ok = QInputDialog.getText(window, title, label, text=default)
    return text, ok


def auto_enumerate(window):
    """Assign card numbers across the project"""
    project = _require_project(window)
    if not project:
        return
    project.assign_card_numbers()
    # The preview re-renders via the change listener; the open card editor's
    # number fields need reloading by hand.
    from shoggoth.ui.card_editor import CardEditor
    if isinstance(window.current_editor, CardEditor):
        window.current_editor.load_card()
    window.status_bar.showMessage(tr("STATUS_PROJECT_ENUMERATED"))


def open_transfer_cards_dialog(window):
    """Open the Transfer Cards dialog, pre-filled from the tree's current
    multi-selection (if any cards are selected) in the active project."""
    project = _require_project(window)
    if not project:
        return

    from PySide6.QtCore import Qt
    selected = []
    for item in window.file_browser.tree.selectedItems():
        data = item.data(0, Qt.UserRole)
        if data and data.get('type') == 'card':
            selected.append(data.get('data'))

    from shoggoth.ui.transfer_dialog import TransferCardsDialog
    dialog = TransferCardsDialog(window, source_project=project, selected_cards=selected)
    dialog.exec()


def add_encounter_set(window):
    project = _require_structural_project(window)
    if not project:
        return
    name, ok = QInputDialog.getText(window, tr("DLG_NEW_ENCOUNTER_SET"), tr("MSG_ENTER_ENCOUNTER_SET"))
    if ok and name:
        project.add_encounter_set(name)
        window.refresh_tree()


def add_guide(window):
    """Add a guide to the project"""
    project = _require_structural_project(window)
    if not project:
        return
    from shoggoth.ui.dialogs import NewGuideDialog
    dialog = NewGuideDialog(project.folder, parent=window)
    if dialog.exec() != NewGuideDialog.Accepted:
        return
    name, file_path = dialog.get_result()
    project.add_guide(name=name, file_location=file_path)
    window.file_browser.refresh()
    window.status_bar.showMessage(tr("STATUS_GUIDE_ADDED"))


def add_scenario_template(window):
    """Add a scenario template"""
    project = _require_structural_project(window)
    if not project:
        return
    name, ok = _get_text_input(window, tr("DLG_SCENARIO_NAME"), tr("MSG_ENTER_SCENARIO"), tr("PLACEHOLDER_SCENARIO"))
    if ok and name:
        project.create_scenario(name)
        window.file_browser.refresh()
        window.status_bar.showMessage(tr("STATUS_SCENARIO_CREATED").format(name=name))
        telemetry.record_template_created('scenario')


def add_campaign_template(window):
    """Add a campaign template"""
    project = _require_structural_project(window)
    if not project:
        return
    project.create_campaign()
    window.file_browser.refresh()
    window.status_bar.showMessage(tr("STATUS_CAMPAIGN_CREATED"))
    telemetry.record_template_created('campaign')


def add_investigator_template(window):
    """Add an investigator template"""
    project = _require_structural_project(window)
    if not project:
        return
    name, ok = _get_text_input(window, tr("DLG_INVESTIGATOR_NAME"), tr("MSG_ENTER_INVESTIGATOR"), tr("PLACEHOLDER_ROLAN"))
    if ok and name:
        project.add_investigator_set(name)
        window.file_browser.refresh()
        window.status_bar.showMessage(tr("STATUS_INVESTIGATOR_CREATED").format(name=name))
        telemetry.record_template_created('investigator')


def add_investigator_project_template(window):
    """Add an investigator project template"""
    project = _require_structural_project(window)
    if not project:
        return
    project.create_player_project()
    window.file_browser.refresh()
    window.status_bar.showMessage(tr("STATUS_PROJECT_CREATED"))
    telemetry.record_template_created('investigator_project')


# ── Modification projects ─────────────────────────────────────────────────

def new_modification_dialog(window):
    """Create a modification (e.g. a translation) of the active project in a
    file of its own, and open it. The active project isn't changed."""
    parent = window.active_project
    if not parent:
        QMessageBox.information(window, tr("DLG_NEW_MODIFICATION"), tr("MSG_OPEN_PROJECT_FIRST_MODIFICATION"))
        return
    if parent.is_modification:
        # Build on the same original rather than stacking modifications
        parent = parent.parent

    from shoggoth.ui.dialogs import NewModificationDialog
    dialog = NewModificationDialog(window, parent)
    if not dialog.exec():
        return
    language, file_path, populate_with = dialog.result_values()

    for project in window.open_projects:
        if path_key(project.file_path) == path_key(file_path):
            QMessageBox.warning(window, tr("DLG_ERROR"), tr("MSG_SAVE_AS_ALREADY_OPEN").format(path=file_path))
            return

    from shoggoth.modification import ModificationProject
    try:
        ModificationProject.create(file_path, parent.file_path, language=language or None,
                                   populate_with=populate_with)
    except Exception as e:
        QMessageBox.critical(window, tr("DLG_ERROR"), tr("ERR_OPEN_PROJECT").format(error=e))
        return
    open_project(window, file_path)


def open_modification_dialog(window):
    """Open a modification: one of the translations older Shoggoth versions
    registered in the active project, or any file picked from disk."""
    registered = window.active_project.translations if window.active_project else {}
    if registered:
        browse = tr("OPT_BROWSE")
        choices = [f"{lang}  ({path.name})" for lang, path in registered.items()] + [browse]
        choice, ok = QInputDialog.getItem(
            window, tr("DLG_OPEN_MODIFICATION"), tr("MSG_CHOOSE_MODIFICATION"), choices, 0, False)
        if not ok:
            return
        if choice != browse:
            open_project(window, str(registered[choice.split("  ")[0]]))
            return
    open_project_dialog(window)
