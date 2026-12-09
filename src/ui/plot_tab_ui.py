# ui/plot_tab_ui.py
import sys
from pathlib import Path

from PyQt6.QtCore import QEvent, QObject, QSettings, Qt
from PyQt6.QtGui import QColor, QIcon, QKeySequence
from PyQt6.QtWebEngineWidgets import QWebEngineView
from PyQt6.QtWidgets import QFontComboBox, QFrame, QGraphicsDropShadowEffect, QHBoxLayout, QPushButton, QSizePolicy, QSplitter, QStackedLayout, QToolBox, QToolButton, QVBoxLayout, \
    QWidget
from matplotlib.backends.backend_qt import NavigationToolbar2QT as NavigationToolbar
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as FigureCanvas

from icons import IconBuilder, IconType
from src.ui.components.plot_settings_panel import PlotSettingsPanel
from src.ui.widgets.DrawingOrderWidgets import DrawingOrderFloatingActionButton, DrawingOrderPopup

class PlotTabUI(QWidget):
    """
    Skeleton of the entire PlotStudio interface.
    Consists of a dual column layout with the FigureCanvas and the NavigationToolbar to the left
    PlotSettingsPanel to the right and a splitter down the middle.
    """

    def __init__(self) -> None:
        super().__init__()

    def init_ui(self, canvas: FigureCanvas, toolbar: NavigationToolbar) -> None:
        main_layout = QHBoxLayout(self)

        left_layout = QVBoxLayout()
        left_layout.setContentsMargins(12, 12, 12, 12)
        left_layout.setSpacing(10)

        self.canvas = canvas
        canvas_index = 1
        self.toolbar = toolbar
        self.toolbar.setObjectName("MatplotlibToolbar")
        tools_to_remove = ["Subplots", "Save"]
        for action in self.toolbar.actions():
            if hasattr(action, "text") and callable(action.text):
                if action.text() in tools_to_remove:
                    self.toolbar.removeAction(action)

        for button in self.toolbar.findChildren(QToolButton):
            button.setCursor(Qt.CursorShape.PointingHandCursor)

        self.canvas_container = QFrame()
        self.canvas_container.setObjectName("CanvasContainer")

        self.canvas_stack = QStackedLayout(self.canvas_container)
        self.canvas_stack.setContentsMargins(0, 0, 0, 0)
        self.canvas_stack.addWidget(self.canvas)

        self.empty_state_view = QWebEngineView()
        self.empty_state_view.page().setBackgroundColor(Qt.GlobalColor.transparent)
        self.web_view = self.empty_state_view
        self.canvas_stack.addWidget(self.empty_state_view)

        self.canvas_stack.setCurrentWidget(self.empty_state_view)

        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.toolbar.addWidget(spacer)

        is_mac = sys.platform == "darwin"
        copy_shortcut_label = "⌘+Shift+C" if is_mac else "Ctrl+Shift+C"

        self.copy_plot_button = QToolButton()
        self.copy_plot_button.setObjectName("CopyPlotToolbarButton")
        self.copy_plot_button.setIcon(IconBuilder.build(IconType.Copy))
        self.copy_plot_button.setShortcut(QKeySequence("Ctrl+Shift+C"))
        self.copy_plot_button.setToolTip(f"Copy plot image to clipboard ({copy_shortcut_label})")
        self.toolbar.addWidget(self.copy_plot_button)

        icon_name = "macOSCmdLogo.svg" if is_mac else "windows_logo.svg"
        icon_path = Path.cwd() / "icons" / icon_name

        self.shortcut_button = QPushButton()
        self.shortcut_button.setObjectName("ShortcutViewerButton")
        self.shortcut_button.setIcon(QIcon(str(icon_path)))
        self.shortcut_button.setToolTip("View Keyboard && Mouse shortcuts")
        self.toolbar.addWidget(self.shortcut_button)

        shadow_effect = QGraphicsDropShadowEffect(self)
        shadow_effect.setBlurRadius(20)
        shadow_effect.setColor(QColor(0, 0, 0, 30))
        shadow_effect.setOffset(0, 4)
        self.canvas_container.setGraphicsEffect(shadow_effect)
        self.canvas.figure.patch.set_alpha(0.0)

        left_layout.addWidget(self.toolbar)
        left_layout.addWidget(self.canvas_container, 1)

        right_layout = QVBoxLayout()

        self.settings_panel = PlotSettingsPanel(parent=self)
        self.custom_tabs = self.settings_panel.custom_tabs

        for name, obj in vars(self.settings_panel).items():
            if isinstance(obj, (QWidget, QToolBox, QFontComboBox)) and not name.startswith("_"):
                setattr(self, name, obj)
            if name in ["las_latex"]:
                setattr(self, name, obj)

        right_layout.addWidget(self.settings_panel, 1)

        # Buttons at bottom
        button_layout = QHBoxLayout()

        self.plot_button = QPushButton("Generate Plot")
        self.plot_button.setObjectName("MainActionButton")
        self.plot_button.setMinimumHeight(40)
        self.plot_button.setIcon(IconBuilder.build(IconType.GeneratePlot))
        self.plot_button.setShortcut(QKeySequence("Ctrl+Return"))

        self.save_plot_button = QPushButton("Save Plot")
        self.save_plot_button.setMinimumHeight(40)
        self.save_plot_button.setIcon(IconBuilder.build(IconType.SavePlot))
        self.save_plot_button.setShortcut(QKeySequence("Ctrl+Alt+S"))
        self.save_plot_button.setToolTip("Export the current plot to PNG, PDF or SVG")

        self.clear_button = QPushButton("Clear")
        self.clear_button.setMinimumHeight(40)
        self.clear_button.setIcon(IconBuilder.build(IconType.ClearPlot))

        self.editor_button = QPushButton("Open Python Editor")
        self.editor_button.setMinimumHeight(40)
        self.editor_button.setShortcut(QKeySequence("Ctrl+Alt+E"))
        self.editor_button.setIcon(IconBuilder.build(IconType.OpenPythonEditor))
        self.editor_button.setToolTip("Open the code editor to view/write python code for the plot.")

        button_layout.addWidget(self.plot_button)
        button_layout.addWidget(self.clear_button)
        button_layout.addWidget(self.editor_button)
        button_layout.addWidget(self.save_plot_button)

        right_layout.addLayout(button_layout)

        # Set layouts
        left_widget = QWidget()
        left_widget.setLayout(left_layout)
        right_widget = QWidget()
        right_widget.setLayout(right_layout)

        # Create splitter
        self.splitter: QSplitter = self._create_splitter(left_widget, right_widget)
        self.splitter.setChildrenCollapsible(False)
        main_layout.addWidget(self.splitter)

        self._setup_drawing_order_ui()

        self.setLayout(main_layout)

    def save_splitter_state(self, settings: QSettings) -> None:
        """Saves the current state of the splitter to QSettings"""
        if self.splitter:
            settings.setValue("plot_tab_splitter_state", self.splitter.saveState())

    def restore_splitter_state(self, settings: QSettings) -> None:
        """Restores the state of the splitter from QSettings"""
        if self.splitter and settings.contains("plot_tab_splitter_state"):
            self.splitter.restoreState(settings.value("plot_tab_splitter_state"))

    def _setup_drawing_order_ui(self) -> None:
        self.drawing_order_fab = DrawingOrderFloatingActionButton(self.canvas_container)
        self.drawing_order_popup = DrawingOrderPopup(self.canvas_container)

        self.canvas_container.installEventFilter(self)
        self.canvas_stack.currentChanged.connect(self._raise_floating_widgets)

        self.drawing_order_fab.show()
        self.drawing_order_popup.hide()
        self._raise_floating_widgets()

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if obj is self.canvas_container and event.type() == QEvent.Type.Resize:
            self._reposition_floating_widgets()
        return super().eventFilter(obj, event)

    def _raise_floating_widgets(self, *args) -> None:
        self.drawing_order_fab.raise_()
        self.drawing_order_popup.raise_()

    def _reposition_floating_widgets(self) -> None:
        margin = 20

        fab_x = margin
        fab_y = self.canvas_container.height() - self.drawing_order_fab.height() - margin
        self.drawing_order_fab.move(fab_x, fab_y)

        popup_x = margin
        popup_y = fab_y - self.drawing_order_popup.height() - 10
        self.drawing_order_popup.move(popup_x, popup_y)

        self._raise_floating_widgets()

    def _create_splitter(self, left, right) -> QSplitter:
        """Create a splitter for resizable panels"""
        from PyQt6.QtWidgets import QSplitter
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(left)
        splitter.addWidget(right)
        splitter.setSizes([700, 300])
        return splitter
