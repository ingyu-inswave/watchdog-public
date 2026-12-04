"""구글 도구의 자리(이슈 #1021 판 F) — 콘솔의 google 층 모듈이 구글 스크립트를 부를 때 보는 곳.

구글과 말하는 스크립트(`gcal.py`, `gmail.py`, `gchat.py`, `gtasks.py`)는 이 파일 옆 `gapi/` 에
산다. 그것을 subprocess 로 부르는 모듈 다섯(`assist`, `calsync`, `chat`, `mail_drafts`,
`weekly_report`)은 판 G 가 이 모듈과 함께 `plugins/google/` 로 옮겼고, 이 모듈 하나로 자리를 받는다.

- `GAPI_DIR` 은 **이 파일 기준 상대**(`<제 위치>/gapi`)다. 저장소, 워크트리, 배포 사본 어디서 돌든
  제 판의 스크립트를 문다 — `~` 로 박으면 워크트리에서 돌려도 본 체크아웃의 스크립트가 돌아
  고친 것이 안 잡히고 초록만 뜬다(옛 `ESQ_GMAIL_DIR` 이 덮던 함정). 환경변수 `WATCHDOG_GOOGLE_GAPI`
  가 덮는다.
- `GOOGLE_PY` 는 구글 라이브러리가 있는 전용 venv 다(`plugins/google/bin/setup-venv` 가 만든다).
  `gmail.py` 는 표준 라이브러리만 써서 맨 `python3` 으로 부른다.
- 비밀값과 토큰의 자리는 여기가 아니라 `gapi/gpaths.py` 가 정한다(`~/.watchdog/google`).
"""
import os

_HERE = os.path.dirname(os.path.abspath(__file__))

GAPI_DIR = os.environ.get("WATCHDOG_GOOGLE_GAPI") or os.path.join(_HERE, "gapi")
# 옛 `tools/gmail/.venv` 폴백은 일부러 두지 않는다 — 콘솔이 도는 머신은 setup-venv 를 돌린다(계획 판 F Task 5).
GOOGLE_PY = (os.environ.get("WATCHDOG_GOOGLE_PY")
             or os.path.expanduser("~/.watchdog/google/venv/bin/python"))
