"""spk 테스트 격리 — 상태 파일이 실 홈(`~/.watchdog/`)으로 새지 않게 한다.

2026-08-20 실측 사고: `phone_listing`(지금의 `folder_listing`) 테스트가 `LOG`·`DIR_STATE_FILE` 을 안
가리고 돌아서 **운영 로그에 가짜 진단 줄을 남겼다**(`ssh 실패(rc=255)` 등 —
픽스처가 만든 값이 진짜 폰 실패처럼 보였다). 로그는 append-only 라 되돌릴 수
없고, 무인 파이프라인의 유일한 진단 근거를 오염시킨다.

그래서 개별 테스트의 monkeypatch 에 기대지 않고 **autouse 로 먼저 덮는다** —
테스트가 깜빡해도 실 경로에 못 쓴다(fail-closed). 개별 테스트가 자기 tmp 로
다시 덮는 건 무해하다.
"""
import pytest

import apprec
from spk import audio_ingest


# 홈으로 새면 안 되는 상태 파일들. 새 상태 파일을 추가하면 여기에도 넣어라 —
# 아래 가드 테스트가 `~` 로 시작하는 기본값을 전부 훑어 누락을 잡는다.
_STATE_ATTRS = ("LOG", "SEEN_FILE", "SKIPPED_FILE", "DIR_STATE_FILE",
                "PULL_FAIL_FILE", "TOKEN_FILE", "ATTEMPT_FILE",
                # 보존 정리(이슈 #1946)가 **지우는** 자리 — 새면 운영 음성이 지워진다.
                "MEETINGS_DIR", "MEMOS_DIR", "QUICK_DIR", "INBOX_DIR", "CACHE_DIR")


@pytest.fixture(autouse=True)
def _isolate_state_files(tmp_path, monkeypatch):
    for attr in _STATE_ATTRS:
        monkeypatch.setattr(audio_ingest, attr, str(tmp_path / attr.lower()))
    # 앱이 보낸 녹음(이슈 #20594) — 수거기가 글로 바꾸고 소리를 지우는 자리다.
    monkeypatch.setattr(apprec, "ROOT", str(tmp_path / "app-rec"))
    # 회의 목록은 있는 빈 폴더로 둔다 — 없으면 run() 이 주기마다 '목록을 못 읽었다' 줄을 남긴다.
    (tmp_path / "meetings_dir").mkdir()
    # 업로드 토큰은 쓰기가 아니라 **읽기**가 문제다 — 격리를 안 하면 테스트가
    # 실 토큰을 읽어 들고, 업로드 경로를 덜 가린 테스트가 진짜 관제소로 POST
    # 할 수 있다. 더미를 깔아 두면 그런 테스트는 인증 실패로 드러난다.
    (tmp_path / "token_file").write_text("test-token", encoding="utf-8")
    # 받는 폴더(`~/phone-rec/...`)는 **읽기만이 아니라 지우고 이름을 바꾸는** 자리다 — 시험이 깜빡하면
    # 보존 정리·✅ 표시가 운영 녹음을 건드린다. 빈 목록으로 먼저 덮어 폴더가 필요한 시험만 자기 tmp 로 돌린다.
    monkeypatch.setattr(audio_ingest.audiofind, "REC_FOLDERS", [])
    yield
