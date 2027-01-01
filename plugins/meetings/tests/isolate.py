"""meetings 플러그인의 테스트 격리 — 루트 conftest 의 `_plugin_isolation` 이 테스트마다 부른다.

옛 루트 `_isolate_memo_meeting_dirs` 몫이다(판 E, #1017). 회의록 업로드가 메모를, 메모 업로드가
회의록을 읽는 경로(cross-track dedup, 2026-08-14)가 있고, 검색·번호 점프·백업 대상 자리가 이 두
디렉터리를 부를 때 읽는다. 격리가 없으면 그 자리를 지나는 핵심 테스트마다 라이브
`~/.watchdog/{meetings,memos}` 를 읽는다. 루트 conftest 는 플러그인 모듈 이름을 모른다(경계 그물)."""
import apprec
import audiofind
import ideamake
import join
import meetings
import memos
import photos
import recdoor
import thoughts
import tidy


class _NoTimer:
    def __init__(self, *_a):
        pass

    def start(self):
        pass


def isolate(monkeypatch, tmp_path):
    monkeypatch.setattr(meetings, "MEETINGS_DIR", str(tmp_path / "meetings-test"))
    monkeypatch.setattr(memos, "MEMOS_DIR", str(tmp_path / "memos-test"))
    monkeypatch.setattr(apprec, "ROOT", str(tmp_path / "app-rec-test"))
    monkeypatch.setattr(photos, "ROOT", str(tmp_path / "photos-test"))
    monkeypatch.setattr(photos, "IN_ROOT", str(tmp_path / "photo-in-test"))
    # 운영 녹음을 읽지 않게(이슈 #20811). 둘째 자리는 수거기가 import 때 받는 폴더로 읽으니 빼지 않는다.
    monkeypatch.setattr(audiofind, "AUDIO_DIRS", [str(tmp_path / "stt-inbox-test"), str(tmp_path / "spk-audio-inbox-test")])
    monkeypatch.setattr(audiofind, "REC_FOLDERS", [])
    monkeypatch.setattr(join, "CACHE_DIR", str(tmp_path / "spk-cache-test"))
    monkeypatch.setattr(thoughts, "QUICK_DIR", str(tmp_path / "quick-test"))
    monkeypatch.setattr(tidy, "_made", {})
    monkeypatch.setattr(ideamake, "_later", _NoTimer)                   # 녹음을 지우는 타이머가 시험이 끝난 뒤에 돌지 않게
    monkeypatch.setattr(recdoor, "VENV_DIR", str(tmp_path / "spk-venv-test"))
    monkeypatch.setattr(recdoor, "INBOX_DIR", str(tmp_path / "spk-audio-inbox-test"))
    monkeypatch.setattr(recdoor, "_wake", {"at": float("-inf"), "due": False})
    monkeypatch.setattr(recdoor, "_later", _NoTimer)                    # 미룬 깨우기가 시험이 끝난 뒤에 돌지 않게
    monkeypatch.setattr(recdoor, "_spawn", lambda fn: None)             # 길이 재기와 알림이 시험이 끝난 뒤에 돌지 않게
    monkeypatch.setattr(recdoor, "_popen", lambda *a, **k: None)        # 시험은 `systemctl` 을 부르지 않는다
