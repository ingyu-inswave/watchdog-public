"""이슈 상세 머리(이슈 #2309 판 1) — 제목과 ⋯, 꼬리 줄, 지금 할 일의 차례와 ⋯ 안에 드는 것."""
import html as _html
import json
import re
import subprocess
from pathlib import Path

import pytest

import issues
import next_view as nv
import timeline
import tracker
import ui
from test_decpanel_js import PW, needs_browser
from test_diag_view import snap  # noqa: F401
from test_next_view import conn  # noqa: F401

WD = Path(issues.__file__).resolve().parent


@pytest.fixture(autouse=True)
def _repo_free(monkeypatch):
    """등록된 저장소가 없는 임시 DB 라 띄우기가 모두 잠긴다 — 잠금은 `tests/test_issue_repo.py` 가 잰다."""
    monkeypatch.setattr(issues, "repo_facts", lambda conn, row, rows=None: (None, []))


def _mk(conn, title, **kw):
    kw.setdefault("size", "M")
    tracker.set_src("web", "t")
    try:
        return tracker.create(conn, title, **kw)
    finally:
        tracker.clear_src()


def _detail(iid, **kw):
    code, h = issues.render_issue_detail("tok", iid, **kw)
    assert code == 200
    return re.sub(r"<(style|script)\b.*?</\1>", "", h, flags=re.S)      # 인라인 스타일·스크립트의 같은 이름은 안 센다


def _block(h, start):
    """`start` 로 시작하는 요소 하나 — 같은 꼬리표의 짝이 맞는 닫는 자리까지."""
    i = h.index(start)
    tag = re.match(r"<(\w+)", start).group(1)
    depth = 0
    for m in re.finditer(rf"<(/?){tag}\b", h[i:]):
        depth += -1 if m.group(1) else 1
        if depth == 0:
            return h[i:i + m.end() + 1]
    raise AssertionError(f"닫히지 않은 {start}")


def _txt(h):
    """보이는 글 — 아이콘 이름은 뺀다."""
    h = re.sub(r'<span class="msr[^>]*>[^<]*</span>', "", h)
    return " ".join(_html.unescape(re.sub(r"<[^>]+>", "", h)).split())


def _head(h):
    return _block(h, '<div class="card id-head">')


def _tail(h):
    return _block(h, '<div class="id-tail" data-rk-part="tail">')


def _panel(h):
    return _block(h, '<div class="id-mpanel">')


def test_head_order(conn):  # noqa: F811
    h = _detail(_mk(conn, "열린 것"))
    head = _head(h)
    assert head.index('class="id-hrow"') < head.index('class="id-tail"') < head.index('class="nx-line')
    row = _block(head, '<div class="id-hrow">')
    assert (row.index("card-title") < row.index('<nav class="faces"') < row.index('class="id-hacts"')
            < row.index('<details class="id-more" id="imore">'))
    assert "id-chiprow" not in h
    # 줄 전체가 아니라 끝의 「설정」만 링크다(이슈 #20621 결정 5)
    assert re.findall(r'<a [^>]*href="#iset"[^>]*>', h) == [
        '<a class="id-set" href="#iset" data-sheet data-pact="id-set" aria-label="설정 고치기 — 상태 · 크기 · 우선순위 · 담당">']


def test_head_buttons_are_done_edit_pin(conn):  # noqa: F811
    acts = _block(_detail(_mk(conn, "열린 것")), '<span class="id-hacts"')
    # 완료는 글자를 남기고, 편집·고정은 아이콘만이다(단추 규칙 #20278 어긋남 40) — 순서는 aria-label 로 센다
    assert re.findall(r"(완료로 닫기)</|aria-label=\"(편집|고정)\"", acts) == [("완료로 닫기", ""), ("", "편집"), ("", "고정")]


def test_tail_words(conn):  # noqa: F811
    iid = _mk(conn, "꼬리")
    t = _tail(_detail(iid))
    a, b = (_txt(_block(t, f'<span class="{c}">')) for c in "ab")
    assert a == "열림 · M 하루 · 보통 · 담당 미정"
    assert re.fullmatch(r"마지막 기록 \d\d-\d\d \d\d:\d\d · 회차 0 · 기록 1", b), b
    link = _block(t, '<a class="id-set"')
    assert ">tune</span>" in link and _txt(link) == "설정" and ">edit<" not in t


def test_tail_of_a_closed_issue_has_no_time_and_says_closed(conn):  # noqa: F811
    iid = _mk(conn, "닫은 것", state="done")
    t = _tail(_detail(iid))
    a, b = (_txt(_block(t, f'<span class="{c}">')) for c in "ab")
    assert a.startswith("닫힘 · ") and "완료" not in a
    assert b.startswith("회차 0 · ") and "마지막" not in b and "수정" not in b


def test_tail_last_record_is_the_latest_log_and_falls_back_to_updated(conn):  # noqa: F811
    iid = _mk(conn, "마지막 기록")
    conn.execute("DELETE FROM issue_log WHERE issue_id=?", (iid,))
    conn.execute("UPDATE issue SET updated='2001-02-03T04:05:00' WHERE id=?", (iid,))
    conn.commit()
    assert "마지막 기록 02-03 04:05" in _txt(_tail(_detail(iid))) or "마지막 기록 2001-02-03 04:05" in _txt(_tail(_detail(iid)))
    for n, at in enumerate(("2001-03-04T05:06:00", "2001-04-05T06:07:00", "2001-03-09T00:00:00")):
        tracker.add_log(conn, iid, f"글 {n}")
        conn.execute("UPDATE issue_log SET at=? WHERE id=(SELECT MAX(id) FROM issue_log)", (at,))
    conn.commit()
    assert "04-05 06:07" in _txt(_tail(_detail(iid)))


def test_settings_rows_end_with_the_fold_mark(conn):  # noqa: F811
    h = _detail(_mk(conn, "설정 줄"))
    side = _block(h, '<section class="sblk kv" id="iset"')
    gears = re.findall(r'<span class="gear"[^>]*>(.*?)</span></summary>', side, re.S)
    assert gears and all(">expand_more<" in g for g in gears), gears


def test_tail_without_size_and_with_maint(conn):  # noqa: F811
    iid = _mk(conn, "옛 행", owner="claude")
    tracker.update(conn, iid, maint=1)
    conn.execute("UPDATE issue SET size=NULL WHERE id=?", (iid,))
    conn.commit()
    t = _tail(_detail(iid))
    assert "크기 미지정 · 보통 · 담당 클로드" in _txt(t) and _txt(t).endswith("· 기록 1 · 유지보수 설정")


def test_tail_records_match_timeline(conn):  # noqa: F811
    iid = _mk(conn, "기록 많은 것")
    for n in range(5):
        tracker.add_log(conn, iid, f"한 마디 {n}")
    n = len(timeline.events(conn, iid))
    assert n >= 6 and f"기록 {n}" in _txt(_tail(_detail(iid)))


def test_tail_team_issue_shows_one_assignee(conn):  # noqa: F811
    row = tracker.get(conn, _mk(conn, "팀 일"))
    kw = {"word_html": ui.pill("idle", "열림"), "rounds": 0, "records": 1}
    t = issues._tail_row(row, team={"mark": "팀 · 담당 abc", "kind": "ok", "people": ["abc"]}, **kw)
    assert 'data-teammark="팀 · 담당 abc"' in t and _txt(t).count("담당") == 1 and "담당 미정" not in _txt(t)
    t = issues._tail_row(row, team={"mark": "개인", "kind": "idle", "people": None}, **kw)
    assert 'data-teammark="개인"' in t and "담당 미정" in _txt(t) and _txt(t).endswith("· 기록 1 · 개인 설정")
    assert "data-teammark" not in issues._tail_row(row, **kw)                # 합류하지 않은 콘솔


def test_fold_outside_only_when_launch_stands(conn):  # noqa: F811
    h = _detail(_mk(conn, "띄울 차례"))
    head = _head(h)
    line = _block(head, '<div class="nx-line')
    rest = head[head.index(line) + len(line):]
    assert "rc-line" not in head and rest.startswith('<details class="lfold">')            # 안 걸린 이슈는 머리 카드에 다시 챙길 날 줄이 없다(#20485 5-2) — 머리 카드 직계, 머리 줄 바로 다음
    assert '<div class="kvr rc-krow">' in h                                                 # 입구는 설정 칸의 마감·약속일 줄 뒤
    assert "lfold" not in _panel(h)
    h = _detail(_mk(conn, "끝난 것", state="done"))
    assert _panel(h).startswith('<div class="id-mpanel"><details class="lfold">') and h.count('class="lfold"') == 1


def test_fold_out_branches():
    """쉬는 세션(「멈추고 다시 띄우기」)과 승인 뒤 설계 회차는 밖, 조정·다른 할 일·일하는 세션·등록부 못 읽음은 안. 나머지는 고치는 동작이 정한다."""
    def ctx(branch, *fixes):
        return {"branch": branch, "diag": nv.diagnose.Diag("", "", False, (), None, fixes, "", "idle"), "diag_err": "", "rounds": []}

    go = nv.diagnose.Fix("launch", "띄우기", (("세션", "없음", "1회차"),), "", "")
    stuck = nv.diagnose.Fix("launch", "띄우기", (), "", "못 띄운다")
    close = nv.diagnose.Fix("close", "완료로 닫기", (("이슈 상태", "진행", "완료"),), "완료", "")
    assert [nv.fold_out(ctx(b)) for b in ("idle", "design")] == [True, True]
    assert [nv.fold_out(ctx(b, go)) for b in ("coord", "other", "busy", "regerr")] == [False] * 4
    assert [nv.fold_out(ctx("ended", *f)) for f in ((go,), (close, go), (stuck,), (close,), ())] == [True, True, False, False, False]


def test_fold_stays_out_when_the_diagnosis_fails(conn, monkeypatch):  # noqa: F811
    """진단이 터져도 띄우기 단추는 남는다(`_no_diag`) — 접이도 그 단추를 따라 밖이다."""
    def boom(*a, **k):
        raise RuntimeError("진단")

    monkeypatch.setattr(nv.diagnose, "of", boom)
    line, fold, out = nv.render_head_for(conn, _mk(conn, "진단 못 함"), token="T", registry=((), ""))
    assert "data-launch" in line and fold and out is True


def test_more_holds_summary_metas_next(conn):  # noqa: F811
    iid = _mk(conn, "담는 것")
    h = _detail(iid)
    p = _panel(h)
    nxt = f'action="/issues/{iid}/next"'
    assert p.index('<details class="id-msum" id="summary">') < p.index(nxt) < p.index("등록 ")
    assert "전 기록을 읽고 복기용 요약을 쓴다 · 계정 사용량 씀" in _block(p, '<details class="id-msum"').split("</summary>")[0]
    assert h.count('id="summary"') == 1 and h.count(nxt) == 1
    assert 'id="summary"' not in _block(h, '<div class="id-main">')
    more = _block(h, '<details class="id-more"')
    assert 'aria-label="더 보기"' in more and 'title="더 보기 — 옵션 바꿔 띄우기 · 요약설명"' in more and ">more_horiz</span>" in more


def test_marks_row_only_when_needed(conn):  # noqa: F811
    assert "id-marks" not in _detail(_mk(conn, "외톨이"))
    done = _mk(conn, "앞 판", state="done")
    nxt = _mk(conn, "열린 후속", parent_id=done)
    marks = _block(_detail(done), '<div class="id-marks">')
    assert f"후속 열림 #{nxt}" in _txt(marks)
    req = _mk(conn, "요건", is_req=1)
    head = _head(_detail(req))
    assert 'class="ichip rq-chip" href="#req"' in _block(head, '<div class="id-marks">')
    assert head.index('class="id-tail"') < head.index('class="id-marks"') < head.index('class="nx-line')


_JS = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const A = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const font = fs.readFileSync(A.font);                  // 없으면 아이콘 이름이 글자로 서서 단추 폭이 부푼다
const b = await chromium.launch();
const out = {};
for (const [name, w, h, touch] of [['phone', 390, 844, true], ['small', 360, 780, true], ['mid', 900, 800, false], ['wide', 1280, 800, false]]) {
  /* 터치 폰은 머리의 완료·편집·고정·⋯ 를 걷고 「이 화면」 칸이 누른다(이슈 #20111 판 4 결정 47) — 머리에 그 단추가 서는 것은 스크립트가 없을
     때(`noscript`)다. 그 자리를 잰다. 넓은 폭은 스크립트 그대로다 */
  const ctx = await b.newContext({ viewport: { width: w, height: h }, hasTouch: touch, isMobile: touch, javaScriptEnabled: !touch });
  const page = await ctx.newPage();
  let cur = A.open;
  await ctx.route('**/*', r => r.fulfill({ document: { contentType: 'text/html', body: cur }, stylesheet: { contentType: 'text/css', body: A.css },
    font: { contentType: 'font/woff2', body: font } }[r.request().resourceType()] || { status: 200, body: '' }));
  const read = () => page.evaluate(async () => {
    await document.fonts.ready;
    const q = s => document.querySelector(s), r = s => q(s).getBoundingClientRect();
    const t = r('.id-hrow>.card-title'), f = r('.id-hrow>nav.faces'), a = r('.id-hacts'), m = r('#imore>summary'), l = r('.id-tail');
    const mid = x => (x.top + x.bottom) / 2, acts = [...document.querySelectorAll('.id-hacts .btn')].map(e => e.getBoundingClientRect());
    const la = r('.id-tail .a'), lb = r('.id-tail .b'), head = r('.id-head');
    return { moreByTitle: m.top < t.bottom && m.left >= t.right - 1, facesBelow: f.top >= t.bottom - 1,
      facesActsOneRow: Math.abs(mid(f) - mid(a)) < 8, actsOneRow: new Set(acts.map(x => Math.round(x.top))).size === 1,
      actsRight: Math.round(head.right - a.right), small: [...document.querySelectorAll('.id-hacts .btn,#imore>summary,.id-tail')]
        .filter(e => e.getBoundingClientRect().height < 44 || e.getBoundingClientRect().width < 44).length,
      tailLines: lb.top >= la.bottom - 1 ? 2 : 1, tailIn: l.right <= head.right && l.left >= head.left,
      over: document.documentElement.scrollWidth - document.documentElement.clientWidth };
  });
  await page.goto('http://t/issues/1');
  out[name] = await read();
  await page.click('#imore>summary');
  await page.mouse.move(0, 0);                          // 올려 둔 채면 툴팁 상자가 폭에 섞인다
  out[name].pop = await page.evaluate(() => {
    const e = document.querySelector('.id-mpanel'), p = e.getBoundingClientRect(), s = document.querySelector('#imore>summary').getBoundingClientRect();
    return { pos: getComputedStyle(e).position, w: Math.round(p.width), right: Math.round(s.right - p.right), below: p.top >= s.bottom - 1,
      inside: p.left >= 0 && p.right <= innerWidth, over: document.documentElement.scrollWidth - document.documentElement.clientWidth };
  });
  cur = A.team;
  await page.goto('http://t/issues/2');
  out[name].team = await read();
  cur = A.open;
  await page.goto('http://t/issues/1#summary');
  if (!touch) out[name].hash = await page.evaluate(() => document.getElementById('imore').open);
  await ctx.close();
}
console.log(JSON.stringify(out));
await b.close();
"""


@needs_browser
def test_head_layout_in_a_real_browser(conn, tmp_path, monkeypatch):  # noqa: F811
    """폰은 제목과 ⋯, 면 전환과 단추의 두 줄이고 꼬리 줄은 두 줄이다. 넓은 폭은 한 줄씩이다. 긴 팀 아이디와 「고정 해제」에서도 안 넘친다.
    터치 폰의 머리 단추는 스크립트가 없을 때만 선다(판 4 — 스크립트가 있으면 「이 화면」 칸) — 폰 두 폭은 그 되살아난 머리를 잰다."""
    a = _mk(conn, "이슈 상세의 머리를 줄여 폰 첫 화면에 결과 리포트와 기록이 들게 한다")
    b = _mk(conn, "팀 일")
    tracker.set_pinned(conn, b, True)
    opened = issues.render_issue_detail("T", a)[1]
    login = "a-very-long-team-login-name-" * 4
    monkeypatch.setattr(issues, "_team_side", lambda c, row: {"mark": f"팀 · 담당 {login}", "kind": "ok", "people": [login]})
    args = {"css": str(ui.CSS), "font": str(WD / "assets" / "msr.woff2"), "open": opened, "team": issues.render_issue_detail("T", b)[1]}
    (tmp_path / "p.json").write_text(json.dumps(args), encoding="utf-8")
    js = tmp_path / "s.mjs"
    js.write_text(_JS.replace("__PW__", PW + "/index.mjs"), encoding="utf-8")
    p = subprocess.run(["node", str(js), str(tmp_path / "p.json")], capture_output=True, text=True, timeout=240)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    for name in ("phone", "small", "mid", "wide"):
        for r in (got[name], got[name]["team"]):
            assert r["moreByTitle"] and r["facesActsOneRow"] and r["actsOneRow"] and r["tailIn"] and r["over"] == 0, (name, got)
            assert r["facesBelow"] is (name in ("phone", "small")) and r["tailLines"] == (1 if name == "wide" else 2), (name, got)
        pop = got[name]["pop"]
        assert pop["pos"] == "absolute" and pop["right"] == 0 and pop["below"] and pop["inside"] and pop["over"] == 0, (name, got)
        if name in ("mid", "wide"):                                         # 폰 두 폭은 스크립트 없이 잰다
            assert got[name]["hash"] is True, (name, got)                   # `#summary` 로 오면 접힌 ⋯ 가 펴진다
    assert not any(got[n][k] if k else got[n]["team"]["small"] for n in ("phone", "small") for k in ("small", ""))      # 44px 아래 누르는 자리
    assert got["phone"]["pop"]["w"] == 342
    assert got["wide"]["pop"]["w"] == 480


_RQ_JS = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const A = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const b = await chromium.launch();
const page = await b.newPage();
let marks = '';
const doc = () => `<!doctype html><meta charset=utf-8><div class="id-head"><a class="id-tail" href="#iset">t</a>${marks}<div class="nx-line">n</div></div>
<aside class="id-side"><form data-rq action="/issues/7/req" method="post"><button>g</button></form></aside><script>window.nxToast=function(){};${A.js}</script>`;
await page.route('**/*', r => r.request().method() === 'POST' ? r.fulfill({ status: 200, contentType: 'application/json', body: '{"ok":true,"msg":"m"}' })
  : r.fulfill({ status: 200, contentType: 'text/html', body: doc() }));
await page.goto('http://t/issues/7');
const kids = () => page.evaluate(() => [...document.querySelector('.id-head').children].map(e => e.className + ':' + e.textContent).join(' '));
const out = [await kids()];
for (const m of ['<div class="id-marks">1</div>', '<div class="id-marks">2</div>', '']) {
  marks = m;
  await page.evaluate(() => { document.querySelector('aside.id-side').dataset.old = '1'; });
  await page.click('form[data-rq] button');
  await page.waitForFunction(() => !document.querySelector('aside.id-side').dataset.old);
  out.push(await kids());
}
console.log(JSON.stringify(out));
await b.close();
"""


@needs_browser
def test_marks_row_follows_requirement_changes_without_a_reload(tmp_path):
    """요건을 달고 떼면 표지 줄이 그 자리에서 서고 바뀌고 걷힌다(`web/req_card.js`) — 줄이 있을 때만 서기 때문에 바꿔 끼우기만으로는 안 생긴다."""
    (tmp_path / "p.json").write_text(json.dumps({"js": str(ui.REQ_CARD_JS)}), encoding="utf-8")
    js = tmp_path / "s.mjs"
    js.write_text(_RQ_JS.replace("__PW__", PW + "/index.mjs"), encoding="utf-8")
    p = subprocess.run(["node", str(js), str(tmp_path / "p.json")], capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout.strip().splitlines()[-1]) == [
        "id-tail:t nx-line:n", "id-tail:t id-marks:1 nx-line:n", "id-tail:t id-marks:2 nx-line:n", "id-tail:t nx-line:n"]
