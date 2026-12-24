"""음성 메시지 소리 자리와 보존(`voicefile`, 이슈 #20346)."""
import inspect
import os
import stat

import pytest

import config
import defaults
import issue_file
import retention
import state_backup
import tick
import tracker
import voicefile
import wdhome

WEBM = b"\x1a\x45\xdf\xa3" + b"\x00" * 16
NOW = 2_000_000_000
HOUR, DAY = 3600, 86400


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _row(conn, state="sent", text="글", dur=10, iid=7):
    conn.execute("INSERT OR IGNORE INTO issue(id, title, created, updated) VALUES(?, '대화', '', '')", (iid,))
    cid = tracker.add_session_chat(conn, iid, "", "m", "socket", text, (), state=state,
                                   voice_dur=dur, stt_then="send")
    return cid


def _sound(iid, cid, age):
    p = voicefile.save(iid, cid, WEBM)
    os.utime(p, (NOW - age, NOW - age))
    return p


def test_root_is_isolated_and_read_at_call_time(tmp_path, monkeypatch):
    assert voicefile.path_for(7, 3).startswith(str(tmp_path))
    monkeypatch.setattr(voicefile, "ROOT", None)
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path / "home"))
    assert voicefile.path_for(7, 3) == wdhome.path("voice", "7", "3.webm")
    assert voicefile.path_for(7, 3) == str(tmp_path / "home" / "voice" / "7" / "3.webm")


def test_save_writes_atomically_with_private_modes():
    p = voicefile.save(7, 3, WEBM)
    assert p == voicefile.path_for(7, 3)
    with open(p, "rb") as f:
        assert f.read() == WEBM
    assert stat.S_IMODE(os.stat(p).st_mode) == 0o600
    assert stat.S_IMODE(os.stat(os.path.dirname(p)).st_mode) == 0o700
    assert stat.S_IMODE(os.stat(voicefile.ROOT).st_mode) == 0o700
    assert os.listdir(os.path.dirname(p)) == ["3.webm"]


def test_save_failure_raises_and_leaves_no_temp(monkeypatch):
    def boom(*_a):
        raise OSError("꽉 찼다")
    monkeypatch.setattr(voicefile.os, "replace", boom)
    with pytest.raises(OSError):
        voicefile.save(7, 3, WEBM)
    assert os.listdir(os.path.join(voicefile.ROOT, "7")) == []


def test_find_looks_in_issue_folder_then_any_folder():
    assert voicefile.find(7, 3) is None
    old = voicefile.save(7, 3, WEBM)
    assert voicefile.find(7, 3) == old
    assert voicefile.find(10007, 3) == old      # 팀으로 올려 이슈 번호가 바뀐 뒤
    assert voicefile.find(7, 4) is None


def test_find_ignores_symlinks(tmp_path):
    out = tmp_path / "outside"
    out.mkdir()
    (out / "3.webm").write_bytes(WEBM)
    os.makedirs(os.path.join(voicefile.ROOT, "7"))
    os.symlink(out / "3.webm", voicefile.path_for(7, 3))
    os.symlink(out, os.path.join(voicefile.ROOT, "8"))
    assert voicefile.find(7, 3) is None


def test_remove_drops_the_sound_wherever_it_is():
    a = voicefile.save(7, 3, WEBM)
    b = voicefile.save(7, 4, WEBM)
    voicefile.remove(10007, 3)
    assert not os.path.exists(a) and os.path.exists(b)
    voicefile.remove(7, 99)      # 없어도 말이 없다


def test_remove_issue_drops_only_that_folder():
    a = voicefile.save(7, 3, WEBM)
    b = voicefile.save(8, 4, WEBM)
    voicefile.remove_issue(7)
    voicefile.remove_issue(7)
    assert not os.path.exists(a) and os.path.exists(b)


def test_issue_file_delete_all_removes_sounds():
    a = voicefile.save(7, 3, WEBM)
    issue_file.delete_all_files(7)     # 첨부 폴더가 없어도 소리는 지운다
    assert not os.path.exists(a)


@pytest.mark.parametrize("data,ok", [(WEBM, True), (WEBM[:4], True), (WEBM[:3], False), (b"", False),
                                     (b"RIFF....WAVE", False)])
def test_is_webm(data, ok):
    assert voicefile.is_webm(data) is ok


@pytest.mark.parametrize("keep,left", [("0", False), ("1", True), ("7", True)])
def test_after_text_removes_only_when_keep_is_zero(conn, keep, left):
    cid = _row(conn, state="stt")
    p = voicefile.save(7, cid, WEBM)
    defaults.put(conn, "talk.voice_keep", keep)
    voicefile.after_text(conn, 7, cid)
    assert os.path.exists(p) is left


def test_voice_keep_setting_factory_and_choices(conn):
    s = defaults._BY_KEY["talk.voice_keep"]
    assert (s.group, s.default, s.scope) == ("voice", "7", "team")
    assert [v for v, _t in s.options] == ["0", "1", "7"]
    assert defaults.get(conn, "talk.voice_keep") == "7"


def test_prune_rowless_file_after_one_hour(conn):
    young = _sound(7, 901, HOUR - 60)
    old = _sound(7, 902, HOUR + 60)
    assert voicefile.prune(conn, NOW) == 1
    assert os.path.exists(young) and not os.path.exists(old)


def test_prune_drops_sound_of_a_deleted_issue_from_an_old_number_folder(conn):
    """팀으로 올려 번호가 바뀐 이슈(행 7)의 소리는 옛 폴더(3)에 있다 — 이슈를 지우면 기한 전이라도 다음 정리가 지운다."""
    cid = _row(conn)
    p = _sound(3, cid, 2 * HOUR)
    assert voicefile.prune(conn, NOW) == 0 and os.path.exists(p)
    conn.execute("DELETE FROM issue WHERE id=7")
    assert voicefile.prune(conn, NOW) == 1 and not os.path.exists(p)


def test_settings_says_when_there_is_no_engine(monkeypatch):
    import plugin_registry
    import settings_page
    class Door:
        available = staticmethod(lambda: True)
    monkeypatch.setitem(plugin_registry.PROVIDERS, "stt", Door)
    assert settings_page.VOICE_NO_ENGINE not in settings_page.render_page("T")
    monkeypatch.delitem(plugin_registry.PROVIDERS, "stt")
    assert settings_page.render_page("T").count(settings_page.VOICE_NO_ENGINE) == 1


def test_prune_by_days_keeps_waiting_and_failed_transcriptions(conn):
    defaults.put(conn, "talk.voice_keep", "1")
    done = _sound(7, _row(conn, "sent"), DAY + 60)
    fresh = _sound(7, _row(conn, "sent"), DAY - 60)
    waiting = _sound(7, _row(conn, "stt", text=""), 3 * DAY)
    failed = _sound(7, _row(conn, "failed", text=""), 3 * DAY)
    send_failed = _sound(7, _row(conn, "failed", text="글"), 3 * DAY)
    assert voicefile.prune(conn, NOW) == 2
    assert not os.path.exists(done) and not os.path.exists(send_failed)
    assert all(os.path.exists(p) for p in (fresh, waiting, failed))


def test_prune_hard_cap_of_seven_days_for_every_row(conn):
    assert voicefile.HARD_DAYS == 7
    paths = [_sound(7, _row(conn, st, text=""), 7 * DAY + 60) for st in ("stt", "failed")]
    assert voicefile.prune(conn, NOW) == 2
    assert not any(os.path.exists(p) for p in paths)


def test_prune_keep_zero_removes_sent_but_not_waiting(conn):
    defaults.put(conn, "talk.voice_keep", "0")
    done = _sound(7, _row(conn, "kept"), 60)
    waiting = _sound(7, _row(conn, "stt", text=""), 60)
    assert voicefile.prune(conn, NOW) == 1
    assert not os.path.exists(done) and os.path.exists(waiting)


def test_prune_removes_empty_folders_and_leftover_temp(conn):
    gone = _sound(7, 903, 2 * HOUR)
    tmp = os.path.join(voicefile.ROOT, "8", "x.tmp")
    os.makedirs(os.path.dirname(tmp))
    with open(tmp, "wb") as f:
        f.write(b"x")
    os.utime(tmp, (NOW - 2 * HOUR, NOW - 2 * HOUR))
    assert voicefile.prune(conn, NOW) == 2
    assert not os.path.exists(os.path.dirname(gone)) and not os.path.exists(os.path.dirname(tmp))
    assert os.path.isdir(voicefile.ROOT)


def test_prune_does_not_follow_symlinks(conn, tmp_path):
    out = tmp_path / "outside"
    out.mkdir()
    (out / "5.webm").write_bytes(WEBM)
    os.utime(out / "5.webm", (NOW - 30 * DAY, NOW - 30 * DAY))
    os.makedirs(os.path.join(voicefile.ROOT, "7"))
    os.symlink(out, os.path.join(voicefile.ROOT, "8"))
    os.symlink(out / "5.webm", voicefile.path_for(7, 5))
    assert voicefile.prune(conn, NOW) == 0
    assert (out / "5.webm").exists()


def test_prune_without_folder(conn):
    assert voicefile.prune(conn, NOW) == 0


def test_state_backup_does_not_carry_sounds(conn):
    """소리는 생체 정보라 백업에 안 담는다 — 백업은 허용 목록이라 적지 않은 자리는 빠진다."""
    voicefile.save(7, _row(conn), WEBM)
    out = state_backup.backup()
    assert not [n for _d, _s, names in os.walk(out) for n in names if n.endswith(".webm")]


def test_tick_prunes_once_a_day(monkeypatch):
    calls = []
    monkeypatch.setattr(voicefile, "prune", lambda conn, now: calls.append(now) or 0)
    tick.voice_prune(NOW)
    tick.voice_prune(NOW + 300)
    tick.voice_prune(NOW + DAY - 1)
    assert calls == [NOW]
    tick.voice_prune(NOW + DAY)
    assert calls == [NOW, NOW + DAY]
    tick.voice_prune(NOW - HOUR)        # 시계가 뒤로 갔으면 다시 잰다
    assert calls[-1] == NOW - HOUR


def test_tick_prune_never_raises_and_retries(monkeypatch, capsys):
    calls = []

    def boom(conn, now):
        calls.append(now)
        raise OSError("못 읽는다")
    monkeypatch.setattr(voicefile, "prune", boom)
    tick.voice_prune(NOW)
    tick.voice_prune(NOW + 300)
    assert calls == [NOW, NOW + 300]
    assert "못 읽는다" in capsys.readouterr().err


def test_tick_main_runs_the_prune():
    assert "voice_prune(now)" in inspect.getsource(tick.main)


def test_retention_ledger_has_the_voice_place():
    p = {x["key"]: x for x in retention.core_places()}["voice"]
    assert p["path"] == voicefile.root() and p["disposal"] == "비우기"
    assert p["max_age_days"] == voicefile.HARD_DAYS + 1
    assert p["runner"] == "unit:" + config.unit_name("watchdog.service")
    assert p["clean"] is None and p["clean_why"]["short"] == "하루 한 번 지움"
    assert retention.is_core_key("voice")
