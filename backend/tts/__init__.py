"""Local Piper TTS voice synthesis, priority queue, and playback package."""

from .voice_manager import (
    AudioPlayerInterface,
    PiperSynthesizer,
    TTSError,
    TTSSynthesizerInterface,
    VoiceService,
    WinSoundAudioPlayer,
    read_wav_duration_seconds,
    scale_wav_volume,
)
from .voice_queue import VoiceItem, VoiceQueue

__all__ = [
    "AudioPlayerInterface",
    "PiperSynthesizer",
    "TTSError",
    "TTSSynthesizerInterface",
    "VoiceItem",
    "VoiceQueue",
    "VoiceService",
    "WinSoundAudioPlayer",
    "read_wav_duration_seconds",
    "scale_wav_volume",
]
