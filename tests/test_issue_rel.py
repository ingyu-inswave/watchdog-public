"""이슈 상세의 「관계」 칸(`issue_rel.py`, 이슈 #20621 판 3 작업 7, 결정 12·답 15·17·18·19) — 요건·계보·선행·병합 네 카드가 한 칸이다.

폼의 모음(`FORMS`)은 네 카드가 따로 서 있을 때 고정했다. 자리를 옮겨도 하나도 빠지지 않는지를 이 표가 잰다."""
import datetime
import re
from html.parser import HTMLParser

import pytest

import chain_state
import issue_rel
import issues
import requirement
import tracker
import ui
import workspan

SRC = ("web", "시험")


def _ts(hours=0):
    return (datetime.datetime.now() - datetime.timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%S")


def _new(conn, title="이슈", *, frm=None, **kw):
    iid = tracker.create(conn, title, size="S", src=SRC, **kw)
    conn.execute("UPDATE issue SET created=?, from_id=? WHERE id=?", (_ts(30), frm, iid))
    conn.commit()
    return iid


def _run(conn, iid, age):
    """세션이 떴던 이슈 — 일의 끝을 막는다(안 띄운 것은 「남겨 둔 것」이다)."""
    tracker.add_session(conn, iid, "t", bg_id=f"s{iid:07d}")
    conn.execute("UPDATE issue_session SET created=? WHERE issue_id=?", (_ts(age), iid))
    conn.commit()


def _done(conn, iid, age=1):
    tracker.update(conn, iid, state="done")
    conn.execute("UPDATE issue SET done_at=? WHERE id=?", (_ts(age), iid))
    conn.commit()


def _merged(conn, n=2, **states):
    srcs = [_new(conn, f"원본 {i}") for i in range(n)]
    for i, st in states.items():
        tracker.update(conn, srcs[int(i[1:])], state=st)
    got, err = tracker.merge_register(conn, srcs, "합친 이슈", "본문")
    assert not err, err
    return got, srcs


def _detail(iid, **kw):
    code, html = issues.render_issue_detail("tok", iid, agents=[], **kw)
    assert code == 200
    return html


def _box(html):
    """관계 칸 하나."""
    at = html.index('id="lineage"')
    return html[html.rindex("<", 0, at):html.index("</section><!--/rel-->", at)]


def _txt(html):
    return " ".join(re.sub(r"<[^>]+>", " ", re.sub(r'<span class="msr[^>]*>[^<]*</span>', "", html)).split())


def _fold(box, mark):
    """`mark` 가 든 접이 하나(속 접이까지)."""
    at = box.rindex("<details", 0, box.index(mark) + len(mark))
    n, i = 0, at
    for m in re.finditer(r"<details\b|</details>", box[at:]):
        n += 1 if m.group(0) == "<details" else -1
        i = at + m.end()
        if n == 0:
            break
    return box[at:i]


def _rows(box):
    """접이 밖에 선 줄 — [(갈래, 번호, 오른쪽 글)]."""
    flat = box
    while m := re.search(r'<details class="ifo(?! rl-req)', flat):
        flat = flat[:m.start()] + flat[m.start() + len(_fold(flat[m.start():], '<details class="ifo')):]
    return [(k, int(n), _txt(w)) for k, n, w in
            re.findall(r'<a class="rl"[^>]* data-rel="([^"]+)".*?<span class="no">#(\d+)</span>.*?<span class="w[^"]*">(.*?)</span></a>', flat, re.S)]


# ── 폼 — 옛 네 카드가 내던 것이 그대로 있다 ────────────────────────────────────────────────

class _Forms(HTMLParser):
    def __init__(self):
        super().__init__()
        self.got, self.cur = [], None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "form":
            self.cur = [a.get("action") or "", "confirm" if "confirm(" in (a.get("onsubmit") or "") else "", []]
        elif self.cur is not None and a.get("name") and a["name"] != "token":
            self.cur[2].append(a["name"] + ("=" + a["value"] if a.get("type") == "hidden" else ""))
        elif self.cur is not None and a.get("name") == "token":
            assert a["value"] == "tok"
            self.cur[2].append("token")

    def handle_endtag(self, tag):
        if tag == "form" and self.cur is not None:
            self.got.append((self.cur[0], self.cur[1], tuple(sorted(self.cur[2]))))
            self.cur = None


def _forms(html, iid):
    p = _Forms()
    p.feed(re.sub(r"<(script|style).*?</\1>", "", html, flags=re.S))
    keep = ("/parent", "/dep", "/reinterpret", "/req", "/merge-rollback")
    return sorted((a[len(f"/issues/{iid}"):], c, f) for a, c, f in p.got if a.startswith(f"/issues/{iid}/") and a.endswith(keep))


PARENT = ("/parent", "", ("parent_id", "token"))
REINT = ("/reinterpret", "", ("token",))
ROLL = ("/merge-rollback", "confirm", ("token",))


def _dep_add(iid):
    return ("/dep", "", (f"back=/issues/{iid}", "dep_id", "op=add", "token"))


def _dep_del(iid, dep):
    return ("/dep", "", (f"back=/issues/{iid}", f"dep_id={dep}", "op=del", "token"))


def _req(op, *more):
    return ("/req", "", tuple(sorted(("back=/issues", f"op={op}", "token", *more))))


SET = _req("set", "recipient", "requester", "set=recipient", "set=requester")


def _case(conn, kind):
    """(이슈, 있어야 할 폼 전부)."""
    if kind == "bare":
        i = _new(conn, "아무것도 아닌 이슈")
        return i, [PARENT, REINT, _dep_add(i), _req("promote"), _req("attach", "req")]
    if kind == "requirement":
        i = _new(conn, "요건", is_req=1)
        _new(conn, "단 이슈", req_id=i)
        return i, [PARENT, REINT, _dep_add(i), SET, _req("demote")]
    if kind == "attached":
        r, d = _new(conn, "요건", is_req=1), _new(conn, "앞 이슈")
        i = _new(conn, "달린 이슈", req_id=r)
        tracker.add_dep(conn, i, d)
        return i, [PARENT, REINT, _dep_del(i, d), _dep_add(i), _req("attach", "req"), _req("detach")]
    if kind == "suggest":
        i = _new(conn, "뿌리")
        for n in range(2):
            _new(conn, f"자식 {n}", parent_id=i)
        assert requirement.card_data(conn, i)["kind"] == "suggest"
        return i, [PARENT, REINT, _dep_add(i), _req("promote"), _req("attach", "req")]
    if kind == "merged":
        i, _srcs = _merged(conn)
        return i, [PARENT, REINT, ROLL, _dep_add(i), _req("promote"), _req("attach", "req")]
    i = _new(conn, "닫힌 이슈")
    _done(conn, i)
    return i, [PARENT, _dep_add(i), _req("promote"), _req("attach", "req")]


@pytest.mark.parametrize("kind", ["bare", "requirement", "attached", "suggest", "merged", "closed"])
def test_no_form_is_lost(conn, kind):
    iid, want = _case(conn, kind)
    html = _detail(iid)
    assert _forms(html, iid) == sorted(want)
    assert _forms(_box(html), iid) == sorted(want)              # 모두 이 칸 안이다


# ── 갈래 줄(결정 12·답 15·17·18) ─────────────────────────────────────────────────────────

def _kids_of(rows, kind):
    return [n for k, n, _w in rows if k == kind]


def test_rows_stand_in_kind_order(conn):
    first = _new(conn, "처음 이슈")
    up = _new(conn, "부모", parent_id=first)
    req = _new(conn, "요건", is_req=1)
    me = _new(conn, "지금 이슈", parent_id=up, req_id=req)
    block = _new(conn, "곁에서 도는 것", parent_id=first)
    dep = _new(conn, "앞서 끝낼 것")
    kid = _new(conn, "끝난 하위", parent_id=me)
    tracker.add_dep(conn, me, dep)
    for i in (first, up, block):
        _run(conn, i, 20)
    _done(conn, first, 10)
    _done(conn, up, 9)
    _done(conn, kid, 8)
    box = _box(_detail(me))
    rows = _rows(box)
    assert [(k, n) for k, n, _w in rows] == [("막는 것", block), ("요건", req), ("선행", dep), ("부모", up), ("하위", kid),
                                             ("처음 이슈", first)], rows
    assert rows[1][2] == "점검 전" and rows[4][2] == "완료", rows
    assert f'href="{ui.base()}/issues/{req}#req"' in box and box.count('id="req"') == 1
    assert "이 일 5건 · 열린 2" in _txt(box)


def test_the_first_issue_has_no_first_row(conn):
    me = _new(conn, "처음")
    kid = _new(conn, "하위", parent_id=me)
    _done(conn, kid)
    assert _rows(_box(_detail(me))) == [("하위", kid, "완료")]


def test_each_kind_folds_after_three(conn):
    me = _new(conn, "지금 이슈")
    deps = [_new(conn, f"선행 {n}") for n in range(5)]
    for d in deps:
        tracker.add_dep(conn, me, d)
    kids = [_new(conn, f"하위 {n}", parent_id=me) for n in range(4)]
    for k in kids:                                              # 열린 후속은 「막는 것」이다
        _done(conn, k)
    box = _box(_detail(me))
    rows = _rows(box)
    assert _kids_of(rows, "선행") == deps[:3] and _kids_of(rows, "하위") == kids[:3], rows
    for title, rest in (("선행 2건 더", deps[3:]), ("하위 1건 더", kids[3:])):
        fold = _fold(box, f"{title}</summary>")
        assert [int(n) for n in re.findall(r'<span class="no">#(\d+)</span>', fold)] == rest, (title, fold)
        assert " open" not in fold[:fold.index(">") + 1]


def test_blockers_fold_after_three_too(conn):
    me = _new(conn, "처음")
    kids = [_new(conn, f"도는 것 {n}", parent_id=me) for n in range(5)]
    for k in kids:
        _run(conn, k, 5)
    box = _box(_detail(me))
    assert _kids_of(_rows(box), "막는 것") == kids[:3]
    fold = _fold(box, "막는 것 2건 더</summary>")
    assert [int(n) for n in re.findall(r'<span class="no">#(\d+)</span>', fold)] == kids[3:]


def test_what_the_now_row_says_is_not_repeated(conn):
    """닫힌 이슈의 「남은 일」 줄이 첫 막는 것을 번호로 말한다 — 관계 칸에는 나머지만 선다(답 15)."""
    me = _new(conn, "닫힌 이슈")
    one, two = (_new(conn, t, parent_id=me) for t in ("남은 일 하나", "남은 일 둘"))
    for k in (one, two):
        _run(conn, k, 5)
    _done(conn, me)
    html = _detail(me)
    said = re.search(r'<p class="nx-left">.*?</p>', html, re.S).group(0)
    assert f">#{one}</a>" in said
    rows = _rows(_box(html))
    assert [(k, n) for k, n, _w in rows] == [("막는 것", two)], rows
    assert f"/issues/{one}\"" in _fold(_box(html), "이 일 전체 3건")            # 나무에는 그대로 있다


def test_a_bare_issue_offers_to_make_a_relation(conn):
    me = _new(conn, "아무것도 아닌 이슈")
    box = _box(_detail(me))
    assert '<div class="ish vh"><h2 class="card-title">관계</h2></div>' in box and _rows(box) == []
    ed = _fold(box, "관계 만들기</summary>")
    assert 'id="req"' in ed[:ed.index(">") + 1] and "관계 고치기" not in box and box.count('id="req"') == 1


@pytest.mark.parametrize("kind", ["requirement", "attached", "suggest", "merged"])
def test_one_req_anchor(conn, kind):
    """`#req` 는 늘 한 자리다 — 요건 줄이 있으면 그 줄, 없으면 「관계 고치기」(답 18)."""
    iid, _want = _case(conn, kind)
    box = _box(_detail(iid))
    assert box.count('id="req"') == 1
    tag = box[box.rindex("<", 0, box.index('id="req"')):box.index('id="req"')]
    assert tag == {"requirement": '<details class="ifo rl-req" ', "attached": '<a class="rl" ',
                   "suggest": '<details class="ifo rl-ed" ', "merged": '<details class="ifo rl-ed" '}[kind], tag
    if kind == "requirement":
        assert "이 이슈가 요건이다 · 단 이슈 1건" in _txt(box)


# ── 병합 원본(답 19)·잠긴 이슈·일 읽기 실패 ──────────────────────────────────────────────────

def _merge_fold(iid):
    return _fold(_box(_detail(iid)), 'data-keep-tab="rel-merge"')


def test_merged_title_says_once_that_all_were_open(conn):
    iid, srcs = _merged(conn, 3)
    fold = _merge_fold(iid)
    title = _txt(fold[fold.index("<summary>"):fold.index("</summary>")])
    assert title.startswith("병합 원본 3건 · ") and title.endswith(" · 모두 열려 있던 이슈"), title
    assert '<span class="w">' not in fold and all(f"#{s}</span>" in fold for s in srcs)


def test_merged_mixed_states_go_to_each_row(conn):
    iid, srcs = _merged(conn, 3, s1="hold")
    fold = _merge_fold(iid)
    assert "모두 열려 있던 이슈" not in fold
    got = [(int(n), w) for n, w in re.findall(r'<span class="no">#(\d+)</span>[^<]*</span><span class="w">([^<]*)</span>', fold)]
    want = [(s, tracker.STATE_LABEL["hold" if s == srcs[1] else "open"]) for s in srcs]
    assert got == want, got


def test_a_locked_issue_has_no_rollback(conn, monkeypatch):
    iid, _srcs = _merged(conn)
    monkeypatch.setattr(tracker, "team_lock_check", lambda c, i: lambda table="issue", row_id=None: True)
    html = _detail(iid)
    assert "병합 원본 2건" in _box(html) and "merge-rollback" not in html and "병합 롤백" not in html


def test_work_read_failure_opens_the_whole_fold(conn, monkeypatch):
    first = _new(conn, "처음")
    me = _new(conn, "하위", parent_id=first)

    def boom(*a, **k):
        raise RuntimeError("일 계산 터짐")
    monkeypatch.setattr(workspan, "work_of", boom)
    box = _box(_detail(me))
    fold = _fold(box, 'data-keep-tab="rel-all"')
    assert " open" in fold[:fold.index(">") + 1]
    assert 'class="wk-fail"' in fold and "일 계산 터짐" in fold and f'/issues/{first}"' in fold
    assert _kids_of(_rows(box), "부모") == [first] and _kids_of(_rows(box), "처음 이슈") == []       # 같은 이슈는 한 줄


def test_chain_state_failure_is_said_inside_the_box(conn, monkeypatch):
    me = _new(conn, "혼자인 이슈")

    def boom(*a, **k):
        raise RuntimeError("판정 터짐")
    monkeypatch.setattr(chain_state, "build", boom)
    fold = _fold(_box(_detail(me)), 'data-keep-tab="rel-all"')
    assert " open" in fold[:fold.index(">") + 1] and "판정 터짐" in fold
