"""소리 찾기(`audiofind`, 이슈 #20811 에서 `spk/identify.py` 를 갈랐다) — numpy 없이 도는 시험."""
import os

import audiofind


def test_a_joined_meeting_never_looks_for_sound_by_title():
    assert audiofind.match_names({"source": "join", "title": "팀회의1", "orig_name": ""}) == ("", "")


def test_seconds_of_what_is_not_sound_is_zero(tmp_path):
    (tmp_path / "깨진.m4a").write_bytes(b"not sound")
    assert audiofind.seconds(str(tmp_path / "깨진.m4a")) == 0.0
    assert audiofind.seconds(str(tmp_path / "없는.m4a")) == 0.0


def test_resolve_audio_strips_prefix_and_original(tmp_path):
    (tmp_path / "음성 260810_140209_회의.m4a").write_bytes(b"x")
    p = audiofind.resolve_audio("음성 260810_140209_회의_original.txt", "", [str(tmp_path)])
    assert p and p.endswith("음성 260810_140209_회의.m4a")


def test_resolve_audio_falls_back_to_title(tmp_path):
    (tmp_path / "260810_162115_본부장.wav").write_bytes(b"x")
    p = audiofind.resolve_audio("", "260810_162115_본부장", [str(tmp_path)])
    assert p and p.endswith("260810_162115_본부장.wav")


def test_resolve_audio_prefers_the_file_name_over_the_title(tmp_path):
    """앱 녹음의 회의명이 다른 녹음의 파일명과 같아도 제 소리를 찾는다(이슈 #20594) — 틀리면 화자가 뒤바뀐다."""
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    (a / "회의.m4a").write_bytes(b"x")
    (b / "회의_ab12cd34.m4a").write_bytes(b"x")
    p = audiofind.resolve_audio("회의_ab12cd34.m4a", "회의", [str(a), str(b)])
    assert p == str(b / "회의_ab12cd34.m4a")


def test_resolve_audio_none_when_missing(tmp_path):
    assert audiofind.resolve_audio("없는파일.txt", "없는회의", [str(tmp_path)]) is None


def test_stem_strips_pull_mark():
    assert audiofind.stem("음성 260810_140209_회의 ✅.m4a") == "260810_140209_회의"


def test_stem_keeps_call_prefix():
    """접두 비대칭은 폴더 간 SEEN 충돌을 막는 안전장치다 — `통화 ` 를 떼면
    두 폴더의 동시각 녹음이 같은 키가 돼 한쪽이 영영 처리되지 않는다."""
    assert audiofind.stem("음성 260820_160026_문의.m4a") == "260820_160026_문의"
    assert audiofind.stem("통화 A_260820_160026_문의.m4a") == "통화 A_260820_160026_문의"
    assert audiofind.stem("통화 A_260820_160026_문의.m4a") != \
        audiofind.stem("음성 A_260820_160026_문의.m4a")


# ── 받는 폴더는 meetings 플러그인 절에서(이슈 #1051·#20518) ───────────────────────

def _spk_child(tmp_path, site_text, code, **extra_env):
    """사이트 설정을 준 자식 프로세스에서 audiofind 를 싣는다 — stt-audio-ingest 처럼 meetings 디렉터리를
    PYTHONPATH 로만 주고(관제소 모듈은 sys.path 에 없다) import 때 정해지는 값을 잰다."""
    import subprocess
    import sys
    site = tmp_path / "site.toml"
    site.write_text(site_text, encoding="utf-8")
    meetings_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("WATCHDOG_", "SPK_", "PYTEST_", "PYTHONPATH"))}
    env.update(HOME=str(tmp_path), WATCHDOG_SITE=str(site), PYTHONPATH=meetings_dir, **extra_env)
    p = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True,
                       timeout=120, cwd=meetings_dir)
    assert p.returncode == 0, p.stderr[-3000:]
    return p.stdout.strip().splitlines()[-1]


def test_rec_folders_from_section(tmp_path):
    """site.toml `[plugins.meetings] rec_folders` 목록을 읽고 `~` 를 편다. 비면 빈 목록이다."""
    code = "import audiofind; print(audiofind.REC_FOLDERS)"
    site = '[plugins.meetings]\nrec_folders = ["~/phone-rec/voice", "/srv/rec/call"]\n'
    assert _spk_child(tmp_path, site, code) == f"['{tmp_path}/phone-rec/voice', '/srv/rec/call']"
    assert _spk_child(tmp_path, "", code) == "[]"


def test_rec_folders_single_string_is_one_item_list(tmp_path):
    code = "import audiofind; print(audiofind.REC_FOLDERS)"
    assert _spk_child(tmp_path, '[plugins.meetings]\nrec_folders = "~/phone-rec/voice"\n', code) \
        == f"['{tmp_path}/phone-rec/voice']"


def test_rec_folders_env_overrides_section(tmp_path):
    """env `SPK_REC_FOLDERS`(`:` 구분)가 site 설정을 이긴다. 빈 조각은 버린다."""
    code = "import audiofind; print(audiofind.REC_FOLDERS)"
    site = '[plugins.meetings]\nrec_folders = ["/srv/rec/voice"]\n'
    assert _spk_child(tmp_path, site, code, SPK_REC_FOLDERS="/a/b::/c/d:") == "['/a/b', '/c/d']"


def test_rec_folders_odd_values_do_not_break_import(tmp_path):
    """숫자 같은 이상한 값은 빈 목록 — 잘못 적은 값이 수거기 전체(import)를 세우면 안 된다."""
    code = "import audiofind; print(audiofind.REC_FOLDERS)"
    assert _spk_child(tmp_path, "[plugins.meetings]\nrec_folders = 7\n", code) == "[]"
    assert _spk_child(tmp_path, '[plugins.meetings]\nrec_folders = [1, "", "/ok"]\n', code) == "['/ok']"


def test_resolve_audio_default_dirs_include_rec_folders(tmp_path, monkeypatch):
    """기본 폴더는 inbox 둘 + 받는 폴더다 — 원본이 받는 폴더에만 남은 회의도 재정리가 찾는다.
    ✅ 붙은 사본도 `stem` 이 마크를 벗겨 찾는다. 부를 때 읽으므로 시험이 갈아 끼운다."""
    rec = tmp_path / "voice"
    rec.mkdir()
    (rec / "음성 260810_140209_회의 ✅.m4a").write_bytes(b"x")
    monkeypatch.setattr(audiofind, "AUDIO_DIRS", [str(tmp_path / "없는 inbox")])
    monkeypatch.setattr(audiofind, "REC_FOLDERS", [])
    assert audiofind.resolve_audio("음성 260810_140209_회의_original.txt", "") is None
    monkeypatch.setattr(audiofind, "REC_FOLDERS", [str(rec)])
    p = audiofind.resolve_audio("음성 260810_140209_회의_original.txt", "")
    assert p == str(rec / "음성 260810_140209_회의 ✅.m4a")


def test_resolve_audio_prefers_inbox_over_rec_folder(tmp_path, monkeypatch):
    inbox, rec = tmp_path / "inbox", tmp_path / "voice"
    inbox.mkdir()
    rec.mkdir()
    (inbox / "음성 회의.m4a").write_bytes(b"x")
    (rec / "음성 회의 ✅.m4a").write_bytes(b"x")
    monkeypatch.setattr(audiofind, "AUDIO_DIRS", [str(inbox)])
    monkeypatch.setattr(audiofind, "REC_FOLDERS", [str(rec)])
    assert audiofind.resolve_audio("음성 회의.txt", "") == str(inbox / "음성 회의.m4a")
