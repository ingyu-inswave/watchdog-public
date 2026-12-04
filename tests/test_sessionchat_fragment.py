"""이슈 화면 세션 대화 — 답 조각(이슈 #807 spec 7절)."""
import re

import pytest

import sessionchat
import sessionchat_data as sd
import tracker
import transcript_data as td
from helpers import fake_sessions

_LIVE = object()


@pytest.fixture(autouse=True)
def _kst():
    with sd.pinned_tz("Asia/Seoul"):
        yield


def _file(tmp_path, monkeypatch, rows, sid=sd.SID):
    d = tmp_path / "projects" / "-home-x"
    d.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("WATCHDOG_CLAUDE_PROJECTS", str(tmp_path / "projects"))
    (d / f"{sid}.jsonl").write_text(td.lines(rows))


def _chat(conn, iid, mid, text="내 글", mode="socket", fids=(), created=None):
    cid = tracker.add_session_chat(conn, iid, sd.SID, mid, mode, text, list(fids))
    if created:
        conn.execute("UPDATE issue_session_chat SET created=? WHERE id=?", (created, cid))
    return cid


def _frag(conn, iid, *, agents=_LIVE, stamp_in="", sid=sd.SID, now=None, registry=_LIVE):
    """등록부는 늘 넘긴다 — 기본은 그 세션의 idle 행 하나(기계의 진짜 등록부를 읽지 않는다)."""
    return sessionchat.render_fragment(
        conn, iid, sid, token="tok", agents=sd.live(status="idle") if agents is _LIVE else agents,
        agents_err="", stamp_in=stamp_in, registry=[sd.reg(status="idle")] if registry is _LIVE else registry,
        now=now or sd.NOW)


def _mark(mid, iid=None):
    return f"[관제소 이슈 #{iid or 7} 대화 {mid} · 사용자가 보냄 · 2026-09-30 11:30]"


def test_fragment_draws_items_in_file_order_with_my_text_from_the_table(conn, tmp_path, monkeypatch):
    iid = sd.issue_with_session(conn)
    _chat(conn, iid, "c1a2b3c4d", text="안녕 <b>")
    _file(tmp_path, monkeypatch, [td.user("프롬프트"), td.peer(_mark("c1a2b3c4d", iid) + "\n안녕 <b>"),
                                  td.tool_use("Bash"), td.tool_result(), td.answer("**답**")])
    code, html = _frag(conn, iid)
    assert code == 200
    p, m, t, a = (html.index(x) for x in ("발사 프롬프트 · 프롬프트", 'class="ln mine"', 'class="ln tool"',
                                          'class="ln say"'))
    assert p < m < t < a
    assert "안녕 &lt;b&gt;" in html and "<b>답</b>" in html and 'data-k="t:toolu_1"' in html
    assert 'data-block="idle"' in html and 'data-live="1"' in html and 'data-asked="1"' in html


def test_fragment_puts_unread_my_text_last_and_counts_old_text_first(conn, tmp_path, monkeypatch):
    """읽기 전 글은 마지막 턴 뒤에, 기록 꼬리보다 오래된 글은 하나씩 그리지 않고 개수로 접는다(설계 5.3)."""
    iid = sd.issue_with_session(conn)
    old = _chat(conn, iid, "m1", text="옛 우편", mode="session")
    conn.execute("UPDATE issue_session_chat SET created='2026-09-01T10:00:00' WHERE id=?", (old,))
    _chat(conn, iid, "c99999999", text="방금 보냄", created="2026-09-25T20:30:05")
    _file(tmp_path, monkeypatch, [td.answer("답", ts="2026-09-25T11:00:00.000Z")])
    _, html = _frag(conn, iid)
    assert html.index("옛 글 1건은 전체 기록에서") < html.index("답") < html.index("방금 보냄")
    assert "옛 우편" not in html and "<time>20:30:05</time>" in html and "관제소가 세션에 넘기는 중" in html


def test_fragment_same_stamp_is_304(conn, tmp_path, monkeypatch):
    iid = sd.issue_with_session(conn)
    _file(tmp_path, monkeypatch, [td.answer("답")])
    code, html = _frag(conn, iid)
    st = html.split('data-stamp="')[1].split('"')[0]
    assert st.startswith("idle|")
    assert _frag(conn, iid, stamp_in=st) == (304, "")
    assert _frag(conn, iid, stamp_in="0:0:idle")[0] == 200


def test_fragment_stamp_breaks_on_a_new_chat_row_or_a_state_change(conn, tmp_path, monkeypatch):
    """파일이 안 바뀌어도 방금 보낸 글이나 state 가 바뀌면 304 가 아니다."""
    iid = sd.issue_with_session(conn)
    _file(tmp_path, monkeypatch, [td.answer("답")])
    _, html = _frag(conn, iid)
    st = html.split('data-stamp="')[1].split('"')[0]
    assert _frag(conn, iid, stamp_in=st) == (304, "")
    _chat(conn, iid, "c1a2b3c4d", text="새 글")
    code, html2 = _frag(conn, iid, stamp_in=st)
    assert code == 200 and "새 글" in html2
    st2 = html2.split('data-stamp="')[1].split('"')[0]
    assert _frag(conn, iid, stamp_in=st2) == (304, "")
    blocked = sd.live(status="idle", state="blocked")
    assert _frag(conn, iid, stamp_in=st2, agents=blocked)[0] == 200


@pytest.mark.parametrize("rows, status, state, want, text", [
    ([td.answer("x")], None, "", "gone", sessionchat.NOW_TEXT["gone"]),
    ([td.info(td.HELD)], "idle", "working", "held", sessionchat.NOW_TEXT["held"]),
    ([td.tool_use("AskUserQuestion", "q", {"questions": [{"question": "A 나 B?"}]})], "waiting", "blocked", "card",
     "질문 카드 · A 나 B?"),
    ([td.tool_use("Bash")], "waiting", "blocked", "perm_term", sessionchat.NOW_TEXT["perm_term"]),  # perm_ask 행이 없다
    ([td.answer("x")], "busy", "working", "busy", sessionchat.NOW_TEXT["busy"]),
    ([td.answer("질문?")], "idle", "blocked", "ask", sessionchat.NOW_TEXT["ask"])])
def test_fragment_now_line_kind_and_text(conn, tmp_path, monkeypatch, rows, status, state, want, text):
    """`data-block` 은 지금 줄의 종류(`transcript.now_line`)이고, 붙박이 자리(`.sc-mid`)가 그 종류의 글을 그린다 —
    질문 카드는 지금 줄 대신 카드다."""
    iid = sd.issue_with_session(conn)
    _file(tmp_path, monkeypatch, rows)
    agents = {} if status is None else sd.live(status=status, state=state)
    _, html = _frag(conn, iid, agents=agents, registry=[] if status is None else [sd.reg(status=status)])
    assert f'data-block="{want}"' in html
    mid = html[html.index('class="sc-mid"'):]
    assert text in mid
    if want != "card":
        assert f'class="now" role="status" aria-live="polite" data-kind="{want}"' in mid


def test_fragment_unasked_list_keeps_file_judgement_only(conn, tmp_path, monkeypatch):
    iid = sd.issue_with_session(conn)
    _file(tmp_path, monkeypatch, [td.tool_use("AskUserQuestion", "q")])
    _, html = sessionchat.render_fragment(conn, iid, sd.SID, token="tok", agents=None, agents_err="ssh 실패",
                                          registry=[sd.reg(status="waiting")], now=sd.NOW)
    assert 'data-asked="0"' in html and 'data-block="card"' in html and 'title="원문: ssh 실패"' in html
    assert "세션 상태를 못 물어봤다" in html and "세션이 끝났다는 뜻이 아니다" in html


def test_fragment_without_a_file_says_so_and_keeps_my_text(conn, tmp_path, monkeypatch):
    iid = sd.issue_with_session(conn)
    _chat(conn, iid, "c1a2b3c4d", text="내 글")
    monkeypatch.setenv("WATCHDOG_CLAUDE_PROJECTS", str(tmp_path / "none"))
    code, html = _frag(conn, iid)
    assert code == 200 and "아직 기록이 없다" in html and "내 글" in html
    assert 'data-stamp="idle|' in html


def test_fragment_shows_every_answer_of_the_last_turn_without_a_cap(conn, tmp_path, monkeypatch):
    """8건 상한(`SHOW_MAX`)을 걷었다 — 접기는 턴 묶음이 맡는다. uuid 없는 글도 열쇠가 겹치지 않는다."""
    iid = sd.issue_with_session(conn)
    _file(tmp_path, monkeypatch, [td.answer(f"답 {i}\n본문") for i in range(10)])
    _, html = _frag(conn, iid)
    assert html.count('class="ln say"') == 10 and "답 0" in html and "<details" not in html
    keys = re.findall(r'data-k="([^"]+)"', html)
    assert len(keys) == len(set(keys))


def test_fragment_draws_thumbnails_and_escapes(conn, tmp_path, monkeypatch):
    import issue_file
    iid = sd.issue_with_session(conn)
    fid = issue_file.save(conn, iid, "a.png", sd.PNG)
    _chat(conn, iid, "c1a2b3c4d", text="<script>", fids=[fid])
    _file(tmp_path, monkeypatch, [td.peer(_mark("c1a2b3c4d", iid) + "\n<script>")])
    _, html = _frag(conn, iid)
    assert f'src="/issues/{iid}/file/{fid}/img"' in html and "&lt;script&gt;" in html


def test_fragment_draws_non_image_attachment_as_download_link(conn, tmp_path, monkeypatch):
    """이미지가 아닌 첨부(이슈 #2022)는 깨진 썸네일이 아니라 이름 달린 내려받기 링크다."""
    import issue_file
    iid = sd.issue_with_session(conn)
    img = issue_file.save(conn, iid, "a.png", sd.PNG)
    log = issue_file.save(conn, iid, "<s>.log", b"ERROR\n")
    _chat(conn, iid, "c1a2b3c4d", text="둘", fids=[img, log])
    _file(tmp_path, monkeypatch, [td.peer(_mark("c1a2b3c4d", iid) + "\n둘")])
    _, html = _frag(conn, iid)
    assert f'src="/issues/{iid}/file/{img}/img"' in html
    assert f'src="/issues/{iid}/file/{log}/img"' not in html
    assert f'href="/issues/{iid}/file/{log}" download' in html and "&lt;s&gt;.log" in html


def test_fragment_draws_deleted_attachment_as_text_not_thumbnail(conn, tmp_path, monkeypatch):
    """첨부 행이 지워진 글(이슈 #2029)은 깨진 썸네일이 아니라 「지워진 파일」 글 칸이다 — 링크도 걸지 않는다."""
    import issue_file
    iid = sd.issue_with_session(conn)
    img = issue_file.save(conn, iid, "a.png", sd.PNG)
    gone = issue_file.save(conn, iid, "b.png", sd.PNG)
    _chat(conn, iid, "c1a2b3c4d", text="둘", fids=[img, gone])
    issue_file.delete(conn, iid, gone)
    _file(tmp_path, monkeypatch, [td.peer(_mark("c1a2b3c4d", iid) + "\n둘")])
    _, html = _frag(conn, iid)
    assert f'src="/issues/{iid}/file/{img}/img"' in html
    assert f"/issues/{iid}/file/{gone}" not in html
    assert html.count("지워진 파일") == 1


def test_fragment_404_for_a_session_of_another_issue(conn):
    iid = sd.issue_with_session(conn)
    other = "22222222-2222-4333-8444-555555555555"
    assert _frag(conn, iid, sid=other) == (404, "")


def test_fragment_head_has_the_full_transcript_link_and_sent_window(conn, tmp_path, monkeypatch):
    fake_sessions(monkeypatch)   # 세션 제공자 대역 — 관제소 레인엔 개인 mangru 가 없다
    iid = sd.issue_with_session(conn)
    _chat(conn, iid, "c1a2b3c4d", created="2026-09-25T20:30:05")
    _file(tmp_path, monkeypatch, [])
    _, html = _frag(conn, iid, now=sd.NOW + 30)
    assert f'href="/ai/s/claude-code/{sd.SID}"' in html and 'data-sent="30"' in html


def test_fragment_head_without_session_provider_has_no_transcript_link(conn, tmp_path,
                                                                      monkeypatch):
    """세션 제공자가 없으면(mangru 를 끈 설치) 「전체 기록」 링크를 안 낸다 — 없는 화면으로
    가는 404 링크 대신 링크 없음이다. 머리 칸은 그대로 선다."""
    from helpers import no_sessions
    no_sessions(monkeypatch)
    iid = sd.issue_with_session(conn)
    _file(tmp_path, monkeypatch, [])
    _, html = _frag(conn, iid)
    assert "/ai/s/" not in html and "전체 기록" not in html
    assert 'class="sc-headx" data-k="head"' in html
