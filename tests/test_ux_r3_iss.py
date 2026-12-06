"""이슈 #760 관제소 UI/UX 3회차 — ISS 묶음 그물.

SYS-E · G2-1·5·6·9·10·12·18·22 · G3-1·5·7·8·9·10·11·12·13·14·15·20·21·22·
24·25·26·28·29. 감사 결과(finding)의 관찰·원인이 계약이다. 여기서 재는 것은
렌더 문자열·CSS 규칙·(node 가 있으면) 인라인 스크립트의 **실제 동작**이고, 픽셀은
라이브 A/B 스윕이 잰다 — pytest 는 브라우저가 아니다."""
import html as _html
import json
import os
import re
import shutil
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import batch               # noqa: E402
import decisions           # noqa: E402
import issue_file          # noqa: E402
import issues              # noqa: E402
import merge_queue         # noqa: E402
import plan                # noqa: E402
import projects            # noqa: E402
import tracker             # noqa: E402
import ui                  # noqa: E402
import verdict             # noqa: E402
from helpers import clocks_in, css_rule, media_block  # noqa: E402


def _node(js):
    """node 로 JS 한 토막을 돌려 마지막 `console.log` 의 JSON 을 돌려준다."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — 인라인 스크립트 동작 검사를 건너뛴다")
    p = subprocess.run([node, "-e", js], capture_output=True, text=True,
                       timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


# ── SYS-E 이슈 로그의 [잔여 본문] 줄 ─────────────────────────────────────

def _log_row(html, lid):
    # 로그 행은 타임라인 항목 `.tli` 다(이슈 #1081, 태그 줄은 `tli sys logtag`) — 항목 머리를 id 로 찾고
    # 클래스는 묻지 않는다.
    i = html.rindex('<div class="tli', 0, html.index(f'id="log{lid}"'))
    j = html.index("</a></div>", i) + len("</a></div>")
    return html[i:j]


def test_sys_e_continue_body_log_folds_to_one_line_summary():
    """전문(평균 2K자)을 펴지 않고 요약 한 줄 접이로 낸다 — 요약은 마크다운
    기호를 걷은 첫 줄, 펼치면 오늘과 같은 전문. 편집 링크·출처 배지는 그대로."""
    tag = issues.CONTINUE_BODY_TAG
    body = (f"{tag} # 판 1 — 눈 게이트 **재검토** `12차` 뒤 마무리\n\n"
            "워크트리 `~/x` 에서 **HANDOFF.md** 를 먼저 읽어라.\n"
            "## 첫 액션\n1. 답을 읽는다")
    conn = tracker.connect()
    iid = tracker.create(conn, "이어달리기", size="M")
    lid = tracker.add_log(conn, iid, body,
                          src=("cli", "issue-handoff", "fd065f19"))
    plain = tracker.add_log(conn, iid, "평범한 댓글 **굵게**")
    conn.close()
    code, html = issues.render_issue_detail("tok", iid)
    assert code == 200
    row = _log_row(html, lid)
    assert '<details class="fold-inline' in row
    summ = re.search(r"<summary[^>]*>(.*?)</summary>", row, re.S).group(1)
    text = _html.unescape(re.sub(r"<[^>]+>", "", summ))
    assert "[잔여 본문] 판 1 — 눈 게이트 재검토 12차 뒤 마무리" in text
    for mark in ("**", "`", "# ", "HANDOFF", "첫 액션"):
        assert mark not in text, (mark, text)
    assert "<br>" not in summ
    # 한 줄 — 넘치면 말줄임(글이 길어도 줄이 안 는다). 인라인 style 이 아니라 `.tsum` 규칙이 진다(#1081).
    assert 'class="tsum"' in summ
    with open(os.path.join(os.path.dirname(issues.__file__), "web", "shell.css"), encoding="utf-8") as f:
        rule = css_rule(f.read(), ".tli.logtag details.fold-inline>summary .tsum")
    assert "white-space:nowrap" in rule and "text-overflow:ellipsis" in rule
    # 펼치면 오늘과 같은 전문
    full = ui.esc(body).replace("\n", "<br>")
    assert full in row[row.index("</summary>"):]
    # 편집 링크·출처 배지는 그대로
    assert f"editlog={lid}#log{lid}" in row
    assert 'class="logsrc"' in row and "fd065f19" in row
    # 평범한 로그 줄은 종전 그대로
    prow = _log_row(html, plain)
    assert "<details" not in prow
    assert "평범한 댓글 **굵게**" in prow


# ── G2-1 판정 칸 「안 함」 확인 ─────────────────────────────────────────

def _vform_tag(html, iid):
    i = html.index(f'action="/issues/{iid}/verdict">')
    return html[html.rindex("<form", 0, i):i]


def _untriaged_row():
    conn = tracker.connect()
    iid = tracker.create(conn, "판정 대상", size="M")
    row = dict(tracker.get(conn, iid))
    conn.close()
    return iid, row


def _onsubmit(tag):
    m = re.search(r'onsubmit="([^"]*)"', tag)
    assert m, f"판정 폼에 onsubmit 이 없다: {tag}"
    return _html.unescape(m.group(1))


def test_g2_1_drop_confirm_says_cut_and_open_decision_count():
    iid, row = _untriaged_row()
    html = issues.issue_rows([row], "tok", "/issues",
                             decisions={iid: [{"title": "가"}, {"title": "나"}]})
    js = _onsubmit(_vform_tag(html, iid))
    assert "confirm(" in js and '"drop"' in js
    assert "절단" in js and "미응답 결정 2건" in js


def test_g2_1_no_open_decisions_still_confirms_the_cut():
    iid, row = _untriaged_row()
    js = _onsubmit(_vform_tag(issues.issue_rows([row], "tok", "/issues"), iid))
    assert "절단" in js and "미응답 결정" not in js


def test_g2_1_confirm_fires_only_for_drop():
    """실제로 돌려 본다 — 클로드·내가는 확인 없이 지나가고, 안 함만 묻는다.
    확인에서 취소하면 제출이 멈춘다(onsubmit 이 false)."""
    iid, row = _untriaged_row()
    html = issues.issue_rows([row], "tok", "/issues",
                             decisions={iid: [{"title": "가"}]})
    js = _onsubmit(_vform_tag(html, iid))
    got = _node(
        "var asked=[];function confirm(m){asked.push(m);return false}"
        f"var h=new Function('confirm',{json.dumps('return function(){' + js + '}')})(confirm);"
        "var out={};"
        "['claude','me','','drop'].forEach(function(v){"
        "  out[v]=h.call({elements:{verdict:{value:v}}})});"
        "console.log(JSON.stringify({out:out,asked:asked}))")
    assert got["out"]["claude"] is True and got["out"]["me"] is True
    assert got["out"][""] is True          # 아무것도 안 골랐으면 서버가 거절한다
    assert got["out"]["drop"] is False     # 확인에서 취소 → 제출 안 함
    assert len(got["asked"]) == 1 and "미응답 결정 1건" in got["asked"][0]


# ── G2-12 가로 폰에서 빠른등록 자동 펼침 ─────────────────────────────────

_MQ_FAKE = r"""
function mq(w,h,p){return function(q){
  var ok=q.split(/\s+and\s+/).every(function(a){
    var m=/^\((min-width|min-height|max-width|max-height|pointer):\s*([a-z0-9]+?)(px)?\)$/.exec(a.trim());
    if(!m)throw new Error('모르는 질의 '+a);
    var v=m[2];
    if(m[1]==='min-width')return w>=+v;if(m[1]==='max-width')return w<=+v;
    if(m[1]==='min-height')return h>=+v;if(m[1]==='max-height')return h<=+v;
    return p===v;});
  return {matches:ok};}}
function run(src,w,h,p){
  var d={tagName:'DETAILS',open:false};
  var document={currentScript:{previousElementSibling:d}};
  var matchMedia=mq(w,h,p);
  eval(src);
  return d.open;}
"""


def test_g2_12_quick_add_auto_opens_only_where_it_leaves_room():
    """가로 폰(844×390, 손가락)은 폭만 보면 데스크톱이라 폼이 펼쳐져 목록이
    0행이었다. 폭 701+ 에 더해 (높이 600+ 또는 마우스)여야 연다."""
    page = issues.quick_form("TOK", "/issues", fold=True)
    src = re.search(r"<script>(.*?)</script>", page, re.S).group(1)
    cases = {"land": (844, 390, "coarse"), "desk": (1280, 800, "fine"),
             "tablet": (1024, 768, "coarse"), "phone": (390, 844, "coarse"),
             "shortdesk": (1280, 500, "fine")}
    got = _node(_MQ_FAKE + "var src=" + json.dumps(src) + ";var r={};"
                + "".join(f"r[{json.dumps(k)}]=run(src,{w},{h},'{p}');"
                          for k, (w, h, p) in cases.items())
                + "console.log(JSON.stringify(r))")
    assert got == {"land": False, "desk": True, "tablet": True,
                   "phone": False, "shortdesk": True}


# ── G2-18 상세 머리 제목 줄바꿈 ──────────────────────────────────────────

def test_g2_18_detail_head_title_carries_wrap_class():
    conn = tracker.connect()
    iid = tracker.create(conn, "아주 긴 제목 " * 6, size="M")
    conn.close()
    _code, html = issues.render_issue_detail("tok", iid)
    assert re.search(rf'<span class="card-title wrap">#{iid} 아주 긴 제목', html)
    # 다른 카드 머리(계보 카드 등)는 그대로 한 줄 말줄임이다 — 줄바꿈은 상세 머리 하나뿐
    assert '<span class="card-title">' in html and html.count('card-title wrap') == 1


# ── G2-22 빈 목록 문구 ──────────────────────────────────────────────────

def _empty_card(html):
    i = html.index('<p class="empty">')
    return html[html.rindex('<div class="card">', 0, i):html.index("</div>", i)]


def test_g2_22_empty_db_points_at_quick_add():
    card = _empty_card(issues.render_issues_page("TOK"))
    assert "아직 이슈가 없다" in card and "위 빠른등록으로 담는다" in card


def test_g2_22_empty_archive_says_what_archive_is():
    conn = tracker.connect()
    tracker.create(conn, "열린 일", size="M")
    conn.close()
    html = issues.render_issues_page("TOK", archived=True)
    card = _empty_card(html)
    assert "보관 중인 이슈가 없다" in card and "「보관」" in card
    assert "아직 이슈가 없다" not in html


def test_g2_22_filter_or_search_miss_offers_a_way_out():
    conn = tracker.connect()
    tracker.create(conn, "열린 일", size="M", tags="a")
    conn.close()
    html = issues.render_issues_page("TOK", tag="없는태그")
    card = _empty_card(html)
    assert "조건에 맞는 이슈가 없다" in card
    assert 'href="/issues?view=list"' in card
    assert "아직 이슈가 없다" not in html
    # 거르기 글만의 0건은 공용 0건 줄이 말한다(이슈 #20007 판 3, 판단 29) — 푸는 길은 칸의 지우기 단추
    html = issues.render_issues_page("TOK", q="zzz-없음")
    assert "「zzz-없음」에 맞는 이슈가 없다" in html and '<p class="empty">' not in html
    assert "아직 이슈가 없다" not in html


def test_g2_22_chip_plus_text_miss_keeps_the_card_not_the_zero_row():
    """칩(태그)과 글이 함께 걸린 0건 — 공용 0건 줄은 글만 탓하고 「필터·검색 풀고 전체 보기」 한 번에 다 푸는 길을 잃는다.
    카드가 말하고 뿌리에 `data-wd-nozero` 가 서서 엔진도 0건 줄을 켜지 않는다(이슈 #20007 판 3 리뷰). 글만의 0건은 그대로 0건 줄."""
    conn = tracker.connect()
    tracker.create(conn, "열린 일", size="M", tags="a")
    conn.close()
    html = issues.render_issues_page("TOK", tag="a", q="zzz-없음")
    card = _empty_card(html)
    assert "조건에 맞는 이슈가 없다" in card and 'href="/issues?view=list"' in card and "필터·검색 풀고 전체 보기" in card
    root = re.search(r'<div class="iss-list"[^>]*>', html).group(0)
    assert "data-wd-nozero" in root
    assert "「zzz-없음」에 맞는 이슈가 없다" not in html          # 0건 줄은 숨은 빈 틀(글 없음)
    assert re.search(r'<div class="fbox-zero" data-wd-fzero[^>]*hidden>', html)
    # 반대 상태 — 글만의 0건은 공용 0건 줄이 보이고 카드·nozero 가 없다
    html = issues.render_issues_page("TOK", q="zzz-없음")
    root = re.search(r'<div class="iss-list"[^>]*>', html).group(0)
    assert "「zzz-없음」에 맞는 이슈가 없다" in html and '<p class="empty">' not in html
    assert "data-wd-nozero" not in root


def test_capped_list_drops_server_total_so_the_count_reads_plus(monkeypatch):
    """조회 상한에 닿은 목록 — 센 수가 전체가 아니라 `data-wd-total` 을 빼서 엔진이 「n건+」로 말한다. 상한 아래면 수를 싣는다."""
    conn = tracker.connect()
    for i in range(3):
        tracker.create(conn, f"상한 일 {i}", size="M")
    conn.close()
    root = lambda h: re.search(r'<div class="iss-list"[^>]*>', h).group(0)   # noqa: E731
    assert 'data-wd-total="3"' in root(issues.render_issues_page("TOK", q="상한"))
    monkeypatch.setattr(issues, "LIST_LIMIT", 3)
    r = root(issues.render_issues_page("TOK", q="상한"))
    assert 'data-q="상한"' in r and "data-wd-total" not in r


def test_g2_22_filter_that_only_matches_done_says_so():
    """완료만 걸린 필터 — 바로 아래 「완료」 줄이 그 건을 가리키는데 「없다」만
    말하면 화면이 두 말을 한다."""
    conn = tracker.connect()
    iid = tracker.create(conn, "끝난 일", size="M", tags="t1")
    tracker.update(conn, iid, state="done")
    conn.close()
    # 태그 거르기 — 「완료」 줄 링크(만든 순 「끝남」)가 태그를 못 싣으니 수를 빼고 글만 둔다(#2344 판 2 결정)
    card = _empty_card(issues.render_issues_page("TOK", tag="t1"))
    assert "조건에 맞는 미결 이슈가 없다" in card and "완료는 아래 「완료」 줄" in card
    # 검색어만 — 링크가 q 를 실으니 가는 곳에서 보이는 수를 적는다
    card = _empty_card(issues.render_issues_page("TOK", q="끝난"))
    assert "조건에 맞는 미결 이슈가 없다" in card and "완료 1건" in card


# ── G2-5 「리포트가 말한 파일」 ─────────────────────────────────────────

_REPORT = (
    '<html><head><style>body{font:14px/1.5 sans-serif} td.num{x:1}'
    ' code.cmd{y:2} .f.sum{z:3} p.back{margin:1.5em}</style>'
    '<script>var a="lib/y.js"; l.a=1;</script></head><body>'
    '<img src="data:image/png;base64,AAAA/BBB.png">'
    '<a href="https://192.0.2.8:8097/git/claude/abc.def">링크</a>'
    '<p>수정: <code>tools/watchdog/verdict.py</code>, ui.py, README.md, '
    '12.5px, 1.45, f.sum, 192.0.2.8, code.cmd, 14px/1.5 와 '
    'docs/console-screens.md</p></body></html>')


def test_g2_5_claimed_paths_reads_text_not_css_or_tags():
    assert verdict.claimed_paths(_REPORT) == [
        "tools/watchdog/verdict.py", "ui.py", "README.md",
        "docs/console-screens.md"]


def test_g2_5_claimed_paths_fold_beyond_six():
    claimed = [f"src/f{i}.py" for i in range(9)]
    out = verdict._compare_html(claimed, ["src/f0.py"])
    head = out[:out.index("<details")]
    assert all(f"src/f{i}.py" in head for i in range(6))
    assert "src/f6.py" not in head
    fold = out[out.index('<details class="fold-inline">'):]
    assert "<summary>3개 더</summary>" in fold
    assert all(f"src/f{i}.py" in fold for i in (6, 7, 8))
    # 여섯 이하면 접이가 없다
    assert "<details" not in verdict._compare_html(claimed[:6], [])


# ── G2-6 회차 카드의 빈 첨부 카드 ────────────────────────────────────────

def _session(c, iid, created):
    c.execute("INSERT INTO issue_session (issue_id, tmux, claude_sid, created,"
              " bg_id) VALUES (?,?,?,?,?)",
              (iid, f"t{created}", "", created, created[-8:]))
    c.commit()


def test_g2_6_round_card_has_no_empty_upload_card():
    conn = tracker.connect()
    iid = tracker.create(conn, "회차", size="M")
    _session(conn, iid, "2026-09-02T10:00:00+09:00")
    issue_file.save(conn, iid, "참고.txt", b"x")         # 증적 아님
    conn.close()
    html = verdict.render_session_cards("tok", iid)
    assert "1회차" in html
    for s in ("파일 올리기", "upload-form", "첨부 파일", "참고.txt"):
        assert s not in html, s


def test_g2_6_round_evidence_is_a_list_without_upload_form():
    conn = tracker.connect()
    iid = tracker.create(conn, "회차", size="M")
    _session(conn, iid, "2026-09-02T10:00:00+09:00")
    fid = issue_file.save(conn, iid, "test-output.txt", b"3 passed")
    conn.execute("UPDATE issue_file SET evidence=1 WHERE id=?", (fid,))
    conn.commit()
    conn.close()
    html = verdict.render_session_cards("tok", iid)
    assert "test-output.txt" in html and "증적" in html
    assert f'href="/issues/{iid}/file/{fid}"' in html
    assert "파일 올리기" not in html and "upload-form" not in html
    assert f'action="/issues/{iid}/file"' not in html


# ── G2-9 답한 주체 라벨 ──────────────────────────────────────────────────

_BY = ("user", "user-via-session", "session-decided", "session-default",
       "default-auto", "backfill")


def _answered(by_list):
    conn = tracker.connect()
    iid = tracker.create(conn, "결정 묶음", size="M")
    for i, by in enumerate(by_list):
        did = tracker.add_decision(conn, iid, title=f"결정{i}", body=f"본문{i}",
                                   options=["가", "나"], default_opt=1)
        tracker.answer_decision(conn, did, answer="1) 가", answer_opt=1, by=by)
    conn.close()
    return iid


def test_g2_9_all_view_speaks_korean_not_identifiers():
    _answered(_BY)
    html = decisions.render_page("tok", {"f": ["all"]})
    for raw in _BY:
        assert f"· {raw})" not in html, raw
    for by in _BY:
        assert f"· {decisions.ANSWERED_BY_LABEL[by]})" in html, by
    assert decisions.ANSWERED_BY_LABEL["user"] == "직접"
    assert decisions.ANSWERED_BY_LABEL["default-auto"] == "자동 기본값"
    assert decisions.ANSWERED_BY_LABEL["backfill"] == "옛 로그"


def test_g2_9_revert_rows_use_the_same_labels():
    _answered(("default-auto", "session-default", "session-decided"))
    html = decisions.render_page("tok", {"f": ["revert"]})
    for by in ("default-auto", "session-default", "session-decided"):
        assert f"· {decisions.ANSWERED_BY_LABEL[by]})" in html, by


def test_g2_9_answer_log_suffix_is_unchanged():
    """로그 글은 저장값이다 — 라벨 사전을 옮겨도 글자가 한 자도 안 바뀐다."""
    conn = tracker.connect()
    iid = tracker.create(conn, "로그", size="M")
    a = tracker.add_decision(conn, iid, title="대리", body="b", options=["가", "나"])
    b = tracker.add_decision(conn, iid, title="직접", body="b", options=["가", "나"])
    conn.close()
    assert decisions.handle_answer(a, {"opt": ["1"], "via": ["session"]})[0] == 200
    assert decisions.handle_answer(b, {"opt": ["2"]})[0] == 200
    conn = tracker.connect()
    logs = [e["text"] for e in tracker.logs(conn, iid)]
    conn.close()
    assert "[결정] 대리 → 1) 가 (대화, 세션 대리기록)" in logs
    assert "[결정] 직접 → 2) 나" in logs


# ── G2-10 결정 본문의 접두·제목 되풀이 ───────────────────────────────────

def _decision(raw):
    p = tracker.parse_decision(raw)
    conn = tracker.connect()
    iid = tracker.create(conn, "결정 표시", size="M")
    did = tracker.add_decision(conn, iid, title=p["title"], body=p["body"],
                               options=p["options"],
                               default_opt=p["default_opt"])
    conn.close()
    return did


def _first_meta(html, did):
    row = html[html.index(f'id="d{did}"'):]
    row = row[:row.index('<div class="row drow"', 10)] \
        if '<div class="row drow"' in row[10:] else row
    # 열린 결정의 본문은 「배경」(이슈 #1326 결정 2·16 — 펴진 `bgfull`, 접힌 `bgd` 의 `clamp`), 읽기 전용 행은 `meta` 다
    # 여러 문장 배경은 줄마다 목록 한 칸이다(이슈 #2373) — 첫 칸이 본문 머리다
    for pat in (r'<p class="bgfull"><span class="lbl2">배경</span> (.*?)</p>',
                r'<div class="bgfull"><span class="lbl2">배경</span> <ul class="bgl"><li>(.*?)</li>',
                r'<span class="clamp">(.*?)</span>',
                r'<p class="meta">(.*?)</p>'):
        m = re.search(pat, row, re.S)
        if m:
            return m.group(1)
    return ""


# 결정 행은 「전체」 보기에서 잰다 — 열림 보기는 목록만이다(이슈 #2403 판단 1)
def test_g2_10_body_drops_prefix_title_and_marks_at_display_only():
    raw = ("[결정 필요] 게이트 트리 ≠ 머지 트리(a61276e01) — 그 사이 **UID 193**"
           " 과 `x.py` 를 본다 1) 가 2) 나")
    did = _decision(raw)
    meta = _first_meta(decisions.render_page("tok", {"f": ["all"]}), did)
    assert meta.startswith("그 사이 UID 193 과 x.py 를 본다"), meta
    for s in ("[결정 필요]", "**", "`", "게이트 트리"):
        assert s not in meta, s
    conn = tracker.connect()
    assert tracker.get_decision(conn, did)["body"] == raw     # 저장값은 그대로
    tracker.answer_decision(conn, did, answer="1) 가", answer_opt=1, by="user")
    conn.close()
    # 읽기 전용(전체 보기) 행도 같은 규칙
    meta2 = _first_meta(decisions.render_page("tok", {"f": ["all"]}), did)
    assert meta2.startswith("그 사이 UID 193"), meta2


def test_g2_10_dot_boundary_and_title_only_body():
    did = _decision("[결정 필요] 배포 순서 · 먼저 A 를 민다 1) 가 2) 나")
    assert _first_meta(decisions.render_page("tok", {"f": ["all"]}), did).startswith(
        "먼저 A 를 민다")
    # 본문이 제목뿐이면 되풀이할 줄을 아예 안 낸다
    did2 = _decision("[결정 필요] 제목만 있는 결정")
    html = decisions.render_page("tok", {"f": ["all"]})
    row = html[html.index(f'id="d{did2}"'):]
    row = row[:row.index('<div class="dtail">')]
    assert '<p class="meta">' not in row and 'class="bgfull"' not in row


def test_g2_10_title_that_does_not_lead_the_body_is_left_alone():
    """제목이 60자에서 잘려 본문 앞머리와 경계가 안 맞으면 접두만 뗀다 —
    문장 중간을 자르지 않는다."""
    long = "아주 긴 결정 제목 " * 10
    did = _decision(f"[결정 필요] {long}— 뒤 1) 가 2) 나")
    meta = _first_meta(decisions.render_page("tok", {"f": ["all"]}), did)
    assert meta.startswith("아주 긴 결정 제목"), meta


# ── G3-5 머지 큐 도움말의 push 배치 시각 ──────────────────────────────────

def _merge_help_card():
    html = merge_queue.render_page("T")
    # 도움말은 이슈 #2413 판 1 부터 접힌 줄 「이 화면 도움말」 안이다(빈 큐 한 줄에도 bin/merge-request 가 있다)
    html = html[html.index('data-fold="help"'):]
    i = html.index("bin/merge-request")
    return html[html.rindex('<div class="card">', 0, i):html.index("</div>", i)]


def _push_job_key():
    """기본 저장소 행이 선언한 push 잡 키 — 핵심 테스트가 플러그인 잡 이름을 적지 않는다(판 D)."""
    return merge_queue.push_spec(merge_queue.PUSH_REPO)["job"]


def _edge_push_job(*scheds, on=True):
    conn = tracker.connect()
    jid = tracker.batch_job_create(conn, _push_job_key(), _push_job_key(), "배치 push")
    for dow, at in scheds:
        tracker.batch_sched_add(conn, jid, dow, at)
    if not on:
        tracker.batch_set_enabled(conn, jid, False)
    conn.commit()
    conn.close()


def test_g3_5_merge_help_has_no_hardcoded_batch_clock():
    card = _merge_help_card()
    assert clocks_in(card) == [], clocks_in(card)
    assert 'href="/batch"' in card


def test_g3_5_merge_help_says_live_schedule():
    # 박힌 문구가 아니라 스케줄 표를 읽는다 — 배치 화면에서 바꾼 시각이 그대로 보인다.
    _edge_push_job(("0,1,2,3,4", "07:30"), ("0,1,2,3,4", "12:00"))
    card = _merge_help_card()
    assert sorted(clocks_in(card)) == ["07:30", "12:00"], clocks_in(card)
    assert 'href="/batch"' in card


def test_g3_5_merge_help_hides_clock_of_disabled_job():
    # 꺼진 잡의 시각을 말하면 「곧 밀리겠지」로 읽힌다 — 시각 없이 링크만.
    _edge_push_job(("0,1,2,3,4", "07:30"), on=False)
    card = _merge_help_card()
    assert clocks_in(card) == [], clocks_in(card)
    assert 'href="/batch"' in card


@pytest.mark.parametrize("job", ["off", "none"])
def test_g3_5_merge_help_says_auto_push_is_off(job):
    # 시각만 빼고 「제 스케줄대로 밀고」 를 남기면 사람은 기다리는데 아무도 안 민다
    # (리뷰 1라운드 Minor). 꺼진 잡·켜진 스케줄 없음·잡 없음이 모두 이 갈래다.
    if job == "off":
        _edge_push_job(("0,1,2,3,4", "07:30"), on=False)
    card = _merge_help_card()
    assert "제 스케줄대로" not in card
    assert "자동 push 는 지금 안 돈다" in card and 'href="/batch"' in card


def test_g3_5_merge_help_says_unknown_when_the_schedule_cannot_be_read(monkeypatch):
    # 조회 실패는 꺼짐이 아니다 — 모르는 것을 「안 돈다」 로도 「제 스케줄대로」 로도 말하지 않는다.
    _edge_push_job(("0,1,2,3,4", "07:30"))

    def boom(*a, **k):
        raise RuntimeError("잠김")
    monkeypatch.setattr(tracker, "batch_job_by_key", boom)
    assert batch.catalog_sched_text(_push_job_key()) is None
    card = _merge_help_card()
    assert "제 스케줄대로" not in card and "안 돈다" not in card
    assert "스케줄을 지금 못 읽었다" in card and 'href="/batch"' in card


# ── G3-7 프로젝트 상세 담당자·일정 삭제 ──────────────────────────────────

def _project(**kw):
    conn = tracker.connect()
    pid = tracker.project_create(conn, "pj", "프로젝트")
    tracker.person_add(conn, pid, "홍길동 프로", "owner")
    tracker.milestone_add(conn, pid, "오픈", "2026-10-01", start="2026-09-20")
    conn.close()
    return pid


def _form_at(html, action):
    i = html.index(f'action="{action}"')
    return html[html.rindex("<form", 0, i):html.index("</form>", i)]


def test_g3_7_person_and_milestone_delete_are_small_danger_with_confirm():
    _project()
    html = projects.render_project_detail("tok", "pj")
    for action, name in (("/projects/pj/person/delete", "홍길동 프로"),
                         ("/projects/pj/milestone/delete", "오픈")):
        form = _form_at(html, action)
        assert 'class="btn sm danger"' in form, form   # 작은 지우기 단추(#1180 규칙 4)
        assert 'class="btn">' not in form
        js = _html.unescape(re.search(r'onsubmit="([^"]*)"', form).group(1))
        assert js.startswith("return confirm(") and name in js
    # 이름 옆 한 줄 — 폼이 행 본문(.row-main) 밖, 같은 행의 형제다
    assert re.search(r'<div class="row-name">홍길동 프로 · owner</div></div>'
                     r'<form action="/projects/pj/person/delete"', html)


# ── G3-8·9·10·11·14 /plan ───────────────────────────────────────────────

def _seed_plan():
    conn = tracker.connect()
    tracker.create(conn, "할 일", size="M")
    conn.close()


def test_g3_8_kpi_labels():
    _seed_plan()
    html = plan.render_page("tok", today="2026-08-16")
    assert '<div class="k">지각 위험 <span class="nw">(이 순서면)</span></div>' in html
    assert '<div class="k">일정 미지정</div>' in html


def test_g3_9_band_centred_on_touch_and_no_fake_disclosure():
    coarse = media_block(plan._CSS, "@media (pointer:coarse){")
    assert "details.gsec>summary.seclab{display:flex;align-items:center}" in coarse
    _seed_plan()
    html = plan.render_page("tok", today="2026-08-16")
    assert "해야 할 것(예측 큐)" in html
    assert "▶ 해야 할 것" not in html


def test_g3_10_label_column_widens_from_768():
    css = plan._CSS
    rule = "@media (min-width:768px){.glabel{width:220px}}"
    assert rule in css
    assert css.index(rule) < css.index("@media (min-width:1180px){.glabel{")


def test_g3_11_all_zero_plan_shows_empty_state_not_an_empty_gantt():
    html = plan.render_page("tok", today="2026-08-16")
    assert "예측할 이슈가 없다" in html
    card = _empty_card(html)
    assert 'href="/issues?view=list#new"' in card
    assert 'class="gantt"' not in html and 'data-zoomer="plan"' not in html
    _seed_plan()
    assert 'class="gantt"' in plan.render_page("tok", today="2026-08-16")


def test_g3_14_all_zero_scan_is_one_line():
    conn = tracker.connect()
    html = plan.render_scan(conn, "tok")
    conn.close()
    assert "세 진단 모두 해당 없음" in html
    assert html.count('<div class="card">') == 1
    assert '<div class="row"><p class="empty">' not in html


def test_g3_14_empty_cards_are_centred_not_wrapped_in_a_row():
    conn = tracker.connect()
    for t in ("[분산DB] 클러스터 설정", "[분산DB] 노드 합류"):
        tracker.create(conn, t, size="M")
    html = plan.render_scan(conn, "tok")
    conn.close()
    assert "주제 군집" in html and "분산DB" in html
    assert '<div class="row"><p class="empty">' not in html
    assert '<div class="rows"><p class="empty">없음</p>' in html


def test_g3_14_dismissed_pairs_stay_reachable_in_the_one_line_card():
    conn = tracker.connect()
    a = tracker.create(conn, "중복 후보 제목", size="M")
    b = tracker.create(conn, "중복 후보 제목", size="M")
    assert tracker.scan_dismiss_add(conn, a, b) is None
    html = plan.render_scan(conn, "tok")
    conn.close()
    assert "세 진단 모두 해당 없음" in html
    assert "무시 기억 1쌍" in html and "dismiss-clear" in html


# 달력 건(G3-1·12·21·22·24)은 판 G 가 google 플러그인으로 옮겼다 — `plugins/google/tests/test_ux_r3_iss_google.py`.
# G3-13(빈 로드맵)과 로드맵 외부 일정 마커(G3-28)는 로드맵과 함께 걷혔다(#2348 판 3).


# ── G3-15·25·29 /projects ───────────────────────────────────────────────

def test_g3_15_project_issues_card_folds_done_newest_first():
    conn = tracker.connect()
    pid = tracker.project_create(conn, "pj", "프로젝트")
    o1 = tracker.create(conn, "열린 일", size="M")
    old = tracker.create(conn, "옛 완료", size="M")
    new = tracker.create(conn, "새 완료", size="M")
    for i in (o1, old, new):
        assert tracker.set_issue_projects(conn, i, [pid])
    for i, at in ((old, "2026-09-01T10:00:00"), (new, "2026-09-20T10:00:00")):
        tracker.update(conn, i, state="done")
        conn.execute("UPDATE issue SET done_at=? WHERE id=?", (at, i))
    conn.commit()
    conn.close()
    html = projects.render_project_detail("tok", "pj")
    i = html.index('<span class="card-title">이슈</span>')
    card = html[i:html.index('<div class="card', i + 10)]
    fold_at = card.index('<details class="fold-inline">')
    assert card.index(f'href="/issues/{o1}"') < fold_at
    fold = card[fold_at:]
    assert "완료 2건" in fold
    assert fold.index(f'href="/issues/{new}"') < fold.index(f'href="/issues/{old}"')
    assert f'href="/issues/{o1}"' not in fold


def test_g3_25_milestone_form_has_labelled_date_fields():
    _project()
    html = projects.render_project_detail("tok", "pj")
    form = _form_at(html, "/projects/pj/milestone")
    assert '<div class="formrow">' in form
    assert '<label class="flabel" for="ms-start">시작일(선택)</label>' in form
    assert '<label class="flabel" for="ms-due">마감·기준일</label>' in form
    assert re.search(r'<input type="date" id="ms-start" name="start">', form)
    assert re.search(r'<input type="date" id="ms-due" name="due" required>', form)
    assert "위는 시작일" not in html


def test_g3_29_project_list_summary_is_the_first_paragraph():
    brief = ("## 2026-09-16\n"
             "현재 상태: #619 구현 판이 닫혔다(2026-09-16). 계획서 단계 1~8 이 "
             "전부 머지되고\n**판 2** 가 시작됐다.\n\n다음 문단은 요약이 아니다")
    conn = tracker.connect()
    pid = tracker.project_create(conn, "hub", "관제소 허브")
    tracker.brief_set(conn, pid, brief)
    conn.close()
    html = projects.render_projects_page("tok")
    m = re.search(r'<div class="row-detail brief" title="([^"]*)">([^<]*)</div>',
                  html)
    assert m.group(2).endswith("전부 머지되고 판 2 가 시작됐다."), m.group(2)
    assert "다음 문단" not in m.group(2) and "**" not in m.group(2)
    # 발사 프롬프트 쪽(issues.py 의 브리프 첫 줄)은 첫 물리 줄 그대로다
    assert projects._first_line(brief).endswith("전부 머지되고")


def test_g3_29_bold_that_crosses_a_line_break_is_stripped_too():
    # 줄마다 평문화하면 여는 ** 와 닫는 ** 가 다른 줄이라 둘 다 남는다.
    brief = "관제소는 이제 **어느 경로로\n만들어졌는지** 를 적는다.\n- `코드` 와 [링크](x) 도"
    assert projects._first_para(brief) == \
        "관제소는 이제 어느 경로로 만들어졌는지 를 적는다. 코드 와 링크 도"


# ── G3-20 /merge 종결 카드의 초록 ────────────────────────────────────────

def _green_p(card):
    m = re.search(r'<p class="meta"([^>]*)>초록: ', card)
    assert m, card
    return m.group(1)


def test_g3_20_closed_cards_clamp_green_active_cards_do_not():
    long = ("게이트 초록 증적 " * 40).strip()     # 저장이 앞뒤 공백을 턴다
    conn = tracker.connect()
    iid = tracker.create(conn, "머지", size="M")
    m = tracker.merge_req_create(conn, iid, "feat-merged", long)
    tracker.merge_req_mark(conn, m, "merged", "머지됨")
    old = tracker.merge_req_create(conn, iid, "feat-res", "옛 실패 초록")
    tracker.merge_req_mark(conn, old, "failed", "충돌")
    new = tracker.merge_req_create(conn, iid, "feat-res", "새 초록")
    tracker.merge_req_mark(conn, new, "merged", "머지됨")
    c = tracker.merge_req_create(conn, iid, "feat-cancel", "취소 초록")
    tracker.merge_req_cancel(conn, c)
    w = tracker.merge_req_create(conn, iid, "feat-wait", "대기 초록")
    conn.close()
    html = merge_queue.render_page("T", show_all=True)
    from helpers import mq_item
    # 이슈 #2413 판 1 — 카드가 아니라 행(.mq-item)이고 초록 문단은 그 펼침 몸통 안이다
    cards = {"feat-merged": mq_item(html, m), "feat-cancel": mq_item(html, c), "resolved": mq_item(html, old),
             "feat-wait": mq_item(html, w)}
    assert ">feat-wait 를 " in cards["feat-wait"] and "실패(해소됨)" in cards["resolved"]
    for key in ("feat-merged", "feat-cancel", "resolved"):
        attrs = _green_p(cards[key])
        assert "-webkit-line-clamp:2" in attrs, key
        assert 'title="' in attrs, key
    assert f'title="{ui.esc(long)}"' in _green_p(cards["feat-merged"])
    assert "line-clamp" not in _green_p(cards["feat-wait"])
