"""디스플레이 공통 인터페이스.

담당: 전성재
"""
from __future__ import annotations

from abc import ABC, abstractmethod

from PIL import Image


class Display(ABC):
    width: int
    height: int

    @abstractmethod
    def show(self, image: Image.Image) -> None:
        """1비트 이미지를 화면에 표시한다 (전체 갱신)."""

    def show_partial(self, image: Image.Image) -> None:
        """직전 화면과 조금만 다른 이미지를 표시한다 (시계처럼 매분 바뀌는 부분).

        부분 갱신을 지원하지 않는 디스플레이는 전체 갱신으로 대신한다.
        """
        self.show(image)

    def clear(self) -> None:
        self.show(Image.new("1", (self.width, self.height), 1))

    def sleep(self) -> None:
        """저전력 모드로 전환 (E-Paper는 전원이 꺼져도 화면 유지)."""

    def close(self) -> None:
        """자원 해제."""

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
