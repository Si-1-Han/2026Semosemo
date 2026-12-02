"""실행 기록 모듈.

매 실행마다 output/history.jsonl 에 한 줄씩 기록하고,
표시한 1비트 프레임을 output/history/ 에 보관한다 (장당 약 2~5KB).

- 장시간 구동 테스트: 성공률, 실패 원인, 단계별 소요 시간 확인
- 발표 자료: 날씨별로 생성된 그림 모음
- 프롬프트: 최근 풍경을 읽어 같은 풍경이 연달아 나오지 않게 함

담당: 한시원
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from PIL import Image

log = logging.getLogger("aiframe")


class RunHistory:
    def __init__(self, output_dir: str | Path, limit: int = 500):
        self.root = Path(output_dir)
        self.frames_dir = self.root / "history"
        self.log_path = self.root / "history.jsonl"
        self.limit = max(1, int(limit))

    def records(self) -> list[dict[str, Any]]:
        if not self.log_path.exists():
            return []
        out = []
        for line in self.log_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:  # 전원 차단으로 마지막 줄이 깨진 경우
                continue
        return out

    def recent_scenes(self, n: int = 3) -> list[str]:
        scenes = [r["scene"] for r in self.records() if r.get("ok") and r.get("scene")]
        return scenes[-n:]

    def append(self, record: dict[str, Any], frame: Image.Image | None = None) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        if frame is not None:
            self.frames_dir.mkdir(parents=True, exist_ok=True)
            name = f"{record['id']}.png"
            frame.convert("1").save(self.frames_dir / name)
            record = {**record, "frame": f"history/{name}"}
        with self.log_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
        self._prune()

    def _prune(self) -> None:
        """기록이 limit을 넘으면 오래된 것부터 지운다 (SD카드 용량 보호)."""
        records = self.records()
        if len(records) <= self.limit:
            return
        drop, keep = records[:-self.limit], records[-self.limit:]
        for r in drop:
            if r.get("frame"):
                (self.root / r["frame"]).unlink(missing_ok=True)
        tmp = self.log_path.with_suffix(".jsonl.tmp")
        tmp.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in keep),
                       encoding="utf-8")
        tmp.replace(self.log_path)
        log.debug("실행 기록 %d건 정리", len(drop))
