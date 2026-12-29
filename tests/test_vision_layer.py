"""Tests for Sprint 5 Vision layer: prompts, parser, LlamaClient, Qwen, Service."""

from __future__ import annotations

import base64
import json
import logging
from typing import Any

import cv2
import httpx
import numpy as np
import pytest

from backend.app.application_context import ApplicationContext
from backend.capture.models import (
    CaptureBundle,
    CapturedFrame,
    CaptureRegionType,
    MonitorInfo,
    Rect,
    WindowDisplayMode,
    WindowInfo,
)
from backend.config.settings import VisionSettings
from backend.league.game_state import ActivePlayerState, GameState
from backend.services.event_bus import Event, EventType
from backend.vision.llama_client import LlamaClient, LlamaServerError
from backend.vision.parser import VisionParseError, VisionResponseParser
from backend.vision.prompts import VisionPromptBuilder
from backend.vision.qwen_provider import QwenProvider
from backend.vision.vision_provider import (
    MinimapObservation,
    VisionAnalysis,
    VisionProvider,
    VisionThreatLevel,
)
from backend.vision.vision_service import VisionService


def _sample_bundle(width: int = 320, height: int = 180) -> CaptureBundle:
    monitor = MonitorInfo(
        index=1,
        bounds=Rect(left=0, top=0, width=1920, height=1080),
        work_area=Rect(left=0, top=0, width=1920, height=1040),
        is_primary=True,
    )
    rect = Rect(left=0, top=0, width=width, height=height)
    window = WindowInfo(
        hwnd=10,
        title="League of Legends (TM) Client",
        pid=100,
        process_name="League of Legends.exe",
        window_rect=rect,
        client_rect=rect,
        monitor=monitor,
        is_minimized=False,
        is_foreground=True,
        is_fullscreen=False,
        is_borderless=True,
        display_mode=WindowDisplayMode.BORDERLESS,
    )
    full_img = np.full((height, width, 3), 120, dtype=np.uint8)
    minimap_img = np.full((64, 64, 3), 40, dtype=np.uint8)
    hud_img = np.full((40, 160, 3), 80, dtype=np.uint8)
    return CaptureBundle(
        window=window,
        frames={
            CaptureRegionType.FULL: CapturedFrame(
                region_type=CaptureRegionType.FULL,
                region=rect,
                image=full_img,
            ),
            CaptureRegionType.MINIMAP: CapturedFrame(
                region_type=CaptureRegionType.MINIMAP,
                region=Rect(left=256, top=116, width=64, height=64),
                image=minimap_img,
            ),
            CaptureRegionType.HUD: CapturedFrame(
                region_type=CaptureRegionType.HUD,
                region=Rect(left=80, top=140, width=160, height=40),
                image=hud_img,
            ),
        },
    )


class _StubVisionProvider(VisionProvider):
    def __init__(
        self,
        analysis: VisionAnalysis | None = None,
        error: Exception | None = None,
    ) -> None:
        self._analysis = analysis or VisionAnalysis(
            summary="Enemy jungler spotted top side.",
            phase_hint="laning",
            threat_level=VisionThreatLevel.MEDIUM,
            in_teamfight=False,
            minimap=MinimapObservation(
                visible_enemies=3,
                missing_enemies=2,
                enemy_jungler_side="top",
                wave_state="pushing",
                wards_visible=2,
            ),
            key_observations=["Enemy jungler near topside river"],
            recommended_focus="Play safe on topside",
            confidence=0.85,
            provider="stub",
            model="qwen2.5-vl",
        )
        self._error = error
        self.calls: list[tuple[CaptureBundle, dict[str, Any] | None]] = []
        self.closed = False

    @property
    def name(self) -> str:
        return "stub"

    def analyze(
        self,
        bundle: CaptureBundle,
        game_context: dict[str, Any] | None = None,
    ) -> VisionAnalysis:
        self.calls.append((bundle, game_context))
        if self._error is not None:
            raise self._error
        return self._analysis

    def is_available(self) -> bool:
        return self._error is None

    def close(self) -> None:
        self.closed = True


def test_prompt_builder_includes_regions_and_context() -> None:
    """VisionPromptBuilder produces system/user prompts with schema and context."""
    builder = VisionPromptBuilder()
    prompt = builder.build(
        regions=[CaptureRegionType.MINIMAP, CaptureRegionType.FULL],
        game_context={"champion": "Ahri", "time": "10:15"},
    )

    assert "JSON" in prompt.system_prompt
    assert "minimap, full" in prompt.user_prompt
    assert '"champion":"Ahri"' in prompt.user_prompt
    assert '"threat_level"' in prompt.user_prompt


def test_response_parser_handles_clean_fenced_and_noisy_json() -> None:
    """VisionResponseParser extracts JSON from fences or surrounding prose."""
    parser = VisionResponseParser()

    noisy = (
        "Here is the analysis:\n```json\n"
        '{"summary": "Teamfight at dragon pit", "phase_hint": "teamfight", '
        '"threat_level": "HIGH", "in_teamfight": true, '
        '"minimap": {"visible_enemies": 9, "missing_enemies": -1, '
        '"enemy_jungler_side": "bot", "wave_state": "neutral", '
        '"wards_visible": 3}, '
        '"key_observations": ["5v5 dragon fight"], '
        '"recommended_focus": "Focus enemy carry", "confidence": 1.4}\n'
        "```\nHope this helps!"
    )

    result = parser.parse(noisy, provider="qwen", model="qwen2.5-vl", latency_ms=145.0)

    assert result.summary == "Teamfight at dragon pit"
    assert result.threat_level == VisionThreatLevel.HIGH
    assert result.in_teamfight is True
    assert result.minimap.visible_enemies == 5  # clamped
    assert result.minimap.missing_enemies == 0  # clamped
    assert result.confidence == 1.0  # clamped
    assert result.provider == "qwen"
    assert result.latency_ms == 145.0

    embedded = (
        'Preamble {not valid yet} {"summary": "Quiet lane", '
        '"threat_level": "unknown_val", "confidence": 0.6}'
    )
    fallback = parser.parse(embedded)
    assert fallback.threat_level == VisionThreatLevel.LOW

    with pytest.raises(VisionParseError):
        parser.parse("No json object at all")


def test_llama_client_encodes_resizes_and_handles_fallback(
    test_logger: logging.Logger,
) -> None:
    """LlamaClient resizes frames, checks health, and falls back on 400."""
    requests_seen: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        if request.url.path == "/v1/chat/completions":
            body = json.loads(request.content.decode("utf-8"))
            requests_seen.append(body)
            if "response_format" in body:
                return httpx.Response(400, text="response_format unsupported")
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {
                                        "summary": "Mid wave pushing",
                                        "threat_level": "low",
                                        "confidence": 0.8,
                                    }
                                )
                            }
                        }
                    ]
                },
            )
        return httpx.Response(404)

    settings = VisionSettings(
        endpoint="http://127.0.0.1:8080",
        max_image_width=256,
        jpeg_quality=75,
    )
    http_client = httpx.Client(
        base_url=settings.endpoint,
        transport=httpx.MockTransport(handler),
    )
    client = LlamaClient(
        settings=settings,
        logger=test_logger,
        http_client=http_client,
    )

    assert client.health_check() is True

    wide_image = np.zeros((540, 960, 3), dtype=np.uint8)
    data_url = client.encode_image_data_url(wide_image)
    assert data_url.startswith("data:image/jpeg;base64,")
    raw_bytes = base64.b64decode(data_url.split(",", maxsplit=1)[1])
    decoded = cv2.imdecode(np.frombuffer(raw_bytes, dtype=np.uint8), cv2.IMREAD_COLOR)
    assert decoded is not None
    assert decoded.shape[1] == 256

    content = client.chat_with_images(
        system_prompt="sys",
        user_prompt="usr",
        images=[wide_image],
    )
    assert "Mid wave pushing" in content
    assert len(requests_seen) == 2
    assert "response_format" in requests_seen[0]
    assert "response_format" not in requests_seen[1]


def test_qwen_provider_analyzes_prioritized_frames(
    test_logger: logging.Logger,
) -> None:
    """QwenProvider sends MINIMAP + FULL and returns a VisionAnalysis."""
    sent_image_counts: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        body = json.loads(request.content.decode("utf-8"))
        user_content = body["messages"][1]["content"]
        sent_image_counts.append(
            sum(1 for item in user_content if item["type"] == "image_url")
        )
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "summary": "Enemy bot duo recalled",
                                    "phase_hint": "laning",
                                    "threat_level": "low",
                                    "in_teamfight": False,
                                    "minimap": {
                                        "visible_enemies": 2,
                                        "missing_enemies": 3,
                                        "enemy_jungler_side": "top",
                                        "wave_state": "pushing",
                                        "wards_visible": 1,
                                    },
                                    "key_observations": ["Bot lane clear"],
                                    "recommended_focus": "Take turret plates",
                                    "confidence": 0.9,
                                }
                            )
                        }
                    }
                ]
            },
        )

    settings = VisionSettings(endpoint="http://127.0.0.1:8080", model="qwen2.5-vl")
    client = LlamaClient(
        settings=settings,
        logger=test_logger,
        http_client=httpx.Client(
            base_url=settings.endpoint,
            transport=httpx.MockTransport(handler),
        ),
    )
    provider = QwenProvider(settings=settings, client=client, logger=test_logger)

    assert provider.is_available() is True
    analysis = provider.analyze(
        _sample_bundle(),
        game_context={"champion": "Jinx", "time": "08:40"},
    )

    assert sent_image_counts == [2]  # MINIMAP + FULL only
    assert analysis.provider == "qwen"
    assert analysis.model == "qwen2.5-vl"
    assert analysis.summary == "Enemy bot duo recalled"
    assert analysis.minimap.visible_enemies == 2


def test_vision_service_keeps_latest_frame_and_emits_analysis(
    app_context: ApplicationContext,
) -> None:
    """VisionService drops stale queued frames and publishes VISION_ANALYZED."""
    provider = _StubVisionProvider()
    service = VisionService(app_context, provider=provider)

    analyzed_events: list[Event] = []
    app_context.event_bus.subscribe(EventType.VISION_ANALYZED, analyzed_events.append)

    # Publish game state context and two rapid frames before step() runs
    game_state = GameState(
        game_mode="CLASSIC",
        game_time=615.0,
        active_player=ActivePlayerState(
            summoner_name="Bautaa",
            champion_name="Ahri",
            position="MIDDLE",
            level=9,
            current_gold=1450.0,
        ),
    )
    app_context.event_bus.emit(
        EventType.GAME_STATE_UPDATED,
        payload={"game_state": game_state},
    )

    stale_bundle = _sample_bundle(width=320, height=180)
    fresh_bundle = _sample_bundle(width=640, height=360)
    app_context.event_bus.emit(
        EventType.FRAME_CAPTURED,
        payload={"bundle": stale_bundle},
    )
    app_context.event_bus.emit(
        EventType.FRAME_CAPTURED,
        payload={"bundle": fresh_bundle},
    )

    service.step()

    assert len(provider.calls) == 1
    analyzed_bundle, passed_context = provider.calls[0]
    assert analyzed_bundle is fresh_bundle
    assert passed_context is not None
    assert passed_context["champion"] == "Ahri"
    assert len(analyzed_events) == 1
    assert analyzed_events[0].payload["provider"] == "stub"
    assert service.last_analysis is not None

    service.on_stop()
    assert provider.closed is True


def test_vision_service_handles_server_error_without_crashing(
    app_context: ApplicationContext,
) -> None:
    """LlamaServerError is caught cleanly and emits no VISION_ANALYZED event."""
    provider = _StubVisionProvider(error=LlamaServerError("server offline"))
    service = VisionService(app_context, provider=provider)

    analyzed_events: list[Event] = []
    app_context.event_bus.subscribe(EventType.VISION_ANALYZED, analyzed_events.append)

    app_context.event_bus.emit(
        EventType.FRAME_CAPTURED,
        payload={"bundle": _sample_bundle()},
    )

    service.step()

    assert len(provider.calls) == 1
    assert analyzed_events == []
    assert service.last_analysis is None


def test_llama_client_health_check_supports_ollama_v1_models(
    test_logger: logging.Logger,
) -> None:
    """LlamaClient.health_check() falls back to /v1/models for Ollama servers."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/health":
            return httpx.Response(404)
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "qwen2.5vl:3b"}]})
        return httpx.Response(404)

    settings = VisionSettings(endpoint="http://127.0.0.1:11434")
    client = LlamaClient(
        settings=settings,
        logger=test_logger,
        http_client=httpx.Client(
            base_url=settings.endpoint,
            transport=httpx.MockTransport(handler),
        ),
    )
    assert client.health_check() is True


def test_llama_client_uses_native_ollama_api_with_think_false(
    test_logger: logging.Logger,
) -> None:
    """LlamaClient uses /api/chat with think=False when targeting Ollama (:11434)."""
    captured_requests: list[tuple[str, dict[str, Any]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        captured_requests.append((request.url.path, body))
        return httpx.Response(
            200,
            json={
                "message": {
                    "content": json.dumps(
                        {
                            "summary": "Top enemigo adelantado",
                            "gank_opportunity": "top",
                            "recommended_action": "Gankeá top ahora.",
                            "threat_level": "medium",
                            "confidence": 0.85,
                        }
                    )
                }
            },
        )

    settings = VisionSettings(
        endpoint="http://127.0.0.1:11434",
        model="qwen3.5:2b",
        api_style="auto",
        disable_thinking=True,
    )
    client = LlamaClient(
        settings=settings,
        logger=test_logger,
        http_client=httpx.Client(
            base_url=settings.endpoint,
            transport=httpx.MockTransport(handler),
        ),
    )
    img = np.zeros((64, 64, 3), dtype=np.uint8)
    raw = client.chat_with_images("sys", "usr", [img])

    assert len(captured_requests) == 1
    path, body = captured_requests[0]
    assert path == "/api/chat"
    assert body["think"] is False
    assert body["format"] == "json"
    assert len(body["messages"][1]["images"]) == 1

    parsed = VisionResponseParser().parse(raw, provider="qwen", model="qwen3.5:2b")
    assert parsed.gank_opportunity == "top"
    assert parsed.recommended_action == "Gankeá top ahora."
