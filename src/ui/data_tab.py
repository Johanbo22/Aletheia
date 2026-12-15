# ui/data_tab.py
import logging
from pathlib import Path
from typing import Any

from PyQt6.QtCore import (
    QEasingCurve,
    QEvent,
    QItemSelectionModel,
    QModelIndex,
    QObject,
    QPropertyAnimation,
    QSettings,
    QSize,
    QTimer,
    Qt,
    pyqtSignal,
    QThreadPool
)
from PyQt6.QtGui import QColor, QFont, QIcon, QKeySequence, QPalette, QShortcut, QWheelEvent
from PyQt6.QtWebEngineWidgets import QWebEngineView
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QHeaderView,
    QListWidgetItem,
    QSplitter,
    QStackedWidget,
    QTabWidget,
    QTableView,
    QVBoxLayout,
    QWidget,
    QLabel,
    QProgressBar
)
from pandas import DataFrame
from sqlalchemy import false

from icons import IconBuilder, IconType
from src.controller.data_tab_controller import DataTabController
from src.core.data_handler import DataHandler
from src.core.global_signals import ToastLevel, global_signals
from src.core.subset_manager import SubsetManager
from src.ui.LandingPage import LandingPage
from src.ui.components.data_operations_panel import DataOperationsPanel
from src.ui.components.data_search_bar import DataSearchBar
from src.ui.components.data_table_delegate import DataTableDelegate
from src.ui.components.data_view_toolbar import DataViewToolbar
from src.ui.components.main_data_table_view import MainDataTableView
from src.ui.components.statistics_generator import StatisticsGenerator
from src.ui.data_table_model import DataTableModel
from src.ui.dialogs import TableCustomizationDialog
from src.ui.models.table_settings_state import TableSettingsState
from src.ui.status_bar import LogLevel, StatusBar
from src.ui.theme import ThemeColors
from src.ui.widgets.DatatypeChip import DtypeChipCreator
from src.ui.workers import StatisticsGenerationWorker

logger = logging.getLogger(__name__)

LARGE_DATASET_CELL_THRESHOLD: int = 50_000
STATISTICS_LOADING_DELAY_MS: int = 120
STATISTICS_FADE_DURATION_MS: int = 500
STATISTICS_LOADING_TEXT: str = "Calculating statistics..."

class DataTab(QWidget):
    """Tab for viewing and manipulating data"""

    request_open_project = pyqtSignal()
    request_recent_project = pyqtSignal(str)
    request_import_file = pyqtSignal()
    request_import_sheets = pyqtSignal()
    request_import_db = pyqtSignal()
    request_open_settings = pyqtSignal()
    request_quit = pyqtSignal()
    request_python_console = pyqtSignal()
    request_switch_to_plot = pyqtSignal()
    request_open_dropped_files = pyqtSignal(list)
    columnQuickPlotRequested = pyqtSignal(str, str)
    data_modified = pyqtSignal()

    def __init__(
            self,
            data_handler: DataHandler,
            status_bar: StatusBar,
            subset_manager: SubsetManager,
    ):
        super().__init__()

        self.data_handler = data_handler
        self.status_bar = status_bar
        self.subset_manager = subset_manager
        self.controller = DataTabController(
            data_handler=self.data_handler, status_bar=self.status_bar, view=self, subset_manager=self.subset_manager
        )
        self.stats_generator = StatisticsGenerator()
        self.plot_tab = None
        self.data_table: MainDataTableView | None = None
        self.stats_text: QWebEngineView | None = None
        self.stats_container: QStackedWidget | None = None
        self.stats_loading_widget: QWidget | None = None
        self.data_tabs: QTabWidget | None = None
        self.subset_view_label = None
        self.aggregation_view_label = None
        self.is_editing: bool = False

        # Statitics loading params
        self._is_statistics_stale: bool = True
        self._is_statistics_loading: bool = False
        self._statistics_generation_token: int = 0
        self._stats_loading_timer: QTimer = QTimer(self)
        self._stats_loading_timer.setSingleShot(True)
        self._stats_loading_timer.setInterval(STATISTICS_LOADING_DELAY_MS)
        self._stats_loading_timer.timeout.connect(self._show_statistics_loading_indicator)

        self.table_settings = TableSettingsState()

        self._pending_table_font_size: int = 10
        self._table_font_size_timer: QTimer = QTimer(self)
        self._table_font_size_timer.setSingleShot(True)
        table_font_size_update_interval: int = 400
        self._table_font_size_timer.setInterval(table_font_size_update_interval)
        self._table_font_size_timer.timeout.connect(self._emit_font_size_log)

        self.init_ui()

    def set_plot_tab(self, plot_tab):
        """Sets a reference to the PlotTab"""
        self.plot_tab = plot_tab

    def init_ui(self):
        """Initialize the data tab UI"""
        main_layout: QHBoxLayout | QHBoxLayout = QHBoxLayout(self)

        left_widget: QWidget | QWidget = self._setup_left_panel()
        right_widget: QWidget | QWidget = self._setup_right_panel()

        self.splitter: QSplitter | QSplitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.addWidget(left_widget)
        self.splitter.addWidget(right_widget)

        self.splitter.setStretchFactor(0, 6)
        self.splitter.setStretchFactor(1, 4)

        main_layout.addWidget(self.splitter)
        self.setLayout(main_layout)

        self.refresh_data_view()

    def save_splitter_state(self, settings: QSettings) -> None:
        """Saves the current state of the splitter"""
        if self.splitter:
            settings.setValue("data_tab_splitter_state", self.splitter.saveState())

    def restore_splitter_state(self, settings: QSettings) -> None:
        """Restores the splitter state from QSettings"""
        if self.splitter and settings.contains("data_tab_splitter_state"):
            self.splitter.restoreState(settings.value("data_tab_splitter_state"))

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        """
        Global event filter for the data tab
        Intercepts the Ctrl+MouseWheel scrolling event on the data table viewport to adjust font size
        :param obj: The object which the eventFilter is tied to
        :param event: The event applied to the object
        :return: True if event is completed, False if not
        """
        if hasattr(self, "data_table") and self.data_table is not None:
            if obj is self.data_table.viewport() and event.type() == QEvent.Type.Wheel:
                if isinstance(event, QWheelEvent) and event.modifiers() == Qt.KeyboardModifier.ControlModifier:
                    delta = event.angleDelta().y()
                    self._adjust_table_font_size(delta)
                    return True
        return super().eventFilter(obj, event)

    def _adjust_table_font_size(self, delta: int) -> None:
        """
        Adjusts the table font size based on the mouse wheel delta angle
        Positive delta increases the font size while negative delta decreases
        :param delta: The change in mouse wheel delta angle
        """
        current_font: QFont = self.data_table.font()
        current_font_size = current_font.pointSize()
        if current_font_size <= 0:
            current_font_size = 10

        new_font_size = current_font_size + (1 if delta > 0 else -1)
        new_font_size = max(6, min(new_font_size, 72))

        if new_font_size != current_font_size:
            current_font.setPointSize(new_font_size)
            self.data_table.setFont(current_font)

            if self.data_table.wordWrap():
                self.data_table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
                self.data_table.resizeColumnsToContents()
            else:
                self.data_table.verticalHeader().setDefaultSectionSize(new_font_size + 20)

            self._pending_table_font_size = new_font_size
            self._table_font_size_timer.start()

    def _emit_font_size_log(self) -> None:
        self.status_bar.log(f"Table font size updated to {self._pending_table_font_size}pt", LogLevel.INFO)

    def _setup_left_panel(self) -> QWidget:
        """Sets up the left panel containing the landing page and data views"""
        left_widget: QWidget | QWidget = QWidget()
        left_layout: QVBoxLayout | QVBoxLayout = QVBoxLayout(left_widget)
        left_layout.setContentsMargins(0, 0, 0, 0)

        self.left_stack = QStackedWidget()
        left_layout.addWidget(self.left_stack)

        self._setup_landing_page()
        self._setup_data_view_container()

        return left_widget

    def _setup_landing_page(self) -> None:
        """Initializes the landing page and its signals"""
        self.landing_page = LandingPage()
        self.landing_page.open_project_clicked.connect(self.request_open_project.emit)
        self.landing_page.recent_project_clicked.connect(self.request_recent_project.emit)
        self.landing_page.import_file_clicked.connect(self.request_import_file.emit)
        self.landing_page.import_sheets_clicked.connect(self.request_import_sheets.emit)
        self.landing_page.import_db_clicked.connect(self.request_import_db.emit)
        self.landing_page.new_dataset_clicked.connect(self.controller.create_new_dataset)
        self.landing_page.settings_clicked.connect(self.request_open_settings.emit)
        self.landing_page.quit_clicked.connect(self.request_quit.emit)
        self.landing_page.filesDropped.connect(self.request_open_dropped_files.emit)
        self.left_stack.addWidget(self.landing_page)

    def _setup_data_view_container(self) -> None:
        """Sets up the container for the data view widgets"""
        self.data_view_widget = QWidget()
        data_view_layout: QVBoxLayout | QVBoxLayout = QVBoxLayout(self.data_view_widget)
        data_view_layout.setContentsMargins(0, 0, 0, 0)
        data_view_layout.setSpacing(6)
        self.left_stack.addWidget(self.data_view_widget)

        self._setup_toolbar_and_search(data_view_layout)
        self._setup_data_tabs(data_view_layout)

    def _setup_toolbar_and_search(self, layout: QVBoxLayout) -> None:
        """Sets up the toolbar and search bar"""
        # Data toolbar
        self.toolbar = DataViewToolbar(parent=self)
        self.toolbar.create_dataset_requested.connect(self.controller.create_new_dataset)
        self.toolbar.refresh_data_requested.connect(self.controller.refresh_google_sheets)
        self.toolbar.python_console_requested.connect(self.request_python_console.emit)
        self.toolbar.edit_mode_toggled.connect(self.toggle_edit_mode)
        layout.addWidget(self.toolbar)

        # Search bar
        self.search_bar = DataSearchBar(data_handler=self.data_handler, parent=self)
        self.search_bar.match_found.connect(self.highlight_cell)
        self.search_bar.clear_selection_requested.connect(
            lambda: self.data_table.clearSelection() if self.data_handler else None)

        self.search_shortcut = QShortcut(QKeySequence.StandardKey.Find, self)
        self.search_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.search_shortcut.activated.connect(self.open_search_bar)

        self.esc_shortcut = QShortcut(QKeySequence("Esc"), self.search_bar)
        self.esc_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.esc_shortcut.activated.connect(self.search_bar.close_search)

        layout.addWidget(self.search_bar)

    def _setup_data_tabs(self, layout: QVBoxLayout) -> None:
        """Creates the tab widget for data and statistics"""
        self.data_tabs = QTabWidget()
        self._setup_data_table()
        self._setup_stats_and_test_tabs()
        self.data_tabs.currentChanged.connect(self._on_data_tab_changed)
        layout.addWidget(self.data_tabs, 1)

    def _setup_data_table(self) -> None:
        """Configures the main data table view"""
        self.data_table = MainDataTableView(self.status_bar, self.data_handler, self)
        self.data_table.viewport().installEventFilter(self)

        self.table_delegate = DataTableDelegate(self.data_table)
        self.data_table.setItemDelegate(self.table_delegate)
        self.data_table.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerItem)
        self.data_table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerItem)

        self.data_table.doubleClicked.connect(self._on_table_double_clicked)

        palette: QPalette = self.data_table.palette()
        active_highlight: QColor | Any = palette.color(QPalette.ColorGroup.Active, QPalette.ColorRole.Highlight)
        active_text: QColor | Any = palette.color(QPalette.ColorGroup.Active, QPalette.ColorRole.HighlightedText)
        palette.setColor(QPalette.ColorGroup.Inactive, QPalette.ColorRole.Highlight, active_highlight)
        palette.setColor(QPalette.ColorGroup.Inactive, QPalette.ColorRole.HighlightedText, active_text)
        self.data_table.setPalette(palette)

        self.data_table.request_table_settings.connect(self.open_table_customization)
        self.data_table.request_statistical_test.connect(self.controller.run_statistical_test_from_selection)
        self.data_table.columnSortRequested.connect(self.controller.sort_column)
        self.data_table.columnFilterRequested.connect(self.controller.focus_filter_for_column)
        self.data_table.columnQuickPlotRequested.connect(self.columnQuickPlotRequested.emit)
        self.data_table.columnRenameRequested.connect(self.controller.rename_column_by_name)
        self.data_table.columnDuplicateRequested.connect(self.controller.duplicate_column_by_name)
        self.data_table.columnChangeTypeRequested.connect(self.controller.change_column_type_by_name)
        self.data_table.columnFillMissingRequested.connect(self.controller.fill_missing_for_column)
        self.data_table.columnDropRequested.connect(self.controller.drop_column_by_name)

        data_table_icon: QIcon | QIcon = IconBuilder.build(IconType.DataExplorerIcon)
        self.data_tabs.addTab(self.data_table, data_table_icon, "Data Table")

    def _setup_stats_and_test_tabs(self) -> None:
        """Sets up the statistics and test results web engine view tabs"""
        # Statistics tab
        self.stats_text = QWebEngineView()
        self.stats_text.page().setBackgroundColor(QColor(Qt.GlobalColor.transparent))

        self.stats_opacity_effect = QGraphicsOpacityEffect(self.stats_text)
        self.stats_text.setGraphicsEffect(self.stats_opacity_effect)

        self.stats_loading_widget = self._create_statistics_loading_widget()
        self.stats_container = QStackedWidget()
        self.stats_container.addWidget(self.stats_text)
        self.stats_container.addWidget(self.stats_loading_widget)
        self.stats_container.setCurrentWidget(self.stats_text)

        stats_icon: QIcon = IconBuilder.build(IconType.ExploreStatisticsIcon)
        self.data_tabs.addTab(self.stats_container, stats_icon, "Statistics")

        # Test results tab
        self.test_results_text = QWebEngineView()
        self.test_results_text.page().setBackgroundColor(Qt.GlobalColor.transparent)

        self.set_test_results_greeting()
        test_result_icon: QIcon | QIcon = IconBuilder.build(IconType.Calculator)
        self.data_tabs.addTab(self.test_results_text, test_result_icon, "Test Results")

    def _create_statistics_loading_widget(self) -> QWidget:
        """Build the loading indicator widget showing while large dataset statistics are computed"""
        loading_widget: QWidget = QWidget(self)
        loading_widget.setObjectName("StatisticsLoadingWidget")

        loading_layout: QVBoxLayout = QVBoxLayout(loading_widget)
        loading_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        loading_layout.setSpacing(12)

        loading_label: QLabel = QLabel(STATISTICS_LOADING_TEXT, loading_widget)
        loading_label.setObjectName("StatisticsLoadingLabel")
        loading_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        loading_progress: QProgressBar = QProgressBar(loading_widget)
        loading_progress.setObjectName("StatisticsLoadingProgress")
        loading_progress.setRange(0, 0)
        loading_progress.setTextVisible(False)
        loading_progress.setFixedWidth(240)

        loading_layout.addWidget(loading_label)
        loading_layout.addWidget(loading_progress, 0, Qt.AlignmentFlag.AlignHCenter)
        return loading_widget

    def _setup_right_panel(self) -> QWidget:
        """Sets up the right side operations panel"""
        right_widget: QWidget | QWidget = QWidget()
        right_layout: QVBoxLayout | QVBoxLayout = QVBoxLayout(right_widget)
        right_layout.setContentsMargins(0, 0, 0, 0)

        self.operations_panel = DataOperationsPanel(parent=self, controller=self.controller)

        right_layout.addWidget(self.operations_panel)
        self.right_widget = right_widget

        return right_widget

    def _on_table_double_clicked(self, index: QModelIndex) -> None:
        """
        Guidance if trying to edit without edit mode enabled
        Enables edit mode and focuses the clicked cell

        :param index: The model index of the clicked cell
        """
        if not self.is_editing:
            global_signals.request_toast(
                "Edit Mode Enabled", "You can now edit the cells", ToastLevel.INFO
            )
            self.toolbar.set_edit_mode(True)
            self.data_table.edit(index)

    def toggle_edit_mode(self, is_editing: bool) -> None:
        """
        Toggles the edit mode in the data table based on toolbar state

        :param is_editing: Flag indicating whether the edit mode has been enabled
        """
        self.is_editing = is_editing
        self._update_edit_triggers()

        log_msg: str = (
            "Edit Mode Enabled. You can now edit the cells in the data table"
            if self.is_editing
            else "Edit Mode Disabled"
        )
        self.status_bar.log(log_msg, LogLevel.INFO)

        current_model = self.data_table.model()
        if isinstance(current_model, DataTableModel):
            current_model.set_editable(self.is_editing)
        else:
            self.refresh_data_view()

    def open_search_bar(self) -> None:
        """Show the inline search bar and focus input"""
        if self.data_handler.df is None:
            return
        self.search_bar.open_search()

    def highlight_cell(self, row_index: int, column_index: int):
        """Scrolls to and highlights the specified index cell in the data table"""
        if self.data_table.model() is None:
            return

        index = self.data_table.model().index(row_index, column_index)
        if index.isValid():
            self.data_table.selectionModel().select(
                index,
                QItemSelectionModel.SelectionFlag.ClearAndSelect
            )
            self.data_table.setCurrentIndex(index)
            self.data_table.scrollTo(index, QTableView.ScrollHint.PositionAtCenter)
            self.data_table.setFocus()

    def _on_table_data_mutated(self) -> None:
        """Handles changes to the data table model"""
        self.update_statistics()
        self.data_modified.emit()

    def refresh_data_view(self, reload_model: bool = True, emit_modified: bool = True) -> None:
        """Refresh the data table and statistics"""
        if self.data_handler.df is None:
            self._handle_empty_data_view()
            return

        # Detect if a completely new dataset or project has been loaded
        history_info: dict[str, Any] = self.data_handler.get_history_info()
        nodes_dict: dict[Any, Any] = history_info.get("nodes", {})
        root_id: Any | None = history_info.get("root_id")
        root_node: Any | None = nodes_dict.get(root_id)

        dataset_signature: str = f"{id(root_node)}_{getattr(self.data_handler, 'file_path', '')}_{getattr(self.data_handler, 'last_gsheet_gid', '')}"
        if getattr(self, "_last_dataset_signature", None) != dataset_signature:
            if not hasattr(self.data_handler, "test_results_history") or not self.data_handler.test_results_history:
                self.set_test_results_greeting()
                if not hasattr(self, "data_tabs") or self.data_tabs is None:
                    return
                self.data_tabs.setCurrentIndex(0)
            else:
                controller = getattr(self, "controller", None)
                if not controller or not hasattr(controller, "_render_test_results_page"):
                    return
                controller._render_test_results_page()
            self._last_dataset_signature = dataset_signature

        if hasattr(self, "left_stack"):
            self.left_stack.setCurrentIndex(1)
        if hasattr(self, "right_widget"):
            self.right_widget.setVisible(True)

        # UI updaters
        self._update_data_model(reload_model)
        self._update_edit_triggers()
        self._update_column_selectors()
        self.update_statistics()
        self._update_data_source_status()
        self._update_subsets_status()
        self._update_history_list()
        if emit_modified:
            self.data_modified.emit()

    def _handle_empty_data_view(self) -> None:
        """Clears the UI when no data is loaded"""
        if hasattr(self, "left_stack"):
            self.left_stack.setCurrentIndex(0)

        if hasattr(self, "landing_page"):
            self.landing_page.refresh_recent_projects()

        if hasattr(self, "right_widget"):
            self.right_widget.setVisible(False)

        if hasattr(self, "data_table") and self.data_table is not None:
            self.data_table.setModel(None)

        self._reset_statistics_state()

        if hasattr(self, "test_results_text") and self.test_results_text is not None:
            self.set_test_results_greeting()

        if hasattr(self, "toolbar"):
            self.toolbar.set_refresh_visible(False)

        self.status_bar.set_data_source("")
        self.status_bar.set_view_context("", "normal")

        self._last_dataset_signature = None
        if hasattr(self, "data_tabs") and self.data_tabs is not None:
            self.data_tabs.setCurrentIndex(0)

    def _update_data_model(self, reload_model: bool) -> None:
        """Updates the table model and restores sorting states"""
        if not reload_model:
            return

        df: DataFrame | None = self.data_handler.df
        if not hasattr(self, "model") or not isinstance(self.model, DataTableModel):
            self.model = DataTableModel(
                self.data_handler,
                editable=self.is_editing,
                float_precision=self.table_settings.precision,
                conditional_rules=self.table_settings.formatting_rules
            )
            self.model.set_bool_render_style(self.table_settings.render_bools)
            self.model.set_nan_display(self.table_settings.nan_display)
            self.model.set_thousands_separator(self.table_settings.thousands_sep)
            self.model.set_scientific_notation(self.table_settings.scientific_notation)

            self.model.columnsInserted.connect(self._update_column_selectors)
            self.model.modelDataModified.connect(self._on_table_data_mutated)
            self.data_table.setSortingEnabled(False)
            self.data_table.setModel(self.model)
        else:
            self.model.update_data()
            self.data_table.setSortingEnabled(False)

            if self.data_table.model() is not self.model:
                self.data_table.setModel(self.model)

        header = self.data_table.horizontalHeader()
        header.blockSignals(True)

        if not self.data_handler.sort_state:
            header.setSortIndicator(-1, Qt.SortOrder.AscendingOrder)
        else:
            col_name, ascending = self.data_handler.sort_state
            try:
                col_index = list(df.columns).index(col_name)
                order = (Qt.SortOrder.AscendingOrder if ascending else Qt.SortOrder.DescendingOrder)
                header.setSortIndicator(col_index, order)
            except ValueError:
                header.setSortIndicator(-1, Qt.SortOrder.AscendingOrder)

        header.blockSignals(False)
        self.data_table.setSortingEnabled(True)

    def _update_edit_triggers(self) -> None:
        """Sets the table edit triggers based on the editing state"""
        if self.is_editing:
            self.data_table.setEditTriggers(QTableView.EditTrigger.DoubleClicked | QTableView.EditTrigger.AnyKeyPressed)
        else:
            self.data_table.setEditTriggers(QTableView.EditTrigger.NoEditTriggers)

    def _update_column_selectors(self) -> None:
        """Updates column selection boxes"""
        df: DataFrame | None = self.data_handler.df
        columns: list[str] = [str(col) for col in df.columns] if df is not None else []
        panel: DataOperationsPanel = self.operations_panel

        DtypeChipCreator.sync_combobox(panel.filtering_tab.filter_column, df, columns)

        hidden_cols = self.controller.column_controller.hidden_columns
        panel.columns_tab.set_columns(columns, hidden_cols, df=df)
        self.controller.column_controller.apply_column_visibility()

        DtypeChipCreator.sync_combobox(panel.datetime_tab.dt_source_combo, df, columns)
        DtypeChipCreator.sync_combobox(panel.datetime_tab.dt_start_combo, df, columns)
        DtypeChipCreator.sync_combobox(panel.datetime_tab.dt_end_combo, df, columns)

        if hasattr(panel, "transform_tab") and hasattr(panel.transform_tab, "sort_column_combo"):
            current_sort = panel.transform_tab.sort_column_combo.currentText()
            DtypeChipCreator.sync_combobox(
                panel.transform_tab.sort_column_combo, df, columns, prepend_items=["[Index]"]
            )
            if current_sort and (current_sort == "[Index]" or current_sort in columns):
                panel.transform_tab.sort_column_combo.setCurrentText(current_sort)
            elif self.data_handler.sort_state and self.data_handler.sort_state[0] in columns:
                panel.transform_tab.sort_column_combo.setCurrentText(self.data_handler.sort_state[0])
            elif self.data_handler.sort_state and self.data_handler.sort_state[0] is None:
                panel.transform_tab.sort_column_combo.setCurrentText("[Index]")

        if hasattr(panel, "subsets_tab") and hasattr(panel.subsets_tab, "subset_column_combo"):
            try:
                DtypeChipCreator.sync_combobox(panel.subsets_tab.subset_column_combo, df, columns)
            except Exception as error:
                logger.warning(f"Could not update subset columns: {error}")
                self.status_bar.log(f"Warning: Could not update subset columns: {error}", LogLevel.WARNING)

        if not self.plot_tab:
            return
        self.plot_tab.update_column_combo()

    def _update_data_source_status(self) -> None:
        """Updates the status bar and refreshes buttons based on data source"""
        if self.data_handler.has_google_sheets_import():
            self.toolbar.set_refresh_visible(True)
            display_name = self.data_handler.last_gsheet_name
            if not display_name:
                display_name = f"GID: {self.data_handler.last_gsheet_gid}"
            self.status_bar.set_data_source(f"Google Sheets: {display_name}")
        elif hasattr(self.data_handler, "file_path") and self.data_handler.file_path:
            try:
                file_name = Path(self.data_handler.file_path).name
            except Exception:
                file_name = str(self.data_handler.file_path)

            self.status_bar.set_data_source(f"Local File: {file_name}")
            self.toolbar.set_refresh_visible(False)
        else:
            self.status_bar.set_data_source("New")
            self.toolbar.set_refresh_visible(False)

    def _update_subsets_status(self) -> None:
        """Refreshes subset info and updates status bar"""
        try:
            if hasattr(self, "subset_manager"):
                self.subset_manager.clear_cache()
            if hasattr(self, "active_subsets_list"):
                self.controller.refresh_active_subsets()
        except Exception as Error:
            logger.warning(f"Could not refresh subsets: {Error}")
            self.status_bar.log(f"Warning: Could not refresh subsets: {Error}", LogLevel.WARNING)

        inserted_name: Any | None = getattr(self.data_handler, "inserted_subset_name", None)
        agg_name: Any | None = getattr(self.data_handler, "viewing_aggregation_name", None)

        if agg_name:
            self.status_bar.set_view_context(f"Viewing Aggregation: {agg_name}")
        elif inserted_name:
            self.status_bar.set_view_context(f"Viewing Subset: {inserted_name}")
        else:
            self.status_bar.set_view_context("", "normal")

    def _update_history_list(self) -> None:
        """Updates the history list and pipeline graph for the branching tree system."""
        panel: DataOperationsPanel = self.operations_panel
        if not hasattr(panel, "history_tab") or not hasattr(panel.history_tab, "history_list"):
            return

        panel.history_tab.history_list.clear()

        history_information: dict[str, Any] = self.data_handler.get_history_info()
        nodes_dict: dict[Any, Any] = history_information.get("nodes", {})
        current_node_id: Any | None = history_information.get("current_node_id")
        root_id: Any | None = history_information.get("root_id")

        if not nodes_dict or not current_node_id or not root_id:
            return

        for node in nodes_dict.values():
            if not node.diff_record or "type" in node.diff_record.metadata:
                continue
            node.diff_record.metadata["type"] = node.diff_record.operation_type.value

        path_to_current: list[Any | None] = []
        curr: Any | None = current_node_id
        while curr:
            path_to_current.append(curr)
            curr = nodes_dict[curr].parent_id if curr in nodes_dict else None
        path_to_current.reverse()

        item_height: int = 32

        def style_item(item: QListWidgetItem, is_active: bool, text: str) -> None:
            item.setSizeHint(QSize(0, item_height))
            font: QFont | None = item.font()
            font.setPointSize(9)

            if not is_active:
                item.setText(text)
                font.setWeight(QFont.Weight.Medium)
                item.setFont(font)
                item.setForeground(QColor("#334155"))
            else:
                item.setText(f"{text}  ← Active")
                font.setWeight(QFont.Weight.Bold)
                item.setFont(font)
                try:
                    active_color: QColor | QColor = QColor(ThemeColors.MainColor)
                    bg_color: QColor | QColor = QColor(ThemeColors.MainColor)
                    bg_color.setAlpha(25)
                except Exception:
                    active_color = QColor("#2563eb")
                    bg_color = QColor("#dbeafe")
                item.setForeground(active_color)
                item.setBackground(bg_color)

        initial_item: QListWidgetItem | QListWidgetItem = QListWidgetItem("0. Initial Data")
        initial_item.setData(Qt.ItemDataRole.UserRole, root_id)
        initial_item.setIcon(IconBuilder.build(IconType.DataExplorerIcon))
        initial_item.setToolTip("The original data state upon import or creation")
        style_item(initial_item, root_id == current_node_id, "0. Initial Data")
        panel.history_tab.history_list.addItem(initial_item)

        for i, node_id in enumerate(path_to_current):
            if node_id == root_id:
                continue

            node = nodes_dict[node_id]
            operation = node.diff_record.metadata
            operation_type = operation.get("type", "Unknown")
            operation_text: str = self._format_operation_text(operation)

            item: QListWidgetItem | QListWidgetItem = QListWidgetItem(f"{i}. {operation_text}")
            item.setData(Qt.ItemDataRole.UserRole, node_id)
            item.setIcon(self._get_icon_for_operation(operation_type))

            details: str = "".join(
                f"<li><b>{k}</b>: {v}</li>" for k, v in operation.items() if k != "type" and not k.endswith("_index"))
            item.setToolTip(
                f"<b>Operation Details:</b><br><ul style='margin-top: 4px; margin-bottom: 0px;'>{details}</ul>")

            style_item(item, node_id == current_node_id, f"{i}. {operation_text}")
            panel.history_tab.history_list.addItem(item)

        if current_node_id in nodes_dict:
            for child_id in nodes_dict[current_node_id].children_ids:
                child_node = nodes_dict[child_id]
                operation = child_node.diff_record.metadata
                operation_type = operation.get("type", "Unknown")
                operation_text = self._format_operation_text(operation)

                item = QListWidgetItem(f"↳ [Branch] {operation_text}")
                item.setData(Qt.ItemDataRole.UserRole, child_id)
                item.setIcon(self._get_icon_for_operation(operation_type))

                font = item.font()
                font.setItalic(True)
                font.setPointSize(9)
                item.setFont(font)
                item.setForeground(QColor("#94A3B8"))
                item.setSizeHint(QSize(0, item_height))

                panel.history_tab.history_list.addItem(item)

        for i in range(panel.history_tab.history_list.count()):
            if panel.history_tab.history_list.item(i).data(Qt.ItemDataRole.UserRole) == current_node_id:
                panel.history_tab.history_list.scrollToItem(panel.history_tab.history_list.item(i))
                break

        if hasattr(panel.history_tab, "pipeline_graph"):
            panel.history_tab.pipeline_graph.build_graph(nodes_dict, root_id, current_node_id,
                                                         self._format_operation_text)

    def _get_icon_for_operation(self, operation_type: str) -> QIcon:
        match operation_type:
            case "filter" | "filter_multiple":
                return IconBuilder.build(IconType.Filter)
            case "clear_filters":
                return IconBuilder.build(IconType.ClearFilter)
            case "drop_column":
                return IconBuilder.build(IconType.DropColumn)
            case "rename_column":
                return IconBuilder.build(IconType.RenameColumn)
            case "change_data_type":
                return IconBuilder.build(IconType.ChangeDataType)
            case "fill_missing":
                return IconBuilder.build(IconType.FillMissingValues)
            case "drop_missing":
                return IconBuilder.build(IconType.DropMissingValues)
            case "drop_duplicates":
                return IconBuilder.build(IconType.RemoveDuplicates)
            case "aggregate" | "melt" | "pivot" | "merge" | "concatenate" | "bin_column" | "normalize":
                return IconBuilder.build(IconType.DataTransform)
            case "sort":
                return IconBuilder.build(IconType.Sort)
            case "computed_column":
                return IconBuilder.build(IconType.Calculator)
            case "text_manipulation" | "split_column" | "regex_replace":
                return IconBuilder.build(IconType.TextOperation)
            case "duplicate_column":
                return IconBuilder.build(IconType.DuplicateColumn)
            case "extract_date_component" | "calculate_date_difference":
                return IconBuilder.build(IconType.DatetimeTools)
            case "remove_rows" | "clip_outliers" | "flag_outliers":
                return IconBuilder.build(IconType.DataCleaning)
            case _:
                return IconBuilder.build(IconType.History)

    def switch_to_plot_tab(self):
        """Helper to swtich to the plot tab"""
        self.request_switch_to_plot.emit()

    def mark_statistics_stale(self) -> None:
        """Mark the statistics tab report as outdated and invalidate jobs"""
        self._is_statistics_stale = True
        self._is_statistics_loading = False
        self._statistics_generation_token += 1
        self._stats_loading_timer.stop()

    def _is_statistics_tab_active(self) -> bool:
        """Return True when the statistics tab is currently selected"""
        if self.data_tabs is None or self.stats_container is None:
            return False
        return self.data_tabs.currentWidget() is self.stats_container

    def _on_data_tab_changed(self, index: int) -> None:
        """Regenerate statistics when switching to a stale statistics tab"""
        if self.data_tabs is None or self.stats_container is None:
            return

        if self.data_tabs.widget(index) is not self.stats_container:
            return

        if not self._is_statistics_stale or self.data_handler.df is None:
            return

        self._start_statistics_generation()

    def update_statistics(self, force: bool = False) -> None:
        """Update the statistics tab when active"""

        if self.data_handler.df is None:
            self._reset_statistics_state()
            return

        if not force and not self._is_statistics_tab_active():
            self.mark_statistics_stale()
            return

        self._start_statistics_generation()

    def _start_statistics_generation(self) -> None:
        """Async HTML report generation for the current DataFrame"""
        df: DataFrame | None = self.data_handler.df
        if df is None or self.stats_text is None:
            return

        self._statistics_generation_token += 1
        generation_token: int = self._statistics_generation_token
        self._is_statistics_loading = True
        self._stats_loading_timer.stop()

        df_snapshot: DataFrame = df.copy(deep=False)
        if df_snapshot.size >= LARGE_DATASET_CELL_THRESHOLD:
            self._show_statistics_loading_indicator()
        else:
            self._stats_loading_timer.start()

        worker: StatisticsGenerationWorker = StatisticsGenerationWorker(
            df=df_snapshot,
            generator=self.stats_generator,
            generation_token=generation_token
        )
        worker.signals.finished.connect(self._on_statistics_generated)
        worker.signals.error.connect(self._on_statistics_generation_error)
        QThreadPool.globalInstance().start(worker)

    def _show_statistics_loading_indicator(self) -> None:
        """Display the loading indicator if statistcs generation is still in progress"""
        if not self._is_statistics_loading:
            return

        if self.stats_container is None or self.stats_loading_widget is None:
            return

        self.stats_container.setCurrentWidget(self.stats_loading_widget)

    def _on_statistics_generated(self, generation_token: int, final_html: str) -> None:
        """Render the generated HTML if result is matching request"""
        if generation_token != self._statistics_generation_token:
            return
        if self.stats_text is None or self.stats_container is None:
            return

        self._stats_loading_timer.stop()
        self._is_statistics_loading = False
        self._is_statistics_stale = False

        self.stats_container.setCurrentWidget(self.stats_text)
        self.stats_text.setHtml(final_html)
        self._animate_statistics_reveal()

    def _on_statistics_generation_error(self, generation_token: int, error_message: str) -> None:
        """Display error message when generation of statistics has failed"""
        if generation_token != self._statistics_generation_token:
            return
        if self.stats_text is None or self.stats_container is None:
            return

        self._stats_loading_timer.stop()
        self._is_statistics_loading = False
        logger.error("Error generating statistics report: %s", error_message)

        self.stats_container.setCurrentWidget(self.stats_text)
        self.stats_text.setHtml(
            f"<p style='color: red;'>Error loading data info: {error_message}</p>"
        )

    def _animate_statistics_reveal(self) -> None:
        """Fade in statistics web view after new HTML is loaded"""
        self.stats_animation = QPropertyAnimation(self.stats_opacity_effect, b"opacity")
        self.stats_animation.setDuration(STATISTICS_FADE_DURATION_MS)
        self.stats_animation.setStartValue(0.0)
        self.stats_animation.setEndValue(1.0)
        self.stats_animation.setEasingCurve(QEasingCurve.Type.InOutQuad)
        self.stats_animation.start()

    def _reset_statistics_state(self) -> None:
        """INValidate pending statistics and clear the statistics view"""
        self._statistics_generation_token += 1
        self._is_statistics_loading = False
        self._is_statistics_stale = False
        self._stats_loading_timer.stop()

        if self.stats_container is not None and self.stats_text is not None:
            self.stats_container.setCurrentWidget(self.stats_text)
        if self.stats_text is not None:
            self.stats_text.setHtml("")

    def clear(self):
        """Clear the data tab contents and restore the initial empty view"""
        if hasattr(self, "model"):
            del self.model

        self._reset_statistics_state()
        if hasattr(self, "test_results_text"):
            self.set_test_results_greeting()

        if hasattr(self, "toolbar"):
            self.toolbar.set_refresh_visible(False)
        self.status_bar.set_data_source("")
        self.status_bar.set_view_context("", "normal")

        self._last_dataset_signature = None
        if hasattr(self, "data_tabs") and self.data_tabs is not None:
            self.data_tabs.setCurrentIndex(0)

    def _format_operation_text(self, operation: dict) -> str:
        """Formatter for operation dict back to better text handling"""
        operation_type: str = operation.get("type", "Unknown")

        match operation_type:
            case "filter":
                return f"Filter: {operation.get('column')} {operation.get('condition')} '{operation.get('value')}'"
            case "filter_multiple":
                filters = operation.get("filters", [])
                return f"Advanced Filter ({len(filters)} conditions)"
            case "clear_filters":
                return "Clear Filters"
            case "drop_column":
                cols = operation.get("columns", operation.get("column", ""))
                if isinstance(cols, list):
                    if len(cols) > 3:
                        return f"Drop Columns: {', '.join(cols[:3])} and {len(cols) - 3} more"
                    return f"Drop Columns: {', '.join(cols)}"
                return f"Drop Column: {cols}"
            case "rename_column":
                return f"Rename: {operation.get('old_name')} -> {operation.get('new_name')}"
            case "set_index":
                return f"Set Index: {operation.get('column')}"
            case "reset_index":
                return "Reset Index"
            case "change_data_type":
                return f"Data type change: {operation.get('column')} -> {operation.get('new_type')}"
            case "fill_missing":
                col: str = operation.get("column", "All Columns")
                return f"Fill missing: {col} ({operation.get('method')})"
            case "drop_missing":
                return "Drop missing Values"
            case "drop_duplicates":
                return "Remove Duplicate Values"
            case "aggregate":
                group_by: list[Any] = operation.get("group_by", [])
                return f"Aggregate: Grouped by {len(group_by)} cols"
            case "melt":
                return "Melt/Unpivot Data"
            case "pivot":
                index_cols: list[Any] = operation.get("index", [])
                return f"Pivot Table (Index: {index_cols})"
            case "merge":
                return f"Merge Data ({operation.get('how', 'inner')})"
            case "concatenate":
                return "Append / Concatenate Data"
            case "sort":
                direction: str = "Asc" if operation.get("ascending") else "Desc"
                return f"Sort: {operation.get('column')} ({direction})"
            case "computed_column":
                return f"Compute: {operation.get('new_column')}"
            case "bin_column":
                return f"Bin: {operation.get('column')} -> {operation.get('new_column')}"
            case "text_manipulation":
                return f"Text Op: {operation.get('operation')} on {operation.get('column')}"
            case "split_column":
                return f"Split: {operation.get('column')}"
            case "regex_replace":
                return f"Regex Replace on {operation.get('column')}"
            case "remove_rows":
                rows: list[Any] = operation.get("rows", [])
                return f"Remove Rows ({len(rows)} rows)"
            case "clip_outliers":
                return f"Clip Outliers ({operation.get('method')})"
            case "duplicate_column":
                return f"Duplicate: {operation.get('column')} -> {operation.get('new_column')}"
            case "normalize":
                return f"Normalize ({operation.get('method')})"
            case "extract_date_component":
                return f"Extract: {operation.get('component')} from {operation.get('column')}"
            case "calculate_date_difference":
                return f"Date Diff: {operation.get('end_column')} - {operation.get('start_column')}"
            case "flag_outliers":
                return f"Flag Outliers: {operation.get('new_column_name')}"
            case _:
                return f"{operation_type.replace('_', ' ').title()}"

    def open_table_customization(self):
        """Opens the settings dialog for the table customzation"""
        if self.data_handler.df is None:
            return

        # Get the current settings
        current_font = self.data_table.font()
        current_font_size = current_font.pointSize()
        if current_font_size <= 0:
            current_font_size = 10

        current_alt_color = (
            self.data_table.palette().color(QPalette.ColorRole.AlternateBase).name()
        )

        current_settings = {
            "alternating_rows"          : self.data_table.alternatingRowColors(),
            "alt_color"                 : current_alt_color,
            "show_grid"                 : self.data_table.showGrid(),
            "grid_color"                : self.table_settings.grid_color,
            "grid_style"                : self.table_settings.grid_style,
            "show_h_headers"            : self.data_table.horizontalHeader().isVisible(),
            "show_v_headers"            : self.data_table.verticalHeader().isVisible(),
            "font_family"               : current_font.family(),
            "font_size"                 : current_font_size,
            "word_wrap"                 : self.data_table.wordWrap(),
            "selection_behavior"        : self.data_table.selectionBehavior(),
            "float_precision"           : self.table_settings.precision,
            "thousands_separator"       : self.table_settings.thousands_sep,
            "scientific_notation"       : self.table_settings.scientific_notation,
            "nan_display"               : self.table_settings.nan_display,
            "conditional_rules"         : self.table_settings.formatting_rules,
            "text_alignment"            : self.table_settings.text_alignment,
            "render_bools_as_checkboxes": self.table_settings.render_bools,
            "column_names"              : list(self.data_handler.df.columns) if self.data_handler.df is not None else []
        }

        dialog: TableCustomizationDialog = TableCustomizationDialog(current_settings, self)
        dialog.settings_applied.connect(self.apply_table_settings)
        if not dialog.exec():
            return
        settings: dict = dialog.get_settings()
        self.apply_table_settings(settings)

    def apply_table_settings(self, settings: dict) -> None:
        """
        Applies a dictionary of customization settings to the data table and its model.
        Used for both live previewing (Apply) and final confirmation (OK).
        """
        self.table_settings.precision = settings.get("float_precision", 2)
        self.table_settings.formatting_rules = settings.get("conditional_rules", [])
        self.table_settings.text_alignment = settings.get("text_alignment", "Left")
        self.table_settings.render_bools = settings.get("render_bools_as_checkboxes", True)
        self.table_settings.nan_display = settings.get("nan_display", "NaN")
        self.table_settings.thousands_sep = settings.get("thousands_separator", False)
        self.table_settings.scientific_notation = settings.get("scientific_notation", False)
        self.table_settings.grid_style = settings.get("grid_style", "Solid Line")
        self.table_settings.grid_color = settings.get("grid_color", "#D3D3D3")

        self.data_table.setAlternatingRowColors(settings["alternating_rows"])
        if settings["alternating_rows"]:
            palette = self.data_table.palette()
            palette.setColor(
                QPalette.ColorRole.AlternateBase, QColor(settings["alt_color"])
            )
            self.data_table.setPalette(palette)

        self.data_table.setShowGrid(settings["show_grid"])
        pen_style: Qt.PenStyle = Qt.PenStyle.SolidLine
        if self.table_settings.grid_style == "Dash Line":
            pen_style = Qt.PenStyle.DashLine
        elif self.table_settings.grid_style == "Dot Line":
            pen_style = Qt.PenStyle.DotLine
        self.data_table.setGridStyle(pen_style)

        if settings.get("show_grid"):
            grid_qcolor: QColor = QColor(self.table_settings.grid_color)
            if grid_qcolor.isValid():
                palette = self.data_table.palette()
                palette.setColor(QPalette.ColorRole.Mid, grid_qcolor)
                self.data_table.setPalette(palette)

        self.data_table.horizontalHeader().setVisible(settings["show_h_headers"])
        self.data_table.verticalHeader().setVisible(settings["show_v_headers"])

        font: QFont | QFont = QFont(settings["font_family"])
        font.setPointSize(settings["font_size"])
        self.data_table.setFont(font)

        self.data_table.setWordWrap(settings["word_wrap"])
        self.data_table.setSelectionBehavior(settings["selection_behavior"])

        if settings["word_wrap"]:
            self.data_table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
            self.data_table.resizeColumnsToContents()
        else:
            self.data_table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
            self.data_table.verticalHeader().setDefaultSectionSize(32)

        if self.data_table.model() and isinstance(self.data_table.model(), DataTableModel):
            self.data_table.model().set_float_precision(self.table_settings.precision)
            self.data_table.model().set_conditional_rules(self.table_settings.formatting_rules)
            self.data_table.model().set_bool_render_style(self.table_settings.render_bools)

            self.data_table.model().set_nan_display(self.table_settings.nan_display)
            self.data_table.model().set_thousands_separator(self.table_settings.thousands_sep)
            self.data_table.model().set_scientific_notation(self.table_settings.scientific_notation)

            self.data_table.model().layoutChanged.emit()

        self.status_bar.log("Table settings updated", LogLevel.SUCCESS)

    def get_selection_state(self):
        """Returns the currently selected row indicies and column names"""
        if self.data_table is None or self.data_table.selectionModel() is None:
            return [], []

        indexes = self.data_table.selectionModel().selectedIndexes()
        if not indexes:
            return [], []

        selected_rows = sorted(list(set(index.row() for index in indexes)))
        if self.data_handler.df is None:
            selected_columns = []
        else:
            col_indices = sorted(list(set(index.column() for index in indexes)))
            selected_columns = []
            for i in col_indices:
                if i < len(self.data_handler.df.columns):
                    selected_columns.append(self.data_handler.df.columns[i])

        return selected_rows, selected_columns

    def set_test_results_greeting(self):
        """Sets the initial instructions for the Test Results tab"""
        try:
            greeting_path: Path = Path.cwd() / "resources" / "stats_test_result_greeting.html"
            if not greeting_path.exists():
                greeting_html: str = (
                    "<div style='text-align: center; font-family: sans-serif; padding: 40px; color: #64748b;'>"
                    "<h2>Statistical Test Suite</h2>"
                    "<p>Run a statistical test from the table to see results here.</p>"
                    "</div>"
                )
            else:
                with open(greeting_path, "r", encoding="utf-8") as file:
                    greeting_html = file.read()
        except Exception as ReadGreetingError:
            self.status_bar.log(f"Failed to load greeting HTML: {str(ReadGreetingError)}", LogLevel.ERROR)
            greeting_html = (
                "<div style='text-align: center; font-family: sans-serif; padding: 40px; color: #64748b;'>"
                "<h2>Statistical Test Suite</h2>"
                "<p>Test Results will appear here.</p>"
                "</div>"
            )

        if not hasattr(self, 'test_results_text') or self.test_results_text is None:
            return
        self.test_results_text.setHtml(greeting_html)
