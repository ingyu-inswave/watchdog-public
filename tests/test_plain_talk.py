"""일반 대화의 대화 면(이슈 #20544 판 1 Task 8) — 이슈 대화 면(`talkview`)을 같이 쓰되 머리·메뉴·이력·지금 줄이 갈린다.

보통 이슈의 대화 면은 한 글자도 안 바뀐다: `tests/fixtures/plain_talk_ordinary.txt` 가 갈래를 넣기 전 출력이다. 대화 면의 마크업을
일부러 고쳤으면 `PLAIN_TALK_WRITE=1` 로 이 시험을 한 번 돌려 다시 적는다."""
import os
import pathlib
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402

import commits  # noqa: E402
import plainchat  # noqa: E402
import repos  # noqa: E402
import sessionchat  # noqa: E402
import talk_data as tk  # noqa: E402
import talkflow  # noqa: E402
import talkview  # noqa: E402
import tracker  # noqa: E402
import transcript_data as td  # noqa: E402
import ui  # noqa: E402

GOLDEN = pathlib.Path(__file__).parent / "fixtures" / "plain_talk_ordinary.txt"
TEXT = "멈춘 세션들이 /tmp 사용하고 있을 수 있을까?"
LOGS = ("[발사 옵션] opus·high — 새 대화", "[요청 발사] opus·high", "[대화] 세션 a ← 글 9자, 이미지 0장 (cffffffff, socket)",
        "[인계 잠금] relay — a → b", "[워크트리 정리] 빈 자리", "[커밋 기록] 1건")
STAY = ("[요청 발사 실패] 폴더를 못 믿는다", "[대화] 전달 실패 — 소켓", "사람이 멈췄다", "보통 기록")


@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    monkeypatch.setattr(commits, "discover", lambda i: ([], ""))


def _norm(html):
    """스크립트·스타일을 빼고 시각처럼 돌릴 때마다 다른 글자를 지운다. 에셋 주소의 내용 해시도 지운다 — 마크업은 그대로인데
    css 를 고칠 때마다 바뀐다(이슈 #20563)."""
    html = re.sub(r"<(script|style)\b.*?</\1>", "", html, flags=re.S)
    for pat, to in ((r'(/assets/[\w-]+)\.[0-9a-f]{12}\.(css|js)"', r'\1.<판>.\2"'),
                    (r'data-(stamp|h)="[^"]*"', r'data-\1=""'), (r"\d{4}-\d\d-\d\d(T[\d:.]+Z?)?", "<날>"),
                    (r"\d\d:\d\d(:\d\d)?", "<때>"), (r"\d{10,}", "<수>"), (r'data-sent="\d+"', 'data-sent=""'),
                    (r"\b\d\d-\d\d\b", "<날>"), (r"단축키 g 다음 \S", "단축키")):
        html = re.sub(pat, to, html)
    return html.replace("><", ">\n<")


def _fill(conn, iid, tmp_path, monkeypatch, first=TEXT):
    """대화와 보통 이슈에 같은 내용 — 회차 하나, 기록 줄, 첫 글과 답 하나."""
    sid, bg = tk.session(conn, iid, 0, n=1)
    for i, t in enumerate(LOGS + STAY):
        tk.log(conn, iid, 2 + i, t)
    tk.transcript(tmp_path, monkeypatch, sid, [td.turn_user(first, "p1", ts=tk.z(1)), td.answer("찾지 못했다.", ts=tk.z(53))])
    return sid


def _page(iid):
    code, h = talkview.render_page("tok", iid, agents={}, registry=())
    assert code == 200
    return re.sub(r"<(script|style)\b.*?</\1>", "", h, flags=re.S)


def _flow(conn, iid, **kw):
    code, h = talkview.render_flow(conn, iid, sid="", frm=tk.loc(-60), token="tok", agents={}, registry=kw.pop("registry", ()),
                                   now=tk.T0 + 3600, **kw)
    assert code == 200
    return h


def test_ordinary_issue_is_unchanged_to_the_letter(tmp_path, monkeypatch):
    import chatsched_view
    monkeypatch.setattr(chatsched_view, "sched_rows", lambda *a, **k: "")     # 「오늘 18:00」 줄은 지금 시각이 정한다
    conn = tracker.connect()
    iid = tracker.create(conn, "보통 이슈", body="본문", size="S", tags="repo:none")
    conn.execute("UPDATE issue SET created=? WHERE id=?", (tk.loc(-5), iid))
    conn.commit()
    _fill(conn, iid, tmp_path, monkeypatch)
    page = _page(iid)
    page = page[page.index('<div id="sessionchat"'):]
    got = _norm(page) + "\n=== 흐름 ===\n" + _norm(_flow(conn, iid)) + "\n"
    if os.environ.get("PLAIN_TALK_WRITE"):
        GOLDEN.write_text(got, encoding="utf-8")
    assert got == GOLDEN.read_text(encoding="utf-8")


def _chat(conn, tmp_path, monkeypatch, *, repo=repos.NO_REPO, first=None):
    iid, _new = plainchat.create(conn, TEXT, repo=repo, nonce="")
    conn.execute("UPDATE issue SET created=? WHERE id=?", (tk.loc(-5), iid))
    conn.commit()
    sid = _fill(conn, iid, tmp_path, monkeypatch, first=first if first is not None else TEXT + plainchat.tail(iid))
    return iid, sid


# ── 머리, ⋮ 메뉴, 서랍 ─────────────────────────────────────────────────────────

def _raw(iid, iwin):
    ui.set_iwin(iwin)
    try:
        return talkview.render_page("tok", iid, agents={}, registry=())[1]
    finally:
        ui.set_iwin(False)


def _shell_css(h):
    return ui.shell_asset(re.search(r'/assets/([^"/]*shell\.[0-9a-f]{12}\.css)"', h)[1])[0].decode()


def test_only_the_chat_column_moves_the_phone_threshold(tmp_path, monkeypatch):
    """대화 목록 옆 칸(`wdiw=1` 이고 일반 대화)의 문서만 폰 문턱이 519 다 — 1280 창의 칸은 624 라 767 이면 폰 꼴로 선다."""
    conn = tracker.connect()
    iid, _sid = _chat(conn, tmp_path, monkeypatch)
    other = tracker.create(conn, "보통 이슈", body="본문", size="S")
    old, new, touch = "(max-width:767px)", "(max-width:519px)", "(max-width:1179px) and (pointer:coarse)"
    plain = [_raw(iid, False), _raw(other, True), _raw(other, False)]     # 폰·따로 연 대화, 이슈 창 속 보통 이슈, 보통 이슈
    for h in plain:
        assert new not in h and "min-width:520px" not in h and "/assets/col-" not in h and old in h
        assert new not in _shell_css(h) and _shell_css(h) == ui.css_with_base(ui.base())
    col = _raw(iid, True)
    css = _shell_css(col)
    for t in (col, css):
        assert old not in t and "(min-width:768px)" not in t and new in t and touch in t
    with monkeypatch.context() as m:
        m.setattr(ui, "col_doc", str)
        was = _raw(iid, True)                                             # 옮기기 전 같은 문서 — 다른 질의는 수까지 같다
    assert (col.count(touch), col.count("@media")) == (was.count(touch), was.count("@media")) and css.count(touch) == ui.SHELL_CSS.count(touch)
    assert ui.col_css(ui.TALK_CSS) in col.replace(f"url({ui.base()}/assets/", "url(/assets/")
    assert f"{touch},{new}" in re.search(r"var phone = talk[^;]*;", col)[0]                    # JS 의 문턱도 같이 옮긴다
    # 바깥 파일로 싣는 스크립트는 안 옮긴다 — 그 안에 폰 문턱이 생기면 여기서 진다
    for name in re.findall(r'<script src="[^"]*/assets/([^"/]+)"', col):
        assert not ui._COL_RE.search(ui.shell_asset(name)[0].decode()), name


def test_column_css_is_served_by_name_and_never_stacks():
    name = ui.SHELL_CSS_URL.rsplit("/", 1)[1]
    got = ui.shell_asset(ui._COL_PFX + name)
    assert got[0].decode() == ui.col_css(ui.shell_asset(name)[0].decode()) and got[1].startswith("text/css")
    assert ui.shell_asset(ui._COL_PFX * 2 + name) is None and ui.shell_asset(ui._COL_PFX + "none.css") is None


def test_is_plain_only_while_the_row_is_a_chat():
    assert talkview.is_plain({"kind": "chat"})
    assert not talkview.is_plain({"kind": "normal"}) and not talkview.is_plain(None)


def test_head_names_the_folder_and_never_the_number(tmp_path, monkeypatch):
    conn = tracker.connect()
    iid, _sid = _chat(conn, tmp_path, monkeypatch)
    page = _page(iid)
    body = page[page.index('<div id="sessionchat"'):]
    head = body[body.index('<header class="hd">'):body.index("</header>")]
    assert "chat_bubble" in head and repos.NO_REPO_NAME in head and f"#{iid}" not in head
    assert '<nav class="faces"' not in body and "data-bp-open" not in body and "tk-bodypop" not in body
    assert f'href="{plainchat.PATH}"' in head                    # 폰 ‹ 는 대화 목록으로
    assert body.count(f"#{iid}") == 1                            # ⋮ 메뉴 끝 한 줄뿐이다
    assert talkview.PLAIN_NUM.format(iid=iid) in body
    assert f"<title>#{iid}" not in page and f'data-stage-sub="#{iid}"' not in page
    other = tracker.create(conn, "보통 이슈", body="본문", size="S")
    page = _page(other)
    assert f'<span class="tk-id">#{other}</span>' in page and '<nav class="faces"' in page and "data-place" not in page


def test_place_names_the_repo_folder(monkeypatch):
    conn = tracker.connect()
    monkeypatch.setattr(repos, "names", lambda c: {"watchdog": "관제소"})
    iid, _new = plainchat.create(conn, TEXT, repo="watchdog", nonce="")
    assert talkview.plain_place(conn, tracker.get(conn, iid)) == "관제소 폴더"
    iid, _new = plainchat.create(conn, TEXT, repo=repos.NO_REPO, nonce="")
    assert talkview.plain_place(conn, tracker.get(conn, iid)) == repos.NO_REPO_NAME


def test_menu_has_the_chat_lines_and_no_issue_lines(tmp_path, monkeypatch):
    conn = tracker.connect()
    iid, _sid = _chat(conn, tmp_path, monkeypatch)
    page = _page(iid)
    menu = page[page.index('<div class="tk-menu"'):]
    menu = menu[:menu.index("<div class=\"sc-body\"")]
    ops = re.findall(r'data-pc-op="(\w+)" data-pc-url="([^"]+)"', menu)
    assert [o for o, _u in ops] == ["pin", "rename", "promote", "archive", "delete", "place"]        # 보관은 맨 위 묶음(이슈 #20618), 지우기는 숨어 있다
    assert all(u == f"/talk/{iid}/{o}" for o, u in ops)
    for name in ("고정", "이름 바꾸기", "이슈로 바꾸기", "보관", "다른 폴더에서 새로 시작", "모델 바꾸기", "새 세션으로 넘어가기", "세션 끄기"):
        assert f'<span class="l">{name}</span>' in menu
    assert "이슈 정보" not in menu and "이슈 고정" not in menu and "add_task" in menu and 'data-act="pin"' not in menu
    plainchat.pin(conn, iid, True)
    conn.execute("UPDATE plain_chat SET archived_at=? WHERE issue_id=?", (tk.loc(0), iid))
    conn.commit()
    ops = re.findall(r'data-pc-op="(\w+)"', _page(iid))
    assert re.search(r'data-pc-op="delete"[^>]*', page)[0] and re.search(r'hidden data-pc-op="delete"', page) and not re.search(r'hidden data-pc-op="delete"', _page(iid))
    assert "unpin" in ops and "unarchive" in ops and "pin" not in ops and "archive" not in ops


def test_drawer_info_tile_turns_the_chat_into_an_issue(tmp_path, monkeypatch):
    conn = tracker.connect()
    iid, _sid = _chat(conn, tmp_path, monkeypatch)
    page = _page(iid)
    tile = re.search(r'<button type="button" class="tk-dt" data-d="info"[^>]*>.*?</button>', page)[0]
    assert f'data-pc-op="promote" data-pc-url="/talk/{iid}/promote"' in tile and "이슈로 바꾸기" in tile and "add_task" in tile
    assert 'data-d="sid" hidden' in page                        # 회차가 하나면 받는 세션 칸이 없다
    tk.session(conn, iid, 100, n=2)
    assert 'data-d="sid" hidden' not in _page(iid)


# ── 첫 글, 이력 접기, 지금 줄 ──────────────────────────────────────────────────

def _first(h):
    return re.search(r'<div class="ln mine" data-k="m:first".*?</time></div>', h, re.S)[0]


def test_first_text_is_my_bubble_without_the_console_tail(tmp_path, monkeypatch):
    conn = tracker.connect()
    iid, _sid = _chat(conn, tmp_path, monkeypatch)
    h = _flow(conn, iid)
    assert f'<div class="txt">{TEXT}</div>' in _first(h) and 'class="lad"' not in _first(h)
    assert plainchat.TAIL_HEAD not in h and "관제소 안내" not in h and talkflow.PROMPT_HEAD not in h and "talk-to-issue" not in h
    assert h.count('data-k="m:first') == 1
    assert h.index('class="seam"') < h.index('data-k="m:first') < h.index("찾지 못했다.")


def test_first_text_keeps_its_files_in_the_bubble(tmp_path, monkeypatch):
    import issue_file
    conn = tracker.connect()
    iid, _new = plainchat.create(conn, TEXT, repo=repos.NO_REPO, nonce="")
    fid = issue_file.save(conn, iid, "로그.txt", b"abc")
    conn.execute("UPDATE issue SET created=? WHERE id=?", (tk.loc(-5), iid))
    conn.commit()
    h = _flow(conn, iid)                                          # 기록이 아직 없다 — 본문에서 세운다(계획 D3)
    assert TEXT in _first(h) and "로그.txt" in _first(h) and 'data-kind="attach"' not in h
    _fill(conn, iid, tmp_path, monkeypatch, first=plainchat._first_prompt(conn, tracker.get(conn, iid)) + plainchat.tail(iid))
    h = _flow(conn, iid)
    assert TEXT in _first(h) and "로그.txt" in _first(h) and 'data-kind="attach"' not in h and "형식을 확인하고" not in h
    assert h.count('data-k="m:first') == 1


def test_console_wake_prompt_stays_folded(tmp_path, monkeypatch):
    conn = tracker.connect()
    iid, _new = plainchat.create(conn, TEXT, repo=repos.NO_REPO, nonce="")
    _fill(conn, iid, tmp_path, monkeypatch, first=plainchat.wake_prompt(tracker.get(conn, iid)) + plainchat.tail(iid))
    h = _flow(conn, iid)
    assert talkflow.PROMPT_HEAD + plainchat.WAKE_HEAD in h and plainchat.TAIL_HEAD not in h


def test_read_prompt_leaves_other_prompts_alone():
    assert plainchat.read_prompt(TEXT) is None and plainchat.read_prompt("") is None
    assert plainchat.read_prompt(f"앞 글 {plainchat.TAIL_HEAD} 는 줄머리가 아니다") is None
    assert plainchat.read_prompt(f"\n-x\n\n{plainchat.TAIL_HEAD}\n1. …") == ("-x", [], True)


def test_read_prompt_keeps_a_human_line_that_looks_like_the_tail():
    """꼬리는 늘 맨 끝에 붙는다 — 사람 글 속의 같은 줄에서 자르지 않는다."""
    said = f"이 줄이 뭐야?\n{plainchat.TAIL_HEAD}\n뒤 글"
    assert plainchat.read_prompt(said + plainchat.tail(7)) == (said, [], True)


MID = "c1234abcd"


@pytest.mark.parametrize("mode", ["socket", "resume"])
def test_follow_up_text_is_my_bubble(tmp_path, monkeypatch, mode):
    """둘째 사람 글은 실제 보내기의 표지 머리 줄(`sessionchat.chat_body`)로 온다 — 「내 글」이고 「발사 글」로 접히지 않는다."""
    conn = tracker.connect()
    iid, sid = _chat(conn, tmp_path, monkeypatch)
    two = "그 파일을 누가 읽어?"
    tk.chat(conn, iid, 70, sid, MID, two, mode=mode)
    tk.transcript(tmp_path, monkeypatch, sid, [
        td.turn_user(TEXT + plainchat.tail(iid), "p1", ts=tk.z(1)), td.answer("찾지 못했다.", ts=tk.z(53)), td.turn_end(ts=tk.z(54), uuid="e1"),
        td.turn_user(sessionchat.chat_body(iid, MID, two, []), "p2", ts=tk.z(75)), td.answer("서버 하나다.", ts=tk.z(80))])
    h = _flow(conn, iid)
    assert re.findall(r'class="ln mine" data-k="([^"]+)"', h) == ["m:first", f"m:{MID}"]
    mine = h[h.index(f'data-k="m:{MID}"'):h.index("서버 하나다.")]
    assert "내 글" in mine and f'<div class="txt">{two}</div>' in mine and f"대화 {MID}" not in h
    assert talkflow.PROMPT_HEAD not in h


def test_html_in_title_first_text_and_answer_is_escaped(tmp_path, monkeypatch):
    conn = tracker.connect()
    bad = '<img src=x onerror=alert(1)> "따옴표" & <b>굵게</b>'
    iid, sid = _chat(conn, tmp_path, monkeypatch)
    conn.execute("UPDATE issue SET title=? WHERE id=?", (bad, iid))
    conn.commit()
    tk.transcript(tmp_path, monkeypatch, sid, [td.turn_user(bad + plainchat.tail(iid), "p1", ts=tk.z(1)), td.answer(bad, ts=tk.z(53)),
                                               td.turn_end(ts=tk.z(54), uuid="e1")])
    page, h = _page(iid), _flow(conn, iid)
    for t in (page, h):
        assert "<img src=x" not in t and "<b>굵게</b>" not in t and "&lt;img src=x" in t
    assert "&lt;img src=x" in _first(h) and h.count("&lt;img src=x") >= 2      # 첫 글과 답


def test_chat_turned_into_an_issue_keeps_the_bubble_and_gets_the_issue_face(tmp_path, monkeypatch):
    conn = tracker.connect()
    iid, _sid = _chat(conn, tmp_path, monkeypatch)
    plainchat.promote(conn, iid, "이슈가 된 것")
    page, h = _page(iid), _flow(conn, iid)
    assert f'<span class="tk-id">#{iid}</span>' in page and '<nav class="faces"' in page and "이슈 정보" in page
    assert "data-pc-op" not in page and TEXT in _first(h) and plainchat.TAIL_HEAD not in h


def test_console_logs_fold_into_one_past_line(tmp_path, monkeypatch):
    conn = tracker.connect()
    iid, _sid = _chat(conn, tmp_path, monkeypatch)
    h = _flow(conn, iid)
    lines = re.findall(r'<div class="ln hist"[^>]*data-kind="(\w+)"', h)
    assert lines.count("past") == 1 and "create" not in lines and lines.count("log") == len(STAY)
    assert f"<summary>지난 기록 {len(LOGS) + 2}</summary>" in h        # 등록과 회차 끝이 더 든다
    past = re.search(r'<div class="ln hist"[^>]*data-kind="past".*?</details>', h, re.S)[0]
    assert all(t.split("—")[0].split("←")[0].strip() in past for t in LOGS)
    assert not any(t in past for t in STAY) and all(t in h for t in STAY)


def test_first_seam_says_when_where_and_which_model(tmp_path, monkeypatch):
    conn = tracker.connect()
    iid, _sid = _chat(conn, tmp_path, monkeypatch)
    at = tk.loc(0)
    assert f'<span class="t">{at[5:10]} {at[11:16]} 시작 · {repos.NO_REPO_NAME} · Opus</span>' in _flow(conn, iid)
    h = _flow(conn, iid)
    assert "여기가 첫 기록이다" not in h and '<span class="who">세션</span>' in h and "세션 · 1회차" not in h
    conn.execute("UPDATE issue_session SET model='' WHERE issue_id=?", (iid,))
    conn.commit()
    assert f"시작 · {repos.NO_REPO_NAME}</span>" in _flow(conn, iid)


def _now(h):
    return re.sub(r"<[^>]+>", " ", re.search(r'<div class="now".*?</div>', h, re.S)[0]).split()


def test_rest_line_says_answer_done_or_stopped(tmp_path, monkeypatch):
    conn = tracker.connect()
    iid, sid = _chat(conn, tmp_path, monkeypatch)
    h = _flow(conn, iid)
    assert " ".join(_now(h)) == "답을 마침 글을 보내면 이어진다"
    assert '<div class="now" data-kind="idle" data-rest="done">' in h      # 폰에서도 이 줄만은 남는다(`web/talk.css` 의 폰 지금 줄 규칙)
    assert 'data-word="답을 마침"' in h and "꺼졌다" not in h and "세션이 끝났다" not in h and "종료됨" not in h[:h.index('class="sc-sheetx"')].split('class="sc-subx"')[0]
    first = TEXT + plainchat.tail(iid)
    stop = {"type": "user", "timestamp": tk.z(60), "uuid": "u-stop", "message": {"role": "user", "content": "[Request interrupted by user]"}}
    tk.transcript(tmp_path, monkeypatch, sid, [td.turn_user(first, "p1", ts=tk.z(1)), td.answer("찾는 중", ts=tk.z(53)), stop])
    h = _flow(conn, iid)
    assert " ".join(_now(h)) == "stop_circle 멈춤 글을 보내면 이어 간다" and 'data-word="멈춤"' in h


def test_round_chip_only_when_there_are_two(tmp_path, monkeypatch):
    conn = tracker.connect()
    iid, _sid = _chat(conn, tmp_path, monkeypatch)
    assert 'class="tk-who"' not in _flow(conn, iid)
    tk.session(conn, iid, 100, n=2)
    assert 'class="tk-who"' in _flow(conn, iid)


# ── 이슈 화면 쪽 ───────────────────────────────────────────────────────────────

def test_issue_detail_marks_the_chat_and_saving_the_form_keeps_the_kind(tmp_path, monkeypatch):
    import issues
    conn = tracker.connect()
    iid, _new = plainchat.create(conn, TEXT, repo=repos.NO_REPO, nonce="")
    page = issues.render_issue_detail("tok", iid)
    page = page if isinstance(page, str) else page[1]
    note = page[page.index('<div class="scforeign"'):]
    assert "<b>대화</b>" in note[:300] and f'href="/talk/{iid}"' in note[:600]
    kinds = re.findall(r'<select name="kind".*?</select>', page, re.S)
    assert kinds and all(re.findall(r'value="(\w+)"', k) == ["chat"] for k in kinds)
    prio = tracker.get(conn, iid)["prio"]
    issues.handle_update(iid, {"title": ["새 이름"], "kind": ["chat"], "body": [TEXT], "state": ["open"], "prio": [prio]})
    row = tracker.get(conn, iid)
    assert row["kind"] == "chat" and row["title"] == "새 이름"
    other = tracker.create(conn, "보통 이슈", body="본문", size="S")
    page = issues.render_issue_detail("tok", other)
    page = page if isinstance(page, str) else page[1]
    assert "이슈가 아니다" not in page and 'value="chat"' not in page


def test_chat_whose_session_has_no_record_yet_is_still_starting(tmp_path, monkeypatch):
    """세션 행은 섰는데 CLI 가 아직 기록을 안 지은 1초 — 이슈의 「새 회차 띄우기」가 아니라 첫 세션을 띄우는 중과 같은 꼴이다."""
    monkeypatch.setenv("WATCHDOG_CLAUDE_PROJECTS", str(tmp_path / "empty"))
    conn = tracker.connect()
    iid, _new = plainchat.create(conn, TEXT, repo=repos.NO_REPO, nonce="")
    plainchat._set(conn, iid, turn="work", turn_at=plainchat._ts())
    boot = _flow(conn, iid)
    sid, _bg = tk.session(conn, iid, 0, n=1)
    h, page = _flow(conn, iid), _page(iid)
    for x in (boot, h):
        assert 'data-lock=""' in x and 'data-card="boot"' in x and TEXT in x
    assert "새 회차" not in h + page and "보관 기간" not in h + page
    tk.transcript(tmp_path, monkeypatch, sid, [td.turn_user(TEXT, "p1", ts=tk.z(1)), td.answer("답", ts=tk.z(2)), td.turn_end(ts=tk.z(3))])
    assert 'data-card=""' in _flow(conn, iid)
    other = tracker.create(conn, "보통 이슈", size="S", tags="repo:none")
    tk.session(conn, other, 0, n=2)
    assert "보내면 2회차가 새로 뜬다" in _flow(conn, other) and "보내면 2회차가 새로 뜬다" in _page(other)      # 이슈는 회차를 말한다(이슈 #20808)
    conn.close()


def test_a_chat_stopped_by_the_limit_does_not_count_rounds_in_its_composer(tmp_path, monkeypatch):
    limit = {"type": "assistant", "isApiErrorMessage": True, "timestamp": tk.z(60), "message": {
        "role": "assistant", "content": [{"type": "text", "text": "You've hit your session limit · resets 3pm"}]}}
    conn = tracker.connect()
    iid, _new = plainchat.create(conn, TEXT, repo=repos.NO_REPO, nonce="")
    sid, _bg = tk.session(conn, iid, 0, n=1)
    tk.transcript(tmp_path, monkeypatch, sid, [td.turn_user(TEXT, "p1", ts=tk.z(1)), limit])
    h = _flow(conn, iid)
    ph = re.findall(r'data-ph(?:-n)?="([^"]*)"', h)
    assert len(ph) == 2 and all(ph) and "회차" not in "".join(ph), ph
    conn.close()


def test_update_never_moves_a_row_across_the_chat_line():
    """대화와 이슈를 오가는 길은 `plainchat` 의 바꾸기와 되돌리기뿐이다 — 묵은 편집 폼(대화일 때 연 것, 되돌리기 전에 연 것)과 종류를 빼고 온
    요청이 이슈를 목록에서 지우거나 대화를 몰래 이슈로 만들지 않는다. 그 폼의 다른 칸은 저장되고 크기도 안 지워진다."""
    import issues
    conn = tracker.connect()
    iid, _ = plainchat.create(conn, "배포 로그 봐 줘", repo="none", nonce="")
    assert tracker.update(conn, iid, kind="normal", prio="high")
    assert (tracker.get(conn, iid)["kind"], tracker.get(conn, iid)["prio"]) == ("chat", "high")
    assert not tracker.update(conn, iid, kind="normal")
    form = {"title": ["묵은 폼"], "body": ["글"], "state": ["open"], "prio": ["normal"], "size": [""], "owner": ["me"]}
    assert issues.handle_update(iid, form)[0] in (200, 303) and tracker.get(conn, iid)["kind"] == "chat"      # 종류 칸이 없는 폼은 normal 로 읽힌다
    plainchat.promote(conn, iid, "배포 로그 정리")
    assert issues.handle_update(iid, {**form, "kind": ["chat"]})[0] in (200, 303)
    row = tracker.get(conn, iid)
    assert (row["kind"], row["size"], row["title"]) == ("normal", "M", "묵은 폼")
    assert conn.execute("SELECT count(*) FROM issue_task WHERE id=?", (iid,)).fetchone()[0] == 1
    assert tracker.update(conn, iid, kind="urgent") and tracker.get(conn, iid)["kind"] == "urgent"      # 이슈끼리는 앞과 같다
    plain = tracker.create(conn, "보통 이슈", size="S")
    assert not tracker.update(conn, plain, kind="chat") and tracker.get(conn, plain)["kind"] == "normal"
    conn.close()


def test_recent_events_and_human_todos_have_no_chat(conn):
    iid, _new = plainchat.create(conn, TEXT, repo=repos.NO_REPO, nonce="")
    other = tracker.create(conn, "보통 이슈", size="S")
    for i in (iid, other):
        tracker.add_event(conn, "report", i)
        tracker.add_todos(conn, i, 0, [("확인", f"할 일 {i}")])
    tracker.add_event(conn, "report", None)
    assert [e["issue_id"] for e in tracker.events(conn, kinds=("report",))] == [None, other]
    assert tracker.closed_daily(conn, 1)[0][1] == 2
    assert [t["issue_id"] for t in tracker.open_todos(conn)] == [other] and tracker.open_todo_count(conn) == 1
    assert tracker.open_todo_count(conn, older_than="9999") == 1
    plainchat.promote(conn, iid, "이슈가 된 것")                     # 이슈가 되면 이슈의 일이다
    assert len(tracker.events(conn, kinds=("report",))) == 3 and tracker.open_todo_count(conn) == 2


def test_session_row_of_a_chat_links_to_the_chat_by_name():
    import sessionlist
    base = {"iid": 7, "title": TEXT, "n": 1, "gen": 1, "key": "0000000a"}
    src = {"chat": True, **base}
    assert sessionlist._head_html(src) == f'<a href="/talk/7">{TEXT}</a>'
    assert sessionlist._head_html({"chat": False, **base}) == f'<a href="/issues/7">#7</a> {TEXT}'
    assert "이슈 없음" in sessionlist._head_html({**base, "iid": None})


def test_usage_screen_calls_a_chat_by_its_name(conn):
    import types

    import usage_page
    import usagewin
    iid, _new = plainchat.create(conn, TEXT, repo=repos.NO_REPO, nonce="")
    other = tracker.create(conn, "보통 이슈", size="S")
    book = types.SimpleNamespace(tracker=conn)
    book.chat = lambda i: usagewin.Book.chat(book, i)
    cls = next(v for v in vars(usage_page).values() if isinstance(v, type) and hasattr(v, "ident"))
    page = types.SimpleNamespace(book=book)
    assert cls.ident(page, iid) == TEXT and cls.ident(page, other) == f"#{other}"
