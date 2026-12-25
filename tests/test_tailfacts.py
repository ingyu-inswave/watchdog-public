"""대화 기록 꼬리에서 뽑은 답의 기억(이슈 #20664, `tailfacts`) — 안 바뀐 기록을 다시 읽지 않고, 바뀌면 다시 읽는다."""
import json
import os

import pytest

import cache
import sessfacts
import sessionlist
import tailfacts
import transcript

LIMIT = "You've hit your session limit · resets 3pm (Asia/Seoul)"


def said(text, ts, error=False):
    return {"type": "assistant", "uuid": "u-" + ts, "timestamp": ts, "isApiErrorMessage": error,
            "message": {"role": "assistant", "content": [{"type": "text", "text": text}]}}


def write(path, *rows, mode="w"):
    with open(path, mode, encoding="utf-8") as f:
        f.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
    return str(path)


def fresh():
    """프로세스가 갓 뜬 것처럼 기억을 비운다."""
    for d in (tailfacts._FACTS, tailfacts._USED, sessfacts._MEMO):
        d.clear()
    tailfacts._STATE.update(loaded=False, dirty=False)


@pytest.fixture
def reads(monkeypatch, tmp_path):
    """기록을 읽은 자리의 목록. 기억과 캐시 폴더는 이 시험의 것이다."""
    monkeypatch.setattr(cache, "CACHE_DIR", str(tmp_path / "cache"))
    got, real = [], transcript.tail_rows
    monkeypatch.setattr(transcript, "tail_rows", lambda p, *a: got.append(p) or real(p, *a))
    fresh()
    yield got
    fresh()


def test_unchanged_file_is_read_once_for_both_answers(tmp_path, reads):
    p = write(tmp_path / "a.jsonl", said(LIMIT, "2026-12-23T01:00:00Z", error=True))
    for _ in range(3):
        assert tailfacts.last_at(p) == "2026-12-23T01:00:00Z"
        assert tailfacts.limit_case(p)["resets"] == "3pm (Asia/Seoul)"
    assert reads == [p]


def test_appended_file_is_read_again(tmp_path, reads):
    p = write(tmp_path / "a.jsonl", said(LIMIT, "2026-12-23T01:00:00Z", error=True))
    assert tailfacts.limit_case(p)
    write(p, said("이어서 했다", "2026-12-23T02:00:00Z"), mode="a")
    assert tailfacts.limit_case(p) is None and tailfacts.last_at(p) == "2026-12-23T02:00:00Z"
    assert len(reads) == 2


def test_same_size_but_newer_file_is_read_again(tmp_path, reads):
    p = write(tmp_path / "a.jsonl", said("가", "2026-12-23T01:00:00Z"))
    tailfacts.last_at(p)
    write(p, said("나", "2026-12-23T05:00:00Z"))
    st = os.stat(p)
    os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns + 1))
    assert tailfacts.last_at(p) == "2026-12-23T05:00:00Z"


def test_line_added_while_reading_is_seen_next_time(tmp_path, reads, monkeypatch):
    p = write(tmp_path / "a.jsonl", said("가", "2026-12-23T01:00:00Z"))
    real = transcript.tail_rows

    def slow(path, *a):
        rows = real(path, *a)
        if len(rows) == 1:
            write(path, said("나", "2026-12-23T02:00:00Z"), mode="a")
        return rows
    monkeypatch.setattr(transcript, "tail_rows", slow)
    assert tailfacts.last_at(p) == "2026-12-23T01:00:00Z"
    assert tailfacts.last_at(p) == "2026-12-23T02:00:00Z"


def test_failed_read_is_not_remembered(tmp_path, reads, monkeypatch):
    """`tail_rows` 는 읽기 실패도 빈 목록으로 낸다 — 파일 한도로 한 번 못 읽은 한도 세션이 「한도 아님」으로 굳으면 안 된다."""
    p = write(tmp_path / "a.jsonl", said(LIMIT, "2026-12-23T01:00:00Z", error=True))
    with monkeypatch.context() as m:
        m.setattr(transcript, "tail_rows", lambda *a: [])
        assert tailfacts.limit_case(p) is None
    assert tailfacts.limit_case(p)["why"] == "limit"


def test_missing_file(tmp_path, reads):
    p = str(tmp_path / "none.jsonl")
    assert tailfacts.last_at(p) == "" and tailfacts.limit_case(p) is None and tailfacts._FACTS == {}


def test_saved_answers_survive_a_restart(tmp_path, reads):
    p = write(tmp_path / "a.jsonl", said(LIMIT, "2026-12-23T01:00:00Z", error=True))
    q = write(tmp_path / "b.jsonl", said("끝", "2026-12-23T01:30:00Z"))
    before = tailfacts.limit_case(p), tailfacts.last_at(q)
    tailfacts.save()
    fresh()
    assert (tailfacts.limit_case(p), tailfacts.last_at(q)) == before
    assert reads == [p, q]
    write(q, said("더", "2026-12-23T03:00:00Z"), mode="a")      # 꺼져 있던 동안 이어진 기록
    assert tailfacts.last_at(q) == "2026-12-23T03:00:00Z"


def test_saved_answers_are_dropped_when_the_judging_code_changed(tmp_path, reads, monkeypatch):
    p = write(tmp_path / "a.jsonl", said("끝", "2026-12-23T01:00:00Z"))
    tailfacts.last_at(p)
    tailfacts.save()
    fresh()
    monkeypatch.setattr(tailfacts, "_CODE", "다른 판")
    tailfacts.last_at(p)
    assert reads == [p, p]


@pytest.mark.parametrize("text", ["", "[]", '{"ts": 1, "rows": []}', '{"ts": 1, "rows": {"code": "%s", "facts": {"/x": [1]}}}'])
def test_broken_saved_file_is_ignored(tmp_path, reads, text):
    os.makedirs(cache.CACHE_DIR)
    with open(cache._path(tailfacts.NAME), "w", encoding="utf-8") as f:
        f.write(text.replace("%s", tailfacts._CODE))
    p = write(tmp_path / "a.jsonl", said("끝", "2026-12-23T01:00:00Z"))
    assert tailfacts.last_at(p) == "2026-12-23T01:00:00Z"


def test_save_writes_only_when_something_new_was_read(tmp_path, reads, monkeypatch):
    p = write(tmp_path / "a.jsonl", said("끝", "2026-12-23T01:00:00Z"))
    saved = []
    monkeypatch.setattr(cache, "save", lambda n, r: saved.append(sorted(r["facts"])))
    tailfacts.last_at(p)
    tailfacts.save()
    tailfacts.last_at(p)
    tailfacts.save()
    assert saved == [[p]]


def test_save_drops_files_nobody_asked_about_lately(tmp_path, reads):
    p = write(tmp_path / "a.jsonl", said("끝", "2026-12-23T01:00:00Z"))
    q = write(tmp_path / "b.jsonl", said("끝", "2026-12-23T01:00:00Z"))
    tailfacts.last_at(p)
    tailfacts.last_at(q)
    tailfacts._USED[p] -= tailfacts.KEEP_S + 1
    tailfacts.save()
    assert list(tailfacts._FACTS) == [q] and list(cache.load(tailfacts.NAME, ttl=float("inf"))[0]["facts"]) == [q]


@pytest.fixture
def pulls(monkeypatch):
    """산 세션의 사실을 새로 뽑은 자리의 목록."""
    got, real = [], sessfacts.compute
    monkeypatch.setattr(sessfacts, "compute", lambda p, prev=None, **kw: got.append(p) or real(p, prev, **kw))
    return got


def test_block_reads_only_when_the_file_changes(tmp_path, reads, pulls):
    p = write(tmp_path / "a.jsonl", said("어느 쪽으로 할까요?", "2026-12-23T01:00:00Z"))
    kw = dict(live=True, status="idle", state="blocked", asked=True, waiting_for="", login=None)
    assert tailfacts.block(p, **kw) == tailfacts.block(p, **kw) == ("ask", "2026-12-23T01:00:00Z")
    assert tailfacts.block(p, **{**kw, "status": "busy"})[0] == "busy" and pulls == [p]
    write(p, said(LIMIT, "2026-12-23T02:00:00Z", error=True), mode="a")
    assert tailfacts.block(p, **kw) == ("limit", "2026-12-23T02:00:00Z") and pulls == [p, p]
    assert tailfacts.block(str(tmp_path / "없다"), **kw) == ("idle", "")


def test_block_equals_reading_the_tail(tmp_path, reads):
    """목록의 막힌 까닭과 마지막 줄 시각은 꼬리를 바로 읽은 답과 같다 — 기록의 갈래마다."""
    import test_sessfacts as facts
    import transcript_data as td
    p = tmp_path / "a.jsonl"
    for rows in facts.CASES.values():
        p.write_text(td.lines(rows), encoding="utf-8")
        for reg in facts.REGS.values():
            for state in ("", "blocked"):
                kw = dict(live=True, asked=True, state=state, login=facts.FIN, status=(reg or {}).get("status") or "",
                          waiting_for=(reg or {}).get("waiting_for") or "")
                last = next((str(r["timestamp"]) for r in reversed(rows) if r.get("timestamp")), "")
                assert tailfacts.block(str(p), **kw) == (transcript.block(rows, **kw), last)


def test_session_list_helpers_go_through_the_memory(tmp_path, reads, pulls, monkeypatch):
    """목록이 회차마다 부르는 셋 — 끝난 회차의 둘(`_limit_info`·`_transcript_last`)은 꼬리만 한 번 읽고 통째로 읽는 자리에 안 묻는다.
    산 회차의 `_block_of` 는 `sessfacts` 에 한 번 묻는다."""
    p = write(tmp_path / "a.jsonl", said(LIMIT, "2026-12-23T01:00:00Z", error=True))
    monkeypatch.setattr(transcript, "path_for", lambda sid: p)
    now = sessionlist.dt.datetime(2026, 12, 23, 10, 30)
    for _ in range(2):
        assert sessionlist._limit_info("s") == ("3pm (Asia/Seoul)", "limit", "2026-12-23T01:00:00Z", "session")
        assert sessionlist._transcript_last("s") == "2026-12-23T01:00:00Z"
    assert reads == [p] and pulls == []
    for _ in range(2):
        assert sessionlist._block_of("s", status="idle", tempo="", now=now) == ("limit", 30)
    assert reads == [p] and pulls == [p]
