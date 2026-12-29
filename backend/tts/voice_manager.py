"""Local Piper TTS synthesizer, Windows audio playback, and VoiceService."""

from __future__ import annotations

import logging
import subprocess
import sys
import tempfile
import threading
import time
import wave
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

import numpy as np

from backend.app.application_context import ApplicationContext
from backend.config.settings import TTSSettings
from backend.domain.advice import AdvicePriority, CoachingAdvice
from backend.services.background_service import BackgroundService
from backend.services.event_bus import Event, EventType
from backend.tts.voice_queue import VoiceItem, VoiceQueue


class TTSError(RuntimeError):
    """Raised when local TTS synthesis or audio playback fails."""


class TTSSynthesizerInterface(Protocol):
    """Contract for local text-to-speech engines."""

    def is_available(self) -> bool:
        """Return whether the TTS engine and voice model are ready."""
        ...

    def synthesize_to_wav(self, text: str, output_path: Path) -> Path:
        """Synthesize ``text`` to a WAV file at ``output_path``."""
        ...


class AudioPlayerInterface(Protocol):
    """Contract for cancellable non-blocking WAV audio playback."""

    def play(self, wav_path: Path, volume: float = 1.0) -> None:
        """Start playing ``wav_path`` scaled by ``volume`` in ``[0.0, 1.0]``."""
        ...

    def stop(self) -> None:
        """Immediately cancel any ongoing playback."""
        ...

    def is_playing(self) -> bool:
        """Return whether an audio utterance is currently playing."""
        ...


def scale_wav_volume(
    source_wav: Path,
    target_wav: Path,
    volume: float,
) -> Path:
    """Write a volume-scaled copy of a 16-bit PCM WAV file."""
    clamped = max(0.0, min(1.0, float(volume)))
    with wave.open(str(source_wav), "rb") as reader:
        params = reader.getparams()
        raw_frames = reader.readframes(params.nframes)

    if params.sampwidth == 2 and abs(clamped - 1.0) > 1e-3:
        samples = np.frombuffer(raw_frames, dtype=np.int16).astype(np.float32)
        scaled = np.clip(samples * clamped, -32768.0, 32767.0).astype(np.int16)
        raw_frames = scaled.tobytes()

    with wave.open(str(target_wav), "wb") as writer:
        writer.setparams(params)
        writer.writeframes(raw_frames)

    return target_wav


def read_wav_duration_seconds(wav_path: Path) -> float:
    """Read playback duration of a WAV file from its header."""
    try:
        with wave.open(str(wav_path), "rb") as reader:
            frames = reader.getnframes()
            rate = reader.getframerate()
            return frames / float(rate) if rate > 0 else 0.0
    except (OSError, wave.Error):
        return 0.0


class PiperSynthesizer:
    """Runs local Piper binary to synthesize speech into WAV files."""

    def __init__(
        self,
        settings: TTSSettings,
        logger: logging.Logger | None = None,
    ) -> None:
        """Initialize with paths from :class:`TTSSettings`."""
        self._piper_path = Path(settings.piper_path)
        self._model_path = Path(settings.model_path)
        self._logger = logger or logging.getLogger(__name__)

    def is_available(self) -> bool:
        """Return whether both Piper binary and ONNX voice model exist."""
        return self._piper_path.is_file() and self._model_path.is_file()

    def synthesize_to_wav(self, text: str, output_path: Path) -> Path:
        """Invoke Piper CLI synchronously to write ``output_path``."""
        if not self.is_available():
            raise TTSError(
                f"Piper executable or voice model not found "
                f"(piper={self._piper_path}, model={self._model_path})."
            )

        output_path.parent.mkdir(parents=True, exist_ok=True)
        cmd = [
            str(self._piper_path),
            "--model",
            str(self._model_path),
            "--output_file",
            str(output_path),
        ]
        try:
            result = subprocess.run(
                cmd,
                input=text.encode("utf-8"),
                capture_output=True,
                timeout=15,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise TTSError(f"Failed executing Piper TTS: {exc}") from exc

        if result.returncode != 0 or not output_path.is_file():
            stderr = result.stderr.decode("utf-8", errors="ignore").strip()
            raise TTSError(
                f"Piper exited with code {result.returncode}: {stderr[:200]}"
            )

        return output_path


class WinSoundAudioPlayer:
    """Non-blocking Windows WAV player using stdlib ``winsound``."""

    def __init__(
        self,
        clock: Callable[[], float] = time.monotonic,
        logger: logging.Logger | None = None,
    ) -> None:
        """Initialize player state."""
        self._clock = clock
        self._logger = logger or logging.getLogger(__name__)
        self._lock = threading.Lock()
        self._play_until: float = 0.0

    def play(self, wav_path: Path, volume: float = 1.0) -> None:
        """Play ``wav_path`` asynchronously with optional volume scaling."""
        playback_path = wav_path
        if volume < 0.999:
            scaled_path = wav_path.with_name(f"{wav_path.stem}_vol.wav")
            playback_path = scale_wav_volume(wav_path, scaled_path, volume)

        duration = read_wav_duration_seconds(playback_path)
        if sys.platform == "win32":
            import winsound

            winsound.PlaySound(
                str(playback_path),
                winsound.SND_FILENAME | winsound.SND_ASYNC,
            )

        with self._lock:
            self._play_until = self._clock() + max(0.05, duration)

    def stop(self) -> None:
        """Immediately halt ongoing WAV playback."""
        if sys.platform == "win32":
            import winsound

            winsound.PlaySound(None, winsound.SND_PURGE)
        with self._lock:
            self._play_until = 0.0

    def is_playing(self) -> bool:
        """Return whether estimated playback time has not yet elapsed."""
        with self._lock:
            return self._clock() < self._play_until


class VoiceService(BackgroundService):
    """Consumes ``ADVICE_READY`` events and speaks them via local Piper TTS.

    Enforces priority ordering, duplicate suppression, playback cooldown, and
    preemption/cancellation for critical tactical alerts.
    """

    def __init__(
        self,
        context: ApplicationContext,
        synthesizer: TTSSynthesizerInterface | None = None,
        player: AudioPlayerInterface | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """Initialize VoiceService from :class:`ApplicationContext`."""
        logger = context.get_logger("VoiceService")
        super().__init__(
            name="VoiceService",
            interval=0.05,
            logger=logger,
        )
        self._context = context
        self._clock = clock
        self._synthesizer: TTSSynthesizerInterface = synthesizer or PiperSynthesizer(
            settings=context.settings.tts,
            logger=context.get_logger("PiperSynthesizer"),
        )
        self._player: AudioPlayerInterface = player or WinSoundAudioPlayer(
            clock=clock,
            logger=logger,
        )
        self._queue = VoiceQueue(
            max_size=context.settings.tts.max_queue_size,
            repeat_window_seconds=context.settings.tts.repeat_window_seconds,
            clock=clock,
        )
        self._temp_dir = Path(tempfile.mkdtemp(prefix="lol_ai_coach_tts_"))
        self._lock = threading.Lock()
        self._current_item: VoiceItem | None = None
        self._last_spoken_at: float | None = None
        self._muted: bool = False
        self._warned_unavailable = False
        self._subscribed = False
        self._subscribe_events()

    @property
    def queue(self) -> VoiceQueue:
        """Expose the internal :class:`VoiceQueue` for inspection/testing."""
        return self._queue

    @property
    def is_muted(self) -> bool:
        """Return whether voice output is currently muted at runtime."""
        with self._lock:
            return self._muted

    def cancel_current(self) -> None:
        """Immediately stop the currently playing utterance."""
        self._player.stop()
        with self._lock:
            self._current_item = None

    def on_stop(self) -> None:
        """Unsubscribe from events, cancel audio, and clean temp WAV files."""
        self._unsubscribe_events()
        self._queue.clear()
        self.cancel_current()
        for wav in self._temp_dir.glob("*.wav"):
            try:
                wav.unlink(missing_ok=True)
            except OSError:
                pass
        try:
            self._temp_dir.rmdir()
        except OSError:
            pass

    def step(self) -> None:
        """Dequeue and play the next eligible advice when cooldown allows."""
        tts_cfg = self._context.settings.tts
        if not tts_cfg.enabled or self.is_muted:
            return

        if self._player.is_playing():
            return

        with self._lock:
            self._current_item = None

        next_item = self._queue.peek()
        if next_item is None:
            return

        now = self._clock()
        if (
            next_item.priority < AdvicePriority.CRITICAL
            and self._last_spoken_at is not None
            and (now - self._last_spoken_at) < tts_cfg.cooldown_seconds
        ):
            return

        item = self._queue.dequeue()
        if item is None:
            return

        if not self._synthesizer.is_available():
            if not self._warned_unavailable:
                self._logger.warning(
                    "Piper TTS unavailable (piper=%s, model=%s). "
                    "Voice output skipped until installed.",
                    tts_cfg.piper_path,
                    tts_cfg.model_path,
                )
                self._warned_unavailable = True
            return

        self._warned_unavailable = False
        wav_path = self._temp_dir / f"utterance_{item.sequence}.wav"
        try:
            synthesized = self._synthesizer.synthesize_to_wav(item.text, wav_path)
            self._player.play(synthesized, volume=tts_cfg.volume)
        except (TTSError, OSError) as exc:
            self._logger.warning("TTS playback failed: %s", exc)
            return

        self._queue.mark_spoken(item.text)
        with self._lock:
            self._current_item = item
            self._last_spoken_at = self._clock()

    def _subscribe_events(self) -> None:
        """Subscribe to advice, user control, and teardown events."""
        if self._subscribed:
            return
        bus = self._context.event_bus
        bus.subscribe(EventType.ADVICE_READY, self._handle_advice_ready)
        bus.subscribe(EventType.TOGGLE_TTS, self._handle_toggle_tts)
        bus.subscribe(EventType.MATCH_ENDED, self._handle_match_stopped)
        bus.subscribe(EventType.CLIENT_CLOSED, self._handle_match_stopped)
        bus.subscribe(EventType.APP_STOPPING, self._handle_match_stopped)
        self._subscribed = True

    def _unsubscribe_events(self) -> None:
        """Unsubscribe all handlers from the event bus."""
        if not self._subscribed:
            return
        bus = self._context.event_bus
        bus.unsubscribe(EventType.ADVICE_READY, self._handle_advice_ready)
        bus.unsubscribe(EventType.TOGGLE_TTS, self._handle_toggle_tts)
        bus.unsubscribe(EventType.MATCH_ENDED, self._handle_match_stopped)
        bus.unsubscribe(EventType.CLIENT_CLOSED, self._handle_match_stopped)
        bus.unsubscribe(EventType.APP_STOPPING, self._handle_match_stopped)
        self._subscribed = False

    def _handle_advice_ready(self, event: Event) -> None:
        """Queue incoming coaching advice and preempt lower-priority speech."""
        if not self._context.settings.tts.enabled or self.is_muted:
            return
        advice = event.payload.get("advice")
        if not isinstance(advice, CoachingAdvice):
            return

        with self._lock:
            current = self._current_item

        if (
            advice.priority >= AdvicePriority.CRITICAL
            and current is not None
            and current.priority < AdvicePriority.CRITICAL
            and self._player.is_playing()
        ):
            self._logger.info("Preempting lower-priority speech for CRITICAL advice.")
            self.cancel_current()

        self._queue.enqueue(
            text=advice.message,
            priority=advice.priority,
            advice_id=advice.advice_id,
        )

    def _handle_toggle_tts(self, event: Event) -> None:
        """Mute or unmute TTS playback on user toggle events."""
        explicit = event.payload.get("muted")
        with self._lock:
            self._muted = (
                bool(explicit) if isinstance(explicit, bool) else not self._muted
            )
            muted = self._muted

        if muted:
            self._queue.clear()
            self.cancel_current()
            self._logger.info("Voice output muted by user.")
        else:
            self._logger.info("Voice output unmuted by user.")

    def _handle_match_stopped(self, _event: Event) -> None:
        """Clear pending queue and stop audio when a match ends."""
        self._queue.clear()
        self.cancel_current()
