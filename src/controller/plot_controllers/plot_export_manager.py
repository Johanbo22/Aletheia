import io
import logging
from pathlib import Path
from typing import Final, TYPE_CHECKING

from matplotlib.artist import Artist
from PyQt6.QtCore import QSettings
from PyQt6.QtGui import QImage, QPixmap
from PyQt6.QtWidgets import QApplication, QWidget

from resources.version import APPLICATION_NAME
from src.core.global_signals import ToastLevel, global_signals
from src.ui.dialogs.PlotExportDialog import PlotExportConfig, PlotExportDialog
from src.ui.status_bar import LogLevel

if TYPE_CHECKING:
    from src.ui.plot_tab import PlotTab

logger: logging.Logger = logging.getLogger(__name__)

DEFAULT_EXPORT_DPI: Final[int] = 300
CLIPBOARD_IMAGE_FORMAT: Final[str] = "png"
EXPORT_PREFS_GROUP: Final[str] = "PlotExportPreferences"
VECTOR_EXPORT_FORMATS: Final[frozenset[str]] = frozenset({"svg", "pdf", "eps", "ps"})

class PlotExportManager:
    """
    Manages exporting plots to disk and copying rendered plots to the system clipboard.
    """

    def __init__(self, plot_tab: "PlotTab") -> None:
        self.plot_tab = plot_tab
        self.view = plot_tab.view
        self.canvas = plot_tab.canvas
        self.plot_engine = plot_tab.plot_engine
        self.status_bar = plot_tab.status_bar

    def save_plot_image(self) -> None:
        """Invoke PlotExportDialog to save the current plot to disk or copy it to the clipboard"""
        if not self._has_active_plot():
            global_signals.request_toast(
                "No Plot", "No plot available to save", ToastLevel.WARNING
            )
            return

        try:
            config = self._get_export_configuration()
            if not config:
                return

            if config["to_clipboard"]:
                self._execute_clipboard_export(config)
                self._handle_clipboard_success()
                return

            filepath = config["filepath"]
            if not filepath:
                return

            self._execute_export(config)
            self._handle_export_success(filepath)

        except PermissionError:
            self._handle_permission_error()
        except (OSError, ValueError, RuntimeError) as err:
            self._handle_general_error(err)

    def copy_plot_to_clipboard(self) -> None:
        """Render the active plot in memory and copy it to system clipboard"""
        if not self._has_active_plot():
            global_signals.request_toast(
                "No Plot", "No plot available to copy", ToastLevel.WARNING
            )
            return

        try:
            config = self._build_quick_clipboard_config()
            self._execute_clipboard_export(config)
            self._handle_clipboard_success()
        except (OSError, ValueError, RuntimeError) as err:
            self._handle_clipboard_error(err)

    def _has_active_plot(self) -> bool:
        """Determine whether a rendered plot is currently in canvas view"""
        if self.plot_engine.current_figure is None:
            return False

        canvas_stack = self.plot_tab.canvas_stack
        empty_state_view = self.plot_tab.empty_state_view
        if canvas_stack is not None and empty_state_view is not None:
            if canvas_stack.currentWidget() is empty_state_view:
                return False

        return True

    def _build_quick_clipboard_config(self) -> PlotExportConfig:
        """Build an export configuration for clipboard copy using saved preferences"""
        assert self.plot_engine.current_figure is not None
        fig_width, fig_height = self.plot_engine.current_figure.get_size_inches()
        settings = QSettings(APPLICATION_NAME, EXPORT_PREFS_GROUP)

        dpi = int(settings.value("last_dpi", DEFAULT_EXPORT_DPI, type=int))
        transparent = bool(settings.value("last_transparent", False, type=bool))
        tight_layout = bool(settings.value("last_tight_layout", True, type=bool))

        return {
            "filepath"    : None,
            "width"       : float(fig_width),
            "height"      : float(fig_height),
            "dpi"         : dpi,
            "transparent" : transparent,
            "tight_layout": tight_layout,
            "format"      : CLIPBOARD_IMAGE_FORMAT,
            "to_clipboard": True,
        }

    def _get_export_configuration(self) -> PlotExportConfig:
        """Handles the PlotExportDialog invocation to get the export configuration"""
        assert self.plot_engine.current_figure is not None
        preview_pixmap = self._get_preview_pixmap()
        fig_width, fig_height = self.plot_engine.current_figure.get_size_inches()

        dialog = PlotExportDialog(
            current_dpi=DEFAULT_EXPORT_DPI,
            preview_pixmap=preview_pixmap,
            fig_width=float(fig_width),
            fig_height=float(fig_height),
            parent=self.plot_tab
        )

        if dialog.exec():
            return dialog.get_config()

        return None

    def _get_preview_pixmap(self) -> QPixmap:
        """Grabs the canvas preview while hiding the selection overlay widget"""
        hidden_overlays = self._hide_overlay_widgets()

        preview_pixmap: QPixmap = self.canvas.grab()

        self._restore_overlay_widgets(hidden_overlays)

        return preview_pixmap

    def _build_savefig_kwargs(self, config: PlotExportConfig) -> dict[str, int | str | bool | None]:
        """Build a Matplotlib save fig kwarg from export configuration"""
        kwargs: dict[str, int | str | bool | None] = {
            "dpi"        : config["dpi"],
            "bbox_inches": "tight" if config["tight_layout"] else None,
            "transparent": config["transparent"],
        }

        if not config["transparent"]:
            kwargs["facecolor"] = self.plot_tab.bg_color
        return kwargs

    @staticmethod
    def _is_vector_export(config: PlotExportConfig) -> bool:
        """Determine whether the disk export target uses a vector graphics format"""
        fmt: str = str(config.get("format", "")).strip().lower()
        if fmt in VECTOR_EXPORT_FORMATS:
            return True

        filepath: str | None = config.get("filepath")
        if filepath:
            return Path(filepath).suffix.lstrip(".").lower() in VECTOR_EXPORT_FORMATS
        return False

    def _temporarily_disable_rasterization(self) -> list[tuple[Artist, bool]]:
        """Disable rasterization on all figure artists for vector exports"""
        saved_states: list[tuple[Artist, bool]] = []
        figure = self.plot_engine.current_figure
        if figure is None:
            return saved_states

        for ax in figure.axes:
            artists: list[Artist] = list(ax.collections) + list(ax.lines) + list(ax.patches)
            for artist in artists:
                was_rasterized: bool = bool(artist.get_rasterized())
                if was_rasterized:
                    saved_states.append((artist, was_rasterized))
                    artist.set_rasterized(False)

        return saved_states

    @staticmethod
    def _restore_rasterization(saved_states: list[tuple[Artist, bool]]) -> None:
        """Restore preivously saved artist rasterization states after a vector export"""
        for artist, was_rasterized in saved_states:
            artist.set_rasterized(was_rasterized)

    def _execute_export(self, config: PlotExportConfig) -> None:
        """Perform file saving with the specified configuration"""
        assert self.plot_engine.current_figure is not None
        filepath = config["filepath"]
        if not filepath:
            raise ValueError("Target filepath is required fr disk export")

        kwargs = self._build_savefig_kwargs(config)
        original_size = self.plot_engine.current_figure.get_size_inches()
        target_size = (config["width"], config["height"])

        hidden_overlays = self._hide_overlay_widgets()
        saved_raster_states: list[tuple[Artist, bool]] = (
            self._temporarily_disable_rasterization() if self._is_vector_export(config) else []
        )

        try:
            self.plot_engine.current_figure.set_size_inches(*target_size)
            self.plot_engine.current_figure.savefig(filepath, **kwargs)
        finally:
            self._restore_rasterization(saved_raster_states)
            self.plot_engine.current_figure.set_size_inches(*original_size)
            self.canvas.draw_idle()
            self._restore_overlay_widgets(hidden_overlays)

    def _render_figure_to_png_bytes(self, config: PlotExportConfig) -> bytes:
        """
        Render the current figure to an in memory PNG byte buffer

        Temporarily hides floating canvas overlays and applies the requested export size,
        then restores the original figure size and overlays.

        :param config: Export settings controlling size, DPI, transparency, and bounding box.
        :return: Raw PNG image bytes.
        """
        assert self.plot_engine.current_figure is not None
        kwargs = self._build_savefig_kwargs(config)
        original_size = self.plot_engine.current_figure.get_size_inches()
        target_size = (config["width"], config["height"])
        buffer = io.BytesIO()

        hidden_overlays = self._hide_overlay_widgets()

        try:
            self.plot_engine.current_figure.set_size_inches(*target_size)
            self.plot_engine.current_figure.savefig(
                buffer, format=CLIPBOARD_IMAGE_FORMAT, **kwargs
            )
            return buffer.getvalue()
        finally:
            self.plot_engine.current_figure.set_size_inches(*original_size)
            self.canvas.draw_idle()
            self._restore_overlay_widgets(hidden_overlays)

    def _execute_clipboard_export(self, config: PlotExportConfig) -> None:
        """
        Render the plot to PNG bytes and place the QImage in system clipboard
        :param config: Export settings
        :raises RuntimeError: If image decoding fails or system clipboard is unavailable
        """
        png_bytes = self._render_figure_to_png_bytes(config)

        image = QImage()
        if not image.loadFromData(png_bytes, "PNG") or image.isNull():
            raise RuntimeError("Failed to decode rendered plot image for clipboard")

        clipboard = QApplication.clipboard()
        if clipboard is None:
            raise RuntimeError("System clipboard is unavailable")

        clipboard.setImage(image)

    def _hide_overlay_widgets(self) -> list[QWidget]:
        """
        Hides UI overlay widgets to prevent them from being rendered
        in the preview and in final export.
        :return: A list of widgets that were hidden so they can be restored later
        """
        hidden_widgets: list[QWidget] = []
        overlay_attributes: tuple[str, ...] = ("selection_overlay", "view_cube", "view_cube_widget")

        for parent in (self.plot_tab, self.canvas):
            for attribute in overlay_attributes:
                widget = getattr(parent, attribute, None)
                if isinstance(widget, QWidget) and widget.isVisible():
                    if widget not in hidden_widgets:
                        widget.hide()
                        hidden_widgets.append(widget)
        return hidden_widgets

    def _restore_overlay_widgets(self, widgets: list[QWidget]) -> None:
        """Restores the visibility of previously hidden overlay widgets"""
        for widget in widgets:
            if hasattr(widget, "show"):
                widget.show()

    def _handle_export_success(self, filepath: str) -> None:
        """Handles UI updates on successful disk export."""
        self.status_bar.log_action(f"Plot saved to {filepath}", level=LogLevel.SUCCESS)
        global_signals.request_toast(
            "Plot Saved", f"Plot saved to:\n{filepath}", ToastLevel.SUCCESS
        )

    def _handle_clipboard_success(self) -> None:
        """Handle UI updates on successful clipboard copy"""
        self.status_bar.log_action("Plot image copied to clipboard", level=LogLevel.SUCCESS)
        global_signals.request_toast(
            "Plot Copied", "Plot image copied to clipboard", ToastLevel.SUCCESS
        )

    def _handle_permission_error(self) -> None:
        """Displays error when the file is locked by the OS."""
        self.status_bar.log(
            "Permission denied: Target file might be open in another program.", LogLevel.ERROR
        )
        global_signals.request_toast(
            "Save Error", "Cannot save the file due to permissions", ToastLevel.ERROR
        )

    def _handle_general_error(self, err: Exception) -> None:
        """Displays generic file export errors."""
        logger.error("Failed to save plot: %s", err)
        self.status_bar.log(f"Failed to save plot: {err}", LogLevel.ERROR)
        global_signals.request_toast(
            "Save Error", f"Could not save plot", ToastLevel.ERROR
        )

    def _handle_clipboard_error(self, err: Exception) -> None:
        """Display errors encountered while copying a plot to the clipboard."""
        logger.error("Failed to copy plot to clipboard: %s", err)
        self.status_bar.log(f"Failed to copy plot to clipboard: {err}", LogLevel.ERROR)
        global_signals.request_toast(
            "Copy Error", "Could not copy plot to clipboard", ToastLevel.ERROR
        )
