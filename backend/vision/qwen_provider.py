"""Qwen2.5-VL implementation of VisionProvider backed by llama.cpp."""

from __future__ import annotations

import logging
import time
from typing import Any

import numpy as np
from numpy.typing import NDArray

from backend.capture.models import CaptureBundle, CaptureRegionType
from backend.config.settings import VisionSettings
from backend.vision.llama_client import LlamaClient
from backend.vision.parser import VisionResponseParser
from backend.vision.prompts import VisionPromptBuilder
from backend.vision.vision_provider import VisionAnalysis, VisionProvider


class QwenProvider(VisionProvider):
    """Analyzes gameplay screenshots using local Qwen2.5-VL via ``llama.cpp``."""

    _PREFERRED_REGIONS: tuple[CaptureRegionType, ...] = (
        CaptureRegionType.MINIMAP,
        CaptureRegionType.FULL,
    )

    def __init__(
        self,
        settings: VisionSettings,
        client: LlamaClient | None = None,
        prompt_builder: VisionPromptBuilder | None = None,
        parser: VisionResponseParser | None = None,
        language: str = "es",
        logger: logging.Logger | None = None,
    ) -> None:
        """Initialize the Qwen provider with its collaborating components."""
        self._settings = settings
        self._language = language
        self._logger = logger or logging.getLogger(__name__)
        self._client = client or LlamaClient(
            settings=settings,
            logger=self._logger,
        )
        self._prompt_builder = prompt_builder or VisionPromptBuilder()
        self._parser = parser or VisionResponseParser()

    @property
    def name(self) -> str:
        """Return provider identifier."""
        return "qwen"

    def is_available(self) -> bool:
        """Return whether the underlying local ``llama.cpp`` server is healthy."""
        return self._client.health_check()

    def close(self) -> None:
        """Close the underlying ``llama.cpp`` HTTP client."""
        self._client.close()

    def analyze(
        self,
        bundle: CaptureBundle,
        game_context: dict[str, Any] | None = None,
    ) -> VisionAnalysis:
        """Send prioritized frames from ``bundle`` to Qwen2.5-VL and parse JSON."""
        regions, images = self._select_frames(bundle)
        if not images:
            raise ValueError("CaptureBundle contains no images to analyze.")

        prompt = self._prompt_builder.build(
            regions=regions,
            game_context=game_context,
            language=self._language,
        )

        started = time.perf_counter()
        raw_response = self._client.chat_with_images(
            system_prompt=prompt.system_prompt,
            user_prompt=prompt.user_prompt,
            images=images,
            model=self._settings.model,
            max_tokens=self._settings.max_tokens,
            temperature=self._settings.temperature,
        )
        latency_ms = (time.perf_counter() - started) * 1000.0

        return self._parser.parse(
            raw_text=raw_response,
            provider=self.name,
            model=self._settings.model,
            latency_ms=latency_ms,
        )

    def _select_frames(
        self,
        bundle: CaptureBundle,
    ) -> tuple[list[CaptureRegionType], list[NDArray[np.uint8]]]:
        """Select the highest-value frames (minimap + full) from a bundle."""
        selected_regions: list[CaptureRegionType] = []
        selected_images: list[NDArray[np.uint8]] = []

        for region_type in self._PREFERRED_REGIONS:
            frame = bundle.frames.get(region_type)
            if frame is not None:
                selected_regions.append(region_type)
                selected_images.append(frame.image)

        if not selected_images:
            for region_type, frame in bundle.frames.items():
                selected_regions.append(region_type)
                selected_images.append(frame.image)

        return selected_regions, selected_images
