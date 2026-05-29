"""Vision LLM 추출 백엔드.

로컬 Ollama 서버 (Qwen2.5-VL-7B Q4) 호출. 외부 API 의존 없음 — 모든 데이터가
로컬 GPU 안에서만 처리됨 (사업의 핵심 셀링포인트: データ国内完結).

향후 백엔드 추가 시 `Extractor` 프로토콜을 준수하면 호출부 변경 없이 교체 가능.
"""

from __future__ import annotations

import base64
import hashlib
import json
import time
from pathlib import Path
from typing import Protocol

from PIL import Image

from .prompts import SYSTEM_PROMPT_JP, build_user_prompt


class ExtractionResult:
    """추출 결과 + 메타 정보를 담는 컨테이너."""

    def __init__(
        self,
        raw_json: dict,
        engine_name: str,
        elapsed_ms: int,
        image_hash: str,
    ) -> None:
        self.raw_json = raw_json
        self.engine_name = engine_name
        self.elapsed_ms = elapsed_ms
        self.image_hash = image_hash


class Extractor(Protocol):
    """추출 백엔드 인터페이스."""

    engine_name: str

    def extract(self, image_path: Path) -> ExtractionResult:
        ...


# ─── 공통 유틸 ──────────────────────────────────────────────────────────

def _hash_image(image_path: Path) -> str:
    h = hashlib.sha256()
    with image_path.open("rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return f"sha256:{h.hexdigest()}"


def _load_and_prepare_image(image_path: Path, max_side: int = 1600) -> Image.Image:
    """이미지 로드 후 너무 크면 다운스케일.

    Qwen2.5-VL은 긴 변 1600px이면 영수증 글자 충분히 읽힘. VRAM 절약.
    """
    img = Image.open(image_path)
    if img.mode != "RGB":
        img = img.convert("RGB")
    w, h = img.size
    if max(w, h) > max_side:
        ratio = max_side / max(w, h)
        img = img.resize((int(w * ratio), int(h * ratio)), Image.LANCZOS)
    return img


def _image_to_base64(img: Image.Image, fmt: str = "JPEG", quality: int = 90) -> str:
    from io import BytesIO

    buf = BytesIO()
    img.save(buf, format=fmt, quality=quality)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _parse_json_response(text: str) -> dict:
    """LLM 응답에서 JSON 추출. 코드블록이 섞여 있어도 견고하게."""
    text = text.strip()
    if text.startswith("```"):
        lines = text.split("\n")
        text = "\n".join(lines[1:-1]) if lines[-1].strip() == "```" else "\n".join(lines[1:])
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1:
        raise ValueError(f"JSON object not found in response: {text[:200]}")
    return json.loads(text[start : end + 1])


# ─── Ollama 백엔드 ──────────────────────────────────────────────────────

class OllamaExtractor:
    """로컬 Ollama 서버로 Qwen2.5-VL 호출.

    사전 준비:
        ollama pull qwen2.5vl:7b
        ollama serve
    """

    def __init__(
        self,
        model: str = "qwen2.5vl:7b",
        host: str = "http://localhost:11434",
        temperature: float = 0.0,
    ) -> None:
        self.model = model
        self.host = host
        self.temperature = temperature
        self.engine_name = f"ollama:{model}"

    def extract(self, image_path: Path) -> ExtractionResult:
        import ollama

        client = ollama.Client(host=self.host)
        img = _load_and_prepare_image(image_path)
        img_b64 = _image_to_base64(img)
        image_hash = _hash_image(image_path)

        start = time.perf_counter()
        response = client.chat(
            model=self.model,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT_JP},
                {
                    "role": "user",
                    "content": build_user_prompt(self.engine_name),
                    "images": [img_b64],
                },
            ],
            options={
                "temperature": self.temperature,
                "num_ctx": 8192,
            },
            format="json",
        )
        elapsed_ms = int((time.perf_counter() - start) * 1000)

        content = response["message"]["content"]
        raw = _parse_json_response(content)
        return ExtractionResult(
            raw_json=raw,
            engine_name=self.engine_name,
            elapsed_ms=elapsed_ms,
            image_hash=image_hash,
        )


# ─── 팩토리 ────────────────────────────────────────────────────────────

def get_extractor(backend: str = "ollama", **kwargs) -> Extractor:
    """백엔드 이름으로 Extractor 인스턴스 생성."""
    if backend == "ollama":
        return OllamaExtractor(**kwargs)
    raise ValueError(f"Unknown backend: {backend}")
