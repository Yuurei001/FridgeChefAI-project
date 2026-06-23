from __future__ import annotations

import json
import re
import threading
import time
from typing import Any, Protocol


class Reasoner(Protocol):
    @property
    def available(self) -> bool: ...

    def generate_json(self, prompt: str) -> dict[str, Any]: ...

    def generate_text(self, prompt: str) -> str: ...

    def detect_ingredients(self, image_path: str) -> list[str]: ...


class GeminiReasoner:
    def __init__(self, api_key: str, model_name: str, enabled: bool = True):
        self.api_key = api_key
        self.model_name = model_name
        self.enabled = enabled
        self._client = None
        self._semaphore = threading.BoundedSemaphore(2)
        if self.available:
            from google import genai
            from google.genai import types

            self._client = genai.Client(
                api_key=api_key,
                http_options=types.HttpOptions(timeout=30_000),
            )

    @property
    def available(self) -> bool:
        return bool(self.api_key and self.enabled)

    def generate_text(self, prompt: str) -> str:
        if not self._client:
            raise RuntimeError("Gemini chưa được cấu hình. Hãy đặt GEMINI_API_KEY.")
        response = self._generate_with_retry(prompt)
        return (response.text or "").strip()

    def _generate_with_retry(self, contents):
        last_error = None
        for attempt in range(3):
            try:
                with self._semaphore:
                    return self._client.models.generate_content(
                        model=self.model_name,
                        contents=contents,
                    )
            except Exception as exc:
                last_error = exc
                if attempt < 2:
                    time.sleep(0.6 * (2**attempt))
        raise RuntimeError(f"Gemini không phản hồi sau 3 lần thử: {last_error}")

    def generate_json(self, prompt: str) -> dict[str, Any]:
        raw = self.generate_text(prompt + "\nChỉ trả về một JSON object hợp lệ.")
        match = re.search(r"\{.*\}", raw, re.DOTALL)
        if not match:
            raise ValueError("Mô hình không trả về JSON object.")
        return json.loads(match.group())

    def detect_ingredients(self, image_path: str) -> list[str]:
        if not self._client:
            raise RuntimeError("Gemini chưa được cấu hình. Hãy đặt GEMINI_API_KEY.")
        from PIL import Image

        image = Image.open(image_path).convert("RGB")
        image.thumbnail((1024, 1024))
        prompt = (
            "Nhận diện tất cả nguyên liệu nấu ăn trong ảnh. "
            "Trả về JSON object dạng {\"ingredients\":[\"cà chua\",\"trứng\"]}."
        )
        response = self._generate_with_retry([prompt, image]).text or ""
        match = re.search(r"\{.*\}", response, re.DOTALL)
        data = json.loads(match.group()) if match else {}
        return [str(item).strip() for item in data.get("ingredients", []) if str(item).strip()]


class OfflineReasoner:
    """Deterministic reasoner used when no external model is configured."""

    available = False

    def generate_json(self, prompt: str) -> dict[str, Any]:
        raise RuntimeError("Offline reasoner cannot generate free-form JSON.")

    def generate_text(self, prompt: str) -> str:
        raise RuntimeError("Offline reasoner cannot generate free-form text.")

    def detect_ingredients(self, image_path: str) -> list[str]:
        raise RuntimeError("Cần GEMINI_API_KEY để nhận diện ảnh.")
