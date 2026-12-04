"""본문 색인기의 talk 원천(이슈 #1382 T3) — 캐시 꼬리 들이기, 주입 표식, 같은 글 묶기.

계획 `plans/2026-10-30-search-v2-p1-1382.md` T3·결정 1·6, 설계 4.3 「대화 잡음」·4.6 talk 줄, X2,
9.3 팀 범위. 캐시를 짓는 것은 talk 타이머뿐이다 — 색인기는 캐시 파일을 읽기만 한다."""
import hashlib
import os
import sqlite3

import pytest

import config
import indexer
import talk
import textindex
from helpers import sync_index

TALK = textindex.KIND_TALK


@pytest.fixture
def tdir(tmp_path, monkeypatch):
    d = tmp_path / "talk-cache"
    d.mkdir()
    monkeypatch.setattr(talk, "TALK_DIR", str(d))
    return d


def _write(d, rel, lines, mode="a"):
    p = d / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, mode, encoding="utf-8") as f:
        for at, role, text in lines:
            f.write(f"{at}\t{role}\t{text}\n")
    return p


def _q(sql, *args):
    conn = sqlite3.connect(textindex.db_path())
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute(sql, args)]
    finally:
        conn.close()


def _talk_docs():
    return {r["key"]: r for r in _q("SELECT * FROM doc WHERE kind = ?", TALK)}


def _key(text):
    return "t:" + hashlib.sha1(indexer.clean_text(text).encode("utf-8")).hexdigest()


def _sync():
    res = sync_index(["talk"])
    assert res["sources"]["talk"]["error"] is None, res
    return res


def _hits(q, **kw):
    return textindex.search(q, kinds=(TALK,), **kw).hits


# ── 들이기 ──────────────────────────────────────────────────────────────────────

def test_talk_lines_are_ingested_from_the_offset(tdir, monkeypatch):
    """덧붙인 줄만 읽는다. 쓰다 만 마지막 줄(개행 없음)은 다음 회차로 미룬다."""
    rel = os.path.join("proj", "s1.txt")
    p = _write(tdir, rel, [("2026-10-30T01:00:00Z", "user", "첫째 발화 사과"),
                           ("2026-10-30T01:00:01Z", "assistant", "둘째 발화 배")])
    parsed = []
    real = talk.parse_line
    monkeypatch.setattr(talk, "parse_line", lambda raw: parsed.append(raw) or real(raw))
    _sync()
    assert set(_talk_docs()) == {_key("첫째 발화 사과"), _key("둘째 발화 배")}
    assert len(parsed) == 2
    off1 = _q("SELECT off FROM talk_ingest WHERE rel = ?", rel)[0]["off"]
    assert off1 == os.path.getsize(p)
    with open(p, "a", encoding="utf-8") as f:
        f.write("2026-10-30T01:00:02Z\tuser\t셋째 발화 감\n")
        f.write("2026-10-30T01:00:03Z\tassistant\t쓰다 만")            # 개행 없음
    parsed.clear()
    _sync()
    assert len(parsed) == 1 and "셋째" in parsed[0]
    docs = _talk_docs()
    assert _key("셋째 발화 감") in docs and not any("쓰다 만" in d["body"] for d in docs.values())
    with open(p, "a", encoding="utf-8") as f:
        f.write(" 줄 끝\n")
    parsed.clear()
    _sync()
    assert len(parsed) == 1
    assert _key("쓰다 만 줄 끝") in _talk_docs()
    assert _q("SELECT off FROM talk_ingest WHERE rel = ?", rel)[0]["off"] == os.path.getsize(p)
    parsed.clear()
    _sync()                                                    # 안 바뀌면 열지도 않는다
    assert parsed == []


def test_rewritten_cache_file_is_reingested(tdir):
    """talk 타이머는 원본이 바뀌면 캐시를 0으로 자르고 다시 쓴다 — 머리가 다르거나 오프셋보다 작아지면
    그 파일의 등장을 지우고 처음부터 읽는다."""
    rel = os.path.join("proj", "s1.txt")
    _write(tdir, rel, [("2026-10-30T01:00:00Z", "user", "옛날 발화 하나"),
                       ("2026-10-30T01:00:01Z", "user", "옛날 발화 둘")])
    _write(tdir, os.path.join("proj", "s2.txt"), [("2026-10-30T02:00:00Z", "user", "옛날 발화 둘")])
    _sync()
    assert _talk_docs()[_key("옛날 발화 둘")]["copies"] == 2
    # 더 짧게 다시 썼다(크기 < 오프셋)
    _write(tdir, rel, [("2026-10-30T03:00:00Z", "user", "새 발화")], mode="w")
    _sync()
    docs = _talk_docs()
    assert _key("옛날 발화 하나") not in docs                    # 남은 등장이 없으면 문서도 지운다
    assert docs[_key("옛날 발화 둘")]["copies"] == 1             # 다른 세션의 등장은 남는다
    assert _key("새 발화") in docs
    # 같은 크기 이상으로 다시 썼는데 머리가 다르다
    _write(tdir, rel, [("2026-10-30T04:00:00Z", "user", "딴 발화"),
                       ("2026-10-30T04:00:01Z", "user", "더 긴 덧붙임 줄입니다")], mode="w")
    _sync()
    docs = _talk_docs()
    assert _key("새 발화") not in docs
    assert {_key("딴 발화"), _key("더 긴 덧붙임 줄입니다")} <= set(docs)


def test_rewrite_with_the_same_first_4kb_is_caught_by_the_window_before_the_offset(tdir):
    """다시 쓰인 캐시의 앞 4KB 가 옛것과 같아도(같은 세션의 앞부분) 오프셋 바로 앞 창이 다르면 처음부터 읽는다 —
    앞 4KB 만 재면 바뀐 가운데를 건너뛰고 오프셋부터 읽어 옛 글이 색인에 남는다(리뷰 지적 5)."""
    rel = os.path.join("proj", "s1.txt")
    pad = [(f"2026-10-30T01:{k // 60:02d}:{k % 60:02d}Z", "assistant", f"앞부분 고정 줄 {k} " + "가" * 60)
           for k in range(80)]                                     # 4KB 를 넘는 같은 머리
    _write(tdir, rel, pad + [("2026-10-30T02:00:00Z", "assistant", "옛가운데바늘 발화")], mode="w")
    _sync()
    assert _key("옛가운데바늘 발화") in _talk_docs()
    size1 = os.path.getsize(tdir / rel)
    assert size1 > 2 * indexer.TALK_HEAD_BYTES
    _write(tdir, rel, pad + [("2026-10-30T03:00:00Z", "assistant", "새가운데바늘 발화"),
                             ("2026-10-30T03:00:01Z", "assistant", "덧붙인 꼬리 발화 하나 더")], mode="w")
    assert os.path.getsize(tdir / rel) >= size1
    _sync()
    docs = _talk_docs()
    assert _key("옛가운데바늘 발화") not in docs
    assert _key("새가운데바늘 발화") in docs


def test_old_head_only_offsets_are_upgraded_without_a_reread(tdir, monkeypatch):
    """옛 판의 `talk_ingest.head`(앞 4KB 해시 하나)는 앞만 견주고 새 꼴로 고쳐 쓴다 — 배포 뒤 캐시 전부를
    다시 읽지(첫 짓기 150초) 않게."""
    rel = os.path.join("proj", "s1.txt")
    p = _write(tdir, rel, [("2026-10-30T01:00:00Z", "assistant", "옛판 발화")], mode="w")
    _sync()
    size = os.path.getsize(p)
    with open(p, "rb") as f:
        old_head = hashlib.sha1(f.read(min(indexer.TALK_HEAD_BYTES, size))).hexdigest()
    conn = sqlite3.connect(textindex.db_path())
    conn.execute("UPDATE talk_ingest SET head = ? WHERE rel = ?", (old_head, rel))
    conn.commit()
    conn.close()
    parsed = []
    real = talk.parse_line
    monkeypatch.setattr(talk, "parse_line", lambda raw: parsed.append(raw) or real(raw))
    _write(tdir, rel, [("2026-10-30T01:00:01Z", "assistant", "덧붙임 발화")])
    _sync()
    assert len(parsed) == 1 and "덧붙임" in parsed[0]
    assert _q("SELECT head FROM talk_ingest WHERE rel = ?", rel)[0]["head"] != old_head


def test_unchanged_file_is_not_opened_when_size_and_mtime_hold(tdir, monkeypatch):
    """크기가 오프셋과 같고 mtime 이 그대로면 해시를 재지 않는다 — 캐시 7천여 파일의 회차마다 해시가 CPU 의 절반
    이었다(콘솔 프로세스의 GIL 을 검색 요청과 나눈다). mtime 이 바뀌면 해시로 다시 본다."""
    rel = os.path.join("proj", "s1.txt")
    p = _write(tdir, rel, [("2026-10-30T01:00:00Z", "assistant", "그대로 발화")])
    _sync()
    calls = []
    real = indexer._talk_head
    monkeypatch.setattr(indexer, "_talk_head", lambda f, off: calls.append(off) or real(f, off))
    _sync()
    assert calls == []
    st = os.stat(p)
    os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns + 10_000_000))
    _sync()
    assert len(calls) == 2                                     # 견주기 한 번 + 새 mtime 으로 고쳐 쓰기 한 번
    calls.clear()
    _sync()
    assert calls == []


def test_removed_cache_file_leaves_the_index(tdir):
    rel = os.path.join("proj", "gone.txt")
    _write(tdir, rel, [("2026-10-30T01:00:00Z", "user", "사라질 발화")])
    _sync()
    assert _key("사라질 발화") in _talk_docs()
    os.remove(tdir / rel)
    _sync()
    assert _key("사라질 발화") not in _talk_docs()
    assert _q("SELECT * FROM talk_ingest WHERE rel = ?", rel) == []
    assert _q("SELECT * FROM talk_occ WHERE rel = ?", rel) == []


def test_missing_talk_dir_is_an_empty_success(tmp_path, monkeypatch):
    monkeypatch.setattr(talk, "TALK_DIR", str(tmp_path / "no-cache-yet"))
    res = sync_index(["talk"])
    assert res["sources"]["talk"]["error"] is None
    assert not os.path.exists(tmp_path / "no-cache-yet")       # 만들지 않는다 — 캐시는 타이머 몫
    st = _q("SELECT asof FROM source_state WHERE name = 'talk'")
    assert st and st[0]["asof"]


# ── 같은 글 묶기(X2) ──────────────────────────────────────────────────────────────

def test_same_text_in_three_sessions_is_one_doc_with_copies_3(tdir):
    text = "ClusterSse 연결이 끊긴 원인은 프록시였다"
    for i, sid in enumerate(("s1", "s2", "s3")):
        _write(tdir, os.path.join("proj", f"{sid}.txt"),
               [(f"2026-10-2{i}T01:00:00Z", "assistant", text)])
    _write(tdir, os.path.join("proj", "s1", "agent-a1.txt"),      # 같은 세션 안 두 번은 한 번
           [("2026-10-29T00:00:00Z", "sub-assistant", "부속 세션의 말")])
    _write(tdir, os.path.join("proj", "s1.txt"), [("2026-10-30T09:00:00Z", "assistant", text)])
    _sync()
    docs = _talk_docs()
    d = docs[_key(text)]
    assert d["copies"] == 3 and d["injected"] == 0
    assert len(_q("SELECT * FROM talk_occ WHERE hash = ?", _key(text)[2:])) == 3
    hits = _hits("ClusterSse")
    assert [h.key for h in hits] == [_key(text)] and hits[0].copies == 3
    # 행의 세션은 가장 최근 등장이다(T5·T6 이 세션 행을 지을 때 쓴다)
    assert hits[0].meta["sid"] == "s1" and hits[0].when == "2026-10-30T09:00:00Z"
    assert hits[0].meta["slug"] == "proj" and hits[0].meta["parent"] is None
    sub = docs[_key("부속 세션의 말")]
    assert sub["copies"] == 1
    m = _hits("부속")[0].meta
    assert (m["sid"], m["parent"], m["role"]) == ("agent-a1", "s1", "sub-assistant")


def test_long_user_line_is_injected(tdir):
    long_ = "주입바늘 " + "가" * (indexer.INJECTED_MAX_CHARS - len("주입바늘 ") + 1)
    edge = "경계바늘 " + "나" * (indexer.INJECTED_MAX_CHARS - len("경계바늘 "))
    assert len(long_) == indexer.INJECTED_MAX_CHARS + 1 and len(edge) == indexer.INJECTED_MAX_CHARS
    _write(tdir, os.path.join("proj", "s1.txt"), [("2026-10-30T01:00:00Z", "user", long_),
                                                   ("2026-10-30T01:00:01Z", "user", edge)])
    _sync()
    docs = _talk_docs()
    assert docs[_key(long_)]["injected"] == 1
    assert docs[_key(edge)]["injected"] == 0
    assert _hits("주입바늘") == [] and len(_hits("주입바늘", injected=True)) == 1
    assert len(_hits("경계바늘")) == 1


@pytest.mark.parametrize("head", indexer.INJECTED_HEADS)
@pytest.mark.parametrize("role", ["user", "sub-user"])
def test_injected_heads_are_marked(tdir, head, role):
    text = f"{head} 머리말바늘 뒤에 오는 글"
    _write(tdir, os.path.join("proj", "s1.txt"), [("2026-10-30T01:00:00Z", role, text)])
    _sync()
    assert _talk_docs()[_key(text)]["injected"] == 1


def test_injected_heads_cover_the_plan_list():
    assert indexer.INJECTED_HEADS == (
        "[Image: original", "Independent check — round", "You are reviewing one task's",
        "You are re-reviewing", "[SYSTEM NOTIFICATION", "The coordinator sent",
        "Another Claude session sent")


def test_third_session_marks_user_text_injected(tdir):
    text = "같은 지시문 세번바늘 을 여러 세션에"
    for sid in ("s1", "s2"):
        _write(tdir, os.path.join("proj", f"{sid}.txt"), [("2026-10-30T01:00:00Z", "user", text)])
    _sync()
    d = _talk_docs()[_key(text)]
    assert (d["copies"], d["injected"]) == (2, 0)
    _write(tdir, os.path.join("proj", "s3.txt"), [("2026-10-30T02:00:00Z", "user", text)])
    _sync()
    d = _talk_docs()[_key(text)]
    assert (d["copies"], d["injected"]) == (3, 1)
    assert _hits("세번바늘") == []


def test_assistant_text_is_never_hidden_as_injected(tdir):
    long_ = "답변바늘 " + "다" * indexer.INJECTED_MAX_CHARS
    headed = f"{indexer.INJECTED_HEADS[0]} 답변머리바늘"
    for sid in ("s1", "s2", "s3"):
        _write(tdir, os.path.join("proj", f"{sid}.txt"),
               [("2026-10-30T01:00:00Z", "assistant", long_),
                ("2026-10-30T01:00:01Z", "sub-assistant", headed)])
    # 같은 글을 user 로도 한 세션에서 — assistant 가 한 번이라도 말한 글은 숨기지 않는다
    _write(tdir, os.path.join("proj", "s4.txt"), [("2026-10-30T02:00:00Z", "user", long_)])
    _sync()
    docs = _talk_docs()
    assert docs[_key(long_)]["injected"] == 0 and docs[_key(long_)]["copies"] == 4
    assert docs[_key(headed)]["injected"] == 0
    assert len(_hits("답변바늘")) == 1 and len(_hits("답변머리바늘")) == 1


def test_command_name_wrapper_is_not_injected(tdir):
    """`<command-name>` 래퍼는 어느 슬래시 명령을 쳤나는 신호다(`talk.py` 가 일부러 남긴다) — 여러
    세션에 같은 글로 나와도 주입이 아니다."""
    text = "<command-message>clear</command-message> <command-name>/clear</command-name>"
    for sid in ("s1", "s2", "s3", "s4"):
        _write(tdir, os.path.join("proj", f"{sid}.txt"), [("2026-10-30T01:00:00Z", "user", text)])
    _sync()
    d = _talk_docs()[_key(text)]
    assert (d["copies"], d["injected"]) == (4, 0)


def test_injected_only_session_is_absent_by_default(tdir):
    """X2 단위 — 주입 글로만 걸리는 세션은 기본 검색에 없다."""
    _write(tdir, os.path.join("proj", "noisy.txt"),
           [("2026-10-30T01:00:00Z", "user", "[SYSTEM NOTIFICATION] 잡음바늘 알림"),
            ("2026-10-30T01:00:01Z", "user", "잡음바늘 " + "라" * indexer.INJECTED_MAX_CHARS)])
    _write(tdir, os.path.join("proj", "real.txt"),
           [("2026-10-30T02:00:00Z", "user", "잡음바늘 은 내가 친 말이다")])
    _sync()
    assert {h.meta["sid"] for h in _hits("잡음바늘")} == {"real"}
    assert {h.meta["sid"] for h in _hits("잡음바늘", injected=True)} == {"real", "noisy"}


# ── 범위·분담 ────────────────────────────────────────────────────────────────────

def test_talk_source_order_and_interval():
    names = [s.name for s in indexer.sources()]
    assert names.index("plugins") < names.index("talk")
    src = {s.name: s for s in indexer.sources()}["talk"]
    assert (src.kinds, src.interval_sec, src.personal_only) == ((TALK,), 30, True)


def test_team_mode_does_not_ingest_talk(tdir, monkeypatch):
    """9.3 팀 범위 — 팀 콘솔은 대화 캐시가 있어도 talk 원천을 등록하지 않는다."""
    _write(tdir, os.path.join("proj", "s1.txt"), [("2026-10-30T01:00:00Z", "user", "팀에 새면 안 될 말")])
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    assert "talk" not in [s.name for s in indexer.sources()]
    sync_index()
    assert _talk_docs() == {}
    assert _q("SELECT * FROM talk_ingest") == [] and _q("SELECT * FROM talk_occ") == []
    assert _q("SELECT * FROM source_state WHERE name = 'talk'") == []


def test_indexer_never_calls_talk_refresh(tdir, monkeypatch):
    """결정 1 — 캐시를 짓는 것은 talk 타이머뿐이다. 색인기는 갱신도, 스캔 DB·잠금도 건드리지 않는다."""
    def boom(*_a, **_kw):
        raise AssertionError("색인기가 talk 캐시 갱신 길을 불렀다")
    for name in ("refresh", "connect", "acquire_lock", "_one"):
        monkeypatch.setattr(talk, name, boom)
    _write(tdir, os.path.join("proj", "s1.txt"), [("2026-10-30T01:00:00Z", "user", "갱신없는바늘")])
    res = sync_index()
    assert res["sources"]["talk"]["error"] is None
    assert len(_hits("갱신없는바늘")) == 1
    assert not os.path.exists(tdir / talk.SCAN_DB) and not os.path.exists(tdir / talk.LOCK_NAME)


def test_parse_line_moved_to_talk():
    assert talk.parse_line("2026-10-30T01:00:00Z\tuser\t말\t탭") == ("2026-10-30T01:00:00Z", "user", "말\t탭")
    assert talk.parse_line("깨진 줄") is None and talk.parse_line("a\tb\t") is None
