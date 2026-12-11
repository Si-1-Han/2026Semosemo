"""이미지 생성 API 연동 모듈.

기본은 OpenAI 이미지 API(gpt-image-2.5-flare)를 쓴다.
API 키가 없거나 provider가 mock이면 테스트용 이미지를 만든다.

담당: 한시원
"""
from __future__ import annotations

import base64
import io

from PIL import Image, ImageDraw

from .config import ImageGenConfig


def generate_image(prompt: str, cfg: ImageGenConfig) -> Image.Image:
    if cfg.provider == "mock" or not cfg.api_key:
        return mock_image(prompt)
    if cfg.provider == "openai":
        return _generate_openai(prompt, cfg)
    raise ValueError(f"지원하지 않는 image_gen.provider: {cfg.provider}")


def _generate_openai(prompt: str, cfg: ImageGenConfig) -> Image.Image:
    import openai  # 필요할 때만 import

    # SDK 자체 재시도(지수 백오프)를 사용: 연결 오류, 429, 5xx에서 자동 재시도
    client = openai.OpenAI(api_key=cfg.api_key, timeout=cfg.timeout_s, max_retries=cfg.max_retries)
    try:
        result = client.images.generate(
            model=cfg.model,
            prompt=prompt,
            size=cfg.size,
            quality=cfg.quality,
            n=1,
        )
    # 자주 겪는 설정 문제는 원인을 바로 알 수 있게 한국어로 바꿔 올린다 (재시도해도 해결 안 되는 오류들)
    except openai.AuthenticationError as e:
        raise RuntimeError("OPENAI_API_KEY가 올바르지 않습니다. 프로젝트 루트의 .env를 확인하세요.") from e
    except openai.PermissionDeniedError as e:
        raise RuntimeError(
            f"'{cfg.model}' 사용 권한이 없습니다. OpenAI 조직 인증이 필요할 수 있습니다: "
            "https://platform.openai.com/settings/organization/general"
        ) from e
    except openai.RateLimitError as e:
        # 크레딧 소진도 429로 오지만, 기다려도 풀리지 않으므로 일반 속도 제한과 구분한다
        if "credit" in str(e).lower() or getattr(e, "code", None) in ("insufficient_quota", "credit_balance_exhausted"):
            raise RuntimeError(
                "OpenAI API 크레딧이 없습니다. 충전 후 몇 분 뒤 다시 시도하세요: "
                "https://platform.openai.com/settings/organization/billing"
            ) from e
        raise
    except (openai.NotFoundError, openai.BadRequestError) as e:
        raise RuntimeError(
            f"이미지 요청이 거부되었습니다 (model={cfg.model}, size={cfg.size}, quality={cfg.quality}). "
            f"종료된 모델이거나 지원하지 않는 크기일 수 있습니다: {e}"
        ) from e
    data = base64.b64decode(result.data[0].b64_json)
    return Image.open(io.BytesIO(data)).convert("RGB")


def mock_image(prompt: str, size: tuple[int, int] = (800, 600)) -> Image.Image:
    """API 없이 파이프라인을 시험하기 위한 그라데이션 산 풍경."""
    w, h = size
    img = Image.new("RGB", size)
    draw = ImageDraw.Draw(img)
    for y in range(h):  # 하늘 그라데이션
        v = int(230 - 120 * y / h)
        draw.line([(0, y), (w, y)], fill=(v, v, min(255, v + 20)))
    draw.ellipse([w * 0.7, h * 0.1, w * 0.85, h * 0.3], fill=(255, 255, 240))  # 해
    draw.polygon([(0, h), (w * 0.3, h * 0.35), (w * 0.6, h)], fill=(70, 70, 70))
    draw.polygon([(w * 0.35, h), (w * 0.7, h * 0.45), (w, h)], fill=(110, 110, 110))
    draw.rectangle([0, h * 0.85, w, h], fill=(40, 40, 40))
    return img
