"""
The UI around freezing a project (shoggoth/freeze.py has the logic):
Project -> Freeze Project / Unfreeze Project, and the notice shown when a
project is opened with something other than what it requires.
"""
import logging
import subprocess
import threading
from pathlib import Path

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import QFileDialog, QMessageBox, QProgressDialog

from shoggoth import freeze
from shoggoth.i18n import tr

logger = logging.getLogger('shoggoth')


def _size(num_bytes):
    return f'{num_bytes / 1024 ** 3:.1f} GB' if num_bytes >= 1024 ** 3 else f'{num_bytes / 1024 ** 2:.0f} MB'


class _FreezeJob(QObject):
    """ Runs freeze.freeze (or another function taking a progress callback
        last) off the UI thread. """
    progress = Signal(int)          # percent
    finished = Signal(object)       # None, or the exception
    result = None

    def __init__(self, project, parent=None, function=None, args=()):
        super().__init__(parent)
        self.project = project
        self.function = function or freeze.freeze
        self.args = args

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        def progress(done, total):
            self.progress.emit(int(done * 100 / max(total, 1)))
        try:
            self.result = self.function(self.project, *self.args, progress)
        except Exception as e:
            logger.exception('freezing the project failed')
            self.finished.emit(e)
        else:
            self.finished.emit(None)


def freeze_project(window):
    """ Project -> Freeze Project """
    project = window.active_project
    if not project:
        QMessageBox.warning(window, tr("DLG_ERROR"), tr("MSG_NO_PROJECT_OPEN"))
        return
    try:
        freeze.check_can_freeze(project)
    except freeze.FreezeError as e:
        QMessageBox.warning(window, tr("Freeze Project"), str(e))
        return

    current = freeze.environment()
    folder = freeze.frozen_folder(project)
    text = tr(
        "Freezing records the Shoggoth version ({version}) and asset pack ({commit}) this project is made with, "
        "and copies them into\n{folder}\n\nFrom then on the project keeps rendering with those files, whatever "
        "updates Shoggoth receives. This copies about {size} and saves the project."
    ).format(version=current['shoggoth'], commit=(current['assets']['commit'] or '?')[:7],
             folder=folder, size=_size(freeze.copy_size()))
    if folder.exists():
        text += '\n\n' + tr("The frozen files already in that folder will be replaced.")
    if QMessageBox.question(window, tr("Freeze Project"), text,
                            QMessageBox.Ok | QMessageBox.Cancel, QMessageBox.Ok) != QMessageBox.Ok:
        return

    dialog = QProgressDialog(tr("Copying Shoggoth and its assets into the project folder..."), None, 0, 100, window)
    dialog.setWindowTitle(tr("Freeze Project"))
    dialog.setWindowModality(Qt.WindowModal)
    dialog.setMinimumDuration(0)
    dialog.setValue(0)

    job = _FreezeJob(project, window)

    def done(error):
        dialog.close()
        job.deleteLater()
        if error is not None:
            QMessageBox.critical(window, tr("Freeze Project"), str(error))
            return
        window.file_browser.refresh()
        QMessageBox.information(window, tr("Freeze Project"), tr(
            "The project is frozen. To work on it with the frozen files, start Shoggoth from\n{folder}\n"
            "or open the project and choose to restart with its frozen files."
        ).format(folder=folder))

    job.progress.connect(dialog.setValue)
    job.finished.connect(done)
    job.start()


def freeze_copy_project(window):
    """ Project -> Freeze a Copy: the project (its whole folder), plus
        Shoggoth and its assets, copied into a new folder and frozen there.
        The open project stays as it is. """
    project = window.active_project
    if not project:
        QMessageBox.warning(window, tr("DLG_ERROR"), tr("MSG_NO_PROJECT_OPEN"))
        return
    title = tr("Freeze a Copy")
    if project.has_unsaved_changes():
        if QMessageBox.question(window, title, tr("Save the project first? The copy is made from the saved file."),
                                QMessageBox.Save | QMessageBox.Cancel, QMessageBox.Save) != QMessageBox.Save:
            return
        from shoggoth.ui.main_window import projects
        projects.save_changes(window, project)
        if project.has_unsaved_changes():
            return  # saving failed (and said so)
    destination = QFileDialog.getExistingDirectory(window, tr("Choose a new, empty folder for the frozen copy"),
                                                   str(Path(project.folder).parent))
    if not destination:
        return
    try:
        freeze.check_can_freeze_copy(project, destination)
    except freeze.FreezeError as e:
        QMessageBox.warning(window, title, str(e))
        return

    current = freeze.environment()
    project_size, shoggoth_size = freeze.copy_project_size(project), freeze.copy_size()
    text = tr(
        "This copies the project's folder ({project_size}) into\n{folder}\ntogether with Shoggoth {version} and "
        "its asset pack ({commit}, {shoggoth_size}), and freezes the copy: it keeps rendering exactly as it does "
        "today, whatever updates Shoggoth receives. Files the project uses from outside its folder are copied "
        "too. The project you have open isn't changed."
    ).format(project_size=_size(project_size), folder=destination, version=current['shoggoth'],
             commit=(current['assets']['commit'] or '?')[:7], shoggoth_size=_size(shoggoth_size))
    if QMessageBox.question(window, title, text, QMessageBox.Ok | QMessageBox.Cancel,
                            QMessageBox.Ok) != QMessageBox.Ok:
        return

    dialog = QProgressDialog(tr("Copying the project, Shoggoth and its assets..."), None, 0, 100, window)
    dialog.setWindowTitle(title)
    dialog.setWindowModality(Qt.WindowModal)
    dialog.setMinimumDuration(0)
    dialog.setValue(0)

    job = _FreezeJob(project, window, function=freeze.freeze_copy, args=(destination,))

    def done(error):
        dialog.close()
        job.deleteLater()
        if error is not None:
            QMessageBox.critical(window, title, str(error))
            return
        box = QMessageBox(window)
        box.setIcon(QMessageBox.Information)
        box.setWindowTitle(title)
        box.setText(tr("The frozen copy is in\n{folder}").format(folder=destination))
        open_copy = box.addButton(tr("Open the copy"), QMessageBox.AcceptRole)
        box.addButton(QMessageBox.Close)
        box.exec()
        if box.clickedButton() is open_copy:
            # a separate Shoggoth: this one can't switch to the copy's assets
            subprocess.Popen(freeze.launch_command_for(job.result))

    job.progress.connect(dialog.setValue)
    job.finished.connect(done)
    job.start()


def unfreeze_project(window):
    """ Project -> Unfreeze Project """
    project = window.active_project
    if not project or not (project.is_frozen or freeze.has_frozen_folder(project)):
        QMessageBox.information(window, tr("Unfreeze Project"), tr("This project isn't frozen."))
        return
    box = QMessageBox(window)
    box.setIcon(QMessageBox.Question)
    box.setWindowTitle(tr("Unfreeze Project"))
    box.setText(tr(
        "The project will follow your installed Shoggoth and its asset updates again. "
        "What it was made with stays recorded in the project."))
    keep = box.addButton(tr("Unfreeze, keep the frozen files"), QMessageBox.AcceptRole)
    delete = box.addButton(tr("Unfreeze and delete the frozen files"), QMessageBox.DestructiveRole)
    box.addButton(QMessageBox.Cancel)
    box.setDefaultButton(keep)
    box.exec()
    if box.clickedButton() not in (keep, delete):
        return
    try:
        freeze.unfreeze(project, delete_files=box.clickedButton() is delete)
    except Exception as e:
        QMessageBox.critical(window, tr("Unfreeze Project"), str(e))
        return
    window.file_browser.refresh()
    window.status_bar.showMessage(tr("Project unfrozen"), 5000)


def notice_on_open(window, project):
    """ Tells the user when a just-opened project isn't being shown with what
        it requires. A frozen project gets a dialog offering to restart with
        its own files; anything else only a status bar message.
    """
    if freeze.has_frozen_folder(project) and project.is_frozen and not freeze.uses_frozen_folder(project):
        box = QMessageBox(window)
        box.setIcon(QMessageBox.Information)
        box.setWindowTitle(tr("Frozen project"))
        box.setText(tr(
            "\"{name}\" is frozen: it keeps its own copy of Shoggoth's assets so its cards don't change. "
            "Right now it is shown with your installed assets instead."
        ).format(name=project.name))
        restart = box.addButton(tr("Restart with its frozen files"), QMessageBox.AcceptRole)
        box.addButton(tr("Continue anyway"), QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is restart:
            restart_with_frozen_files(window, project)
        return
    found = freeze.mismatches(project)
    if found:
        message = tr("\"{name}\" was {details}; its cards may look different here.").format(
            name=project.name, details=' and '.join(found))
        logger.warning(message)
        window.status_bar.showMessage(message, 15000)


def restart_with_frozen_files(window, project):
    """ Closes this Shoggoth (asking about unsaved changes as usual) and starts
        the project with its frozen files.
    """
    command = freeze.launch_command(project)
    if not window.close():
        return
    subprocess.Popen(command)
