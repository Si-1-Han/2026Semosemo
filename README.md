# 2026Semosemo — 날씨 기반 AI 전자액자

> 컴퓨터구조론 조별 프로젝트 · 팀 **세모세모**

라즈베리파이 4B와 4.2인치 E-Paper(400×300, 흑백)로 만드는 전자액자입니다.
설정한 지역의 날씨를 받아 오고, 그 날씨와 시간대에 맞는 풍경을 AI가 **흑백 펜화 스타일**로 그립니다.
그림은 디더링을 거쳐 액자에 표시되고, 일정 간격으로 새 그림으로 바뀝니다.

```
config.yaml ─► 날씨 API ─► 프롬프트 생성 ─► 이미지 생성 API ─► 영상처리(디더링) ─► SPI ─► E-Paper
 (관측소)     (기상청 ASOS)  (날씨+시간+랜덤풍경)   (OpenAI)        (400x300 1bit)          (SSD1683)
```

## 팀 구성

| 이름 | 역할 | 담당 코드 |
|---|---|---|
| 전성재 (조장) | 하드웨어·디스플레이 | `src/aiframe/display/`, `scripts/test_display.py`, 액자 제작 |
| 한시원 | 백엔드·AI 파이프라인 | `config.py`, `prompt.py`, `image_gen.py`, `sun.py`, `scheduler.py`, `history.py`, `main.py` |
| 채성우 | 영상처리 | `imaging.py` (리사이즈, 대비, 디더링, 문구 오버레이), `weather.py` (기상청 연동) |

## 폴더 구조

```
2026Semosemo/
├─ src/aiframe/
│  ├─ main.py          # 진입점, 전체 흐름 + 단계별 시간 측정
│  ├─ config.py        # config.yaml / .env 로딩
│  ├─ weather.py       # 기상청 ASOS 시간자료
│  ├─ sun.py           # 일출·일몰 계산 (시간대 판정)
│  ├─ prompt.py        # 프롬프트 생성 (날씨 + 시간대 + 계절 + 랜덤 풍경)
│  ├─ scheduler.py     # 정각 정렬 주기 실행, 야간 휴식, 실패 재시도
│  ├─ history.py       # 실행 기록 (output/history.jsonl)
│  ├─ image_gen.py     # 이미지 생성 API (OpenAI / mock)
│  ├─ imaging.py       # 리사이즈 · 디더링 · 오버레이
│  └─ display/
│     ├─ base.py       # 디스플레이 인터페이스
│     ├─ epd42.py      # WeAct 4.2" E-Paper SPI 드라이버 (SSD1683)
│     └─ mock.py       # PNG 저장용 가짜 디스플레이
├─ config/config.example.yaml
├─ scripts/install_rpi.sh, test_display.py, summarize_history.py
├─ systemd/aiframe.service
├─ tests/
└─ docs/  (계획서, 배선도, 협업 규칙)
```

## 빠른 시작

### PC에서 개발 (하드웨어 없이)
```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
pip install -e .
cp config/config.example.yaml config/config.yaml
cp .env.example .env               # API 키 입력 (비워 두면 mock 데이터로 동작)

python -m aiframe --once --mock           # API 키 없이 전체 흐름 확인 → output/latest_frame.png
python -m aiframe --once --display mock   # 실제 API + PNG 출력
pytest
```

### 라즈베리파이 4B
```bash
git clone https://github.com/Si-1-Han/2026Semosemo.git
cd 2026Semosemo
bash scripts/install_rpi.sh
.venv/bin/python scripts/test_display.py   # 배선 확인용 테스트 패턴
.venv/bin/python -m aiframe --once         # 실제 1회 실행

# 상시 구동 (부팅 시 자동 실행)
sudo cp systemd/aiframe.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now aiframe
journalctl -u aiframe -f                   # 로그 보기
.venv/bin/python scripts/summarize_history.py   # 장시간 구동 결과 요약
```

### 실행 옵션
| 옵션 | 설명 |
|---|---|
| `--once` | 한 번만 실행 |
| `--mock` | 날씨·이미지·디스플레이 모두 mock |
| `--now` | 반복 모드에서 첫 실행을 바로 (기본은 다음 정각까지 대기) |
| `--interval N` | 갱신 주기(분) 덮어쓰기 |
| `--no-quiet` | 야간 휴식 시간 무시 (시연용) |
| `--next` | 다음 실행 예정 시각만 출력 |
| `--no-clock` | 매분 시계·기온 갱신 끄기 (그림 주기에만 화면 갱신) |
| `--no-button` | 설정과 관계없이 전원 버튼 끄기 |

### 전원 버튼
`config.yaml`에서 `power.button: true`로 켜면, 버튼을 누를 때마다 액자가 꺼지고 켜집니다 (배선: [docs/WIRING.md](docs/WIRING.md)).
- **끌 때**: 검은 바탕의 '액자를 껐습니다' 화면이 남고, 그림 생성·시계·날씨 조회를 모두 멈춥니다 (API 비용 없음).
- **켤 때**: 흰 바탕의 '액자를 켰습니다' 화면 뒤에 그림이 돌아옵니다. 최근 그림이 있으면 그대로 쓰고, 오래됐으면 새로 그립니다.
- 켜짐/꺼짐 상태는 `output/power_state.json`에 저장되어 재부팅 뒤에도 유지됩니다.
- 라즈베리파이가 종료될 때는 '액자가 꺼졌습니다' 화면을 남겨, 멈춘 시계가 그대로 보이지 않게 합니다 (`power.exit_screen`).

### 화면 갱신 방식
- **그림**: `schedule.interval_minutes`(기본 60분)마다 새로 그려 **전체 갱신** (화면이 몇 번 깜빡임)
- **시계·기온**: 그 사이 **1분마다** 저장해 둔 그림 위에 글자만 다시 얹어 **부분 갱신** (깜빡임 없음)
  - 기온·날씨 문구는 `schedule.weather_minutes`(기본 10분)마다 다시 조회합니다. 기상청 ASOS는 1시간 단위 관측이라 기온 값 자체는 정시마다 바뀝니다.
  - 부분 갱신이 `display.full_refresh_every`(기본 60)번 쌓이면 잔상을 지우려고 한 번 전체 갱신합니다.
  - 야간 휴식 시간에는 그림만 쉬고 시계는 계속 갑니다.
배선은 [docs/WIRING.md](docs/WIRING.md)를 참고하세요.

## 하드웨어

- Raspberry Pi 4B
- [WeAct Studio 4.2" E-Paper 모듈 (흑백)](https://www.openidea.co.kr/goods/details?goodsId=55400): 400×300, SSD1683, SPI
- 점퍼 케이블, 5V 3A 전원, 액자 프레임

## 문서

- [프로젝트 계획서](docs/PROPOSAL.md)
- [진척도](docs/PROGRESS.md)
- [배선도](docs/WIRING.md)
- [협업 규칙](docs/CONTRIBUTING.md)
