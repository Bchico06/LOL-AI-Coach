"""Factory for configuring structured application loggers."""

from __future__ import annotations

import logging
from pathlib import Path


class LoggerFactory:
    """Creates and configures application loggers with console and file outputs."""

    @staticmethod
    def create(
        name: str,
        level: str,
        log_file: str | Path,
    ) -> logging.Logger:
        """Create or retrieve a configured logger instance.

        Args:
            name: Logger name.
            level: Logging level string (e.g., ``INFO``, ``DEBUG``).
            log_file: Path to the output log file.

        Returns:
            A configured :class:`logging.Logger` instance.
        """
        log_path = Path(log_file)
        log_path.parent.mkdir(parents=True, exist_ok=True)

        logger = logging.getLogger(name)
        numeric_level = getattr(logging, level.upper(), logging.INFO)
        logger.setLevel(numeric_level)
        logger.propagate = False

        if logger.handlers:
            return logger

        formatter = logging.Formatter(
            "[%(asctime)s] %(levelname)s | %(name)s | %(message)s",
            "%H:%M:%S",
        )

        console_handler = logging.StreamHandler()
        console_handler.setFormatter(formatter)

        file_handler = logging.FileHandler(log_path, encoding="utf-8")
        file_handler.setFormatter(formatter)

        logger.addHandler(console_handler)
        logger.addHandler(file_handler)

        return logger
