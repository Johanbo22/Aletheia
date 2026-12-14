# ui/DataPlotStudioApp.py
from pathlib import Path
from typing import Callable, Optional

from PyQt6.QtCore import QEvent, QObject, QSettings, QThreadPool, QTimer, Qt, pyqtSlot
from PyQt6.QtGui import QAction, QCloseEvent, QFont, QIcon, QKeyEvent, QKeySequence, QShortcut
from PyQt6.QtWidgets import QApplication, QDialog, QDockWidget, QMainWindow, QMessageBox, QPushButton, QTabBar

from icons.icon_registry import IconBuilder, IconType
from resources.version import APPLICATION_NAME, APPLICATION_VERSION
from src.core.code_exporter import CodeExporter
from src.core.data_handler import DataHandler
from src.core.global_signals import LogLevel, global_signals
from src.core.logger import Logger
from src.core.project_manager import ProjectManager
from src.core.resource_loader import get_resource_path
from src.core.style_reloader import StyleReloader
from src.core.version_checker import VersionCheckWorker
from src.startup.appInit import (
    DEFAULT_SHOW_SPLASH_SCREEN, SHOW_SPLASH_SCREEN_KEY, USER_SETTINGS_GROUP
)
from src.startup.startup_splash_screen import StartupStage
from src.ui.dialogs import AboutDialog, HelpExplorerDialog, SettingsDialog
from src.ui.main_window import MainWindow
from src.ui.menu_bar import MenuBar
from src.ui.status_bar import StatusBar
from src.ui.widgets.CustomTitleBar import CustomTitleBar

# Simple Monkeypatch for now. Needs fixing.
# TODO fix this. Must be removed at some point.
_original_qdialog_exec = QDialog.exec

def _non_blocking_exec(self, *args, **kwargs) -> int:
    if self.parent() is not None:
        self.setWindowModality(Qt.WindowModality.WindowModal)
    return _original_qdialog_exec(self, *args, **kwargs)

QDialog.exec = _non_blocking_exec

class DataPlotStudio(QMainWindow):
    """Main Application shell"""

    def __init__(self, status_callback: Optional[Callable[[StartupStage | str], None]] = None) -> None:
        super().__init__()
        self._status_callback: Optional[Callable[[StartupStage | str], None]] = status_callback
        self.setWindowTitle(f"{APPLICATION_NAME} - v{APPLICATION_VERSION}")
        self.setWindowIcon(IconBuilder.build(IconType.AppIcon))
        self.setMinimumSize(800, 600)
        self.resize(1280, 720)

        # !FOR DEBUGGING ONLY
        self._current_settings: dict = {}
        self._style_reloader: Optional[StyleReloader] = None

        # Caching to reduce thread blocking when quitting settings...
        self._stylesheet_cache: dict[bool, str] = {}
        self._applied_dark_mode: Optional[bool] = None
        self._applied_font_key: Optional[tuple[str, int]] = None

        self._report_startup_status(StartupStage.CORE_MANAGERS)
        # Initialize the core managers
        self.project_manager = ProjectManager()
        self.data_handler = DataHandler()
        self.code_exporter = CodeExporter()
        self.logger = Logger.get_instance()

        self._help_explorer: Optional[HelpExplorerDialog] = None

        # Create the status bar
        self.status_bar_widget = StatusBar()
        self.setStatusBar(self.status_bar_widget)
        self.status_bar_widget.set_logger(self.logger)

        self.status_bar_widget.log(f"{APPLICATION_NAME} started", "INFO")

        # Load settings
        self._report_startup_status(StartupStage.SETTINGS_AND_THEME)
        app_settings = QSettings(f"{APPLICATION_NAME}", "UserSettings")
        self.settings = {
            "dark_mode"              : app_settings.value("dark_mode", False, type=bool),
            "font_family"            : app_settings.value("font_family", "Consolas", type=str),
            "font_size"              : app_settings.value("font_size", 10, type=int),
            "enable_autosave"        : app_settings.value("enable_autosave", True, type=bool),
            "autosave_interval"      : app_settings.value("autosave_interval", 5, type=int),
            SHOW_SPLASH_SCREEN_KEY   : app_settings.value(SHOW_SPLASH_SCREEN_KEY, DEFAULT_SHOW_SPLASH_SCREEN, type=bool),
            "check_updates_on_launch": app_settings.value("check_updates_on_launch", True, type=bool)
        }
        self.apply_settings(self.settings)

        # Create the menu bar
        self._report_startup_status(StartupStage.MENU_AND_TITLEBAR)
        self.menu_bar = MenuBar(self)
        self.menu_bar.setNativeMenuBar(False)
        self.custom_title_bar = CustomTitleBar(self, self.menu_bar)
        self.setMenuWidget(self.custom_title_bar)

        # Create the main widget
        self._report_startup_status(StartupStage.MAIN_WORKSPACE)
        self.main_widget = MainWindow(
            self.data_handler,
            self.project_manager,
            self.code_exporter,
            self.logger,
            self.status_bar_widget
        )
        self.setCentralWidget(self.main_widget)

        self._report_startup_status(StartupStage.DOCK_PANELS)
        self._setup_dock_widgets()
        self._connect_signals()

        self._report_startup_status(StartupStage.RESTORING_LAYOUT)
        self._restore_window_state()
        self.main_widget._update_window_title()

        if QApplication.instance() is not None:
            QApplication.instance().installEventFilter(self)

        QTimer.singleShot(1500, self._check_for_updates_on_startup)

    def _report_startup_status(self, stage: StartupStage) -> None:
        """
        Forwards the current init stage to the status callback
        :param stage: The StartupStage event
        """
        if self._status_callback is None:
            return
        self._status_callback(stage)

    def eventFilter(self, obj: QObject, event: QEvent | QKeyEvent) -> bool:
        """
        Global event filter
        """
        if event.type() == QEvent.Type.KeyPress:
            if event.key() == Qt.Key.Key_F1 and not event.isAutoRepeat():
                self.show_help_explorer()
                return True
        return super().eventFilter(obj, event)

    def _check_for_updates_on_startup(self) -> None:
        """
        Performs a version check against the latest release on GitHub
        """
        if not bool(self.settings.get("check_updates_on_launch", True)):
            return

        worker = VersionCheckWorker(APPLICATION_VERSION)
        worker.signals.check_completed.connect(self._on_startup_version_check_completed)
        worker.signals.error_object.connect(self._on_startup_version_check_failed)
        self._startup_version_worker = worker
        QThreadPool.globalInstance().start(worker)

    @pyqtSlot(bool, str, str)
    def _on_startup_version_check_completed(self, update_available: bool, latest_tag: str, installed_tag: str) -> None:
        """Notifies the landing page when the installed version is outdated"""
        self._startup_version_worker = None
        if update_available:
            global_signals.request_update_notification(latest_tag, installed_tag)
            self.status_bar_widget.log(
                f"Update available: v{latest_tag} (installed: v{installed_tag})", LogLevel.INFO
            )
        else:
            self.status_bar_widget.log(f"Application is up to date (v{installed_tag})", LogLevel.INFO)

    @pyqtSlot(object)
    def _on_startup_version_check_failed(self, error: object) -> None:
        """Logs startup version check failures"""
        self._startup_version_worker = None
        self.status_bar_widget.log(f"Startup version check failed: {error}", LogLevel.WARNING)

    def _restore_window_state(self) -> None:
        """
        Recovers the user's previous window size, monitor placement, and dock layout.
        Synchronizes the Tab UI if the Plot Studio was left undocked in the previous session.
        """
        settings = QSettings(f"{APPLICATION_NAME}", "AppLayout")
        if settings.contains("geometry") and settings.contains("windowState"):
            self.restoreGeometry(settings.value("geometry"))
            self.restoreState(settings.value("windowState"))

            if self.plot_dock.isVisible():
                current_index = self.main_widget.tabs.indexOf(self.main_widget.plot_tab)
                if current_index != -1:
                    self.main_widget.tabs.removeTab(current_index)
                    self.plot_dock.setWidget(self.main_widget.plot_tab)

        self.main_widget.data_tab.restore_splitter_state(settings)
        self.main_widget.plot_tab.restore_splitter_state(settings)

    def _setup_dock_widgets(self) -> None:
        """Setup of the docking panels"""
        self.plot_dock: QDockWidget = QDockWidget("Plot Studio", self)
        self.plot_dock.setObjectName("plotStudioDock")
        self.plot_dock.setAllowedAreas(Qt.DockWidgetArea.LeftDockWidgetArea | Qt.DockWidgetArea.RightDockWidgetArea)
        self.plot_dock.setMinimumWidth(450)
        self.plot_dock.setWindowIcon(IconBuilder.build(IconType.Undocked))
        self.plot_dock.hide()
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.plot_dock)

        # Have to save location data so tab can be remade
        self.plot_tab_index: int = self.main_widget.tabs.indexOf(self.main_widget.plot_tab)
        self.plot_tab_icon: QIcon = self.main_widget.tabs.tabIcon(self.plot_tab_index)
        self.plot_tab_text: str = self.main_widget.tabs.tabText(self.plot_tab_index)

        self.main_widget.tabs.tabBar().setTabButton(self.plot_tab_index, QTabBar.ButtonPosition.RightSide,
                                                    self._create_undock_button())

        self.plot_dock.visibilityChanged.connect(self._on_dock_visibility_changed)

        self.toggle_dock_shortcut = QShortcut(QKeySequence("Ctrl+D"), self)
        self.toggle_dock_shortcut.activated.connect(self._toggle_plot_dock_state)

    def _toggle_plot_dock_state(self) -> None:
        if self.plot_dock.isVisible():
            self.plot_dock.close()
        else:
            self._undock_plot_tab()

    def _create_undock_button(self) -> QPushButton:
        # Need to create button again because pointer is destroyed when tab is self.main_widget.tabs.removeTab(current_index)
        btn = QPushButton()
        btn.setIcon(IconBuilder.build(IconType.Docked))
        btn.setObjectName("undockTabButton")
        btn.setToolTip("Undock Plot Studio to side panel")
        btn.setFlat(True)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setFixedSize(24, 24)
        btn.clicked.connect(self._undock_plot_tab)
        return btn

    def _undock_plot_tab(self) -> None:
        """Removes the plot tab from the QTabWidget and places it into the QDockWidget."""
        current_index = self.main_widget.tabs.indexOf(self.main_widget.plot_tab)
        if current_index != -1:
            self.main_widget.tabs.removeTab(current_index)
            self.plot_dock.setWidget(self.main_widget.plot_tab)
            self.plot_dock.show()

            self.plot_dock.raise_()
            self.plot_dock.activateWindow()
            self.main_widget.plot_tab.setFocus()

    def _on_dock_visibility_changed(self, visible: bool) -> None:
        """Restores the plot widget back to a standard tab when the dock is closed."""
        if not visible and self.plot_dock.widget() == self.main_widget.plot_tab:
            self.plot_dock.setWidget(None)

            new_index = self.main_widget.tabs.addTab(self.main_widget.plot_tab, self.plot_tab_icon, self.plot_tab_text)
            self.main_widget.tabs.tabBar().setTabButton(new_index, QTabBar.ButtonPosition.RightSide,
                                                        self._create_undock_button())
            self.main_widget.tabs.setCurrentIndex(new_index)

    def _update_view_menu_visibility(self, *args) -> None:
        """Updates the visibility of the View menu based on the current"""
        is_plot_active = False
        if self.plot_dock.isVisible():
            is_plot_active = True
        elif self.main_widget.tabs.currentWidget() == self.main_widget.plot_tab:
            is_plot_active = True

        self.menu_bar.view_menu.menuAction().setVisible(is_plot_active)

    def _connect_signals(self) -> None:
        """Routing signals to the main widget"""
        self.main_widget.window_title_changed.connect(self.setWindowTitle)
        self.main_widget.data_tab.request_python_console.connect(self.main_widget.open_python_console)
        self.main_widget.data_tab.request_open_settings.connect(self.open_settings)

        self.main_widget.tabs.currentChanged.connect(self._update_view_menu_visibility)
        global_signals.help_explorer_requested.connect(self.show_help_explorer_for_topic)

        # Window state signals
        window_menu = self.menu_bar.addMenu("&Window")
        reset_layout_action = QAction("Reset Window Layout", self)
        reset_layout_action.setShortcut(QKeySequence("Ctrl+Shift+R"))
        reset_layout_action.setToolTip("Restores all docks and tabs to their default position")
        reset_layout_action.triggered.connect(self._reset_window_layout)
        window_menu.addAction(reset_layout_action)

        # File menu
        self.menu_bar.file_new.triggered.connect(self.main_widget.plot_tab.reset_settings_without_prompt)
        self.menu_bar.file_new.triggered.connect(self.main_widget.new_project)
        self.menu_bar.file_open.triggered.connect(self.main_widget.open_project)
        self.menu_bar.file_save.triggered.connect(self.main_widget.save_project)
        self.menu_bar.file_save_as.triggered.connect(self.main_widget.save_project_as)
        self.menu_bar.import_file.triggered.connect(self.main_widget.plot_tab.reset_settings_without_prompt)
        self.menu_bar.import_file.triggered.connect(self.main_widget.import_file)
        self.menu_bar.import_sheets.triggered.connect(self.main_widget.plot_tab.reset_settings_without_prompt)
        self.menu_bar.import_sheets.triggered.connect(self.main_widget.import_google_sheets)
        self.menu_bar.import_database.triggered.connect(self.main_widget.plot_tab.reset_settings_without_prompt)
        self.menu_bar.import_database.triggered.connect(self.main_widget.import_from_database)

        # Export menu
        self.menu_bar.export_code.triggered.connect(self.main_widget.export_code)
        self.menu_bar.export_logs.triggered.connect(self.main_widget.export_logs)
        self.menu_bar.export_data_action.triggered.connect(self.main_widget.export_data_dialog)
        self.menu_bar.export_sheets_action.triggered.connect(self.main_widget.export_google_sheets)

        # Edit menu
        self.menu_bar.undo_action.triggered.connect(self.main_widget.undo)
        self.menu_bar.redo_action.triggered.connect(self.main_widget.redo)
        self.menu_bar.python_console_action.triggered.connect(self.main_widget.open_python_console)

        # View menu
        self.menu_bar.zoom_in_action.triggered.connect(self.main_widget.zoom_in)
        self.menu_bar.zoom_out_action.triggered.connect(self.main_widget.zoom_out)
        self.menu_bar.reset_action.triggered.connect(self.main_widget.zoom_reset)

        # App level
        self.menu_bar.settings_action.triggered.connect(self.open_settings)
        self.menu_bar.about_action.triggered.connect(self.show_about)
        self.menu_bar.explore_help_action.triggered.connect(self.show_help_explorer)

        self._update_view_menu_visibility()

    def _reset_window_layout(self) -> None:
        """Panic button for lost docks: returns the UI to a tabbed starting state."""
        self.plot_dock.close()
        self.plot_dock.setFloating(False)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.plot_dock)
        self.status_bar_widget.log("Window layout reset to default", "INFO")

    def closeEvent(self, event: QCloseEvent) -> None:
        """Checks for unsaved changes before exiting"""

        def save_layout():
            """Helper to save UI state before the application teardown."""
            settings = QSettings(f"{APPLICATION_NAME}", "AppLayout")
            settings.setValue("geometry", self.saveGeometry())
            settings.setValue("windowState", self.saveState())
            self.main_widget.data_tab.save_splitter_state(settings)
            self.main_widget.plot_tab.save_splitter_state(settings)

        if hasattr(self.main_widget, "unsaved_changes") and self.main_widget.unsaved_changes:
            reply = QMessageBox.question(
                self,
                "Unsaved Changes",
                "You have unsaved changes. Do you want to save the current project before exiting?",
                QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Save
            )
            if reply == QMessageBox.StandardButton.Save:
                if self.main_widget.save_project():
                    save_layout()
                    event.accept()
                else:
                    event.ignore()
            elif reply == QMessageBox.StandardButton.Discard:
                save_layout()
                event.accept()
            else:
                event.ignore()
        else:
            save_layout()
            event.accept()

    def open_settings(self) -> None:
        """Opens the settings dialog"""
        dialog = SettingsDialog(self.settings, self)

        if not dialog.exec():
            return

        new_settings: dict[str, str | int | bool] = dialog.get_settings()
        theme_changed: bool = self.settings.get("dark_mode") != new_settings.get("dark_mode")

        self.settings.update(new_settings)

        app_settings = QSettings(f"{APPLICATION_NAME}", USER_SETTINGS_GROUP)
        for key, value in self.settings.items():
            app_settings.setValue(key, value)

        self.apply_settings(self.settings)
        self.main_widget.apply_autosave_settings(self.settings)

        if theme_changed:
            theme_name: str = "Dark" if new_settings.get("dark_mode") else "Light"
            self.main_widget.show_toast(
                "Theme Changed", f"Applied {theme_name} theme", duration_ms=2000
            )

        self.status_bar_widget.log("Settings updated", "INFO")

    def show_about(self) -> None:
        """Shows the About dialog box"""
        AboutDialog.show_about_dialog(
            parent=self,
            application_version=self.project_manager.APPLICATION_VERSION
        )

    def show_help_explorer(self) -> None:
        """
        Shows the Help Explorer dialog
        Can be viewed from anywhere and acts like an independent window
        """
        if self._help_explorer is None:
            self._help_explorer = HelpExplorerDialog(None)
            self._help_explorer.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
        self._help_explorer.show()
        self._help_explorer.raise_()
        self._help_explorer.activateWindow()

    def show_help_explorer_for_topic(self, topic_id: str) -> None:
        """
        Shows the Help Explorer dialog and navigates to a specific topic ID

        :param topic_id: The specific topic ID to display
        """
        self.show_help_explorer()
        if self._help_explorer is not None:
            self._help_explorer.navigate_to_topic(topic_id)

    def apply_settings(self, settings: dict[str, str | int | bool], force_reload: bool = False) -> None:
        """
        Apply settings update to the application if changed

        Skip font and stylesheet updates if the settings are unchanged
        """
        self._current_settings = settings.copy()
        font_family: str = str(settings.get("font_family", "Consolas"))
        font_size: int = int(settings.get("font_size", 10))
        dark_mode: bool = bool(settings.get("dark_mode", False))

        font_key: tuple[str, int] = (font_family, font_size)
        if force_reload or self._applied_font_key != font_key:
            QApplication.setFont(QFont(font_family, font_size))
            self._applied_font_key = font_key

        if force_reload or self._applied_dark_mode != dark_mode:
            self._apply_theme_stylesheet(dark_mode, force_reload=force_reload)
            self._applied_dark_mode = dark_mode

    def _apply_theme_stylesheet(self, dark_mode: bool, force_reload: bool = False) -> None:
        """Load, cache and apply theme settings"""
        app = QApplication.instance()
        if not isinstance(app, QApplication):
            return

        if force_reload or dark_mode not in self._stylesheet_cache:
            styles_root: Path = Path(get_resource_path("ui/styles"))
            theme_folder: str = "dark_theme" if dark_mode else "light_theme"
            active_theme_dir: Path = styles_root / theme_folder

            stylesheet_paths: list[Path] = []
            if active_theme_dir.exists() and active_theme_dir.is_dir():
                stylesheet_paths = sorted(active_theme_dir.rglob("*.css"))

            self._stylesheet_cache[dark_mode] = self.load_stylesheets(stylesheet_paths)

        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        self.setUpdatesEnabled(False)
        try:
            app.setStyleSheet(self._stylesheet_cache[dark_mode])
        finally:
            self.setUpdatesEnabled(True)
            QApplication.restoreOverrideCursor()

    def enable_live_reloader(self) -> None:
        styles_dir: Path = Path(get_resource_path("ui/styles"))
        self._style_reloader = StyleReloader(
            styles_dir=styles_dir,
            reload_callback=self.reload_styles,
            parent=self
        )

    def reload_styles(self) -> None:
        if not self._current_settings:
            return
        self.apply_settings(self._current_settings, force_reload=True)
        self.main_widget.apply_autosave_settings(self._current_settings)
        self.status_bar_widget.log("Styles reloaded", "INFO")

    @classmethod
    def load_stylesheets(cls, absolute_paths: list[Path]) -> str:
        combined_css: str = ""
        for path in absolute_paths:
            if path.exists() and path.is_file():
                try:
                    combined_css += path.read_text(encoding="utf-8") + "\n"
                except Exception as err:
                    print(f"Failed to read stylesheet {path.name}: {err}")

        return combined_css
