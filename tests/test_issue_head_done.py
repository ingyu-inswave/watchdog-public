"""이슈 상세 머리와 할 일 「내 차례 이슈」 행의 「완료」(이슈 #20074) — 둘 다 기존 상태 폼(`/issues/<N>/state`)으로 간다.

브라우저 장면(상세 머리 → 진단 줄 「취소」)은 Playwright·node 가 없으면 건너뛴다(test_diag_js.py 와 같은 길)."""
import json
import re
import html
import subprocess

import pytest

import issues
import next_view as nv
import todos
import tracker
import ui
from helpers import inline_assets
from test_decpanel_js import PW, needs_browser
from test_diag_view import snap  # noqa: F401
from test_diagnose import _issue, _pans  # noqa: F401
from test_next_view import conn  # noqa: F401
from test_todos_page import _row_html as _row


def _mk(conn, title, **kw):
    tracker.set_src("web", "t")
    try:
        return tracker.create(conn, title, size="M", **kw)
    finally:
        tracker.clear_src()


def _fields(form_html):
    return dict(re.findall(r'<input type="hidden" name="([^"]+)" value="([^"]*)"', form_html))


def test_detail_head_has_done_button_only_while_open(conn):  # noqa: F811
    a = _mk(conn, "열린 것")
    tracker.update(conn, a, state="doing")
    d = _mk(conn, "끝난 것", state="done")
    _, html_open = issues.render_issue_detail("tok", a)
    _, html_done = issues.render_issue_detail("tok", d)
    head = html_open[html_open.index('class="id-hacts"'):]
    head = head[:head.index("</span></div>") + 7]
    m = re.search(r'<span class="id-done" data-dg="(\d+)" data-dg-btn><form action="([^"]+)" method="post" data-dg-do="close">(.*?)</form>',
                  head)
    assert m and int(m.group(1)) == a and m.group(2) == f"/issues/{a}/state"
    assert _fields(m.group(3)) == {"token": "tok", "state": "done", "end": "완료", "was": "doing", "back": "/issues"}
    assert head.index("id-done") < head.index("edittog")        # 머리 단추 줄 맨 앞
    assert 'class="id-done"' not in html_done
    assert "id-done-w" not in html_open


def test_detail_head_warns_field_support_issue(conn):  # noqa: F811
    f = _mk(conn, "[기술지원] 2026-12-07 한빛", tags="기술지원")
    _, page = issues.render_issue_detail("tok", f)
    assert 'class="id-done"' in page                              # 막지 않는다
    assert 'class="meta id-done-w"' in page and todos.FIELD_CLOSE_WARN in page


def test_head_done_form_goes_through_state_handler(conn):  # noqa: F811
    a = _mk(conn, "닫을 것")
    btn, _ = issues.head_done(tracker.get(conn, a), "tok")
    form = {k: [v] for k, v in _fields(btn).items()}
    code, body, loc = issues.handle_state(a, form)
    assert (code, loc) == (200, "/issues")                        # 스크립트 없는 길 — 상세를 연 화면으로 돌아온다
    assert tracker.get(conn, a)["state"] == "done" and tracker.get(conn, a)["end_kind"] == "완료"
    # 스크립트 길(fmt=json)은 취소 값을 받는다 — 진단 줄 닫기와 같은 길
    b = _mk(conn, "취소할 것")
    btn, _ = issues.head_done(tracker.get(conn, b), "tok")
    form = {k: [v] for k, v in _fields(btn).items()} | {"fmt": ["json"]}
    code, body, _ = issues.handle_state(b, form)
    got = json.loads(body)
    assert got["ok"] and got["said"] == "완료로 닫았다" and got["undo"]["undo"] == "1" and got["undo"]["state"] == "open"
    assert got["state"] == "done"                                 # 지금 상태 — 머리 폼의 `was` 를 맞추는 재료
    code, body, _ = issues.handle_state(b, {k: [v] for k, v in got["undo"].items()} | {"fmt": ["json"]})
    assert json.loads(body)["ok"] and tracker.get(conn, b)["state"] == "open"


# ── 설정 시트의 상태 고르기(이슈 #2309) ───────────────────────────────

def _state(iid, **kw):
    code, body, loc = issues.handle_state(iid, {k: [v] for k, v in kw.items() if v != ""} | {"fmt": ["json"]})
    assert loc == ""
    return code, json.loads(body)


def _round(conn, iid):
    tracker.add_session(conn, iid, f"i{iid}x", bg_id="ab12cd34")


@pytest.mark.parametrize("was,to,rounds,end", [
    ("doing", "hold", 1, ""), ("open", "hold", 1, ""), ("open", "hold", 0, ""), ("open", "doing", 0, ""), ("hold", "open", 1, ""),
    ("hold", "doing", 1, ""), ("done", "doing", 1, "절단"), ("done", "open", 0, "")])
def test_any_state_change_can_be_undone_when_asked(conn, was, to, rounds, end):  # noqa: F811
    """`undo_any=1` — 되돌리면 앞 상태 그대로다. 회차가 있는 이슈의 보류를 열림으로 되돌려도 진행으로 바꿔 읽지 않는다."""
    a = _mk(conn, "바꿀 것")
    for _ in range(rounds):
        _round(conn, a)
    tracker.update(conn, a, state=was, **({"end_kind": end} if end else {}))
    code, got = _state(a, state=to, was=was, undo_any="1")
    assert code == 200 and got["ok"] and tracker.get(conn, a)["state"] == got["state"] != was
    code, back = _state(a, **got["undo"])
    row = tracker.get(conn, a)
    assert code == 200 and back["ok"] and row["state"] == was, (got, back)
    assert row["end_kind"] == ((end or "완료") if was == "done" else "")


def test_undoing_a_mistaken_reopen_keeps_the_old_finish_time(conn, monkeypatch):  # noqa: F811
    """오래전에 끝난 이슈를 잘못 풀었다가 되돌리면 완료 시각도 그때다. 선행 해제 알림은 다시 안 나간다."""
    a = _mk(conn, "끝난 것")
    tracker.update(conn, a, state="done", end_kind="절단")
    conn.execute("UPDATE issue SET done_at='2026-10-01T10:00:00' WHERE id=?", (a,))
    conn.commit()
    b = _mk(conn, "기다리던 것")
    assert tracker.add_dep(conn, b, a, allow_done=True) is None
    sent = []
    monkeypatch.setattr(issues, "_emit_unblocked", lambda *x: sent.append(x))
    undo = _state(a, state="doing", was="done", undo_any="1")[1]["undo"]
    for bad in ("어제", "2999-01-01T00:00:00"):
        assert _state(a, **undo | {"done_at": bad})[0] == 400 and tracker.get(conn, a)["state"] == "doing"
    assert _state(a, **undo)[1]["ok"]
    row = tracker.get(conn, a)
    assert (row["state"], row["end_kind"], row["done_at"], sent) == ("done", "절단", "2026-10-01T10:00:00", [])


def test_state_answer_without_undo_any_is_as_before(conn):  # noqa: F811
    a = _mk(conn, "바꿀 것")
    assert _state(a, state="hold", was="open") == (200, {"ok": True, "said": "보류로 바꿨다", "undo": None, "state": "hold"})
    tracker.update(conn, a, state="done", end_kind="완료")
    assert _state(a, state="doing", was="done")[1]["undo"] is None


def test_state_undo_never_overwrites_a_newer_state(conn):  # noqa: F811
    """되돌리기 전에 다른 세션이 상태를 바꿨으면 409 이고 덮어쓰지 않는다(Review Focus 4)."""
    a = _mk(conn, "바꿀 것")
    undo = _state(a, state="hold", was="open", undo_any="1")[1]["undo"]
    tracker.update(conn, a, state="doing")
    code, got = _state(a, **undo)
    assert code == 409 and got == {"ok": False, "said": "그새 바뀌었다 — 지금은 「진행」다. 아무것도 바꾸지 않았다.",
                                  "now": {"vals": {"state": "doing"}, "word": "진행", "same": False}}
    assert tracker.get(conn, a)["state"] == "doing"


def test_mine_row_close_form_and_swipe(conn):  # noqa: F811
    dispose = _mk(conn, "위임 대기", tags=tracker.DISPOSE_HOLD_TAG)
    me = _mk(conn, "내가 할 이슈", owner="claude", tags=tracker.NO_LAUNCH_TAG)   # 「내가 함」(직접)은 걷힌다(#20152) — 사람이 띄울 판
    field = _mk(conn, "[기술지원] 2026-12-07 한빛", owner="me", tags="기술지원")
    page = todos.render_page("tok")
    row = _row(page, f"mine-{me}")
    m = re.search(r'<form class="nw-f" action="([^"]+)" method="post" data-sw="close" data-close>(.*?)</form>', row)
    assert m and m.group(1) == f"/issues/{me}/state"
    assert _fields(m.group(2)) == {"token": "tok", "state": "done", "end": "완료", "was": "open", "back": "/todos"}
    assert 'data-swipe-l="close"' in row and "열기" in row          # 「열기」 주 단추는 그대로
    assert "data-close" not in _row(page, f"mine-{dispose}")      # 판정할 차례는 판정이 할 일
    frow = _row(page, f"mine-{field}")
    assert "data-close" in frow and html.unescape(todos.FIELD_CLOSE_WARN) in html.unescape(frow)
    # 스크립트 없는 길 — 할 일 화면으로 돌아오고 행이 빠진다
    code, _, loc = issues.handle_state(me, {k: [v] for k, v in _fields(m.group(2)).items()})
    assert code == 200 and loc == "/todos"
    assert f'data-key="mine-{me}"' not in todos.render_page("tok")


_JS = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const A = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const b = await chromium.launch();
const out = {};
const ctx = await b.newContext({ viewport: { width: A.w, height: 900 } });
const page = await ctx.newPage();
const s = { posts: [], line: A.open, answer: [{ ok: true, said: '완료로 닫았다', undo: { undo: '1', state: 'doing', tags: '', rank: '', closed: '9', as: '완료' } },
                                            { ok: true, said: '닫기를 취소했다 — 진행으로 돌아갔다', undo: null }] };
await ctx.route('**/*', async (route) => {
  const r = route.request(), u = new URL(r.url());
  if (r.method() === 'POST') {
    s.posts.push(Object.fromEntries(new URLSearchParams(r.postData() || '')));
    return route.fulfill({ status: 200, contentType: 'text/html', body: JSON.stringify(s.answer.shift()) });
  }
  if (u.pathname.endsWith('/todoline')) return route.fulfill({ status: 200, contentType: 'text/html', body: s.line });
  return route.fulfill({ status: 200, contentType: 'text/html', body:
    `<!doctype html><meta charset=utf-8><style>${A.css}</style><div class="card id-head"><div class="id-hrow"><span class="card-title">t</span><span class="id-hacts">${A.btn}</span></div>${A.open}</div><script>${A.js}</script>` });
});
await page.goto('http://t/issues/1');
const st = () => page.evaluate(() => ({
  btnShown: !document.querySelector('.id-done form').hidden && document.querySelector('.id-done button').getBoundingClientRect().width > 0,
  headNote: !!document.querySelector('.id-done .dg-note'),
  lineNote: (document.querySelector('#launch .dg-note .t') || {}).textContent || null,
  undo: document.querySelectorAll('[data-dg-undo]').length,
  lineGoDisabled: document.querySelector('#launch [data-dg-go]') ? document.querySelector('#launch [data-dg-go]').disabled : null }));
out.start = await st();
s.line = A.done;
await page.click('.id-done button');
await page.waitForSelector('#launch [data-dg-undo]');
out.closed = await st();
s.line = A.open;
await page.click('[data-dg-undo]');
await page.waitForFunction(() => /취소했다/.test((document.querySelector('#launch .dg-note .t') || {}).textContent || ''));
out.undone = await st();
out.posts = s.posts;
console.log(JSON.stringify(out));
await b.close();
"""


@needs_browser
def test_head_done_closes_and_undoes_in_a_real_browser(conn, tmp_path):  # noqa: F811
    def line(iid):
        return nv.render_head_for(conn, iid, token="T", registry=((), ""))[0]

    a = _issue(conn, state="doing", body=_pans("끝남 08ee24e271"), rounds=1)      # 진단 줄도 닫기를 권하는 이슈
    btn, _ = issues.head_done(tracker.get(conn, a), "T")
    args = {"css": ui.CSS, "js": ui.DIAG_JS, "btn": btn, "open": line(a), "w": 390}
    tracker.update(conn, a, state="done", end_kind="완료")
    args["done"] = line(a)
    (tmp_path / "p.json").write_text(json.dumps(args), encoding="utf-8")
    js = tmp_path / "s.mjs"
    js.write_text(_JS.replace("__PW__", PW + "/index.mjs"), encoding="utf-8")
    p = subprocess.run(["node", str(js), str(tmp_path / "p.json")], capture_output=True, text=True, timeout=240)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    # 머리 폼은 방식이 정해져 진단 줄의 「닫기」를 잠그지 않는다
    assert got["start"] == {"btnShown": True, "headNote": False, "lineNote": None, "undo": 0, "lineGoDisabled": False}
    # 닫으면 머리 단추는 숨고, 한 일과 「취소」는 진단 줄에 한 벌만
    assert got["closed"]["btnShown"] is False and got["closed"]["headNote"] is False
    assert got["closed"]["lineNote"] == "완료로 닫았다" and got["closed"]["undo"] == 1
    assert got["undone"]["btnShown"] is True and got["undone"]["undo"] == 0
    close, undo = got["posts"]
    assert close == {"token": "T", "state": "done", "end": "완료", "was": "doing", "back": "/issues", "fmt": "json"}
    assert undo["undo"] == "1" and undo["token"] == "T" and undo["fmt"] == "json"


_TD_JS = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const A = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const b = await chromium.launch();
const ctx = await b.newContext({ viewport: { width: 1280, height: 900 } });
const page = await ctx.newPage();
await page.clock.install();
const s = { posts: [], refuse: false };
await ctx.route('**/*', async (route) => {
  const r = route.request(), u = new URL(r.url());
  if (r.method() === 'POST') {
    s.posts.push(u.pathname + ' ' + (r.postData() || ''));
    if (s.refuse) return route.fulfill({ status: 200, contentType: 'text/html', body: A.refused });
    return route.fulfill({ status: 302, headers: { location: '/todos' } });
  }
  if (u.pathname === '/todos') return route.fulfill({ status: 200, contentType: 'text/html', body: A.page });
  return route.fulfill({ status: 200, contentType: 'text/html', body: '' });
});
await page.goto('http://t/todos');
const key = A.key, out = {};
const st = () => page.evaluate((k) => { const r = document.querySelector('.td-row[data-key="' + k + '"]'), t = document.querySelector('.nx-toast span');
  return { shown: !!r && r.getClientRects().length > 0 && r.getBoundingClientRect().height > 4, toast: t ? t.textContent : null }; }, key);
const submit = () => page.evaluate((k) => document.querySelector('.td-row[data-key="' + k + '"] form[data-close]').requestSubmit(), key);
out.start = await st();
await submit(); await page.clock.runFor(1000);
out.pending = await st(); out.postsPending = s.posts.length;
await page.click('.nx-toast button:not([data-now])'); await page.clock.runFor(1000);
out.undone = await st(); out.postsUndone = s.posts.length;
await submit(); await page.clock.runFor(11000); await page.waitForTimeout(300); await page.clock.runFor(1000);
out.sent = await st(); out.postsSent = s.posts.slice();
s.refuse = true; s.posts = [];
await page.goto('http://t/todos');
await submit(); await page.clock.runFor(11000); await page.waitForTimeout(300); await page.clock.runFor(500);
out.refused = await st();
console.log(JSON.stringify(out));
await b.close();
"""


@needs_browser
def test_mine_close_defers_undoes_and_shows_refusal_in_a_real_browser(conn, tmp_path):  # noqa: F811
    me = _mk(conn, "내가 할 이슈", owner="claude", tags=tracker.NO_LAUNCH_TAG)   # 직접 「내가 함」은 걷힌다(#20152)
    page = inline_assets(todos.render_page("T"))     # 셸 자산(손맛 모듈 feel.js 등)을 본문으로 — route 가 /assets 를 빈 글로 준다(#20201)
    refused = ui.page("경고", ui.alert("판 밖 등록 물음 1건이 답 없이 남았다", "이대로 완료하면 묻힌다"))
    (tmp_path / "p.json").write_text(json.dumps({"page": page, "key": f"mine-{me}", "refused": refused}), encoding="utf-8")
    js = tmp_path / "s.mjs"
    js.write_text(_TD_JS.replace("__PW__", PW + "/index.mjs"), encoding="utf-8")
    p = subprocess.run(["node", str(js), str(tmp_path / "p.json")], capture_output=True, text=True, timeout=240)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    assert got["start"] == {"shown": True, "toast": None}
    assert got["pending"]["shown"] is False and got["pending"]["toast"] == f"#{me} 완료로 닫는다" and got["postsPending"] == 0
    assert got["undone"]["shown"] is True and got["postsUndone"] == 0            # 되돌리면 아무것도 안 나간다
    assert got["sent"]["shown"] is False and len(got["postsSent"]) == 1
    path, body = got["postsSent"][0].split(" ", 1)
    assert path == f"/issues/{me}/state"
    assert dict(x.split("=", 1) for x in body.split("&")) == {
        "token": "T", "state": "done", "end": "%EC%99%84%EB%A3%8C", "was": "open", "back": "%2Ftodos"}
    assert got["refused"]["shown"] is True                                        # 거절이면 행이 되살아나고
    assert got["refused"]["toast"].startswith("판 밖 등록 물음 1건이 답 없이 남았다 — 행을 되살렸다")


def test_detail_more_panel_links_to_the_issue_token_usage(conn):  # noqa: F811
    """⋯ 정보 줄 끝 — 그 이슈의 토큰 사용량(처음부터의 합)으로 간다(이슈 #20436). 머리 꼬리 줄은 통째로 설정 링크라 거기엔 못 둔다."""
    a = _mk(conn, "쓴 것")
    _, page = issues.render_issue_detail("tok", a)
    assert page.index('id="imore"') < page.index(f'href="/usage?issue={a}&amp;days=all"')      # ⋯ 칸 안
