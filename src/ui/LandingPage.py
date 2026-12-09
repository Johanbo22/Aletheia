from pathlib import Path

from PyQt6.QtCore import QSettings, QUrl, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QDesktopServices, QDragEnterEvent, QDragLeaveEvent, QDragMoveEvent, QDropEvent, QHideEvent, QResizeEvent
from PyQt6.QtWidgets import (QDialog, QDialogButtonBox, QFrame, QGraphicsDropShadowEffect, QHBoxLayout, QLabel,
                             QMessageBox, QPushButton, QScrollArea, QTextBrowser, QVBoxLayout, QWidget)

from icons import IconBuilder, IconType
from resources.version import APPLICATION_NAME, APPLICATION_VERSION
from src.core.global_signals import ToastLevel, global_signals
from src.core.markdown_parser import ParseMode, parse_changelog
from src.core.resource_loader import get_resource_path
from src.ui.dialogs.RenameProjectDialog import RenameProjectDialog
from src.ui.widgets.LandingDropOverlay import LandingDropOverlay, inspect_dropped_urls
from src.ui.widgets.ProjectCard import ProjectCard

class ChangelogViewer(QDialog):
    """
    Dialog to display parsed changelog content
    """

    def __init__(self, title: str, content_html: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumSize(500, 400)
        self.resize(700, 600)

        layout = QVBoxLayout()
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(15)

        self.browser = QTextBrowser()
        self.browser.setObjectName("ChanglogTextBrowser")
        self.browser.setHtml(content_html)
        self.browser.setOpenExternalLinks(True)
        layout.addWidget(self.browser)

        button_box = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        button_box.rejected.connect(self.close)
        close_btn = button_box.button(QDialogButtonBox.StandardButton.Close)
        if close_btn:
            close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        layout.addWidget(button_box)
        self.setLayout(layout)

class LandingPage(QWidget):
    """Welcome page when the application starts"""
    open_project_clicked = pyqtSignal()
    recent_project_clicked = pyqtSignal(str)
    import_file_clicked = pyqtSignal()
    import_sheets_clicked = pyqtSignal()
    import_db_clicked = pyqtSignal()
    new_dataset_clicked = pyqtSignal()
    settings_clicked = pyqtSignal()
    quit_clicked = pyqtSignal()
    update_available = pyqtSignal(str, str)
    filesDropped = pyqtSignal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._last_drop_is_supported: bool = False
        self.setAcceptDrops(True)
        self.init_ui()
        self._drop_overlay: LandingDropOverlay = LandingDropOverlay(self)
        self._connect_update_signal()

    def _connect_update_signal(self) -> None:
        global_signals.update_available.connect(self.update_available.emit)

    def init_ui(self):
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # A left panel where most actions would be stored
        actions_panel = QFrame()
        actions_panel.setObjectName("landing_sidebar")
        actions_layout = QVBoxLayout(actions_panel)
        actions_layout.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)
        actions_layout.setContentsMargins(20, 60, 20, 20)
        actions_layout.setSpacing(20)

        # Logo and title
        logo_label = QLabel()
        logo_pixmap_sizeXY: int = 72
        logo_pixmap = IconBuilder.build(IconType.AppIcon).pixmap(logo_pixmap_sizeXY, logo_pixmap_sizeXY)
        if not logo_pixmap.isNull():
            logo_label.setPixmap(
                logo_pixmap.scaled(logo_pixmap_sizeXY, logo_pixmap_sizeXY, Qt.AspectRatioMode.KeepAspectRatio,
                                   Qt.TransformationMode.SmoothTransformation))
        logo_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        title_label = QLabel(f"{APPLICATION_NAME}")
        title_label.setObjectName("landing_title")
        title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        actions_layout.addWidget(logo_label)
        actions_layout.addWidget(title_label)

        separator = QFrame()
        separator.setObjectName("sidebar_separator")
        separator.setFixedHeight(8)
        actions_layout.addWidget(separator)
        actions_layout.addSpacing(15)

        # Buttons
        button_width = 280

        self.button_open = self._create_action_button(
            "Open Existing Project", IconType.OpenProject, self.open_project_clicked, button_width, "MainActionButton"
        )
        self.button_import_file = self._create_action_button(
            "Import from File", IconType.ImportFile, self.import_file_clicked, button_width
        )
        self.button_import_sheet = self._create_action_button(
            "Import from Google Sheets", IconType.ImportGoogleSheets, self.import_sheets_clicked, button_width
        )
        self.button_import_db = self._create_action_button(
            "Import from Database", IconType.ImportDatabase, self.import_db_clicked, button_width
        )
        self.button_new = self._create_action_button(
            "Create Empty Dataset", IconType.NewProject, self.new_dataset_clicked, button_width, "MainActionButton"
        )
        self.button_settings = self._create_action_button(
            "Settings", IconType.Settings, self.settings_clicked, button_width
        )
        self.button_quit = self._create_action_button(
            "Quit", IconType.Quit, self.quit_clicked, button_width
        )

        def create_section_label(text: str) -> QLabel:
            label = QLabel(text.upper())
            label.setProperty("styleClass", "landing_section_label")
            label.setFixedWidth(button_width)
            label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom)
            label.setContentsMargins(5, 0, 0, 0)
            return label

        actions_layout.addSpacing(10)

        spacing_between_actions: int = 15
        split_layout = QHBoxLayout()
        split_layout.setSpacing(spacing_between_actions)

        left_actions_layout = QVBoxLayout()
        left_actions_layout.setAlignment(Qt.AlignmentFlag.AlignTop)

        left_actions_layout.addWidget(create_section_label("Start"))
        left_actions_layout.addWidget(self.button_open)
        left_actions_layout.addWidget(self.button_new)

        left_actions_layout.addSpacing(spacing_between_actions)
        left_actions_layout.addWidget(create_section_label("Import Data"))
        left_actions_layout.addWidget(self.button_import_file)
        left_actions_layout.addWidget(self.button_import_sheet)
        left_actions_layout.addWidget(self.button_import_db)

        left_actions_layout.addSpacing(spacing_between_actions)
        left_actions_layout.addWidget(create_section_label("Application"))
        left_actions_layout.addWidget(self.button_settings)
        left_actions_layout.addWidget(self.button_quit)

        left_actions_layout.addStretch()

        right_recent_layout = QVBoxLayout()
        right_recent_layout.setAlignment(Qt.AlignmentFlag.AlignTop)

        right_recent_layout.addWidget(create_section_label("Recent Projects"))

        self.recent_projects_layout = QVBoxLayout()
        self.recent_projects_layout.setSpacing(spacing_between_actions)
        self.recent_projects_layout.setContentsMargins(0, 0, 0, 0)
        right_recent_layout.addLayout(self.recent_projects_layout)
        self._recent_button_width = button_width
        self._populate_recent_projects(button_width)

        right_recent_layout.addStretch()

        vertical_separator = QFrame()
        vertical_separator.setObjectName("landing_vertical_separator")
        vertical_separator_width: int = 2
        vertical_separator.setFixedWidth(vertical_separator_width)

        split_layout.addLayout(left_actions_layout)
        split_layout.addWidget(vertical_separator)
        split_layout.addLayout(right_recent_layout)

        actions_layout.addLayout(split_layout)
        actions_layout.addStretch()

        # Right side. a whats new panel/updates
        whats_new_scroll_area = QScrollArea()
        whats_new_scroll_area.setWidgetResizable(True)
        whats_new_scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        whats_new_scroll_area.setObjectName("landing_scroll_area")
        info_panel = QFrame()
        info_panel.setObjectName("InfoPanel")
        info_panel.setFrameShape(QFrame.Shape.StyledPanel)

        shadow_effect = QGraphicsDropShadowEffect(self)
        blur_radius: int = 30
        shadow_effect.setBlurRadius(blur_radius)
        shadow_effect.setColor(QColor(0, 0, 0, 35))
        shadow_effect.setOffset(0, 8)
        info_panel.setGraphicsEffect(shadow_effect)

        info_layout = QVBoxLayout(info_panel)
        info_layout.setContentsMargins(30, 30, 30, 30)
        info_layout.setSpacing(spacing_between_actions)

        whats_new_header_layout = QVBoxLayout()
        whats_new_header_layout.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

        info_title = QLabel("What's New")
        info_title.setObjectName("whats_new_title")

        app_version = QLabel(f"App. Ver. {APPLICATION_VERSION}")
        app_version.setObjectName("app_version_label")

        whats_new_header_layout.addWidget(info_title)
        whats_new_header_layout.addWidget(app_version)

        whats_new_content = "<h3 style='color:red'>Loading failed</h3>"
        try:
            news_path = Path(get_resource_path("../resources/whats_new.html"))

            if not news_path.exists():
                news_path = Path(__file__).parent.parent.parent / "resources" / "whats_new.html"

            if news_path.exists():
                whats_new_content = news_path.read_text(encoding="utf-8")
            else:
                whats_new_content += f"<p>File not found at: {news_path.absolute()}</p>"
        except Exception as FailedToLoadWhatsNewError:
            whats_new_content = f"<h3>Error</h3><p>{str(FailedToLoadWhatsNewError)}</p>"

        info_content = QLabel(whats_new_content)
        info_content.setWordWrap(True)
        info_content.setTextFormat(Qt.TextFormat.RichText)
        info_content.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        info_content.setObjectName("whats_new_content")

        more_info_label = QLabel(
            '<br>'
            '<a href="current_fixes" style="color: #2980b9; text-decoration: none; font-weight: bold; font-size: 13px;">View Current Bug Fixes & Changes</a><br><br>'
            '<a href="past_versions" style="color: #2980b9; text-decoration: none; font-weight: bold; font-size: 13px;">View Version History</a>'
        )
        more_info_label.setTextFormat(Qt.TextFormat.RichText)
        more_info_label.linkActivated.connect(self.handle_changelog_link)
        more_info_label.setCursor(Qt.CursorShape.PointingHandCursor)
        more_info_label.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        header_separator = QFrame()
        header_separator.setFixedHeight(1)
        header_separator.setObjectName("landing_header_separator")

        info_layout.addLayout(whats_new_header_layout)
        info_layout.addWidget(info_content)
        info_layout.addWidget(more_info_label)
        info_layout.addStretch()
        whats_new_scroll_area.setWidget(info_panel)

        right_panel = QWidget()
        right_panel.setObjectName("LandingPage")
        right_layout = QVBoxLayout(right_panel)
        right_layout.setContentsMargins(50, 60, 50, 60)
        right_layout.addWidget(whats_new_scroll_area)

        layout.addWidget(actions_panel, 5)
        layout.addWidget(right_panel, 4)

    def handle_changelog_link(self, link: str) -> None:
        if link == "current_fixes":
            self.show_changelog_popup("Current Bug Fixes and Changes", mode=ParseMode.Fixes)
        elif link == "past_versions":
            self.show_changelog_popup("Version History", mode=ParseMode.History)

    @staticmethod
    def _create_action_button(text: str, icon_type: IconType, signal: pyqtSignal, width: int,
                              object_name: str = "") -> QPushButton:
        """Creates an action button"""
        button = QPushButton(text)
        if object_name:
            button.setObjectName(object_name)
        button.setProperty("size_variant", "large")
        button.setIcon(IconBuilder.build(icon_type))
        button.setFixedWidth(width)
        button.clicked.connect(signal.emit)
        return button

    def show_changelog_popup(self, title: str, mode: str) -> None:
        changelog_path = Path(get_resource_path("CHANGELOG.md"))
        if not changelog_path.exists():
            changelog_path = Path(__file__).parent.parent.parent / "CHANGELOG.md"

        if not changelog_path.exists():
            content = "<h3 style='color:red'>CHANGELOG.md not found</h3>"
        else:
            try:
                raw_text = changelog_path.read_text(encoding="utf-8")
                content = parse_changelog(raw_text, mode, APPLICATION_VERSION)
            except Exception as Error:
                content = f"<h3 style='color:red'>Error reading changelog</h3><p>{str(Error)}</p>"

        dialog = ChangelogViewer(title, content, self)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.exec()

    @staticmethod
    def _open_folder_in_explorer(file_path_str: str) -> None:
        """Opens the folder containing the project file in the system file explorer"""
        file_path = Path(file_path_str)
        if file_path.exists():
            folder_path = file_path.parent.absolute()
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder_path)))

    def _create_recent_project_card(self, file_path_str: str, button_width: int) -> ProjectCard:
        """Creates a recent project card """
        card = ProjectCard(file_path_str, button_width, parent=self)
        card.openRequested.connect(self.recent_project_clicked.emit)
        card.renameRequested.connect(self._handle_rename_request)
        card.revealRequested.connect(self._open_folder_in_explorer)
        card.removeRequested.connect(self._handle_remove_request)
        card.deleteRequested.connect(self._handle_delete_request)
        return card

    def _handle_rename_request(self, file_path_str: str) -> None:
        """Renames a project file on disk and updates the list"""
        file_path = Path(file_path_str)
        if not file_path.exists():
            global_signals.request_toast("File Not Found", "The project file could not be found", ToastLevel.WARNING)
            self._handle_remove_request(file_path_str)
            return

        sibling_stems = [
            sibling.stem for sibling in file_path.parent.glob(f"*{file_path.suffix}")
            if sibling.name != file_path.name
        ]

        dialog = RenameProjectDialog(file_path.stem, sibling_stems, parent=self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return

        new_path = file_path.with_name(f"{dialog.get_new_name()}{file_path.suffix}")
        try:
            file_path.rename(new_path)
        except OSError as RenameError:
            global_signals.request_toast("Rename Failed", f"Could not rename project: {RenameError}", ToastLevel.ERROR)
            return

        recent_files = self._get_recent_projects_list()
        if file_path_str in recent_files:
            recent_files[recent_files.index(file_path_str)] = str(new_path)
            self._save_recent_projects_list(recent_files)

        global_signals.request_toast("Project Renamed", f"Renamed to {new_path.name}", ToastLevel.SUCCESS)
        self.refresh_recent_projects()

    def _handle_remove_request(self, file_path_str: str) -> None:
        """Removes a project file entry from the list without deleting the file"""
        recent_files = self._get_recent_projects_list()
        if file_path_str in recent_files:
            recent_files.remove(file_path_str)
            self._save_recent_projects_list(recent_files)
        self.refresh_recent_projects()

    def _handle_delete_request(self, file_path_str: str) -> None:
        """Deletes a project file from disk and removes it from recents"""
        file_path = Path(file_path_str)

        confirm = QMessageBox.question(
            self, "Delete Project",
            f"Are you sure you want to permanently delete '{file_path.name}'?\nThis cannot be undone",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )
        if confirm != QMessageBox.StandardButton.Yes:
            return

        try:
            if file_path.exists():
                file_path.unlink()
        except OSError as DeleteError:
            global_signals.request_toast("Delete Failed", f"Could not delete project: {DeleteError}", ToastLevel.ERROR)
            return

        self._handle_remove_request(file_path_str)
        global_signals.request_toast("Project Deleted", f"Deleted {file_path.name}", ToastLevel.SUCCESS)

    def _get_recent_projects_list(self) -> list[str]:
        """Retrieve the recent project paths from QSettings"""
        settings = QSettings(f"{APPLICATION_NAME}", "RecentProjects")
        recent_files = settings.value("recent_files", [])

        if not recent_files:
            return []
        if isinstance(recent_files, str):
            return [recent_files]
        if not isinstance(recent_files, list):
            return list(recent_files)
        return recent_files

    def _save_recent_projects_list(self, recent_files: list[str]) -> None:
        QSettings(f"{APPLICATION_NAME}", "RecentProjects").setValue("recent_files", recent_files)

    def refresh_recent_projects(self) -> None:
        """Redraw the recent project cards"""
        self._populate_recent_projects(self._recent_button_width)

    def _populate_recent_projects(self, button_width: int) -> None:
        recent_files: list[str] = self._get_recent_projects_list()

        valid_files: list[str] = []
        max_history_limit: int = 20
        max_display_limit: int = 4

        while self.recent_projects_layout.count():
            item = self.recent_projects_layout.takeAt(0)
            widget = item.widget()
            if widget:
                widget.deleteLater()

        if not recent_files:
            self._show_no_recent_projects_label(button_width)
            return

        for file_path_str in recent_files:
            if len(valid_files) >= max_history_limit:
                break

            if not isinstance(file_path_str, str):
                continue

            file_path = Path(file_path_str)
            if file_path.exists() and file_path_str not in valid_files:
                valid_files.append(file_path_str)

        display_files = valid_files[:max_display_limit]

        if not display_files:
            self._show_no_recent_projects_label(button_width)
        else:
            for file_path_str in display_files:
                card = self._create_recent_project_card(file_path_str, button_width)
                self.recent_projects_layout.addWidget(card)

        if valid_files != recent_files:
            self._save_recent_projects_list(valid_files)

    def _show_no_recent_projects_label(self, button_width: int) -> None:
        """Displays and empty state indicator when no recent projects exist"""
        no_recent_label = QLabel("No recent projects found")
        no_recent_label.setObjectName("no_recent_label")
        no_recent_label.setFixedWidth(button_width)
        no_recent_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.recent_projects_layout.addWidget(no_recent_label)

    def resizeEvent(self, event: QResizeEvent) -> None:
        """Keep the active drag overlay aligned to the landing page bounds"""
        super().resizeEvent(event)
        self._drop_overlay.sync_to_parent()

    def hideEvent(self, event: QHideEvent) -> None:
        """Ensure the drag overlay is dismissed if the landing page hides"""
        self._last_drop_is_supported = False
        self._drop_overlay.hide_immediately()
        super().hideEvent(event)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        """INspect the dragged file URL and presetnt the overlay with state"""
        if not event.mimeData().hasUrls():
            event.ignore()
            return

        result = inspect_dropped_urls(event.mimeData().urls())
        self._last_drop_is_supported = result.is_supported
        self._drop_overlay.show_for_result(result)

        if result.is_supported:
            top_window = self.window()
            if top_window is not None:
                top_window.activateWindow()
            event.setDropAction(Qt.DropAction.CopyAction)
        else:
            event.setDropAction(Qt.DropAction.IgnoreAction)
        event.accept()

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:
        """Maintain the drop cursor action while the mimeData().urls() payload moves"""
        if not event.mimeData().hasUrls():
            event.ignore()
            return

        if self._last_drop_is_supported:
            event.setDropAction(Qt.DropAction.CopyAction)
        else:
            event.setDropAction(Qt.DropAction.IgnoreAction)
        event.accept()

    def dragLeaveEvent(self, event: QDragLeaveEvent) -> None:
        """Fade out the overlay when dragged file leaves event zone"""
        self._last_drop_is_supported = False
        self._drop_overlay.hide_overlay()
        event.accept()

    def dropEvent(self, event: QDropEvent) -> None:
        """Dismiss the overlay and report supported fil Url via filesDropped signal"""
        self._drop_overlay.hide_overlay()
        self._last_drop_is_supported = False

        if not event.mimeData().hasUrls():
            event.ignore()
            return

        urls: list[QUrl] = list(event.mimeData().urls())
        result = inspect_dropped_urls(urls)

        if not result.is_supported:
            event.ignore()
            return

        event.setDropAction(Qt.DropAction.CopyAction)
        event.accept()
        self.filesDropped.emit(urls)
