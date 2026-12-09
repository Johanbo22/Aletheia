from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Final, Optional

from PyQt6.QtCore import QEasingCurve, QPropertyAnimation, QUrl, Qt
from PyQt6.QtGui import QFontMetrics
from PyQt6.QtWidgets import QFrame, QGraphicsOpacityEffect, QLabel, QVBoxLayout, QWidget

from icons import IconBuilder, IconType
from resources.version import PROJECT_EXTENSION

SUPPORTED_DATA_EXTENSIONS: Final[frozenset[str]] = frozenset(
    {".csv", ".xlsx", ".xls", ".txt", ".json", ".geojson", ".shp", ".gpkg"}
)
SUPPORTED_DROP_EXTENSIONS: Final[frozenset[str]] = SUPPORTED_DATA_EXTENSIONS | frozenset(
    {PROJECT_EXTENSION.lower()}
)
SUPPORTED_FORMATS_HINT: Final[str] = (
    f"Supported: CSV, Excel, JSON, GeoJSON, Shapefile, GeoPackage, TXT, or Aletheia files ({PROJECT_EXTENSION})"
)

class DropOverlayState(StrEnum):
    """Visual state of the landing page drag and drop overlay"""
    SUPPORTED = "supported"
    UNSUPPORTED = "unsupported"

@dataclass(frozen=True)
class DropInspectionResult:
    """
    Immutable result produced by inspecting dragged or dropped Urls

    :param is_supported: True when the primary local file has a supported extension.
    :param file_path: Resolved Path of the primary local file, or None when no file was provided.
    :param display_name: Human-readable filename or folder name for feedback text.
    :param extra_file_count: Number of additional local files that will be ignored.
    :param is_project: True when the primary file is an Aletheia project archive.
    """
    is_supported: bool
    file_path: Optional[Path]
    display_name: str
    extra_file_count: int
    is_project: bool

def inspect_dropped_urls(urls: Sequence[QUrl]) -> DropInspectionResult:
    """
    Validate dragged Urls against Aletheia's supported dataset and project formats

    :param urls: Sequence of QUrls instances from a drag or drop mine payload
    :return: DropInspectionResult describing if the payload can be opened
    """
    local_paths: list[Path] = [Path(url.toLocalFile()) for url in urls if url.isLocalFile()]
    local_files: list[Path] = [path for path in local_paths if path.is_file()]

    if not local_files:
        fallback_name: str = local_paths[0].name if local_paths else ""
        return DropInspectionResult(
            is_supported=False,
            file_path=None,
            display_name=fallback_name,
            extra_file_count=0,
            is_project=False,
        )

    primary_file: Path = local_files[0]
    suffix: str = primary_file.suffix.lower()
    is_supported: bool = suffix in SUPPORTED_DROP_EXTENSIONS
    is_project: bool = suffix == PROJECT_EXTENSION.lower()
    extra_file_count: int = max(0, len(local_files) - 1)

    return DropInspectionResult(
        is_supported=is_supported,
        file_path=primary_file,
        display_name=primary_file.name,
        extra_file_count=extra_file_count,
        is_project=is_project
    )

class LandingDropOverlay(QFrame):
    """Transparent full-page overlay displayed while dragging files over the landing page"""

    ANIMATION_DURATION_MS: Final[int] = 140
    ICON_SIZE_PX: Final[int] = 48
    MAX_FILENAME_WIDTH_PX: Final[int] = 420
    CARD_MAX_WIDTH_PX: Final[int] = 520

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self._is_hiding: bool = False
        self._current_state: DropOverlayState = DropOverlayState.SUPPORTED

        self.setObjectName("LandingDropOverlay")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAcceptDrops(False)

        self._build_ui()
        self._setup_animation()
        self.hide()

    def _build_ui(self) -> None:
        outer_layout = QVBoxLayout(self)
        outer_layout.setContentsMargins(40, 40, 40, 40)
        outer_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._card = QFrame(self)
        self._card.setObjectName("LandingDropCard")
        self._card.setProperty("dropState", DropOverlayState.SUPPORTED.value)
        self._card.setMaximumWidth(self.CARD_MAX_WIDTH_PX)

        card_layout = QVBoxLayout(self._card)
        card_layout.setContentsMargins(44, 36, 44, 36)
        card_layout.setSpacing(10)
        card_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._icon_label = QLabel(self._card)
        self._icon_label.setObjectName("LandinDropIcon")
        self._icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._title_label = QLabel(self._card)
        self._title_label.setObjectName("LandinDropTitle")
        self._title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._filename_label = QLabel(self._card)
        self._filename_label.setObjectName("LandinDropFilename")
        self._filename_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._filename_label.setWordWrap(True)

        self._hint_label = QLabel(SUPPORTED_FORMATS_HINT, self._card)
        self._hint_label.setObjectName("LandingDropHint")
        self._hint_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._hint_label.setWordWrap(True)

        card_layout.addWidget(self._icon_label)
        card_layout.addWidget(self._title_label)
        card_layout.addWidget(self._filename_label)
        card_layout.addSpacing(4)
        card_layout.addWidget(self._hint_label)

        outer_layout.addWidget(self._card)

    def _setup_animation(self) -> None:
        self._opacity_effect = QGraphicsOpacityEffect(self)
        self._opacity_effect.setOpacity(0.0)
        self.setGraphicsEffect(self._opacity_effect)

        self._fade_animation = QPropertyAnimation(self._opacity_effect, b"opacity", self)
        self._fade_animation.setDuration(self.ANIMATION_DURATION_MS)
        self._fade_animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._fade_animation.finished.connect(self._on_fade_finished)

    def show_for_result(self, result: DropInspectionResult) -> None:
        """Update overlay message and state for the drag payload"""
        self._apply_result_content(result)
        self.sync_to_parent()
        self._is_hiding = False
        self.show()
        self.raise_()
        self._animate_opacity(1.0)

    def hide_overlay(self) -> None:
        """Fade the overlay out and hide it once transparent"""
        if not self.isVisible() or self._is_hiding:
            return
        self._is_hiding = True
        self._animate_opacity(0.0)

    def hide_immediately(self) -> None:
        """Stop any running animation and hide the overlay"""
        self._fade_animation.stop()
        self._is_hiding = False
        self._opacity_effect.setOpacity(0.0)
        self.hide()

    def sync_to_parent(self) -> None:
        """Resize the overlay to cover its parent widget rect"""
        parent = self.parentWidget()
        if parent is not None:
            self.setGeometry(parent.rect())

    def _apply_result_content(self, result: DropInspectionResult) -> None:
        target_state = DropOverlayState.SUPPORTED if result.is_supported else DropOverlayState.UNSUPPORTED
        self._set_drop_state(target_state)

        icon_type = self._resolve_icon(result)
        pixmap = IconBuilder.build(icon_type).pixmap(self.ICON_SIZE_PX, self.ICON_SIZE_PX)
        self._icon_label.setPixmap(pixmap)

        if result.is_supported:
            title = "Drop to open project" if result.is_project else "Drop to import dataset"
            elided_name = self._elide_filename(result.display_name)
            if result.extra_file_count > 0:
                detail = f"{elided_name} (+{result.extra_file_count} more will be ignored)"
            else:
                detail = elided_name
        else:
            title = "Unsupported file type"
            if result.display_name:
                elided_name = self._elide_filename(result.display_name)
                detail = f"'{elided_name}' cannot be opened in Aletheia"
            else:
                detail = "Drop a supported local file rather than a folder or a link"

        self._title_label.setText(title)
        self._filename_label.setText(detail)

    @staticmethod
    def _resolve_icon(result: DropInspectionResult) -> IconType:
        if not result.is_supported:
            return IconType.Close
        if result.is_project:
            return IconType.OpenProject
        return IconType.ImportFile

    def _elide_filename(self, filename: str) -> str:
        metrics = QFontMetrics(self._filename_label.font())
        return metrics.elidedText(filename, Qt.TextElideMode.ElideMiddle, self.MAX_FILENAME_WIDTH_PX)

    def _set_drop_state(self, state: DropOverlayState) -> None:
        self._current_state = state
        if self._card.property("dropState") == state.value:
            return
        self._card.setProperty("dropState", state)
        self._card.style().unpolish(self._card)
        self._card.style().polish(self._card)

    def _animate_opacity(self, target_opacity: float) -> None:
        current_value = self._fade_animation.currentValue()
        start_opacity: float = (
            float(current_value) if isinstance(current_value, (int, float)) else self._opacity_effect.opacity()
        )
        self._fade_animation.stop()
        self._fade_animation.setStartValue(start_opacity)
        self._fade_animation.setEndValue(target_opacity)
        self._fade_animation.start()

    def _on_fade_finished(self) -> None:
        if self._is_hiding:
            self._is_hiding = False
            self.hide()
