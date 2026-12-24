"""일반 대화의 값과 동작(`plainchat.py`, 이슈 #20544) — 이름 짓기, 같은 열쇠 한 번, 보관·고정, 이슈로 바꾸기와 10초 되돌리기."""
import datetime as dt
import sqlite3
import threading

import pytest

import plainchat
import team_fixture
import tracker

T = dt.datetime(2026, 12, 18, 18, 20, 5)


@pytest.fixture(autouse=True)
def _rules(monkeypatch):
    """비밀값 규칙은 패턴만 쓴다 — 이 머신의 실제 비밀 값 파일을 시험이 읽지 않는다."""
    import teampromote
    monkeypatch.setattr(plainchat, "_rules", lambda: teampromote._secret_rules(values=[]))


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _new(conn, text="안녕", nonce="n1", **kw):
    iid, made = plainchat.create(conn, text, repo=kw.pop("repo", "none"), nonce=nonce, now=kw.pop("now", T), **kw)
    assert made
    return iid


def _set(conn, iid, **cols):
    conn.execute(f"UPDATE plain_chat SET {', '.join(k + '=?' for k in cols)} WHERE issue_id=?", (*cols.values(), iid))
    conn.commit()


# ── 이름 ────────────────────────────────────────────────────────────────────

def test_name_first_sentence():
    assert plainchat.name_of("lg타워 ip 바뀌었어? 확인해 줘", [], T) == "lg타워 ip 바뀌었어?"


def test_name_short_first_sentence_joins_next():
    assert plainchat.name_of("안돼. 로그인 화면이 하얗게 떠", [], T) == "안돼. 로그인 화면이 하얗게 떠"


def test_name_first_line_when_no_punctuation():
    assert plainchat.name_of("배포 로그 좀 봐 줘\n어제 것부터", [], T) == "배포 로그 좀 봐 줘"


def test_name_cut_at_word_end():
    text = "이 함수가 왜 이렇게 느린지 한번 같이 봐 주면 좋겠는데 시간이 날 때 확인해 주세요 고마워요"
    out = plainchat.name_of(text, [], T)
    assert out.endswith("…") and len(out) <= 41
    assert text.startswith(out[:-1]) and text[len(out) - 1] == " "        # 낱말 한가운데서 자르지 않았다


def test_name_cut_without_space():
    out = plainchat.name_of("가" * 100, [], T)
    assert out == "가" * 40 + "…"


def test_name_from_files_when_text_empty():
    assert plainchat.name_of("", ["a.png"], T) == "사진 1장 · 12-18 18:20"
    assert plainchat.name_of("  ", ["a.PNG", "b.jpg"], T) == "사진 2장 · 12-18 18:20"
    assert plainchat.name_of("", ["log.txt"], T) == "파일 1개 · 12-18 18:20"
    assert plainchat.name_of("", ["a.png", "log.txt"], T) == "파일 2개 · 12-18 18:20"


def test_name_text_wins_over_files():
    assert plainchat.name_of("이거 봐 줘", ["a.png"], T) == "이거 봐 줘"


def test_name_secret_hides_text():
    assert plainchat.name_of("토큰은 ghp_" + "a1" * 15 + " 이야", [], T) == "새 대화 12-18 18:20"


def test_name_empty_everything():
    assert plainchat.name_of("", [], T) == "새 대화 12-18 18:20"


# ── 만들기 ──────────────────────────────────────────────────────────────────

def test_create_row_and_tags(conn):
    iid, made = plainchat.create(conn, "첫 글이다. 둘째", repo="edge", nonce="k1", now=T)
    assert made
    got = plainchat.get(conn, iid)
    assert got["kind"] == "chat" and got["tags"] == "repo:edge" and got["body"] == "첫 글이다. 둘째"
    assert got["title"] == "첫 글이다. 둘째" and got["nonce"] == "k1" and got["created"] == "2026-12-18T18:20:05"
    assert conn.execute("SELECT count(*) FROM issue_task WHERE id=?", (iid,)).fetchone()[0] == 0


def test_create_none_repo_tag(conn):
    assert plainchat.get(conn, _new(conn, repo="none"))["tags"] == "repo:none"


def test_create_bad_repo_refused(conn):
    with pytest.raises(plainchat.Refused):
        plainchat.create(conn, "글", repo="없는 저장소!", nonce="k", now=T)
    assert conn.execute("SELECT count(*) FROM issue WHERE kind='chat'").fetchone()[0] == 0


def test_create_blank_text_without_files_refused(conn):
    with pytest.raises(plainchat.Refused):
        plainchat.create(conn, "  ", repo="none", nonce="k", now=T)


def test_create_same_nonce_twice(conn):
    a = plainchat.create(conn, "첫 글", repo="none", nonce="same", now=T)
    b = plainchat.create(conn, "첫 글", repo="none", nonce="same", now=T)
    assert a[1] is True and b == (a[0], False)
    assert conn.execute("SELECT count(*) FROM issue WHERE kind='chat'").fetchone()[0] == 1


def test_create_loser_path_deletes_its_row(conn, monkeypatch):
    """먼저 읽을 때는 비어 보였다가 넣을 때 부딪힌다 — 진 쪽의 이슈 행이 지워지고 이긴 번호가 돌아온다."""
    won, _ = plainchat.create(conn, "먼저", repo="none", nonce="dup", now=T)
    real, calls = plainchat._by_nonce, []
    monkeypatch.setattr(plainchat, "_by_nonce", lambda c, n: None if not calls and not calls.append(1) else real(c, n))
    assert plainchat.create(conn, "나중", repo="none", nonce="dup", now=T) == (won, False)
    assert [r[0] for r in conn.execute("SELECT id FROM issue WHERE kind='chat'")] == [won]
    assert conn.execute("SELECT count(*) FROM plain_chat").fetchone()[0] == 1


def test_create_nonce_race_leaves_no_orphan(conn):
    """두 연결이 같은 열쇠로 동시에 만든다 — 행 하나, 표 하나, 진 쪽의 이슈 행이 안 남는다."""
    out, errs = [], []
    gate = threading.Barrier(2)

    def run():
        c = tracker.connect()
        try:
            gate.wait()
            out.append(plainchat.create(c, "동시에 보낸 글", repo="none", nonce="race", now=T))
        except Exception as e:  # noqa: BLE001
            errs.append(e)
        finally:
            c.close()

    ts = [threading.Thread(target=run) for _ in range(2)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not errs, errs
    assert sorted(m for _i, m in out) == [False, True] and out[0][0] == out[1][0]
    assert conn.execute("SELECT count(*) FROM issue WHERE kind='chat'").fetchone()[0] == 1
    assert conn.execute("SELECT count(*) FROM plain_chat").fetchone()[0] == 1


def test_create_without_nonce_never_dedups(conn):
    a = plainchat.create(conn, "글", repo="none", nonce="", now=T)
    b = plainchat.create(conn, "글", repo="none", nonce="", now=T)
    assert a[0] != b[0] and a[1] and b[1]


def test_existing_db_gets_table(tmp_path, monkeypatch):
    """옛 빌드가 만든 DB 에 표가 없어도 접속이 만든다."""
    p = str(tmp_path / "old.db")
    c = tracker.connect(p)
    c.execute("DROP TABLE plain_chat")
    c.commit()
    c.close()
    c = tracker.connect(p)
    assert c.execute("SELECT count(*) FROM plain_chat").fetchone()[0] == 0
    c.close()


def test_get_missing(conn):
    assert plainchat.get(conn, 999999) is None
    plain = tracker.create(conn, "보통", size="S")
    assert plainchat.get(conn, plain) is None            # 일반 대화 표에 없는 이슈


# ── 이름 고치기·고정·읽음 ──────────────────────────────────────────────────

def test_rename(conn):
    iid = _new(conn)
    plainchat.rename(conn, iid, "  새 이름  ")
    assert plainchat.get(conn, iid)["title"] == "새 이름"
    with pytest.raises(plainchat.Refused):
        plainchat.rename(conn, iid, "   ")


def test_pin_and_seen(conn):
    iid = _new(conn)
    plainchat.pin(conn, iid, True)
    assert plainchat.get(conn, iid)["pinned_at"]
    plainchat.pin(conn, iid, False)
    assert plainchat.get(conn, iid)["pinned_at"] == ""
    plainchat.seen(conn, iid, now=T)
    assert plainchat.get(conn, iid)["read_at"] == "2026-12-18T18:20:05"


def test_unknown_number_refused(conn):
    for fn in (lambda: plainchat.pin(conn, 999999, True), lambda: plainchat.seen(conn, 999999),
               lambda: plainchat.archive(conn, 999999), lambda: plainchat.rename(conn, 999999, "x"),
               lambda: plainchat.promote(conn, 999999, "x")):
        with pytest.raises(plainchat.Refused):
            fn()


# ── 보관 ────────────────────────────────────────────────────────────────────

def test_archive_roundtrip(conn):
    iid = _new(conn)
    plainchat.archive(conn, iid)
    assert plainchat.get(conn, iid)["archived_at"]
    plainchat.unarchive(conn, iid)
    assert plainchat.get(conn, iid)["archived_at"] == ""


@pytest.mark.parametrize("turn", ["work"])
def test_archive_refused_while_busy(conn, turn):
    iid = _new(conn)
    _set(conn, iid, turn=turn)
    with pytest.raises(plainchat.Refused):
        plainchat.archive(conn, iid)
    assert plainchat.get(conn, iid)["archived_at"] == ""


def test_archive_refused_with_held_message(conn):
    iid = _new(conn)
    _set(conn, iid, hold_at="2026-12-18T19:00:00")
    with pytest.raises(plainchat.Refused):
        plainchat.archive(conn, iid)


def test_archive_refused_while_voice_is_transcribing(conn):
    iid = _new(conn)
    tracker.add_session_chat(conn, iid, "", "c000v0001", "socket", "", [], state="stt", voice_dur=5, stt_then="send")
    with pytest.raises(plainchat.Refused):
        plainchat.archive(conn, iid)


@pytest.mark.parametrize("turn", ["", "done", "stopped", "wait"])
def test_archive_allowed_when_quiet(conn, turn):
    iid = _new(conn)
    _set(conn, iid, turn=turn)
    plainchat.archive(conn, iid)
    assert plainchat.get(conn, iid)["archived_at"]


def test_sending_a_message_brings_an_archived_chat_back(conn):
    iid = _new(conn)
    for state, back in (("kept", False), ("sent", True), ("waking", True), ("sched", True)):      # 임시저장은 아직 보낸 글이 아니다
        plainchat.archive(conn, iid)
        tracker.add_session_chat(conn, iid, "s" * 8, f"m-{state}", "socket", "이어서", [], state=state)
        assert (plainchat.get(conn, iid)["archived_at"] == "") is back, state


# ── 이슈로 바꾸기 ───────────────────────────────────────────────────────────

def test_promote_makes_normal_issue(conn, monkeypatch):
    """팀 저장소 폴더의 대화도 이슈가 될 때 팀 서버로 안 올라간다 — 올리기 줄도 서버 호출도 0."""
    team_fixture.joined(conn)
    conn.execute("INSERT INTO repo(key, label, github, base, enabled, team, created, updated)"
                 " VALUES('edge', 'edge', 'org/edge', 'main', 1, 1, 't', 't')")
    conn.commit()
    api = team_fixture.FakeApi(monkeypatch)
    iid = _new(conn, "처음 글이다", repo="edge")
    plainchat.promote(conn, iid, "고친 제목", now=T)
    row = tracker.get(conn, iid)
    assert row["kind"] == "normal" and row["size"] == "M" and row["title"] == "고친 제목"
    got = plainchat.get(conn, iid)
    assert got["kind"] == "normal" and got["promoted_at"] == "2026-12-18T18:20:05" and got["old_title"] == "처음 글이다"
    assert conn.execute("SELECT count(*) FROM team_pending").fetchone()[0] == 0
    assert api.calls == []
    assert conn.execute("SELECT count(*) FROM issue_task WHERE id=?", (iid,)).fetchone()[0] == 1


def test_promote_blank_title_keeps_name(conn):
    iid = _new(conn, "처음 글이다")
    plainchat.promote(conn, iid, "  ", now=T)
    assert tracker.get(conn, iid)["title"] == "처음 글이다"


def test_promote_twice_refused(conn):
    iid = _new(conn)
    plainchat.promote(conn, iid, "제목", now=T)
    with pytest.raises(plainchat.Refused):
        plainchat.promote(conn, iid, "제목", now=T)


def test_unpromote_within_undo_window(conn):
    iid = _new(conn, "처음 글이다")
    plainchat.promote(conn, iid, "고친 제목", now=T)
    plainchat.unpromote(conn, iid, now=T + dt.timedelta(seconds=plainchat.UNDO_SEC - 1))
    row = tracker.get(conn, iid)
    assert row["kind"] == "chat" and row["title"] == "처음 글이다" and not row["size"]
    got = plainchat.get(conn, iid)
    assert got["promoted_at"] == "" and got["old_title"] == "" and got["promoted_told"] == 0
    plainchat.promote(conn, iid, "다시", now=T)           # 되돌린 뒤 다시 바꿀 수 있다
    assert tracker.get(conn, iid)["kind"] == "normal"


def test_unpromote_after_window_refused(conn):
    iid = _new(conn)
    plainchat.promote(conn, iid, "제목", now=T)
    with pytest.raises(plainchat.Refused):
        plainchat.unpromote(conn, iid, now=T + dt.timedelta(seconds=plainchat.UNDO_SEC))
    assert tracker.get(conn, iid)["kind"] == "normal"


def test_unpromote_not_promoted_refused(conn):
    iid = _new(conn)
    with pytest.raises(plainchat.Refused):
        plainchat.unpromote(conn, iid, now=T)


def test_unpromote_after_told_refused(conn):
    iid = _new(conn)
    plainchat.promote(conn, iid, "제목", now=T)
    plainchat.promote_mark_told(conn, iid)
    with pytest.raises(plainchat.Refused):
        plainchat.unpromote(conn, iid, now=T + dt.timedelta(seconds=1))


def test_promote_due_once(conn):
    iid = _new(conn)
    plainchat.promote(conn, iid, "제목", now=T)
    assert plainchat.promote_due(conn, now=T + dt.timedelta(seconds=plainchat.UNDO_SEC - 1)) == []
    due = T + dt.timedelta(seconds=plainchat.UNDO_SEC)
    assert plainchat.promote_due(conn, now=due) == [iid]
    assert plainchat.promote_due(conn, now=due) == [iid]            # 알렸다고 적기 전에는 계속 준다
    plainchat.promote_mark_told(conn, iid)
    assert plainchat.promote_due(conn, now=due) == []


def test_promote_due_skips_unpromoted_and_plain_chats(conn):
    a = _new(conn, nonce="a")
    b = _new(conn, nonce="b")
    plainchat.promote(conn, b, "제목", now=T)
    plainchat.unpromote(conn, b, now=T)
    assert plainchat.promote_due(conn, now=T + dt.timedelta(hours=1)) == []
    assert a != b


def test_constants():
    assert (plainchat.NAME, plainchat.NEW, plainchat.UNDO_SEC, plainchat.PATH) == ("대화", "새 대화", 10, "/talk")


# ── 첫 판의 리뷰가 찾은 것 ──────────────────────────────────────────────────

def test_unreadable_secret_rules_only_change_the_name(conn, monkeypatch):
    """비밀값 규칙을 못 읽으면 글을 이름에 싣지 않을 뿐이다 — 대화는 만들어지고 원문도 그대로다."""
    def broken():
        raise PermissionError("secret")
    monkeypatch.setattr(plainchat, "_rules", broken)
    row = plainchat.get(conn, _new(conn, "배포 로그 좀 봐 줘"))
    assert (row["title"], row["body"]) == ("새 대화 12-18 18:20", "배포 로그 좀 봐 줘")


def test_unpromote_restores_the_null_size(conn):
    iid = _new(conn, "배포 로그 좀 봐 줘")
    assert tracker.get(conn, iid)["size"] is None
    plainchat.promote(conn, iid, "", now=T)
    plainchat.unpromote(conn, iid, now=T)
    assert tracker.get(conn, iid)["size"] is None


def test_after_ts_counts_the_same_second_as_conversation():
    """`promoted_at` 은 초로 잘려 적힌다 — 바꾼 같은 초에 온 글(밀리초가 붙은 전사 시각)은 대화 때 글이다. 다음 초부터가 팀 몫이다."""
    since = "2026-12-18T22:20:45"
    base = dt.datetime(2026, 12, 18, 22, 20, 45).astimezone(dt.timezone.utc)

    def at(**d):
        return (base + dt.timedelta(**d)).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
    assert not plainchat.after_ts(at(), since)
    assert not plainchat.after_ts(at(milliseconds=300), since)
    assert not plainchat.after_ts(at(milliseconds=999), since)
    assert plainchat.after_ts(at(seconds=1), since)
    assert not plainchat.after_ts(at(seconds=-1), since)
