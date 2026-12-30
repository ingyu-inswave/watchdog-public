"""이슈 상세 머리(이슈 #2309 판 1) — 제목과 ⋯, 꼬리 줄, 지금 할 일의 차례와 ⋯ 안에 드는 것."""
import html as _html
import json
import re
import subprocess
from pathlib import Path

import pytest

import issues
import next_view as nv
import repos
import timeline
import tracker
import ui
from test_decpanel_js import PW, needs_browser
from test_diag_view import snap  # noqa: F401
from test_next_view import conn  # noqa: F401

WD = Path(issues.__file__).resolve().parent
_REAL_FACTS = issues.repo_facts      # 저장소 값이 선 꼬리 줄은 진짜 판정이 있어야 한다 — 아래 `_repo_free` 를 되돌려 쓴다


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


_TAIL = '<div class="id-tail" id="ival" tabindex="-1" role="group" aria-label="이슈 값" data-rk-part="tail">'


def _tail(h):
    return _block(h, _TAIL)


def _vals(t):
    """꼬리 줄의 값 → `[(열쇠, 누를 수 있나, aria-label, 보이는 글)]` — 판(`template`) 속은 안 센다."""
    bare = re.sub(r"<template\b.*?</template>", "", t, flags=re.S)
    out = []
    for m in re.finditer(r'<span class="iv" data-v="(\w+)">', bare):
        span = _block(bare[m.start():], m.group(0))
        label = re.search(r'aria-label="([^"]*)"', span)
        out.append((m.group(1), "<button" in span, label.group(1) if label else "", _txt(span)))
    return out


def _facts(t):
    return _txt(_block(t, '<span class="facts">'))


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


def test_tail_values_are_buttons_and_facts_are_not(conn):  # noqa: F811
    iid = _mk(conn, "꼬리")
    t = _tail(_detail(iid))
    assert _vals(t) == [("state", True, "상태 열림 — 누르면 고른다", "열림"), ("size", True, "크기 M 하루 — 누르면 고른다", "M 하루"),
                        ("prio", True, "우선순위 보통 — 누르면 고른다", "보통"), ("owner", True, "담당 미정 — 누르면 고른다", "담당 미정")]
    for key in ("state", "size", "prio", "owner"):
        btn = re.search(rf'<button[^>]*data-v-open="{key}"[^>]*>', t).group(0)
        assert 'class="ivb"' in btn and 'aria-haspopup="dialog"' in btn and 'aria-expanded="false"' in btn
    state = re.search(r'data-v-open="state".*?</button>', t, re.S).group(0)
    assert '<span class="pill idle">열림' in state and ">expand_more</span></span>" in state      # 상태는 알약 안에 꺾쇠
    assert re.fullmatch(r"마지막 기록 \d\d-\d\d \d\d:\d\d · 회차 0 · 기록 1", _facts(t)), _facts(t)
    assert "<button" not in _block(t, '<span class="facts">') and "<a " not in _block(t, '<span class="facts">')
    link = _block(t, '<a class="id-set"')
    assert ">tune</span>" in link and _txt(link) == "설정" and ">edit<" not in t
    assert t.index('<span class="vals">') < t.index('<span class="facts">') < t.index('<a class="id-set"')


def test_tail_carries_the_panels_in_templates(conn):  # noqa: F811
    """판은 꼬리 줄 안의 `template` 이다 — 다시 받으면 함께 바뀐다. 부류·태그·마감은 줄에 값이 없어 끝에 선다."""
    iid = _mk(conn, "판")
    h = _detail(iid)
    t = _tail(h)
    keys = re.findall(r'<template data-vp="(\w+)">', t)
    assert keys == ["state", "size", "prio", "owner", "kind", "tags", "dates"]
    assert len(re.findall(r"<template data-vp=", h)) == len(keys)                       # 꼬리 줄 밖엔 없다
    for key in keys:
        assert f'data-vp-key="{key}"' in re.search(rf'<template data-vp="{key}">(.*?)</template>', t, re.S).group(1)
    assert t.index('<a class="id-set"') < t.index('<template data-vp="kind">')
    head = _head(h)
    after = head[head.index(t) + len(t):]
    assert after.startswith('<div class="iv-msg" role="alert" data-iv-msg hidden></div>')     # 까닭 줄 — 다시 그리는 자리 밖


def test_tail_plain_text_when_panels_fail(conn, monkeypatch, capsys):  # noqa: F811
    import issue_vals

    def boom(*a, **k):
        raise RuntimeError("판 고장")
    monkeypatch.setattr(issue_vals, "panels", boom)
    t = _tail(_detail(_mk(conn, "판 없이")))
    assert "<button" not in t and "<template" not in t
    assert [(k, b, x) for k, b, _, x in _vals(t)] == [("state", False, "열림"), ("size", False, "M 하루"), ("prio", False, "보통"),
                                                      ("owner", False, "담당 미정")]
    assert "판 고장" in capsys.readouterr().err


def test_tail_of_a_closed_issue_has_no_time_and_says_closed(conn):  # noqa: F811
    iid = _mk(conn, "닫은 것", state="done")
    t = _tail(_detail(iid))
    assert _vals(t)[0] == ("state", True, "상태 닫힘 — 누르면 고른다", "닫힘")
    assert _facts(t).startswith("회차 0 · ") and "마지막" not in _facts(t) and "수정" not in _facts(t)


def test_tail_label_says_the_stored_state_too(conn):  # noqa: F811
    """머리 알약은 「띄울 차례」처럼 저장된 상태와 다른 낱말일 수 있다 — 낭독 이름은 둘 다 말한다."""
    row = tracker.get(conn, _mk(conn, "띄울 차례"))
    row["state"] = "doing"
    t = issues._tail_row(row, word_html=ui.pill("warn", "띄울 차례"), rounds=1, records=1, panels={"state": "판"})
    assert 'aria-label="상태 띄울 차례, 저장된 상태 진행 — 누르면 고른다"' in t


def test_tail_last_record_is_the_latest_log_and_falls_back_to_updated(conn):  # noqa: F811
    iid = _mk(conn, "마지막 기록")
    conn.execute("DELETE FROM issue_log WHERE issue_id=?", (iid,))
    conn.execute("UPDATE issue SET updated='2001-02-03T04:05:00' WHERE id=?", (iid,))
    conn.commit()
    assert "마지막 기록 02-03 04:05" in _facts(_tail(_detail(iid))) or "마지막 기록 2001-02-03 04:05" in _facts(_tail(_detail(iid)))
    for n, at in enumerate(("2001-03-04T05:06:00", "2001-04-05T06:07:00", "2001-03-09T00:00:00")):
        tracker.add_log(conn, iid, f"글 {n}")
        conn.execute("UPDATE issue_log SET at=? WHERE id=(SELECT MAX(id) FROM issue_log)", (at,))
    conn.commit()
    assert "04-05 06:07" in _facts(_tail(_detail(iid)))


def test_tail_repo_and_project_values(conn, monkeypatch):  # noqa: F811
    monkeypatch.setattr(issues, "repo_facts", _REAL_FACTS)
    iid = _mk(conn, "저장소와 프로젝트")
    ids = [tracker.project_create(conn, k, n) for k, n in (("aa", "알파 일"), ("bb", "베타 일"))]
    conn.commit()
    v = _vals(_tail(_detail(iid)))
    assert [k for k, *_ in v] == ["state", "size", "prio", "owner", "repo", "proj"]
    assert v[4][3] == "저장소 안 정함" and v[5][3] == "프로젝트 없음" and v[5][2] == "프로젝트 없음 — 누르면 고른다"
    conn.executemany("INSERT INTO issue_project(issue_id, project_id) VALUES(?,?)", [(iid, p) for p in ids])
    conn.commit()
    t = _tail(_detail(iid))
    assert re.fullmatch(r"프로젝트 (알파|베타) 일 외 1개", _vals(t)[5][3])
    proj = re.search(r'data-v-open="proj".*?</button>', t, re.S).group(0)
    assert '<span class="ivk">프로젝트</span>' in proj
    repo = re.search(r'data-v-open="repo".*?</button>', t, re.S).group(0)
    assert '<span class="ivk">저장소</span>' in repo and ">folder_open</span>" in repo         # 폰은 앞머리 대신 아이콘
    assert " no" in re.search(r'class="ivx[^"]*"', repo).group(0)                             # 안 정한 값은 회색


def _side(h):
    return _block(h, '<section class="sblk kv" id="iset"')


def test_settings_rows_on_the_tail_are_marked_duplicates(conn):  # noqa: F811
    tracker.project_create(conn, "work", "일감")
    conn.commit()
    side = _side(_detail(_mk(conn, "겹친 줄")))
    rows = re.findall(r'<details class="kvr([^"]*)"[^>]*data-keep="iset-(\w+)"><summary data-v-open="(\w+)"', side)
    assert [(k, "kvr-dup" in c, o) for c, k, o in rows] == [
        ("state", True, "state"), ("prio", True, "prio"), ("size", True, "size"), ("kind", False, "kind"),
        ("owner", True, "owner"), ("tags", False, "tags"), ("proj", True, "proj"), ("dates", False, "dates")]
    assert '<div class="kvr rc-krow">' in side                                    # 다시 챙길 날은 겹치지 않는다
    css = re.sub(r"/\*.*?\*/", "", str(ui.IDHEAD_CSS), flags=re.S).replace("\n", "")
    assert "@media (scripting:enabled){#iset .kvr-dup{display:none}.sheet>#iset .kvr-dup{display:block}}" in css


def test_settings_rows_stay_when_the_panels_could_not_be_drawn(conn, monkeypatch):  # noqa: F811
    """판을 못 그리면 꼬리 줄은 글자뿐이다 — 겹친 줄까지 감추면 고칠 자리가 없다."""
    import issue_vals
    monkeypatch.setattr(issues, "repo_facts", _REAL_FACTS)
    tracker.project_create(conn, "work", "일감")
    conn.commit()
    iid = _mk(conn, "판 없음")
    assert "kvr-dup" in _side(_detail(iid))
    def boom(*a, **k):
        raise RuntimeError("시험")
    monkeypatch.setattr(issue_vals, "panels", boom)
    h = _detail(iid)
    assert "button" not in _tail(h) and "kvr-dup" not in _side(h) and 'data-keep="iset-repo"' in _side(h)


def test_settings_rows_of_a_team_issue_include_the_team_assignee(conn, monkeypatch):  # noqa: F811
    monkeypatch.setattr(issues, "repo_facts", _REAL_FACTS)
    monkeypatch.setattr(issues, "_team_side", lambda c, row: {"mark": "팀 · 담당 abc", "kind": "ok", "people": ["abc"]})
    side = _side(_detail(_mk(conn, "팀 일")))
    dup = re.findall(r'<details class="kvr[^"]*kvr-dup[^"]*" data-keep="iset-(\w+)"', side)
    assert dup == ["state", "prio", "size", "owner", "repo", "assignee"]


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
    assert [x for *_, x in _vals(t)] == ["열림", "크기 미지정", "보통", "담당 클로드"]
    assert _vals(t)[1][2] == "크기 미지정 — 누르면 고른다" and _facts(t).endswith("· 기록 1 · 유지보수")


def test_tail_records_match_timeline(conn):  # noqa: F811
    iid = _mk(conn, "기록 많은 것")
    for n in range(5):
        tracker.add_log(conn, iid, f"한 마디 {n}")
    n = len(timeline.events(conn, iid))
    assert n >= 6 and f"기록 {n}" in _facts(_tail(_detail(iid)))


def test_tail_team_issue_shows_the_team_assignee_after_the_owner(conn):  # noqa: F811
    row = tracker.get(conn, _mk(conn, "팀 일"))
    row["assignee"] = "abc"
    kw = {"word_html": ui.pill("idle", "열림"), "rounds": 0, "records": 1}
    t = issues._tail_row(row, team={"mark": "팀 · 담당 abc", "kind": "ok", "people": ["abc"]}, **kw)
    assert [k for k, *_ in _vals(t)] == ["state", "size", "prio", "owner", "assignee"]
    assert _vals(t)[4][3] == "팀 담당 abc"
    assert 'data-teammark="팀 · 담당 abc">팀</span>' in t
    assert '<span class="tph">팀 담당 abc · </span>' in t                       # 폰은 팀 담당이 사실의 글이다
    t = issues._tail_row(row, team={"mark": "팀 · 담당(꺼짐) abc", "kind": "warn", "people": []}, **kw)
    assert _vals(t)[4][3] == "팀 담당 abc(꺼짐)"
    t = issues._tail_row(row, team={"mark": "개인", "kind": "idle", "people": None}, **kw)
    assert 'data-teammark="개인">개인</span>' in t and "담당 미정" in _txt(t) and "tph" not in t
    assert _facts(t).endswith("· 기록 1 · 개인")
    assert "data-teammark" not in issues._tail_row(row, **kw)                # 합류하지 않은 콘솔


def test_fold_outside_only_when_launch_stands(conn):  # noqa: F811
    h = _detail(_mk(conn, "띄울 차례"))
    head = _head(h)
    line = _block(head, '<div class="nx-line')
    rest = head[head.index(line) + len(line):]
    assert "rc-line" not in head and rest.startswith('<div data-rk-part="rc"></div><details class="lfold">')            # 안 걸린 이슈는 머리 카드에 다시 챙길 날 줄이 없다(#20485 5-2) — 머리 카드 직계, 머리 줄 바로 다음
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


def test_marks_row_is_gone(conn):  # noqa: F811
    """표지 줄(요건 칩, 「후속 열림」 알약)은 관계 칸의 요건 줄과 「남은 일」 줄이 맡는다(이슈 #20621)."""
    done = _mk(conn, "앞 판", state="done")
    _mk(conn, "열린 후속", parent_id=done)
    for iid in (done, _mk(conn, "요건", is_req=1)):
        h = _detail(iid)
        assert "id-marks" not in h and "후속 열림" not in h and "rq-chip" not in h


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
    const seen = [...document.querySelectorAll('.id-tail .ivb,.id-tail .id-set')].filter(e => e.getClientRects().length);
    const mid = x => (x.top + x.bottom) / 2, acts = [...document.querySelectorAll('.id-hacts .btn')].map(e => e.getBoundingClientRect());
    const la = r('.id-tail .vals'), lb = r('.id-tail .facts'), head = r('.id-head');
    return { moreByTitle: m.top < t.bottom && m.left >= t.right - 1, facesBelow: f.top >= t.bottom - 1,
      facesActsOneRow: Math.abs(mid(f) - mid(a)) < 8, actsOneRow: new Set(acts.map(x => Math.round(x.top))).size === 1,
      actsRight: Math.round(head.right - a.right), small: [...document.querySelectorAll('.id-hacts .btn,#imore>summary'), ...seen]
        .filter(e => e.getBoundingClientRect().height < 44 || e.getBoundingClientRect().width < 44).length,
      tailH: Math.round(l.height), shown: [...document.querySelectorAll('.id-tail .iv')].filter(e => e.getClientRects().length).map(e => e.dataset.v),
      tailLines: Math.abs(mid(la) - mid(lb)) < 8 ? 1 : 2, tailIn: l.right <= head.right + 8 && l.left >= head.left - 8,
      clipped: seen.filter(e => e.getBoundingClientRect().right > l.right + 1).length,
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
    """폰은 제목과 ⋯, 면 전환과 단추의 두 줄이고 꼬리 줄은 두 줄 56px 이다. 마우스 창은 좁으면 줄을 바꾼다. 긴 팀 아이디·프로젝트·저장소 이름에서도 안 넘친다.
    터치 폰의 머리 단추는 스크립트가 없을 때만 선다(판 4 — 스크립트가 있으면 「이 화면」 칸) — 폰 두 폭은 그 되살아난 머리를 잰다."""
    monkeypatch.setattr(issues, "repo_facts", _REAL_FACTS)
    long = "이름이아주긴프로젝트이름이름이름이름이름이름이름이름이름이름"
    pid = tracker.project_create(conn, "long", long)
    repos.add(conn, "aa", github="x/y", base="main", label=long + " 저장소")
    a = _mk(conn, "이슈 상세의 머리를 줄여 폰 첫 화면에 결과 리포트와 기록이 들게 한다", tags="repo:aa")
    b = _mk(conn, "팀 일", owner="claude", tags="repo:aa")
    conn.executemany("INSERT INTO issue_project(issue_id, project_id) VALUES(?,?)", [(a, pid), (b, pid)])
    conn.commit()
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
            assert r["facesBelow"] is (name in ("phone", "small")) and r["clipped"] == 0, (name, got)
            if name in ("phone", "small"):                                  # 두 줄 56px — 팀 담당과 프로젝트는 줄에서 숨는다
                assert r["tailH"] == 56 and r["tailLines"] == 2 and r["shown"] == ["state", "size", "prio", "owner", "repo"], (name, got)
            if name == "wide":
                assert r["shown"][-1] == "proj", (name, got)          # 긴 이름이면 줄을 바꾼다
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
let n = 0;
const doc = () => `<!doctype html><meta charset=utf-8><div class="id-head"><a class="id-tail" href="#iset">t</a><div class="nx-line">n</div></div>
<aside class="id-side"><form data-rq action="/issues/7/req" method="post"><button>g</button></form><details data-keep-tab="rel-req"><summary>요건 ${n}</summary></details></aside><script>window._keepTab=function(root,old){root.querySelector('details').open=old.querySelector('details').open;};window.nxToast=function(){};${A.js}</script>`;
await page.route('**/*', r => r.request().method() === 'POST' ? r.fulfill({ status: 200, contentType: 'application/json', body: '{"ok":true,"msg":"m"}' })
  : r.fulfill({ status: 200, contentType: 'text/html', body: doc() }));
await page.goto('http://t/issues/7');
const kids = () => page.evaluate(() => { const d = document.querySelector('aside.id-side details'); return [d.textContent, d.open]; });
await page.evaluate(() => { document.querySelector('aside.id-side details').open = true; });
const out = [await kids()];
for (const m of [1, 2]) {
  n = m;
  await page.evaluate(() => { document.querySelector('aside.id-side').dataset.old = '1'; });
  await page.click('form[data-rq] button');
  await page.waitForFunction(() => !document.querySelector('aside.id-side').dataset.old);
  out.push(await kids());
}
console.log(JSON.stringify(out));
await b.close();
"""


_LONG_JS = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const A = JSON.parse(fs.readFileSync(process.argv[2], 'utf8')), font = fs.readFileSync(A.font), b = await chromium.launch(), out = {};
for (const w of [320, 344, 360, 375, 390, 412, 430, 480]) {
  const ctx = await b.newContext({ viewport: { width: w, height: 844 }, hasTouch: true, isMobile: true, javaScriptEnabled: false }), page = await ctx.newPage();
  await ctx.route('**/*', r => r.fulfill({ document: { contentType: 'text/html', body: A.html }, stylesheet: { contentType: 'text/css', body: A.css },
    font: { contentType: 'font/woff2', body: font } }[r.request().resourceType()] || { status: 200, body: '' }));
  await page.goto('http://t/issues/1');
  out[w] = await page.evaluate(async () => { await document.fonts.ready;
    const set = document.querySelector('.id-set').getBoundingClientRect(), at = (x, y) => document.elementFromPoint(x, y), y = set.top + 22;
    // 값마다 가운데를 짚어 그 값이 나오면 보이는 것이다. 보이는 것의 오른쪽 끝이 「설정」을 넘으면 겹친다
    const vals = [...document.querySelectorAll('.id-tail .iv')].filter(e => e.getClientRects().length).map(e => { const i = e.querySelector('.ivb').getBoundingClientRect(),
      hit = at((i.left + i.right) / 2, y); return { v: e.dataset.v, seen: !!hit && e.querySelector('.ivb').contains(hit), left: i.left, right: i.right, w: i.width }; }).filter(x => x.seen);
    return { shown: vals.map(x => x.v), over: Math.max(...vals.map(x => x.right)) - set.left, least: Math.min(...vals.map(x => x.w)),
      set: !!at((set.left + set.right) / 2, y).closest('.id-set'), page: document.documentElement.scrollWidth - innerWidth }; });
  await ctx.close();
}
console.log(JSON.stringify(out)); await b.close();
"""


@needs_browser
def test_a_long_state_never_pushes_the_values_over_the_settings_button(conn, tmp_path, monkeypatch):  # noqa: F811
    """폰에서 상태 글이 길면(「예약 · API 자리가 나면」) 44px 를 못 지키는 저장소가, 더 좁으면 담당까지 통째로 빠진다. 「설정」의 아이콘에는 아무것도 안 겹친다."""
    monkeypatch.setattr(issues, "repo_facts", _REAL_FACTS)
    repos.add(conn, "aa", github="x/y", base="main", label="proj")
    iid = _mk(conn, "자리를 기다린다", size="S", tags="repo:aa,wait:api")
    page = issues.render_issue_detail("T", iid)[1]
    assert "예약 · API 자리가 나면" in page
    (tmp_path / "p.json").write_text(json.dumps({"css": str(ui.CSS), "font": str(WD / "assets" / "msr.woff2"), "html": page}), encoding="utf-8")
    js = tmp_path / "s.mjs"
    js.write_text(_LONG_JS.replace("__PW__", PW + "/index.mjs"), encoding="utf-8")
    p = subprocess.run(["node", str(js), str(tmp_path / "p.json")], capture_output=True, text=True, timeout=240)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    for w, r in got.items():
        assert r["over"] <= (12 if w == "320" else 0) and r["set"] and r["least"] >= 43.5 and r["page"] == 0, (w, got)
    assert {w: r["shown"][3:] for w, r in got.items()} == {
        "320": [], "344": [], "360": [], "375": ["owner"], "390": ["owner"], "412": ["owner"], "430": ["owner"], "480": ["owner", "repo"]}


@needs_browser
def test_side_is_redrawn_after_a_requirement_change_and_keeps_open_folds(tmp_path):
    """요건을 달고 떼면 옆 칸이 그 자리에서 다시 그려지고 펴 둔 접이가 이어진다(`web/req_card.js` `refresh`)."""
    (tmp_path / "p.json").write_text(json.dumps({"js": str(ui.REQ_CARD_JS)}), encoding="utf-8")
    js = tmp_path / "s.mjs"
    js.write_text(_RQ_JS.replace("__PW__", PW + "/index.mjs"), encoding="utf-8")
    p = subprocess.run(["node", str(js), str(tmp_path / "p.json")], capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout.strip().splitlines()[-1]) == [["요건 0", True], ["요건 1", True], ["요건 2", True]]
