"""
Qt UI layer for Shoggoth update checking and dialogs.

Imports core logic from updater.py; this module should only be imported
in UI/Qt contexts (not from tool.py CLI paths).
"""
import sys
import json
import shutil
import logging
import threading
import requests
import tempfile
import subprocess
import platform
import zipfile
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QObject, Signal, QProcess, Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QFormLayout,
    QLabel, QPushButton, QTextBrowser, QProgressBar,
    QPlainTextEdit, QMessageBox, QApplication
)
from shoggoth import files
from shoggoth.files import root_dir
from shoggoth.i18n import tr
from shoggoth.updater import (
    InstallationType, VersionInfo,
    get_current_version, detect_installation_type, compare_versions,
    GITHUB_RELEASES_LIST_URL, PYPI_API_URL,
    download_full_assets, reset_assets, AssetFilesFailed, ASSET_BRANCH,
    check_asset_update, apply_asset_update,
)
from shoggoth.files import asset_dir

logger = logging.getLogger(__name__)

GITHUB_RELEASES_URL = "https://github.com/tokeeto/shoggoth/releases/latest"


def _file_list(paths, limit=15):
    shown = "\n".join(f"  \u2022 {p}" for p in paths[:limit])
    if len(paths) > limit:
        shown += "\n  " + tr("MSG_ASSET_UPDATE_MORE_FILES").format(count=len(paths) - limit)
    return shown


class BackgroundAssetUpdater(QObject):
    """Keeps the asset pack current while the app runs, silently when all goes well.

    The check and the download run on worker threads. If the update would
    overwrite files the user changed, the user is asked first (on the main
    thread); declining postpones those files to the next launch, where they're
    asked again. Files that still fail after the updater's retries are
    reported. `window.on_assets_updated()` runs whenever files changed.
    """

    _confirm_needed = Signal(object)  # AssetUpdatePlan
    _finished = Signal(object)        # AssetUpdateResult, or an error string

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        # connected before any thread starts, so no emit can be missed
        self._confirm_needed.connect(self._ask_about_modified)
        self._finished.connect(self._on_finished)

    def start(self):
        threading.Thread(target=self._check, daemon=True).start()

    def _check(self):
        try:
            plan = check_asset_update()
        except Exception as exc:
            logger.warning(f"Background asset update failed: {exc}")
            self._finished.emit(str(exc))
            return
        if plan is None:
            return
        if plan.modified:
            self._confirm_needed.emit(plan)
        else:
            self._apply(plan, False)

    def _apply(self, plan, overwrite_modified):
        try:
            result = apply_asset_update(plan, overwrite_modified)
        except Exception as exc:
            logger.warning(f"Background asset update failed: {exc}")
            self._finished.emit(str(exc))
            return
        self._finished.emit(result)

    def _ask_about_modified(self, plan):
        answer = QMessageBox.question(
            self.window,
            tr("DLG_ASSET_UPDATE_MODIFIED"),
            tr("MSG_ASSET_UPDATE_MODIFIED").format(files=_file_list(plan.modified), folder=asset_dir),
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        overwrite = answer == QMessageBox.Yes
        threading.Thread(target=self._apply, args=(plan, overwrite), daemon=True).start()

    def _on_finished(self, result):
        if isinstance(result, str):
            QMessageBox.warning(self.window, tr("DLG_ASSET_UPDATE_FAILED"),
                                tr("MSG_ASSET_UPDATE_ERROR").format(error=result))
            return
        if result.changed:
            self.window.on_assets_updated()
        if result.failed:
            QMessageBox.warning(self.window, tr("DLG_ASSET_UPDATE_FAILED"),
                                tr("MSG_ASSET_UPDATE_FAILED").format(files=_file_list(result.failed)))


class FirstRunDownloadDialog(QDialog):
    """Shown on first launch when no asset pack is present.

    Explains what is being downloaded, shows live progress, and offers a
    Restart button once the download completes so the app can reload all
    assets (translations, drop-down lists, etc.).
    """

    _progress_signal = Signal(int, int)   # downloaded_bytes, total_bytes
    _complete_signal = Signal()
    _partial_signal = Signal(list)        # paths that could not be written
    _error_signal = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("DLG_FIRST_RUN_DOWNLOAD"))
        self.setMinimumWidth(520)
        self.setModal(True)
        # Prevent accidental close via the window X button while downloading
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowCloseButtonHint)

        self._setup_ui()
        self._progress_signal.connect(self._on_progress)
        self._complete_signal.connect(self._on_complete)
        self._partial_signal.connect(self._on_partial)
        self._error_signal.connect(self._on_error)

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(12)

        title = QLabel(tr("MSG_FIRST_RUN_TITLE"))
        title.setStyleSheet("font-size: 13pt; font-weight: bold;")
        title.setWordWrap(True)
        layout.addWidget(title)

        info = QLabel(tr("MSG_FIRST_RUN_INFO"))
        info.setWordWrap(True)
        layout.addWidget(info)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 0)   # indeterminate until we know total size
        layout.addWidget(self.progress_bar)

        self.status_label = QLabel(tr("MSG_FIRST_RUN_CONNECTING"))
        self.status_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.status_label)

        layout.addStretch()

        btn_row = QHBoxLayout()
        btn_row.addStretch()

        self.continue_btn = QPushButton(tr("BTN_CONTINUE_SHOGGOTH"))
        self.continue_btn.setVisible(False)
        self.continue_btn.clicked.connect(self.accept)
        btn_row.addWidget(self.continue_btn)

        layout.addLayout(btn_row)

    # ------------------------------------------------------------------
    # Public API

    def start_download(self):
        """Kick off the background download thread."""
        thread = threading.Thread(target=self._download, daemon=True)
        thread.start()

    # ------------------------------------------------------------------
    # Background thread

    def _download(self):
        try:
            # records the pack in the state file itself (commit read from the archive)
            download_full_assets(
                branch=ASSET_BRANCH,
                progress_callback=lambda dl, total: self._progress_signal.emit(dl, total),
            )
            self._complete_signal.emit()
        except AssetFilesFailed as exc:
            # The pack is installed and recorded; the few failed files are
            # retried by the background update. Don't lock the user out.
            logger.error(f"First-run asset download: {exc}")
            self._partial_signal.emit(exc.failed)
        except Exception as exc:
            logger.exception("First-run asset download failed")
            self._error_signal.emit(str(exc))

    # ------------------------------------------------------------------
    # Slot handlers (main thread)

    def _on_progress(self, downloaded: int, total: int):
        if total > 0:
            self.progress_bar.setRange(0, 100)
            percent = min(100, int(downloaded * 100 / total))
            self.progress_bar.setValue(percent)
            mb_dl = downloaded / (1024 * 1024)
            mb_tot = total / (1024 * 1024)
            self.status_label.setText(
                tr("MSG_FIRST_RUN_PROGRESS").format(downloaded=f"{mb_dl:.0f}", total=f"{mb_tot:.0f}")
            )
        else:
            mb_dl = downloaded / (1024 * 1024)
            self.status_label.setText(
                tr("MSG_FIRST_RUN_DOWNLOADING").format(downloaded=f"{mb_dl:.0f}")
            )

    def _on_complete(self):
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(100)
        self.status_label.setText(tr("MSG_FIRST_RUN_COMPLETE"))
        self.continue_btn.setVisible(True)
        # Re-enable the close button now that we're done
        self.setWindowFlags(self.windowFlags() | Qt.WindowCloseButtonHint)
        self.show()

    def _on_partial(self, failed: list):
        self._on_complete()
        self.status_label.setWordWrap(True)
        self.status_label.setText(tr("MSG_ASSET_UPDATE_FAILED").format(files=_file_list(failed)))

    def _on_error(self, error: str):
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.status_label.setText(tr("MSG_FIRST_RUN_ERROR").format(error=error))
        self.setWindowFlags(self.windowFlags() | Qt.WindowCloseButtonHint)
        self.show()


class ResetAssetsDialog(QDialog):
    """Progress dialog for a forced full asset re-download."""

    _progress_signal = Signal(int, int)
    _complete_signal = Signal()
    _error_signal = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("DLG_RESET_ASSETS"))
        self.setMinimumWidth(520)
        self.setModal(True)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowCloseButtonHint)

        self._setup_ui()
        self._progress_signal.connect(self._on_progress)
        self._complete_signal.connect(self._on_complete)
        self._error_signal.connect(self._on_error)

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(12)

        title = QLabel(tr("MSG_RESET_ASSETS_TITLE"))
        title.setStyleSheet("font-size: 13pt; font-weight: bold;")
        title.setWordWrap(True)
        layout.addWidget(title)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 0)
        layout.addWidget(self.progress_bar)

        self.status_label = QLabel(tr("MSG_FIRST_RUN_CONNECTING"))
        self.status_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.status_label)

        layout.addStretch()

        btn_row = QHBoxLayout()
        btn_row.addStretch()

        self.close_btn = QPushButton(tr("BTN_CLOSE"))
        self.close_btn.setVisible(False)
        self.close_btn.clicked.connect(self.accept)
        btn_row.addWidget(self.close_btn)

        layout.addLayout(btn_row)

    def start_reset(self):
        thread = threading.Thread(target=self._do_reset, daemon=True)
        thread.start()

    def _do_reset(self):
        try:
            reset_assets(
                progress_callback=lambda dl, total: self._progress_signal.emit(dl, total),
            )
            self._complete_signal.emit()
        except Exception as exc:
            logger.exception("Asset reset failed")
            self._error_signal.emit(str(exc))

    def _on_progress(self, downloaded: int, total: int):
        if total > 0:
            self.progress_bar.setRange(0, 100)
            percent = min(100, int(downloaded * 100 / total))
            self.progress_bar.setValue(percent)
            mb_dl = downloaded / (1024 * 1024)
            mb_tot = total / (1024 * 1024)
            self.status_label.setText(
                tr("MSG_FIRST_RUN_PROGRESS").format(downloaded=f"{mb_dl:.0f}", total=f"{mb_tot:.0f}")
            )
        else:
            mb_dl = downloaded / (1024 * 1024)
            self.status_label.setText(
                tr("MSG_FIRST_RUN_DOWNLOADING").format(downloaded=f"{mb_dl:.0f}")
            )

    def _on_complete(self):
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(100)
        self.status_label.setText(tr("MSG_RESET_ASSETS_COMPLETE"))
        self.setWindowFlags(self.windowFlags() | Qt.WindowCloseButtonHint)
        self.close_btn.setVisible(True)
        self.show()

    def _on_error(self, error: str):
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.status_label.setText(tr("MSG_FIRST_RUN_ERROR").format(error=error))
        self.setWindowFlags(self.windowFlags() | Qt.WindowCloseButtonHint)
        self.close_btn.setVisible(True)
        self.show()


class UpdateChecker(QObject):
    """Background update checker with thread-safe signals"""

    update_available = Signal(object)  # VersionInfo
    check_complete = Signal(bool)      # has_update
    check_failed = Signal(str)         # error message

    def __init__(self, parent=None):
        super().__init__(parent)
        self.current_version = get_current_version()
        self.installation_type = detect_installation_type()

    def check_for_updates(self):
        """Start background update check (spawns thread)"""
        thread = threading.Thread(target=self._do_check, daemon=True)
        thread.start()

    def _do_check(self):
        """Perform the actual update check (runs in background thread)"""
        try:
            if self.installation_type == InstallationType.BINARY:
                version_info = self._check_github_releases()
            else:
                version_info = self._check_pypi()

            if version_info and compare_versions(self.current_version, version_info.version):
                self.update_available.emit(version_info)
                self.check_complete.emit(True)
            else:
                self.check_complete.emit(False)
        except Exception as e:
            logger.warning(f"Update check failed: {e}")
            self.check_failed.emit(str(e))

    def _check_pypi(self) -> Optional[VersionInfo]:
        """Query PyPI JSON API for latest version"""
        try:
            response = requests.get(
                PYPI_API_URL,
                headers={'Accept': 'application/json', 'User-Agent': 'Shoggoth-Updater'}
            )
            data = response.json()
            info = data.get('info', {})
            return VersionInfo(
                version=info.get('version', ''),
                release_notes=info.get('summary', ''),
            )
        except Exception as e:
            logger.warning(f"PyPI check failed: {e}")
            raise

    def _check_github_releases(self) -> Optional[VersionInfo]:
        """Query GitHub Releases API for the latest version, aggregating patch
        notes for every published release newer than the installed version
        (newest first) so the update dialog shows the full changelog, not
        just the newest entry."""
        try:
            response = requests.get(
                GITHUB_RELEASES_LIST_URL,
                headers={'Accept': 'application/vnd.github.v3+json', 'User-Agent': 'Shoggoth-Updater'}
            )
            response.raise_for_status()
            releases = response.json()

            # The API returns releases newest-first already; keep that order.
            newer_releases = [
                r for r in releases
                if not r.get('draft') and not r.get('prerelease')
                and compare_versions(self.current_version, r.get('tag_name', '').lstrip('v'))
            ]
            if not newer_releases:
                return None

            notes_parts = []
            for r in newer_releases:
                version = r.get('tag_name', '').lstrip('v')
                body = (r.get('body') or '').strip()
                notes_parts.append(f"## {version}\n\n{body}" if body else f"## {version}")
            combined_notes = "\n\n---\n\n".join(notes_parts)

            latest = newer_releases[0]
            download_url = None
            assets = latest.get('assets', [])
            system = platform.system().lower()
            machine = platform.machine().lower()

            for asset in assets:
                name = asset.get('name', '').lower()
                if system == 'windows' and 'win' in name:
                    download_url = asset.get('browser_download_url')
                    break
                elif system == 'darwin':
                    if machine == 'arm64' and 'mac' in name and 'intel' not in name:
                        download_url = asset.get('browser_download_url')
                        break
                    elif machine != 'arm64' and 'mac-intel' in name:
                        download_url = asset.get('browser_download_url')
                        break

            return VersionInfo(
                version=latest.get('tag_name', '').lstrip('v'),
                download_url=download_url,
                release_notes=combined_notes,
                published_at=latest.get('published_at', ''),
            )
        except Exception as e:
            logger.warning(f"GitHub check failed: {e}")
            raise


class UpdateDialog(QDialog):
    """Dialog shown when an update is available"""

    UPDATE_NOW = 1
    NOT_NOW = 2
    SKIP_VERSION = 3
    MANUAL_DOWNLOAD = 4

    def __init__(self, version_info: VersionInfo, current_version: str, parent=None):
        super().__init__(parent)
        self.version_info = version_info
        self.current_version = current_version
        self.result_action = self.NOT_NOW

        self.setWindowTitle(tr("DLG_UPDATE_AVAILABLE"))
        self.setMinimumWidth(500)
        self.setMinimumHeight(300)

        self.setup_ui()

    def setup_ui(self):
        layout = QVBoxLayout()

        header = QLabel(tr("MSG_NEW_VERSION_AVAILABLE"))
        header.setStyleSheet("font-size: 14pt; font-weight: bold; margin-bottom: 10px;")
        layout.addWidget(header)

        version_layout = QFormLayout()
        version_layout.addRow(tr("LABEL_CURRENT_VERSION"), QLabel(self.current_version))
        version_layout.addRow(tr("LABEL_NEW_VERSION"), QLabel(f"<b>{self.version_info.version}</b>"))
        layout.addLayout(version_layout)

        if self.version_info.release_notes:
            notes_label = QLabel(tr("LABEL_RELEASE_NOTES"))
            notes_label.setStyleSheet("margin-top: 10px; font-weight: bold;")
            layout.addWidget(notes_label)

            notes_browser = QTextBrowser()
            notes_browser.setMarkdown(self.version_info.release_notes)
            notes_browser.setMaximumHeight(200)
            layout.addWidget(notes_browser)

        layout.addStretch()

        button_layout = QHBoxLayout()

        update_btn = QPushButton(tr("BTN_UPDATE_NOW"))
        update_btn.setDefault(True)
        update_btn.clicked.connect(self._on_update_now)
        button_layout.addWidget(update_btn)

        later_btn = QPushButton(tr("BTN_NOT_NOW"))
        later_btn.clicked.connect(self._on_not_now)
        button_layout.addWidget(later_btn)

        skip_btn = QPushButton(tr("BTN_SKIP_VERSION"))
        skip_btn.clicked.connect(self._on_skip_version)
        button_layout.addWidget(skip_btn)

        manual_btn = QPushButton(tr("BTN_MANUAL_DOWNLOAD"))
        manual_btn.clicked.connect(self._on_manual_download)
        button_layout.addWidget(manual_btn)

        layout.addLayout(button_layout)
        self.setLayout(layout)

    def _on_update_now(self):
        self.result_action = self.UPDATE_NOW
        self.accept()

    def _on_not_now(self):
        self.result_action = self.NOT_NOW
        self.reject()

    def _on_skip_version(self):
        self.result_action = self.SKIP_VERSION
        self.reject()

    def _on_manual_download(self):
        self.result_action = self.MANUAL_DOWNLOAD
        QDesktopServices.openUrl(QUrl(GITHUB_RELEASES_URL))
        self.reject()


class UpdateProgressDialog(QDialog):
    """Shows update download/install progress"""

    # Signals for safe cross-thread UI updates from the download thread
    _download_progress = Signal(int, int, int)  # percent, downloaded_bytes, total_bytes
    _download_complete = Signal()
    _download_error = Signal(str)

    def __init__(self, version_info: VersionInfo, installation_type: InstallationType, parent=None):
        super().__init__(parent)
        self.version_info = version_info
        self.installation_type = installation_type
        self.process = None
        self.download_path = None

        self._download_progress.connect(self._update_download_progress)
        self._download_complete.connect(self._on_download_complete)
        self._download_error.connect(self._on_download_error)

        self.setWindowTitle(tr("DLG_UPDATING"))
        self.setMinimumWidth(500)
        self.setMinimumHeight(300)
        self.setModal(True)

        self.setup_ui()

    def setup_ui(self):
        layout = QVBoxLayout()

        self.status_label = QLabel(tr("MSG_STARTING_UPDATE"))
        self.status_label.setStyleSheet("font-weight: bold;")
        layout.addWidget(self.status_label)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        layout.addWidget(self.progress_bar)

        self.output_log = QPlainTextEdit()
        self.output_log.setReadOnly(True)
        self.output_log.setMaximumHeight(150)
        layout.addWidget(self.output_log)

        layout.addStretch()

        button_layout = QHBoxLayout()
        button_layout.addStretch()

        self.cancel_btn = QPushButton(tr("BTN_CANCEL"))
        self.cancel_btn.clicked.connect(self._on_cancel)
        button_layout.addWidget(self.cancel_btn)

        self.close_btn = QPushButton(tr("BTN_CLOSE"))
        self.close_btn.clicked.connect(self.accept)
        self.close_btn.setVisible(False)
        button_layout.addWidget(self.close_btn)

        layout.addLayout(button_layout)
        self.setLayout(layout)

    def start_update(self):
        if self.installation_type == InstallationType.PYPI:
            self._start_pip_upgrade()
        elif self.installation_type == InstallationType.BINARY:
            self._start_binary_download()

    def _start_pip_upgrade(self):
        self.status_label.setText(tr("MSG_INSTALLING_VIA_PIP"))
        self.progress_bar.setRange(0, 0)

        self.process = QProcess(self)
        self.process.readyReadStandardOutput.connect(self._on_stdout)
        self.process.readyReadStandardError.connect(self._on_stderr)
        self.process.finished.connect(self._on_pip_finished)
        self.process.start(sys.executable, ["-m", "pip", "install", "--upgrade", 'shoggoth'])

    def _on_stdout(self):
        if self.process:
            data = self.process.readAllStandardOutput().data().decode('utf-8', errors='replace')
            self.output_log.appendPlainText(data.strip())

    def _on_stderr(self):
        if self.process:
            data = self.process.readAllStandardError().data().decode('utf-8', errors='replace')
            self.output_log.appendPlainText(data.strip())

    def _on_pip_finished(self, exit_code, exit_status):
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(100)
        self.cancel_btn.setVisible(False)
        self.close_btn.setVisible(True)

        if exit_code == 0:
            self.status_label.setText(tr("MSG_UPDATE_COMPLETE_RESTART"))
            self.output_log.appendPlainText(tr("MSG_UPDATE_SUCCESSFUL"))
        else:
            self.status_label.setText(tr("MSG_UPDATE_FAILED"))
            self.output_log.appendPlainText(tr("MSG_UPDATE_FAILED_CODE").format(code=exit_code))
            self.output_log.appendPlainText(tr("MSG_TRY_MANUAL_PIP"))

    def _start_binary_download(self):
        if not self.version_info.download_url:
            self.status_label.setText(tr("MSG_NO_DOWNLOAD_PLATFORM"))
            self.output_log.appendPlainText(tr("MSG_NO_COMPATIBLE_DOWNLOAD"))
            self.output_log.appendPlainText(tr("MSG_PLEASE_VISIT_URL").format(url=GITHUB_RELEASES_URL))
            self.cancel_btn.setVisible(False)
            self.close_btn.setVisible(True)
            return

        self.status_label.setText(tr("MSG_DOWNLOADING_UPDATE"))
        thread = threading.Thread(target=self._download_binary, daemon=True)
        thread.start()

    def _download_binary(self):
        try:
            url = self.version_info.download_url
            if not url:
                raise ValueError("No download URL")
            filename = url.split('/')[-1]

            temp_dir = Path(tempfile.gettempdir())
            self.download_path = temp_dir / filename

            response = requests.get(url, stream=True, timeout=30)
            response.raise_for_status()

            total_size = int(response.headers.get('content-length', 0))
            downloaded = 0

            with open(self.download_path, 'wb') as f:
                for chunk in response.iter_content(chunk_size=8192):
                    if chunk:
                        f.write(chunk)
                        downloaded += len(chunk)
                        percent = min(100, int(downloaded * 100 / total_size)) if total_size > 0 else 0
                        self._download_progress.emit(percent, downloaded, total_size)

            self._download_complete.emit()

        except Exception as e:
            self._download_error.emit(str(e))

    def _update_download_progress(self, percent, downloaded, total):
        mb_downloaded = downloaded / (1024 * 1024)
        if total > 0:
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(percent)
            mb_total = total / (1024 * 1024)
            self.status_label.setText(tr("MSG_DOWNLOADING_PROGRESS").format(downloaded=f"{mb_downloaded:.1f}", total=f"{mb_total:.1f}"))
        else:
            self.progress_bar.setRange(0, 0)  # indeterminate
            self.status_label.setText(tr("MSG_DOWNLOADING_UPDATE") + f" ({mb_downloaded:.1f} MB)")

    def _on_download_complete(self):
        self.progress_bar.setValue(100)
        self.status_label.setText(tr("MSG_DOWNLOAD_COMPLETE"))
        self.cancel_btn.setVisible(False)
        self.close_btn.setVisible(True)

        self.output_log.appendPlainText(tr("MSG_DOWNLOADED_TO").format(path=self.download_path))
        self.output_log.appendPlainText("\n" + tr("MSG_CLICK_RUN_INSTALLER"))

        run_btn = QPushButton(tr("BTN_RUN_INSTALLER"))
        run_btn.clicked.connect(self._run_installer)
        self.layout().itemAt(self.layout().count() - 1).layout().insertWidget(0, run_btn)

    def _on_download_error(self, error: str):
        self.status_label.setText(tr("MSG_DOWNLOAD_FAILED"))
        self.output_log.appendPlainText(tr("MSG_ERROR_DETAIL").format(error=error))
        self.output_log.appendPlainText(tr("MSG_DOWNLOAD_MANUALLY"))
        self.output_log.appendPlainText(GITHUB_RELEASES_URL)
        self.cancel_btn.setVisible(False)
        self.close_btn.setVisible(True)

    def _run_installer(self):
        if not self.download_path or not self.download_path.exists():
            return
        try:
            if sys.platform == 'win32' and getattr(sys, 'frozen', False):
                # A running exe can't overwrite its own files, so the swap happens
                # out-of-process: stage the new build, hand off to the companion
                # ShoggothLauncher.exe (ships alongside Shoggoth.exe, see
                # shoggoth/launcher.py), then quit so it can finish the job once we've
                # released our file locks.
                self._stage_windows_update()
                QApplication.quit()
            elif sys.platform == 'win32':
                import os
                os.startfile(str(self.download_path))
            elif sys.platform == 'darwin':
                subprocess.Popen(['open', str(self.download_path)])
            else:
                self.download_path.chmod(self.download_path.stat().st_mode | 0o111)
                subprocess.Popen([str(self.download_path)])
                QApplication.quit()
        except Exception as e:
            QMessageBox.critical(
                self,
                tr("DLG_ERROR"),
                f"{tr('ERR_UPDATE_OCCURRED')}:\n{e}\n\n{tr('MSG_DOWNLOAD_MANUALLY_FROM')}\n{self.download_path}"
            )

    def _stage_windows_update(self):
        """Extract the downloaded release zip and write the handoff marker that
        ShoggothLauncher.exe reads to perform the actual install (see
        shoggoth/launcher.py for the full contract)."""
        current_exe = Path(sys.executable)
        install_dir = current_exe.parent
        exe_name = current_exe.name

        staging_root = root_dir / "pending_update" / self.version_info.version
        if staging_root.exists():
            shutil.rmtree(staging_root, ignore_errors=True)
        staging_root.mkdir(parents=True, exist_ok=True)

        with zipfile.ZipFile(self.download_path) as zf:
            zf.extractall(staging_root)

        # The release zip is a folder tree (onedir build); find wherever the exe
        # ended up rather than assuming a fixed nesting depth.
        staging_dir = next((p.parent for p in staging_root.rglob(exe_name)), None)
        if staging_dir is None:
            raise RuntimeError(f"No {exe_name} found inside {self.download_path.name}")

        launcher = install_dir / "ShoggothLauncher.exe"
        if not launcher.exists():
            raise RuntimeError(
                f"{launcher.name} not found next to {exe_name}. "
                "Reinstall Shoggoth from the latest release to enable in-app updates."
            )

        marker = {
            "staging_dir": str(staging_dir),
            "install_dir": str(install_dir),
            "exe_name": exe_name,
            "version": self.version_info.version,
        }
        (root_dir / "pending_update.json").write_text(json.dumps(marker))

        # cwd must NOT be install_dir: on Windows a directory that is a running
        # process's current working directory is locked against rename/delete,
        # and the launcher's whole job is to rename install_dir out from under
        # itself. root_dir is where it already reads the marker and writes its log.
        subprocess.Popen([str(launcher)], cwd=str(root_dir))

    def _on_cancel(self):
        if self.process and self.process.state() != QProcess.NotRunning:
            self.process.kill()
        self.reject()


class UpdateManager(QObject):
    """Coordinates update checking and UI"""

    def __init__(self, settings_manager, parent=None):
        super().__init__(parent)
        self.settings = settings_manager
        self.parent_widget = parent
        self.checker = UpdateChecker(self)

        self.checker.update_available.connect(self._on_update_available)
        self.checker.check_complete.connect(self._on_check_complete)
        self.checker.check_failed.connect(self._on_check_failed)

        self._is_manual_check = False

    def should_check_for_updates(self) -> bool:
        if files.frozen_root:
            # the copy of Shoggoth a frozen project keeps must stay as it is
            return False
        if self.checker.installation_type == InstallationType.DEVELOPMENT:
            logger.info("Skipping update check in development mode")
            return False
        if not self.settings.getboolean('Shoggoth', 'auto_check_updates', True):
            return False
        return True

    def check_for_updates_async(self):
        self._is_manual_check = False
        self.checker.check_for_updates()

    def check_for_updates_manual(self):
        self._is_manual_check = True
        if self.checker.installation_type == InstallationType.DEVELOPMENT:
            QMessageBox.information(
                self.parent_widget,
                tr("DLG_DEVELOPMENT_MODE"),
                tr("MSG_UPDATES_DISABLED_DEV")
            )
            return
        self.checker.check_for_updates()

    def _on_check_complete(self, has_update: bool):
        if not has_update and self._is_manual_check:
            QMessageBox.information(
                self.parent_widget,
                tr("DLG_UP_TO_DATE"),
                tr("MSG_LATEST_VERSION")
            )

    def _on_update_available(self, version_info: VersionInfo):
        skipped = self.settings.get('Shoggoth', 'skipped_version', '')
        if not self._is_manual_check and skipped == version_info.version:
            logger.info(f"Skipping update notification for version {version_info.version}")
            return

        dialog = UpdateDialog(version_info, self.checker.current_version, self.parent_widget)
        dialog.exec()

        if dialog.result_action == UpdateDialog.UPDATE_NOW:
            self._perform_update(version_info)
        elif dialog.result_action == UpdateDialog.SKIP_VERSION:
            self.settings.set('Shoggoth', 'skipped_version', version_info.version)
            self.settings.save()

    def _on_check_failed(self, error: str):
        if self._is_manual_check:
            QMessageBox.warning(
                self.parent_widget,
                tr("DLG_UPDATE_CHECK_FAILED"),
                tr("MSG_CHECK_FAILED_RETRY")
            )

    def _perform_update(self, version_info: VersionInfo):
        dialog = UpdateProgressDialog(version_info, self.checker.installation_type, self.parent_widget)
        dialog.show()
        dialog.start_update()
        dialog.exec()
