# 배선도 — WeAct 4.2" E-Paper ↔ Raspberry Pi 4B

WeAct 공식 라즈베리파이 예제와 같은 핀 배치입니다.

| E-Paper 핀 | 기능 | Pi 물리 핀 | BCM |
|---|---|---|---|
| VCC | 전원 3.3V | 1 | 3V3 |
| GND | 접지 | 20 | GND |
| SDA | SPI MOSI | 19 | GPIO10 |
| SCL | SPI SCLK | 23 | GPIO11 |
| CS | SPI 칩 선택 | 24 | GPIO8 (CE0) |
| D/C | 명령/데이터 선택 | 22 | GPIO25 |
| RES | 리셋 | 11 | GPIO17 |
| BUSY | 작업 중 신호 | 18 | GPIO24 |

> ⚠️ VCC는 반드시 **3.3V**(1번 핀)에 연결합니다.
> GND는 어느 접지 핀이든 같습니다(6·9·14·20·25·30·34·39). 쿨링팬이 4번(5V)·6번(GND)을 쓰고 있어 20번을 씁니다.

## 전원 버튼 (S·V·G 3핀 모듈)

| 버튼 핀 | 기능 | Pi 물리 핀 | BCM |
|---|---|---|---|
| S | 신호 | 13 | GPIO27 |
| V | 전원 3.3V | 17 | 3V3 |
| G | 접지 | 14 | GND |

> ⚠️ V는 반드시 **3.3V**(17번)에 연결합니다. 5V(2·4번)에 꽂으면 S선으로 5V가 들어가 GPIO가 망가질 수 있습니다.
> 3.3V 핀 1번은 E-Paper가 쓰고 있어 같은 3.3V인 17번을 씁니다.

- 누를 때마다 액자가 켜지고 꺼집니다 (`config.yaml`의 `power.button: true`).
- 누르면 HIGH가 되는지 LOW가 되는지는 모듈마다 달라서, 시작할 때 평소 전압으로 자동 판별합니다.
- 확인: `.venv/bin/python scripts/test_button.py` → 누를 때마다 "눌림"이 출력되면 정상

### 사용 중인 핀 한눈에 보기

| 물리 핀 | 용도 | | 물리 핀 | 용도 |
|---|---|---|---|---|
| 1 | E-Paper VCC (3.3V) | | 2 | (5V, 비어 있음) |
| 3 | | | 4 | 쿨링팬 5V |
| 5 | | | 6 | 쿨링팬 GND |
| 7 | | | 8 | |
| 9 | | | 10 | |
| 11 | E-Paper RES (GPIO17) | | 12 | |
| **13** | **버튼 S (GPIO27)** | | **14** | **버튼 G (GND)** |
| 15 | | | 16 | |
| **17** | **버튼 V (3.3V)** | | 18 | E-Paper BUSY (GPIO24) |
| 19 | E-Paper SDA (GPIO10) | | 20 | E-Paper GND |
| 21 | | | 22 | E-Paper D/C (GPIO25) |
| 23 | E-Paper SCL (GPIO11) | | 24 | E-Paper CS (GPIO8) |

## 동작 원리 (컴퓨터구조 관점)

- **SPI 통신**: Pi(마스터)가 SCLK에 맞춰 MOSI로 한 비트씩 보냅니다. CS가 LOW일 때만 모듈이 신호를 받습니다.
- **D/C 핀**: LOW면 보내는 바이트를 *명령(레지스터 주소)* 으로, HIGH면 *데이터* 로 해석합니다.
- **BUSY 핀**: 컨트롤러(SSD1683)가 화면을 갱신하는 동안 HIGH가 됩니다. 소프트웨어가 이 핀을 폴링하며 기다립니다.
- **프레임버퍼**: 400×300 픽셀을 1비트로 표현하면 15,000바이트입니다. 가로 50바이트 × 세로 300줄로 RAM(0x24)에 순서대로 씁니다.
- **쌍안정성**: E-Paper는 전원을 끊어도 마지막 화면이 유지됩니다. 그래서 갱신 후 deep sleep으로 전력을 거의 쓰지 않습니다.

## 확인 방법
```bash
sudo raspi-config nonint do_spi 0   # SPI 켜기
ls /dev/spidev0.*                    # spidev0.0 이 보여야 함
python scripts/test_display.py       # 체커보드 테스트 패턴 출력
```
