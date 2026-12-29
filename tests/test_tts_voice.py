"""Tests for Sprint 9 Piper TTS VoiceQueue, WAV scaling, and VoiceService."""

from __future__ import annotations

import wave
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from backend.app.application_context import ApplicationContext
from backend.config.settings import TTSSettings
from backend.domain.advice import AdviceCategory, AdvicePriority, CoachingAdvice
from backend.services.event_bus import EventType
from backend.tts.voice_manager import (
    PiperSynthesizer,
    TTSError,
    VoiceService,
    read_wav_duration_seconds,
    scale_wav_volume,
)
from backend.tts.voice_queue import VoiceQueue


class _MutableClock:
    def __init__(self, start: float = 10.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def _write_test_wav(path: Path, sample_rate: int = 16000, frames: int = 1600) -> Path:
    samples = np.full(frames, 10000, dtype=np.int16)
    with wave.open(str(path), "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(sample_rate)
        writer.writeframes(samples.tobytes())
    return path


class _FakeSynthesizer:
    def __init__(self, available: bool = True) -> None:
        self.available = available
        self.synthesized: list[str] = []

    def is_available(self) -> bool:
        return self.available

    def synthesize_to_wav(self, text: str, output_path: Path) -> Path:
        self.synthesized.append(text)
        return _write_test_wav(output_path)


class _FakeAudioPlayer:
    def __init__(self) -> None:
        self.played: list[tuple[Path, float]] = []
        self.playing = False
        self.stop_calls = 0

    def play(self, wav_path: Path, volume: float = 1.0) -> None:
        self.played.append((wav_path, volume))
        self.playing = True

    def stop(self) -> None:
        self.playing = False
        self.stop_calls += 1

    def is_playing(self) -> bool:
        return self.playing


def test_voice_queue_prioritizes_deduplicates_and_evicts() -> None:
    """VoiceQueue orders by priority, dedups repeats, and evicts lowest on full."""
    clock = _MutableClock()
    queue = VoiceQueue(max_size=2, repeat_window_seconds=20.0, clock=clock)

    assert queue.enqueue("Low tip", AdvicePriority.LOW) is True
    assert queue.enqueue("  low   tip ", AdvicePriority.HIGH) is False  # duplicate
    assert queue.enqueue("Medium tip", AdvicePriority.MEDIUM) is True
    assert queue.size() == 2

    # Full queue evicts LOW when CRITICAL arrives
    assert queue.enqueue("Critical alert!", AdvicePriority.CRITICAL) is True
    assert queue.size() == 2

    first = queue.dequeue()
    assert first is not None and first.text == "Critical alert!"
    queue.mark_spoken(first.text)

    # Recently spoken blocked within repeat window
    assert queue.enqueue("Critical alert!", AdvicePriority.CRITICAL) is False
    clock.advance(25.0)
    assert queue.enqueue("Critical alert!", AdvicePriority.CRITICAL) is True

    assert queue.clear() == 2
    assert queue.dequeue() is None


def test_wav_volume_scaling_and_duration(tmp_path: Path) -> None:
    """scale_wav_volume reduces 16-bit PCM amplitude and duration reads accurately."""
    src = _write_test_wav(tmp_path / "src.wav", sample_rate=16000, frames=8000)
    dst = tmp_path / "scaled.wav"

    assert abs(read_wav_duration_seconds(src) - 0.5) < 0.01

    scale_wav_volume(src, dst, volume=0.5)
    with wave.open(str(dst), "rb") as reader:
        scaled_samples = np.frombuffer(
            reader.readframes(reader.getnframes()),
            dtype=np.int16,
        )
    assert int(scaled_samples[0]) == 5000


def test_piper_synthesizer_unavailable_raises_clean_error(tmp_path: Path) -> None:
    """PiperSynthesizer reports unavailable and raises TTSError when files missing."""
    synth = PiperSynthesizer(
        TTSSettings(
            piper_path=str(tmp_path / "missing_piper.exe"),
            model_path=str(tmp_path / "missing.onnx"),
        )
    )
    assert synth.is_available() is False
    with pytest.raises(TTSError):
        synth.synthesize_to_wav("hello", tmp_path / "out.wav")


def test_voice_service_speaks_respects_cooldown_and_preempts_critical(
    app_context: ApplicationContext,
) -> None:
    """VoiceService enforces cooldowns and cancels lower-priority speech on CRITICAL."""
    clock = _MutableClock(100.0)
    tts_cfg = TTSSettings(
        enabled=True,
        volume=0.75,
        cooldown_seconds=5.0,
        repeat_window_seconds=20.0,
    )
    settings = app_context.settings.model_copy(update={"tts": tts_cfg})
    context = replace(app_context, settings=settings)

    synth = _FakeSynthesizer(available=True)
    player = _FakeAudioPlayer()
    service = VoiceService(context, synthesizer=synth, player=player, clock=clock)

    low = CoachingAdvice(
        rule_id="r1",
        category=AdviceCategory.VISION,
        priority=AdvicePriority.LOW,
        message="Place a ward soon.",
    )
    medium = CoachingAdvice(
        rule_id="r2",
        category=AdviceCategory.RECALL,
        priority=AdvicePriority.MEDIUM,
        message="Recall with 1600 gold.",
    )
    critical = CoachingAdvice(
        rule_id="r3",
        category=AdviceCategory.SURVIVAL,
        priority=AdvicePriority.CRITICAL,
        message="Danger! Retreat now.",
    )

    context.event_bus.emit(EventType.ADVICE_READY, payload={"advice": low})
    service.step()
    assert synth.synthesized == ["Place a ward soon."]
    assert player.played[-1][1] == 0.75
    assert player.is_playing() is True

    # Incoming CRITICAL preempts currently playing LOW utterance
    context.event_bus.emit(EventType.ADVICE_READY, payload={"advice": critical})
    assert player.stop_calls == 1
    assert player.is_playing() is False

    # CRITICAL bypasses cooldown and plays immediately
    service.step()
    assert synth.synthesized[-1] == "Danger! Retreat now."
    player.playing = False

    # MEDIUM waits until cooldown elapses
    context.event_bus.emit(EventType.ADVICE_READY, payload={"advice": medium})
    service.step()
    assert len(synth.synthesized) == 2

    clock.advance(6.0)
    service.step()
    assert synth.synthesized[-1] == "Recall with 1600 gold."

    # Runtime mute via System Tray cancels active playback and blocks new speech
    context.event_bus.emit(EventType.TOGGLE_TTS)
    assert service.is_muted is True
    assert player.is_playing() is False

    context.event_bus.emit(EventType.ADVICE_READY, payload={"advice": critical})
    assert service.queue.size() == 0

    context.event_bus.emit(EventType.TOGGLE_TTS)
    assert service.is_muted is False

    service.on_stop()
    assert service.queue.size() == 0
