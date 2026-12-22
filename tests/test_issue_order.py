"""이슈 상세 정보 면의 차례(이슈 #20621 판 1 작업 1, 결정 1·2·14) — 기록이 본문보다 먼저 서고, 본문과 옆 칸은
안에서 따로 스크롤되지 않는다. 받은 요청과 편집 중인 화면만 본문이 앞이다."""
import re

import pytest

import commits
import issues
import tracker
import ui
from test_decpanel_js import needs_browser
from test_keep_tab_js import _run


@pytest.fixture(autouse=True)
def _no_commits(monkeypatch):
    monkeypatch.setattr(commits, "discover", lambda iid: ([], ""))


def _issue(**kw):
    conn = tracker.connect()
    iid = tracker.create(conn, "차례를 재는 이슈", size="M", body=kw.pop("body", "첫 줄\n\n둘째 줄"))
    tracker.add_report(conn, iid, "결과", 10)
    conn.commit()
    conn.close()
    return iid


def _main(iid, **kw):
    """본문 열만 — `<style>` 안의 같은 이름에 걸리지 않게 자른다."""
    code, html = issues.render_issue_detail("T", iid, agents={}, **kw)
    assert code == 200
    return html[html.index('<div class="id-main">'):html.index('<aside class="id-side"')]


def _at(main, *marks):
    return [main.index(m) for m in marks]


BODY = 'class="card bodycard"'
RECORD = 'class="card isec tlsec"'
DOCS = "issue-docs"


def test_log_before_body():
    a, b = _issue(), _issue()
    conn = tracker.connect()
    iid, err = tracker.merge_register(conn, [a, b], "합친 이슈", "합친 본문")
    assert not err, err
    tracker.add_report(conn, iid, "결과", 10)
    tracker.add_decision(conn, iid, title="무엇으로 할까", body="둘 가운데 고른다", options=("가", "나"))
    conn.commit()
    conn.close()
    main = _main(iid)
    assert "병합 원본" not in main                   # 병합 원본은 옆 칸 「관계」의 접이다(이슈 #20621)
    at = _at(main, 'id="idec"', DOCS, RECORD, BODY)
    assert at == sorted(at), at
    assert main.count(BODY) == 1


def test_body_stays_right_after_reports_when_it_leads(monkeypatch):
    """받은 요청·편집 중이면 답할 결정 → 리포트 → 본문 → 기록이다(이슈 #20621 결정 14)."""
    iid = _issue()
    conn = tracker.connect()
    tracker.add_decision(conn, iid, title="무엇으로 할까", body="둘 가운데 고른다", options=("가", "나"))
    conn.commit()
    conn.close()
    monkeypatch.setattr(issues, "_recv_of", lambda conn, row: ("screen", "alice", True))
    for kw in ({}, {"edit": True}):
        main = _main(iid, **kw)
        at = _at(main, 'id="idec"', DOCS, BODY, RECORD)
        assert at == sorted(at), at


def test_body_first_when_waiting(monkeypatch):
    iid = _issue()
    monkeypatch.setattr(issues, "_recv_of", lambda conn, row: ("screen", "alice", True))
    main = _main(iid)
    at = _at(main, DOCS, BODY, RECORD)
    assert at == sorted(at), at
    assert main.count(BODY) == 1


def test_body_first_when_editing():
    iid = _issue()
    main = _main(iid, edit=True)
    at = _at(main, DOCS, BODY, RECORD)
    assert at == sorted(at), at
    assert main.count(BODY) == 1


def _view(iid):
    main = _main(iid)
    return main[main.index('<div class="pane view">'):main.index('<div class="pane edit">')]


def test_body_head():
    iid = _issue()
    conn = tracker.connect()
    created = tracker.get(conn, iid)["created"]
    conn.close()
    want = f"{ui.fmt_dt(created)} 등록할 때 쓴 글"

    def check():
        view = _view(iid)
        start = view.index('<div class="card-head bodyhead">')
        head = view[start:view.index("</div>", start)]
        assert ">본문</span>" in head and want in head, head
        label = re.search(rf'<label [^>]*for="edittog{iid}".*?</label>', head, re.S)
        assert label and "편집" in label.group(0), head
        # 예전 자리(본문 아래 단추 줄)에는 없다
        assert view.count(f'for="edittog{iid}"') == 1 and 'class="btns"' not in view, view
        assert view.index('class="card-head bodyhead"') < view.index('<div class="id-clip">')

    check()
    conn = tracker.connect()
    tracker.update(conn, iid, body="나중에 고친 본문")
    conn.commit()
    conn.close()
    check()


def _rules(css):
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    return [([s.strip() for s in m.group(1).split(",")], m.group(2))
            for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", css)]


def test_no_inner_scroll_css():
    rules = _rules(str(ui.CSS))
    side = [body for sels, body in rules if any(re.search(r"\.id-side$", s) for s in sels)]
    assert side
    for body in side:
        assert not re.search(r"position:\s*sticky|max-height|overflow", body), body
    md = [body for sels, body in rules if ".bodycard .pane.view .md" in sels]
    assert md and "max-height:none" in md[0] and "overflow:visible" in md[0], md
    assert ".pane.view .md{max-height:46vh" in str(ui.CSS), "프로젝트 브리프의 상한은 남는다"


def test_row_menu_targets_44_on_touch():
    """상세 안 행의 ⋯(리포트·첨부 지우기)는 손가락에 44px — 셸의 행 ⋯ 기본 폭은 40px 다."""
    css = re.sub(r"/\*.*?\*/", "", str(ui.IDHEAD_CSS), flags=re.S)
    coarse = css[css.index("@media (pointer:coarse)"):]
    assert re.search(r"\.id-grid :is\(\.row,\.att\)>\.rowmenu>summary\{[^}]*min-width:44px;min-height:44px", coarse), coarse[:600]
    assert re.search(r"\.id-grid :is\(\.row,\.att\)>\.rowmenu \.rmenu \.mi\{[^}]*min-height:44px", coarse), coarse[:600]


def test_phone_head_rows_stay_tight():
    """폰에서 본문 머리의 「편집」이 둘째 줄로 밀리지 않고, 「남은 일」의 44px 번호 링크가 줄 간격을 벌리지 않는다."""
    css = re.sub(r"/\*.*?\*/", "", str(ui.CSS), flags=re.S)
    assert ".card-head.bodyhead{flex-wrap:nowrap}" in css
    assert re.search(r"\.bodyhead>\.card-title\{[^}]*min-width:0", css)
    assert re.search(r"\.nx-left a\{[^}]*min-height:44px;margin:-13px 0", css)


_EDIT_JS = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const A = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const b = await chromium.launch();
const out = {};
for (const [name, vp] of [['desk', { width: 1280, height: 700 }], ['narrow', { width: 800, height: 700 }]]) {
  const page = await (await b.newContext({ viewport: vp })).newPage();
  await page.route('**/*', r => r.request().url().endsWith('/issues/7') ? r.fulfill({ status: 200, contentType: 'text/html', body: A.html }) : r.fulfill({ status: 204, body: '' }));
  await page.goto('http://t/issues/7');
  await page.addStyleTag({ content: A.css });
  await page.evaluate(() => { document.querySelector('.tlsec').style.minHeight = '2000px'; scrollTo(0, 0); });
  await page.click('.id-head label[for^="edittog"]');
  await page.waitForTimeout(100);
  out[name] = await page.evaluate(() => document.querySelector('.bodycard .pane.edit').getBoundingClientRect().top);
}
console.log(JSON.stringify(out));
await b.close();
"""


@needs_browser
def test_edit_button_brings_the_form_into_view(tmp_path, monkeypatch):
    """머리의 「편집」은 기록 아래에 선 폼을 화면 안으로 데려온다 — 누르고도 아무 일이 없어 보이지 않는다."""
    monkeypatch.setattr(commits, "discover", lambda iid: ([], ""))
    conn = tracker.connect()
    iid = tracker.create(conn, "편집할 이슈", size="M", body="본문이다.")
    conn.close()
    html = issues.render_issue_detail("T", iid, agents={})[1]
    got = _run(_EDIT_JS, {"html": html, "css": str(ui.CSS)}, tmp_path)
    assert all(0 <= y < 200 for y in got.values()), got
