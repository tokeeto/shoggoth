"""
The UI around freezing a project (shoggoth/freeze.py has the logic):
Project -> Freeze Project / Unfreeze Project, and the notice shown when a
project is opened with something other than what it requires.
"""
import logging
import subprocess
import threading

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import QMessageBox, QProgressDialog

from shoggoth import freeze
from shoggoth.i18n import tr

logger = logging.getLogger('shoggoth')


def _size(num_bytes):
    return f'{num_bytes / 1024 ** 3:.1f} GB' if num_bytes >= 1024 ** 3 else f'{num_bytes / 1024 ** 2:.0f} MB'


class _FreezeJob(QObject):
    """ Runs freeze.freeze off the UI thread. """
    progress = Signal(int)          # percent
    finished = Signal(object)       # None, or the exception

    def __init__(self, project, parent=None):
        super().__init__(parent)
        self.project = project

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        try:
            freeze.freeze(self.project, lambda done, total: self.progress.emit(int(done * 100 / max(total, 1))))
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
