"""Packaging helper invoking PyInstaller with lol_ai_coach.spec."""

from __future__ import annotations

import logging
import subprocess
import sys
from pathlib import Path


def build_distribution() -> int:
    """Run PyInstaller against ``lol_ai_coach.spec``."""
    logging.basicConfig(level=logging.INFO, format="[%(levelname)s] %(message)s")
    logger = logging.getLogger("build_exe")

    root = Path(__file__).resolve().parent.parent
    spec_file = root / "lol_ai_coach.spec"
    if not spec_file.is_file():
        logger.error("Spec file not found: %s", spec_file)
        return 1

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--clean",
        "--noconfirm",
        str(spec_file),
    ]
    logger.info("Running: %s", " ".join(cmd))
    try:
        result = subprocess.run(cmd, cwd=root, check=False)
    except OSError as exc:
        logger.error("Failed to invoke PyInstaller: %s", exc)
        return 1

    if result.returncode != 0:
        logger.error(
            "PyInstaller failed (exit=%s). Install it with: pip install pyinstaller",
            result.returncode,
        )
        return result.returncode

    logger.info("Distribution created in %s", root / "dist" / "LOL-AI-Coach")
    return 0


if __name__ == "__main__":
    raise SystemExit(build_distribution())
