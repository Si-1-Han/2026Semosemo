"""장시간 구동 테스트 결과 요약.

    python scripts/summarize_history.py                 # output/history.jsonl
    python scripts/summarize_history.py --since 2026-12-01
    python scripts/summarize_history.py --markdown > docs/longrun_result.md

성공률, 실패 원인, 단계별 평균/최대 소요 시간, 날씨·시간대 분포를 출력한다.
"""
import argparse
import json
import statistics
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STAGES = ["weather", "image_gen", "imaging", "display"]


def load(path: Path, since: str | None):
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            continue
        if since and r.get("started_at", "") < since:
            continue
        rows.append(r)
    return rows


def summarize(rows, markdown: bool) -> str:
    ok = [r for r in rows if r.get("ok")]
    fail = [r for r in rows if not r.get("ok")]
    lines = []
    h = "## " if markdown else ""
    lines.append(f"{h}실행 요약")
    lines.append(f"- 기간: {rows[0]['started_at']} ~ {rows[-1]['started_at']}")
    lines.append(f"- 실행 {len(rows)}회 / 성공 {len(ok)}회 / 실패 {len(fail)}회 "
                 f"(성공률 {len(ok) / len(rows) * 100:.1f}%)")

    lines.append("")
    lines.append(f"{h}단계별 소요 시간 (성공한 실행 기준, ms)")
    if markdown:
        lines += ["| 단계 | 평균 | 중앙값 | 최대 |", "|---|---:|---:|---:|"]
    for stage in STAGES:
        vals = [r["timings_ms"][stage] for r in ok if stage in r.get("timings_ms", {})]
        if not vals:
            continue
        avg, med, mx = statistics.mean(vals), statistics.median(vals), max(vals)
        if markdown:
            lines.append(f"| {stage} | {avg:,.0f} | {med:,.0f} | {mx:,} |")
        else:
            lines.append(f"- {stage:10s} 평균 {avg:8,.0f}  중앙값 {med:8,.0f}  최대 {mx:8,}")

    if fail:
        lines.append("")
        lines.append(f"{h}실패 원인")
        for err, n in Counter(r.get("error", "?").split(":")[0] for r in fail).most_common():
            lines.append(f"- {err}: {n}회")

    lines.append("")
    lines.append(f"{h}날씨 · 시간대 분포")
    cond = Counter(r["weather"]["condition"] for r in ok if r.get("weather"))
    tod = Counter(r["weather"]["time_of_day"] for r in ok if r.get("weather"))
    lines.append("- 날씨: " + ", ".join(f"{k} {v}" for k, v in cond.most_common()))
    lines.append("- 시간대: " + ", ".join(f"{k} {v}" for k, v in tod.most_common()))
    scenes = Counter(r["scene"] for r in ok if r.get("scene"))
    lines.append(f"- 사용된 풍경 종류: {len(scenes)}가지")
    return "\n".join(lines)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", default=str(ROOT / "output" / "history.jsonl"))
    ap.add_argument("--since", help="이 시각 이후만 (예: 2026-12-01 또는 2026-12-01T09:00)")
    ap.add_argument("--markdown", action="store_true")
    args = ap.parse_args()
    path = Path(args.file)
    if not path.exists():
        sys.exit(f"기록 파일이 없습니다: {path}")
    rows = load(path, args.since)
    if not rows:
        sys.exit("해당 기간의 기록이 없습니다")
    print(summarize(rows, args.markdown))
