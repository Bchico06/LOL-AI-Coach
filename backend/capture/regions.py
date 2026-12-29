"""Resolution-independent screen region calculations for League of Legends."""

from __future__ import annotations

from dataclasses import dataclass

from backend.capture.models import CaptureRegionType, Rect


@dataclass(frozen=True, slots=True)
class NormalizedRegion:
    """Region defined as fractional coordinates within a window client area."""

    x: float
    y: float
    width: float
    height: float

    def __post_init__(self) -> None:
        """Validate that normalized bounds stay within ``[0.0, 1.0]``."""
        if not (0.0 <= self.x <= 1.0 and 0.0 <= self.y <= 1.0):
            raise ValueError("Normalized origin coordinates must be in [0.0, 1.0].")
        if not (0.0 < self.width <= 1.0 and 0.0 < self.height <= 1.0):
            raise ValueError("Normalized dimensions must be in (0.0, 1.0].")


DEFAULT_LOL_REGIONS: dict[CaptureRegionType, NormalizedRegion] = {
    CaptureRegionType.FULL: NormalizedRegion(x=0.0, y=0.0, width=1.0, height=1.0),
    CaptureRegionType.MINIMAP: NormalizedRegion(
        x=0.82,
        y=0.72,
        width=0.18,
        height=0.28,
    ),
    CaptureRegionType.HUD: NormalizedRegion(
        x=0.25,
        y=0.78,
        width=0.50,
        height=0.22,
    ),
    CaptureRegionType.SCOREBOARD: NormalizedRegion(
        x=0.18,
        y=0.18,
        width=0.64,
        height=0.64,
    ),
}


class RegionCalculator:
    """Computes pixel-space capture regions relative to a game client window."""

    def __init__(
        self,
        region_ratios: dict[CaptureRegionType, NormalizedRegion] | None = None,
    ) -> None:
        """Initialize with standard or custom normalized region ratios."""
        self._ratios: dict[CaptureRegionType, NormalizedRegion] = dict(
            DEFAULT_LOL_REGIONS
        )
        if region_ratios:
            self._ratios.update(region_ratios)

    def resolve(
        self,
        client_rect: Rect,
        region_type: CaptureRegionType,
        custom_rect: Rect | None = None,
    ) -> Rect:
        """Resolve a logical region into clamped screen-space pixel coordinates."""
        if not client_rect.is_valid:
            raise ValueError("client_rect must have positive dimensions.")

        if region_type == CaptureRegionType.CUSTOM:
            if custom_rect is None:
                raise ValueError(
                    "custom_rect is required for CaptureRegionType.CUSTOM."
                )
            return self.clamp(custom_rect, client_rect)

        ratio = self._ratios.get(region_type)
        if ratio is None:
            raise ValueError(f"Unsupported capture region type: {region_type}")

        left = client_rect.left + round(client_rect.width * ratio.x)
        top = client_rect.top + round(client_rect.height * ratio.y)
        width = max(1, round(client_rect.width * ratio.width))
        height = max(1, round(client_rect.height * ratio.height))

        return self.clamp(
            Rect(left=left, top=top, width=width, height=height),
            client_rect,
        )

    def build_active_regions(
        self,
        client_rect: Rect,
        include_minimap: bool = True,
        include_hud: bool = True,
        include_scoreboard: bool = False,
    ) -> dict[CaptureRegionType, Rect]:
        """Resolve the enabled capture regions for a frame capture cycle."""
        regions: dict[CaptureRegionType, Rect] = {
            CaptureRegionType.FULL: self.resolve(client_rect, CaptureRegionType.FULL)
        }
        if include_minimap:
            regions[CaptureRegionType.MINIMAP] = self.resolve(
                client_rect,
                CaptureRegionType.MINIMAP,
            )
        if include_hud:
            regions[CaptureRegionType.HUD] = self.resolve(
                client_rect,
                CaptureRegionType.HUD,
            )
        if include_scoreboard:
            regions[CaptureRegionType.SCOREBOARD] = self.resolve(
                client_rect,
                CaptureRegionType.SCOREBOARD,
            )
        return regions

    @staticmethod
    def clamp(rect: Rect, bounds: Rect) -> Rect:
        """Clamp ``rect`` so it stays completely inside ``bounds``."""
        left = max(bounds.left, min(rect.left, bounds.right))
        top = max(bounds.top, min(rect.top, bounds.bottom))
        right = max(left, min(rect.right, bounds.right))
        bottom = max(top, min(rect.bottom, bounds.bottom))
        return Rect.from_ltrb(left, top, right, bottom)

    @staticmethod
    def to_relative_slice(region: Rect, origin: Rect) -> tuple[int, int, int, int]:
        """Compute ``(x1, y1, x2, y2)`` offsets of ``region`` inside ``origin``."""
        clamped = RegionCalculator.clamp(region, origin)
        x1 = clamped.left - origin.left
        y1 = clamped.top - origin.top
        x2 = clamped.right - origin.left
        y2 = clamped.bottom - origin.top
        return x1, y1, x2, y2
