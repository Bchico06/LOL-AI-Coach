"""HTTP client for multimodal inference against local llama.cpp or Ollama servers."""

from __future__ import annotations

import base64
import logging
from typing import Any

import cv2
import httpx
import numpy as np
from numpy.typing import NDArray

from backend.config.settings import VisionSettings


class LlamaServerError(RuntimeError):
    """Raised when communication with the local vision LLM server fails."""


class LlamaClient:
    """Communicates with local ``llama-server`` (OpenAI) or ``Ollama`` APIs.

    Encapsulates image resizing, JPEG base64 encoding, health checks, and
    multimodal requests so no other layer talks directly to the VLM server.
    """

    def __init__(
        self,
        settings: VisionSettings,
        logger: logging.Logger | None = None,
        http_client: httpx.Client | None = None,
    ) -> None:
        """Initialize the client targeting ``settings.endpoint``."""
        self._settings = settings
        self._logger = logger or logging.getLogger(__name__)
        self._owns_client = http_client is None
        self._http_client = http_client or httpx.Client(
            base_url=settings.endpoint.rstrip("/"),
            timeout=httpx.Timeout(
                connect=2.0,
                read=float(settings.timeout),
                write=5.0,
                pool=2.0,
            ),
        )

    def close(self) -> None:
        """Close the underlying HTTP client if owned by this instance."""
        if self._owns_client:
            self._http_client.close()

    def _use_ollama_api(self) -> bool:
        """Select native Ollama ``/api/chat`` (supports ``think: false``) or OpenAI."""
        if self._settings.api_style == "ollama":
            return True
        if self._settings.api_style == "openai":
            return False
        return ":11434" in self._settings.endpoint

    def health_check(self) -> bool:
        """Verify local llama.cpp or Ollama OpenAI-compatible server health."""
        try:
            response = self._http_client.get("/health")
            if response.status_code == 200:
                try:
                    payload = response.json()
                except ValueError:
                    return True
                if isinstance(payload, dict) and "status" in payload:
                    return str(payload["status"]).lower() == "ok"
                return True
        except httpx.HTTPError:
            return False

        # Fallback for Ollama and other OpenAI-compatible local servers.
        try:
            models_resp = self._http_client.get("/v1/models")
            return models_resp.status_code == 200
        except httpx.HTTPError:
            return False

    def encode_image_base64(
        self,
        image: NDArray[np.uint8],
        max_width: int | None = None,
        jpeg_quality: int | None = None,
    ) -> str:
        """Resize if needed and encode a BGR image as raw base64 JPEG text."""
        if image.ndim < 2 or image.shape[0] == 0 or image.shape[1] == 0:
            raise ValueError("Cannot encode an empty image.")

        target_max_width = max_width or self._settings.max_image_width
        quality = jpeg_quality or self._settings.jpeg_quality

        prepared: NDArray[Any] = image
        height, width = image.shape[:2]
        if width > target_max_width:
            scale = target_max_width / float(width)
            new_height = max(1, round(height * scale))
            prepared = cv2.resize(
                image,
                (target_max_width, new_height),
                interpolation=cv2.INTER_AREA,
            )

        ok, buffer = cv2.imencode(
            ".jpg",
            prepared,
            [int(cv2.IMWRITE_JPEG_QUALITY), int(quality)],
        )
        if not ok:
            raise LlamaServerError("Failed to encode frame as JPEG.")

        return base64.b64encode(buffer.tobytes()).decode("ascii")

    def encode_image_data_url(
        self,
        image: NDArray[np.uint8],
        max_width: int | None = None,
        jpeg_quality: int | None = None,
    ) -> str:
        """Resize if needed and encode a BGR image as a JPEG base64 data URL."""
        encoded = self.encode_image_base64(
            image=image,
            max_width=max_width,
            jpeg_quality=jpeg_quality,
        )
        return f"data:image/jpeg;base64,{encoded}"

    def chat_with_images(
        self,
        system_prompt: str,
        user_prompt: str,
        images: list[NDArray[np.uint8]],
        model: str | None = None,
        max_tokens: int | None = None,
        temperature: float | None = None,
    ) -> str:
        """Send a multimodal chat completion request to llama.cpp or Ollama."""
        if not images:
            raise ValueError("At least one image is required for vision analysis.")

        if self._use_ollama_api():
            return self._chat_ollama(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                images=images,
                model=model or self._settings.model,
                max_tokens=max_tokens or self._settings.max_tokens,
                temperature=(
                    self._settings.temperature if temperature is None else temperature
                ),
            )

        return self._chat_openai(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            images=images,
            model=model or self._settings.model,
            max_tokens=max_tokens or self._settings.max_tokens,
            temperature=(
                self._settings.temperature if temperature is None else temperature
            ),
        )

    def _chat_ollama(
        self,
        system_prompt: str,
        user_prompt: str,
        images: list[NDArray[np.uint8]],
        model: str,
        max_tokens: int,
        temperature: float,
    ) -> str:
        """Send native Ollama ``POST /api/chat`` with ``think: false`` support."""
        encoded_images = [self.encode_image_base64(image) for image in images]
        body: dict[str, Any] = {
            "model": model,
            "stream": False,
            "format": "json",
            "keep_alive": "30m",
            "options": {
                "temperature": temperature,
                "num_predict": max_tokens,
                "num_ctx": 2048,
            },
            "messages": [
                {"role": "system", "content": system_prompt},
                {
                    "role": "user",
                    "content": user_prompt,
                    "images": encoded_images,
                },
            ],
        }
        if self._settings.disable_thinking:
            body["think"] = False

        try:
            response = self._http_client.post("/api/chat", json=body)
        except httpx.HTTPError as exc:
            raise LlamaServerError(
                f"Unable to reach Ollama server at {self._settings.endpoint}: {exc}"
            ) from exc

        if response.status_code != 200:
            raise LlamaServerError(
                f"Ollama server returned HTTP {response.status_code}: "
                f"{response.text[:200]}"
            )

        try:
            payload = response.json()
        except ValueError as exc:
            raise LlamaServerError("Ollama server returned invalid JSON.") from exc

        message = payload.get("message") if isinstance(payload, dict) else None
        if not isinstance(message, dict) or not isinstance(message.get("content"), str):
            raise LlamaServerError("Unexpected Ollama /api/chat payload structure.")
        return str(message["content"])

    def _chat_openai(
        self,
        system_prompt: str,
        user_prompt: str,
        images: list[NDArray[np.uint8]],
        model: str,
        max_tokens: int,
        temperature: float,
    ) -> str:
        """Send OpenAI-compatible ``POST /v1/chat/completions`` to llama.cpp."""
        user_content: list[dict[str, Any]] = [
            {"type": "text", "text": user_prompt},
        ]
        for image in images:
            data_url = self.encode_image_data_url(image)
            user_content.append(
                {
                    "type": "image_url",
                    "image_url": {"url": data_url},
                }
            )

        body: dict[str, Any] = {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_content},
            ],
            "max_tokens": max_tokens,
            "temperature": temperature,
            "response_format": {"type": "json_object"},
        }

        response = self._post_completions(body)
        if response.status_code in (400, 422):
            fallback_body = {
                key: value for key, value in body.items() if key != "response_format"
            }
            response = self._post_completions(fallback_body)

        if response.status_code != 200:
            raise LlamaServerError(
                f"llama.cpp server returned HTTP {response.status_code}: "
                f"{response.text[:200]}"
            )

        try:
            payload = response.json()
        except ValueError as exc:
            raise LlamaServerError("llama.cpp server returned invalid JSON.") from exc

        return self._extract_message_content(payload)

    def _post_completions(self, body: dict[str, Any]) -> httpx.Response:
        """Execute POST /v1/chat/completions and wrap transport errors."""
        try:
            return self._http_client.post("/v1/chat/completions", json=body)
        except httpx.HTTPError as exc:
            raise LlamaServerError(
                f"Unable to reach llama.cpp server at {self._settings.endpoint}: {exc}"
            ) from exc

    @staticmethod
    def _extract_message_content(payload: Any) -> str:
        """Extract assistant text content from an OpenAI-style response."""
        if not isinstance(payload, dict):
            raise LlamaServerError("Unexpected llama.cpp payload structure.")

        choices = payload.get("choices")
        if not isinstance(choices, list) or not choices:
            raise LlamaServerError("llama.cpp response contained no choices.")

        message = choices[0].get("message")
        if not isinstance(message, dict):
            raise LlamaServerError("llama.cpp response choice lacked message.")

        content = message.get("content")
        if isinstance(content, str):
            return content

        if isinstance(content, list):
            text_parts = [
                str(part.get("text", ""))
                for part in content
                if isinstance(part, dict) and part.get("type") == "text"
            ]
            return "\n".join(part for part in text_parts if part)

        raise LlamaServerError("llama.cpp message content had unsupported type.")
