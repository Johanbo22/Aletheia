from dataclasses import dataclass
from enum import StrEnum
from typing import Final

OUTSIDE_RIGHT_ANCHOR_X: Final[float] = 1.02
OUTSIDE_RIGHT_SECONDARY_ANCHOR_X: Final[float] = 1.15
OUTSIDE_LEFT_ANCHOR_X: Final[float] = -0.15
OUTSIDE_TOP_ANCHOR_Y: Final[float] = 1.02
OUTSIDE_TOP_WITH_TITLE_ANCHOR_Y: Final[float] = 1.08
OUTSIDE_BOTTOM_ANCHOR_Y: Final[float] = -0.18
CENTER_ANCHOR_COORD: Final[float] = 0.5
OUTSIDE_BORDER_AXES_PAD: Final[float] = 0.0

class LegendPlacement(StrEnum):
    """Supported legend placements"""
    BEST = "best"
    UPPER_RIGHT = "upper right"
    UPPER_LEFT = "upper left"
    LOWER_LEFT = "lower left"
    LOWER_RIGHT = "lower right"
    RIGHT = "right"
    CENTER_LEFT = "center left"
    CENTER_RIGHT = "center right"
    LOWER_CENTER = "lower center"
    UPPER_CENTER = "upper center"
    CENTER = "center"
    OUTSIDE_RIGHT = "outside right"
    OUTSIDE_TOP = "outside top"
    OUTSIDE_BOTTOM = "outside bottom"
    OUTSIDE_LEFT = "outside left"

LEGEND_PLACEMENT_OPTIONS: Final[tuple[str, ...]] = tuple(
    placement.value for placement in LegendPlacement
)

@dataclass(frozen=True)
class ResolvedLegendPlacement:
    """Matplotlib legend positioning args"""
    loc: str
    bbox_to_anchor: tuple[float, float] | None = None
    borderaxespad: float | None = None
    is_outside: bool = False

def resolve_legend_placement(
        placement: str,
        *,
        has_secondary_y: bool = False,
        has_title: bool = False
) -> ResolvedLegendPlacement:
    """Resolve a user facing legend placement into matplotlib args"""

    if placement == LegendPlacement.OUTSIDE_RIGHT:
        anchor_x: float = (
            OUTSIDE_RIGHT_SECONDARY_ANCHOR_X
            if has_secondary_y
            else OUTSIDE_RIGHT_ANCHOR_X
        )
        return ResolvedLegendPlacement(
            loc=LegendPlacement.CENTER_LEFT.value,
            bbox_to_anchor=(anchor_x, CENTER_ANCHOR_COORD),
            borderaxespad=OUTSIDE_BORDER_AXES_PAD,
            is_outside=True,
        )

    if placement == LegendPlacement.OUTSIDE_LEFT:
        return ResolvedLegendPlacement(
            loc=LegendPlacement.CENTER_RIGHT.value,
            bbox_to_anchor=(OUTSIDE_LEFT_ANCHOR_X, CENTER_ANCHOR_COORD),
            borderaxespad=OUTSIDE_BORDER_AXES_PAD,
            is_outside=True,
        )

    if placement == LegendPlacement.OUTSIDE_TOP:
        anchor_y: float = (
            OUTSIDE_TOP_WITH_TITLE_ANCHOR_Y if has_title else OUTSIDE_TOP_ANCHOR_Y
        )
        return ResolvedLegendPlacement(
            loc=LegendPlacement.LOWER_CENTER.value,
            bbox_to_anchor=(CENTER_ANCHOR_COORD, anchor_y),
            borderaxespad=OUTSIDE_BORDER_AXES_PAD,
            is_outside=True,
        )

    if placement == LegendPlacement.OUTSIDE_BOTTOM:
        return ResolvedLegendPlacement(
            loc=LegendPlacement.UPPER_CENTER.value,
            bbox_to_anchor=(CENTER_ANCHOR_COORD, OUTSIDE_BOTTOM_ANCHOR_Y),
            borderaxespad=OUTSIDE_BORDER_AXES_PAD,
            is_outside=True,
        )

    return ResolvedLegendPlacement(loc=placement)
