"""#20794 Task 2 — 정하는 길: `POST /issues/<id>/settle` 과 답 뒤의 기록(`settle.note_answer`)."""
import importlib.machinery
import importlib.util
import os
import sqlite3
import subprocess
import urllib.error
import urllib.parse
import urllib.request

import pytest

import config
import console
import decisions
import disposition
import issues
import settle
import tracker
from helpers import LiveConsole, new_issue

TOKEN = "tok-20794"


def _card(title="줄 간격", pick=2, wait=False):
    text, hints = decisions.compose_decision(
        title=title, goal="목록을 읽기 쉽게 한다", bg=["목록이 빽빽해 한 화면에서 훑기 어렵다"], see=["시안 => /issues/1"],
        opts=["좁게 => 한 화면에 더 선다", "넓게 => 읽기 편하다"], pick=pick, why="눈이 덜 아프다", wait=wait)
    assert not hints
    return text


@pytest.fixture
def pushed(monkeypatch):
    got = []
    monkeypatch.setattr(issues, "_notify_new_decision", lambda *a: got.append(a))
    return got


@pytest.fixture
def cli(origin_bound):
    """세션 CLI 가 보낸 요청의 출처."""
    tracker.set_src("cli", "issue-ask", origin_bound.sid)
    yield origin_bound
    tracker.clear_src()


def _settle(ob, kind="fork", text=None, **kw):
    kw.setdefault("agents", ob.agents)
    return issues.handle_settle(ob.iid, {"text": [text or _card()], "kind": [kind]}, ob.sid, **kw)


def _settled(conn):
    return [dict(r) for r in conn.execute("SELECT * FROM settled ORDER BY did, q")]


def _decisions(conn, iid):
    return tracker.decisions(conn, iid)


def test_only_the_cli_may_settle(conn, cli, pushed):
    """글 검사는 `cli` 출처에만 돈다 — 다른 출처를 받으면 검사 없이 정해진다."""
    for src in ("web", "launch", "batch"):
        tracker.set_src(src, "POST /issues/settle")
        code, body = _settle(cli)
        assert code == 400 and "issue-ask" in body, src
    assert _decisions(conn, cli.iid) == [] and _settled(conn) == [] and pushed == []


# ---- 정한다 ----

def test_on_kind_settles(conn, cli, pushed):
    code, body = _settle(cli)
    assert code == 200
    assert body == f"정했다 {cli.iid}.1: 2) 넓게 — 이어 가라. 사람은 저녁에 보고 틀리면 뒤집는다"
    [d] = _decisions(conn, cli.iid)
    assert (d["state"], d["answered_by"], d["answer_opt"]) == ("answered", "session-decided", 2)
    assert d["answer"].startswith("넓게")
    # 보기 차례는 카드 그대로다(끝의 「현 상태 유지」까지 물은 카드와 같다)
    assert [o.split(" ")[0] for o in tracker.decision_options(d)[:2]] == ["좁게", "넓게"]
    model = decisions.decision_model(d)          # 본문이 카드 글이라 목적과 볼 것이 읽힌다
    assert model["goal"] == "목록을 읽기 쉽게 한다" and [lb for lb, _u in model["see"]] == ["시안"]
    assert pushed == []
    assert [(r["did"], r["q"], r["kind"], r["rec"], r["mode"], r["pick"]) for r in _settled(conn)] == [
        (d["id"], 0, "fork", 2, "settled", None)]


def test_off_kind_posts_the_same_card_as_log(conn, cli, pushed):
    code, body = _settle(cli, "screen")
    assert code == 200
    assert body.startswith(f"물었다 {cli.iid}.1: ") and body.endswith(" — 답을 기다려라") and "꺼져 있다" in body
    [d] = _decisions(conn, cli.iid)
    assert d["state"] == "open"
    assert issues.handle_log(cli.iid, {"text": [_card()]})[0] == 200
    other = _decisions(conn, cli.iid)[-1]
    for col in ("title", "body", "options", "default_opt", "default_note"):
        assert d[col] == other[col], col
    assert d["log_id"] and other["log_id"]
    assert pushed[0][2:] == pushed[1][2:] and pushed[0][:2] == (cli.iid, d["id"])
    assert [(r["did"], r["kind"], r["rec"], r["mode"]) for r in _settled(conn)] == [(d["id"], "screen", 2, "asked")]


def test_no_single_recommendation_posts_and_records_nothing(conn, cli, pushed):
    text, hints = decisions.compose_short(ask="어느 쪽인가요?", opts=["서울", "부산"])
    assert not hints
    code, body = _settle(cli, text=text)
    assert code == 200 and body.startswith("물었다 ")
    assert [d["state"] for d in _decisions(conn, cli.iid)] == ["open"] and len(pushed) == 1
    assert _settled(conn) == []


def test_unknown_caller_is_asked(conn, cli, pushed):
    code, body = _settle(cli, agents={})
    assert code == 200 and body.startswith("물었다 ")
    assert [d["state"] for d in _decisions(conn, cli.iid)] == ["open"]


def test_live_sessions_are_looked_up_when_not_given(conn, cli, pushed, monkeypatch):
    monkeypatch.setattr(issues, "_launch_agents", lambda: cli.agents)
    assert _settle(cli, agents=None)[1].startswith("정했다 ")


# ---- 거절 ----

def _counts(conn, iid):
    return (len(tracker.logs(conn, iid)), len(_decisions(conn, iid)), len(_settled(conn)))


@pytest.mark.parametrize("kind", ["fork", "screen"])
def test_lint_refusal_leaves_nothing(conn, cli, pushed, kind):
    before = _counts(conn, cli.iid)
    code, body = _settle(cli, kind, text=f"{tracker.DECISION_PREFIX} 줄 간격 — 1) 좁게 2) 넓게")
    assert code == 422 and "배경" in body
    assert _counts(conn, cli.iid) == before and pushed == []


@pytest.mark.parametrize("kind,text,word", [("nope", None, "fork·outside·launch·screen·method"), ("", None, "종류"),
                                            ("fork", "그냥 기록", "결정")])
def test_bad_request_is_400_and_leaves_nothing(conn, cli, pushed, kind, text, word):
    before = _counts(conn, cli.iid)
    code, body = _settle(cli, kind, text=text)
    assert code == 400 and word in body
    assert _counts(conn, cli.iid) == before


def test_missing_issue_is_not_404(cli, pushed):
    """404 는 「이 주소가 없는 옛 콘솔」만이다 — 명령이 `/log` 로 다시 올린다."""
    code, body = issues.handle_settle(999999, {"text": [_card()], "kind": ["fork"]}, cli.sid, agents=cli.agents)
    assert code == 400 and "999999" in body


def test_record_failure_leaves_no_decision_and_never_says_settled(conn, cli, pushed, monkeypatch):
    def boom(*a, **kw):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(settle, "record", boom)
    code, body = _settle(cli)
    assert code == 500 and "정했다" not in body
    assert _decisions(conn, cli.iid) == []


def test_record_failure_on_asked_still_reports_the_card(conn, cli, pushed, monkeypatch):
    def boom(*a, **kw):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(settle, "record", boom)
    code, body = _settle(cli, "screen")
    assert code == 200 and body.startswith("물었다 ")
    assert len(_decisions(conn, cli.iid)) == 1 and len(pushed) == 1


# ---- 사람의 답 ----

def _asked(conn, cli):
    assert _settle(cli, "screen")[0] == 200
    return _decisions(conn, cli.iid)[-1]["id"]


def _picks(conn):
    return [(r["q"], r["pick"]) for r in _settled(conn)]


def _human():
    tracker.set_src("web", "POST /decisions/answer")


@pytest.mark.parametrize("form,pick", [({"opt": ["1"]}, 1), ({"opt": ["2"]}, 2), ({"text": ["둘 다 아니다"]}, 0)])
def test_answer_fills_pick(conn, cli, pushed, form, pick):
    did = _asked(conn, cli)
    _human()
    assert decisions.handle_answer(did, form)[0] == 200
    assert _picks(conn) == [(0, pick)]


def test_answer_relayed_by_session_fills_pick(conn, cli, pushed):
    did = _asked(conn, cli)
    assert decisions.handle_answer(did, {"opt": ["1"], "via": ["session"]})[0] == 200
    assert _picks(conn) == [(0, 1)]


@pytest.mark.parametrize("via", ["session-default", "session-decided", ""])
def test_answer_not_from_a_person_leaves_pick_empty(conn, cli, pushed, via):
    """`via` 가 빈 것도 명령이 친 것이면 사람 답이 아니다(`--all-default` 가 이 길이다)."""
    did = _asked(conn, cli)
    assert decisions.handle_answer(did, {"opt": ["2"], "via": [via]})[0] == 200
    assert _picks(conn) == [(0, None)]


def test_bulk_answers_fill_pick(conn, cli, pushed):
    a, b = _asked(conn, cli), _asked(conn, cli)
    _human()
    form = {"d": [str(a), str(b)], f"d{a}_opt": ["2"], f"d{b}_text": ["다른 길"]}
    assert decisions.handle_answers(cli.iid, form)[0] == 200
    assert [(r["did"], r["pick"]) for r in _settled(conn)] == [(a, 2), (b, 0)]


def test_accept_proposals_fill_pick(conn, cli, pushed):
    did = _asked(conn, cli)
    _human()
    assert decisions.handle_accept_proposals(cli.iid, {"d": [f"{did}:2"]})[1]["ok"] == [did]
    assert _picks(conn) == [(0, 2)]


BUNDLE = (f"{tracker.DECISION_PREFIX} 설계 묶음 — 설계서가 갈리는 방법 두 가지를 함께 정한다 — "
          "1) 자리: 위 — 눈에 먼저 든다 (권장) / 아래 — 손이 닿는다 · "
          "2) 이름: 짧게 — 한 줄에 선다 (권장) / 길게 — 뜻이 선다 · 기본값(답 없으면): 없음 — 기다린다")


def _bundle(conn, iid):
    assert issues.handle_log(iid, {"text": [BUNDLE]})[0] == 200
    did = _decisions(conn, iid)[-1]["id"]
    for q in (1, 2):
        settle.record(conn, did, iid, "fork", 1, "asked", q=q)
    return did


@pytest.mark.parametrize("answer,picks", [
    ({"b0": "1", "b1": "0"}, [(1, 2), (2, 1)]),
    ({"text": "둘 다 다시"}, [(1, 0), (2, 0)]),
])
def test_bundle_answer_fills_each_question(conn, cli, pushed, answer, picks):
    did = _bundle(conn, cli.iid)
    _human()
    assert decisions.handle_answer(did, {k: [v] for k, v in answer.items()})[0] == 200
    assert _picks(conn) == picks


def test_bundle_bulk_and_proposal_answers_fill_each_question(conn, cli, pushed):
    a, b = _bundle(conn, cli.iid), _bundle(conn, cli.iid)
    _human()
    assert decisions.handle_answers(cli.iid, {"d": [str(a)], f"d{a}_b0": ["1"], f"d{a}_b1": ["1"]})[0] == 200
    assert decisions.handle_accept_proposals(cli.iid, {"d": [f"{b}:b"]})[1]["ok"] == [b]
    assert [(r["did"], r["q"], r["pick"]) for r in _settled(conn)] == [(a, 1, 2), (a, 2, 2), (b, 1, 1), (b, 2, 1)]


def test_note_failure_does_not_lose_the_answer(conn, cli, pushed, monkeypatch):
    def boom(*a, **kw):
        raise sqlite3.OperationalError("database is locked")
    did = _asked(conn, cli)
    monkeypatch.setattr(settle, "note_answer", boom)
    _human()
    assert decisions.handle_answer(did, {"opt": ["1"]})[0] == 200
    assert tracker.get_decision(conn, did)["state"] == "answered"


# ---- 라우트 ----

def _post(lc, path, data, headers=()):
    req = urllib.request.Request(lc.base + path, data=urllib.parse.urlencode(data).encode(), method="POST",
                                 headers=dict(headers))
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, r.headers.get_content_type(), r.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get_content_type(), e.read().decode("utf-8")


def test_route_answers_plain_text(conn, origin_bound, pushed, monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    monkeypatch.setattr(issues, "_launch_agents", lambda: origin_bound.agents)
    head = {"X-Watchdog-Src": "cli:issue-ask", "X-Watchdog-Session": origin_bound.sid}
    path = f"/issues/{origin_bound.iid}/settle"
    form = {"token": TOKEN, "kind": "fork", "text": _card()}
    with LiveConsole() as lc:
        code, ctype, body = _post(lc, path, form, head)
        assert (code, ctype) == (200, "text/plain") and body.startswith("정했다 ")
        assert _post(lc, path, {**form, "token": "틀림"}, head)[0] == 403
        assert _post(lc, path + "/", form, head)[0] == 404
    assert len(_decisions(conn, origin_bound.iid)) == 1


# ---- 둘째 줄 — 정한 뒤 세션이 할 일 ----

LAUNCH = "등록하고 바로 띄운다 => 세션이 고친다"


def _dispose_cli():
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin", "issue-dispose")
    loader = importlib.machinery.SourceFileLoader("issue_dispose_for_step", path)
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(mod)
    return mod


def _outside(rec, title="단추의 \"색\" 과 $값", ask=True):
    """`ask` 가 거짓이면 「[판 밖 등록]」 머리와 등록 칸이 없다 — 이슈 띄우기로 올리는 꼴이다."""
    text, hints = decisions.compose_decision(
        title=title, goal="목록을 읽기 쉽게 한다", bg=["단추 색이 화면마다 다르다"], see=["시안 => /issues/1"],
        opts=["등록만 => 이슈로 남긴다", LAUNCH, "이 판에서 이어서 고친다 => 한 줄이다", "기록만 남긴다 => 이슈를 안 만든다"],
        pick=rec, why="눈이 덜 아프다", register={"size": "S", "spots": 1, "impact": "드물게 헷갈린다", "basis": "추정"} if ask else None)
    assert not hints
    return text


def _step(conn, cli, kind, rec, **kw):
    tracker.setting_set(conn, settle.key_of(kind), "1")
    code, body = _settle(cli, kind, text=_outside(rec, **kw))
    assert code == 200 and body.startswith("정했다 "), body
    return body.splitlines()[1:]


@pytest.mark.parametrize("kind", ["outside", "launch"])
@pytest.mark.parametrize("rec, tail", [(1, ""), (2, " — 저녁 알림에 실린 다음 날 아침에 뜬다")])
def test_second_line_is_the_command_that_makes_the_issue(conn, cli, pushed, tmp_path, kind, rec, tail):
    """빈칸 셋만 채우면 그대로 도는 명령이다 — 셸이 읽어 `issue-dispose` 가 받는 글까지 잰다."""
    [step] = _step(conn, cli, kind, rec, ask=kind == "outside")
    head, body = f"다음: {config.CLI_BIN}/issue-dispose ", tmp_path / "본문.md"
    assert step.startswith(head) and step.endswith(f"--settled {cli.iid}.1{tail}")
    body.write_text("재현", encoding="utf-8")
    line = step[len("다음: "):].removesuffix(tail).replace("<S|M|L>", "S").replace("<본문.md>", str(body)).replace("<근거>", "판 밖")
    out = subprocess.run(["bash", "-c", f"printf '%s\\0' {line}"], capture_output=True, text=True, check=True).stdout
    argv = out.split("\0")[:-1]
    form, origin = _dispose_cli().parse_args(argv[1:])
    assert origin == cli.iid and form["title"] == '단추의 "색" 과 $값' and form["settled"] == f"{cli.iid}.1"
    code, text = disposition.act(conn, form.pop("kind"), origin, form, cli.sid, agents=cli.agents)
    assert code == 200, text


def test_second_line_for_the_other_options(conn, cli, pushed):
    log = f"{config.CLI_BIN}/issue-log {cli.iid}"
    assert _step(conn, cli, "outside", 3) == [f'다음: 고친 뒤 {log} "[판 밖 등록 처리] {cli.iid}.1 → 이 판: <커밋>"']
    assert _step(conn, cli, "outside", 4, title="줄 간격") == [
        f'다음: {log} "[판 밖 등록 처리] {cli.iid}.2 → 안 함: 기록만 — <근거>"']


def test_other_kinds_have_no_second_line(conn, cli, pushed):
    assert "\n" not in _settle(cli)[1]


@pytest.mark.parametrize("where", ["title", "option"])
def test_launching_an_existing_issue_is_asked(conn, cli, pushed, where):
    """이미 있는 이슈를 띄우자는 물음은 정하지 않는다 — 정하면 `--settled` 가 이슈를 하나 더 만든다."""
    other = new_issue(conn, "남은 일")
    tracker.set_src("cli", "issue-ask", cli.sid)       # `new_issue` 가 출처를 지웠다
    tracker.setting_set(conn, "settle.launch", "1")
    title = f"#{other} 을 띄울까" if where == "title" else "남은 일을 띄울까"
    text, hints = decisions.compose_decision(
        title=title, goal="목록을 읽기 쉽게 한다", bg=["남은 일이 있어 이어서 고칠 때가 되었다"], see=["시안 => /issues/1"],
        opts=[f"#{other} 을 바로 띄운다 => 세션이 고친다" if where == "option" else "바로 띄운다 => 세션이 고친다", "나중에 => 안 띄운다"],
        pick=1, why="급하다")
    assert not hints
    code, body = _settle(cli, "launch", text=text)
    assert code == 200 and body.startswith("물었다 ") and f"이미 있는 이슈 #{other}" in body
    assert settle.why_ask(conn, cli.iid, "launch", tracker.parse_decision(_outside(2, title=f"#{cli.iid} 의 발견을 띄울까", ask=False)),
                          cli.sid, agents=cli.agents) == ""           # 제 이슈 번호는 괜찮다


# ---- 승인과 바깥 일은 기한 뒤 기본값으로 닫히지 않는다(이슈 #20817) ----

def _ask(title, opts, pick=1, wait=False, why="다 봤다"):
    text, hints = decisions.compose_decision(title=title, goal="목록을 읽기 쉽게 한다", bg=["목록이 빽빽해 한 화면에서 훑기 어렵다"],
                                             opts=opts, pick=pick, why=why, wait=wait)
    assert not hints
    return text


APPROVAL = ("바로 넣을까", ["이대로 승인 => 넣는다", "고칠 곳을 적는다 => 고쳐 다시 묻는다"])
OUTSIDE = ("결과를 알릴까", ["담당자에게 메일을 보낸다 => 담당자가 안다", "그대로 둔다 => 아무도 모른다"])
PLAIN = ("줄 간격", ["좁게 => 한 화면에 더 선다", "넓게 => 읽기 편하다"])


def _expire(conn, monkeypatch, did):
    """기한이 지난 뒤의 자동 확정 한 바퀴 → 확정한 수."""
    import batch
    tracker.mark_decision_notified(conn, did, "2026-12-01T09:00:00")
    monkeypatch.setattr(batch, "resume_on_decision", lambda *a, **k: None)
    return batch.apply_decision_defaults(now="2026-12-01T18:00:00")


@pytest.mark.parametrize("kind", ["fork", "screen"])       # screen 은 꺼진 종류라 앞에서 걸린다
@pytest.mark.parametrize("card", [APPROVAL, OUTSIDE])
def test_approval_and_outside_wait_for_a_person(conn, cli, pushed, monkeypatch, kind, card):
    code, body = _settle(cli, kind, text=_ask(*card))
    assert code == 200 and body.startswith("물었다 ")
    [d] = _decisions(conn, cli.iid)
    assert d["body"] == _ask(*card, wait=True)             # `--wait` 로 올린 카드와 한 글자도 다르지 않다
    assert d["default_opt"] is None and settle.recommended(d) == 1
    assert [(r["rec"], r["mode"]) for r in _settled(conn)] == [(1, "asked")]
    assert _expire(conn, monkeypatch, d["id"]) == 0
    assert tracker.get_decision(conn, d["id"])["state"] == "open"


def test_other_asked_cards_still_close_by_default(conn, cli, pushed, monkeypatch):
    assert _settle(cli, "screen", text=_ask(*PLAIN))[1].startswith("물었다 ")
    [d] = _decisions(conn, cli.iid)
    assert d["default_opt"] == 1 and _expire(conn, monkeypatch, d["id"]) == 1


@pytest.mark.parametrize("why", ["다 봤다(시험 셋)", "2 단계만 남았다", "셋을 봤다. 남은 것이 없다"])
@pytest.mark.parametrize("pick", [1, 2])
def test_drop_default_keeps_the_recommendation(why, pick):
    text = _ask(*APPROVAL, pick=pick, why=why)
    got = settle.drop_default(text)
    q = tracker.parse_decision(got)
    assert q["default_opt"] is None and settle.recommended(q) == pick and decisions.lint_decision(got) == []
    assert settle.drop_default(got) == got


def test_kindless_approval_needs_wait(conn, cli, pushed):
    before = _counts(conn, cli.iid)
    form = {"text": [_ask(*APPROVAL)]}
    code, why, _loc = issues.handle_log(cli.iid, form)
    assert code == 422 and "--wait" in why and _counts(conn, cli.iid) == before
    assert issues.handle_log_check(cli.iid, form)[0] == 422
    assert issues.handle_log_check(cli.iid, {**form, "kind": ["fork"]})[0] == 200      # 정하는 길이 기본값을 뗀다
    for text in (_ask(*APPROVAL, wait=True), _ask(*OUTSIDE), _ask(*PLAIN)):
        assert issues.handle_log(cli.iid, {"text": [text]})[0] == 200
    assert [d["default_opt"] for d in _decisions(conn, cli.iid)] == [None, 1, 1]


def test_kindless_boundary_approval_is_not_refused():
    """합격선 승인은 숫자 기본값이 있어도 타이머가 안 닫는다 — 새로 거절할 까닭이 없다."""
    assert settle.default_refusal(_ask("합격선 승인", APPROVAL[1])) == ""


def test_kindless_register_about_approval_keeps_its_default():
    assert settle.default_refusal("[결정 필요] [판 밖 등록] 승인 카드 여백 — 배경이 열 자를 넘게 적힌 줄이다 — 1) 이 판에서 고친다 — 더해진다 "
                                  "2) 기록만 남긴다 — 묻힌다 · 기본값(답 없으면): 1 · 작다") == ""
