"""Helper script to verify and install local Piper TTS and vision models."""

from __future__ import annotations

import argparse
import logging
import shutil
import subprocess
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

PIPER_WINDOWS_ZIP_URL = (
    "https://github.com/rhasspy/piper/releases/download/"
    "2023.11.14-2/piper_windows_amd64.zip"
)

VOICE_DOWNLOAD_URLS: dict[str, tuple[str, str]] = {
    "es_AR-daniela-high": (
        "https://huggingface.co/rhasspy/piper-voices/resolve/main/"
        "es/es_AR/daniela/high/es_AR-daniela-high.onnx",
        "https://huggingface.co/rhasspy/piper-voices/resolve/main/"
        "es/es_AR/daniela/high/es_AR-daniela-high.onnx.json",
    ),
    "es_ES-davefx-medium": (
        "https://huggingface.co/rhasspy/piper-voices/resolve/main/"
        "es/es_ES/davefx/medium/es_ES-davefx-medium.onnx",
        "https://huggingface.co/rhasspy/piper-voices/resolve/main/"
        "es/es_ES/davefx/medium/es_ES-davefx-medium.onnx.json",
    ),
    "en_US-lessac-medium": (
        "https://huggingface.co/rhasspy/piper-voices/resolve/main/"
        "en/en_US/lessac/medium/en_US-lessac-medium.onnx",
        "https://huggingface.co/rhasspy/piper-voices/resolve/main/"
        "en/en_US/lessac/medium/en_US-lessac-medium.onnx.json",
    ),
}


@dataclass(frozen=True, slots=True)
class ModelEnvironmentStatus:
    """Snapshot of locally available TTS and vision runtimes."""

    piper_binary_ready: bool
    piper_voice_ready: bool
    llama_server_installed: bool
    llama_server_running: bool
    ollama_installed: bool
    ollama_running: bool


def _probe_http(url: str, timeout: float = 1.5) -> bool:
    """Return whether ``url`` answers HTTP 200."""
    try:
        resp = httpx.get(url, timeout=timeout)
        return resp.status_code == 200
    except httpx.HTTPError:
        return False


def check_environment(
    models_dir: Path,
    voice: str = "es_AR-daniela-high",
    llama_endpoint: str = "http://127.0.0.1:8080",
    ollama_endpoint: str = "http://127.0.0.1:11434",
) -> ModelEnvironmentStatus:
    """Inspect local Piper files, CLI tools, and running vision servers."""
    piper_dir = models_dir / "piper"
    piper_exe = piper_dir / "piper.exe"
    voice_onnx = piper_dir / f"{voice}.onnx"
    voice_json = piper_dir / f"{voice}.onnx.json"

    return ModelEnvironmentStatus(
        piper_binary_ready=piper_exe.is_file(),
        piper_voice_ready=voice_onnx.is_file() and voice_json.is_file(),
        llama_server_installed=shutil.which("llama-server") is not None,
        llama_server_running=_probe_http(f"{llama_endpoint.rstrip('/')}/health"),
        ollama_installed=shutil.which("ollama") is not None,
        ollama_running=_probe_http(f"{ollama_endpoint.rstrip('/')}/v1/models"),
    )


def _download_file(url: str, destination: Path, logger: logging.Logger) -> None:
    """Stream-download ``url`` to ``destination`` atomically."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    temp_target = destination.with_suffix(destination.suffix + ".part")
    logger.info("Downloading %s -> %s", url, destination)
    with httpx.stream("GET", url, follow_redirects=True, timeout=120.0) as resp:
        resp.raise_for_status()
        with temp_target.open("wb") as handle:
            for chunk in resp.iter_bytes(chunk_size=131072):
                handle.write(chunk)
    temp_target.replace(destination)


def _safe_extract_piper_zip(zip_path: Path, target_dir: Path) -> None:
    """Extract Piper zip contents safely into ``target_dir``."""
    target_dir.mkdir(parents=True, exist_ok=True)
    resolved_target = target_dir.resolve()

    with zipfile.ZipFile(zip_path, "r") as archive:
        for member in archive.infolist():
            if member.is_dir():
                continue
            member_path = Path(member.filename)
            parts = member_path.parts
            # Strip top-level "piper/" folder inside the official release zip
            rel_parts = parts[1:] if parts and parts[0].lower() == "piper" else parts
            if not rel_parts:
                continue
            dest = (target_dir / Path(*rel_parts)).resolve()
            if resolved_target not in dest.parents and dest != resolved_target:
                raise ValueError(f"Unsafe archive entry path: {member.filename}")
            dest.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(member, "r") as src, dest.open("wb") as dst:
                shutil.copyfileobj(src, dst)


def install_piper(
    models_dir: Path,
    voice: str = "es_AR-daniela-high",
    logger: logging.Logger | None = None,
) -> bool:
    """Download and install Piper binary and ONNX voice model locally."""
    log = logger or logging.getLogger("setup_models")
    if voice not in VOICE_DOWNLOAD_URLS:
        log.error(
            "Unsupported voice '%s'. Available: %s",
            voice,
            ", ".join(sorted(VOICE_DOWNLOAD_URLS)),
        )
        return False

    piper_dir = models_dir / "piper"
    piper_exe = piper_dir / "piper.exe"
    voice_onnx = piper_dir / f"{voice}.onnx"
    voice_json = piper_dir / f"{voice}.onnx.json"

    try:
        if not piper_exe.is_file():
            with tempfile.TemporaryDirectory(prefix="piper_dl_") as tmp_dir:
                zip_path = Path(tmp_dir) / "piper_windows_amd64.zip"
                _download_file(PIPER_WINDOWS_ZIP_URL, zip_path, log)
                _safe_extract_piper_zip(zip_path, piper_dir)
        else:
            log.info("Piper binary already installed at %s", piper_exe)

        onnx_url, json_url = VOICE_DOWNLOAD_URLS[voice]
        if not voice_onnx.is_file():
            _download_file(onnx_url, voice_onnx, log)
        else:
            log.info("Voice ONNX already installed at %s", voice_onnx)

        if not voice_json.is_file():
            _download_file(json_url, voice_json, log)
        else:
            log.info("Voice config already installed at %s", voice_json)
    except (httpx.HTTPError, OSError, zipfile.BadZipFile, ValueError) as exc:
        log.error("Piper installation failed: %s", exc)
        return False

    ready = piper_exe.is_file() and voice_onnx.is_file() and voice_json.is_file()
    if ready:
        log.info("Piper TTS ready in %s (voice=%s).", piper_dir, voice)
    return ready


def pull_ollama_model(
    model: str = "qwen2.5vl:3b",
    logger: logging.Logger | None = None,
) -> bool:
    """Pull a local multimodal model via installed Ollama CLI."""
    log = logger or logging.getLogger("setup_models")
    ollama_bin = shutil.which("ollama")
    if ollama_bin is None:
        log.error("Ollama CLI not found in PATH.")
        return False

    log.info("Pulling Ollama model '%s'...", model)
    result = subprocess.run([ollama_bin, "pull", model], check=False)
    if result.returncode != 0:
        log.error("ollama pull %s failed with exit code %s.", model, result.returncode)
        return False

    log.info(
        "Model '%s' ready. Configure config/settings.yaml -> vision.endpoint: "
        "http://127.0.0.1:11434 and vision.model: %s",
        model,
        model,
    )
    return True


def build_arg_parser() -> argparse.ArgumentParser:
    """Build CLI argument parser for ``setup_models.py``."""
    parser = argparse.ArgumentParser(
        description="Verify or install local Piper TTS and Vision models."
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Check status of Piper TTS, llama.cpp, and Ollama.",
    )
    parser.add_argument(
        "--piper",
        action="store_true",
        help="Download Piper Windows binary and ONNX voice into models/piper/.",
    )
    parser.add_argument(
        "--ollama",
        action="store_true",
        help="Pull recommended vision model via Ollama.",
    )
    parser.add_argument(
        "--voice",
        default="es_AR-daniela-high",
        choices=sorted(VOICE_DOWNLOAD_URLS.keys()),
        help="Piper voice model to install (default: es_AR-daniela-high).",
    )
    parser.add_argument(
        "--model",
        default="qwen2.5vl:3b",
        help="Ollama vision model tag (default: qwen2.5vl:3b).",
    )
    parser.add_argument(
        "--models-dir",
        default="models",
        help="Local directory for model binaries (default: models).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run CLI model setup or status diagnostics."""
    logging.basicConfig(level=logging.INFO, format="[%(levelname)s] %(message)s")
    logger = logging.getLogger("setup_models")
    args: Any = build_arg_parser().parse_args(argv)
    models_dir = Path(args.models_dir)

    did_action = False
    ok = True

    if args.piper:
        did_action = True
        ok = install_piper(models_dir=models_dir, voice=args.voice, logger=logger)

    if args.ollama and ok:
        did_action = True
        ok = pull_ollama_model(model=args.model, logger=logger)

    if args.check or not did_action:
        status = check_environment(models_dir=models_dir, voice=args.voice)
        logger.info("Local Model Environment Status:")
        logger.info(
            "  Piper binary (%s/piper/piper.exe): %s",
            models_dir,
            "READY" if status.piper_binary_ready else "MISSING",
        )
        logger.info(
            "  Piper voice  (%s): %s",
            args.voice,
            "READY" if status.piper_voice_ready else "MISSING",
        )
        logger.info(
            "  llama-server: installed=%s | running=%s",
            status.llama_server_installed,
            status.llama_server_running,
        )
        logger.info(
            "  Ollama:       installed=%s | running=%s",
            status.ollama_installed,
            status.ollama_running,
        )

    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
