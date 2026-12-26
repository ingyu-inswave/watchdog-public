"""검색 창 순수 층의 브랜치·워크트리 몫(이슈 #1722 Task 8, spec D10 · 시안 B1·B3·B10·B12·B14·B16·B20·B25·B29·B36~B40).

node 위에서 `web/search.js` 원문을 그대로 돌린다(`test_search_js._node`). 글귀는 `decisions.md` 9절 글자 그대로 단언하고,
9절에 없는 자리(9곳 넘는 「모두에서 찾기」 둘째 행, 안 본 머리의 워크트리·pending 조각, 한 곳짜리 안 본 브랜치 행의 Enter
글)는 계획이 정한 글이다. 안 본 곳 수(F8): 묶음 머리의 N 은 `over` + `pending` 전부, 접힌 행 제목 「안 본 브랜치 N곳」 은
브랜치 `over` + 브랜치 `pending` 만이고 워크트리 쪽은 둘째 칸에만 선다.
"""
from test_search_js import _node

SHA = "1b2db5f9a341" + "0" * 28
P = "webapp-manager/src/main/java/a/B.java"


def _place(label, kind="branch", ref=None, line=6, when=100, aliases=(), dir_=None, sha=SHA):
    if ref is None and kind == "branch":
        ref = "refs/heads/" + label
    href = ("/live/" + dir_ + "/f/" + P) if kind == "worktree" and not ref else \
        "/code/edge/" + (SHA if kind == "branch" else ref.split("/", 2)[2]) + "/blob/" + P + "?q=X" + (f"#L{line}" if line else "")
    return {"label": label, "kind": kind, "ref": ref, "sha": sha, "dir": dir_, "aliases": list(aliases), "line": line,
            "when": when, "href": href}


def _br(key, title="B.java:6", **kw):
    places = kw.pop("places", None) or [_place("for-site")]
    row = {"key": key, "kind": "branch", "title": title, "loc": "class X", "tail": P, "href": places[0]["href"],
           "line": places[0]["line"], "when": places[0]["when"], "places": places}
    row.update(kw)
    return row


# ── 종류·묶음 ──────────────────────────────────────────────────────────────────

def test_branch_rows_band_and_tab():
    got = _node("""
      var r = {kind: 'branch', key: 'b:x:1'};
      console.log(JSON.stringify([S.classOf('branch'), S.bandOf(r), S.tabOf(r), S.kindIcon(r),
                                  S.tabOf({kind: 'file', key: 'bf:x', places: [{label: 'a'}]})]));""")
    assert got == ["branch", "branch", "body", "description", "file"]


def test_layout_groups_order_and_caps():
    rows7 = [_br(f"b:x:{i}", when=100 - i) for i in range(7)]
    rows16 = [_br(f"b:y:{i}", when=100 - i) for i in range(15)] + [_br("b:y:ph", phrase=True, when=1)]
    got = _node("""
      function mk(tab, rows){
        var st = S.newView({q: 'X', tab: tab, gen: 1});
        S.addChunk(st, {contrib: 'code', gen: 1, items: [{key: 'c:1', kind: 'code', title: 'A.java:1', grade: 0}]});
        S.addChunk(st, {contrib: 'branch', gen: 1, items: rows});
        S.addChunk(st, {contrib: 'talk', gen: 1, items: [{key: 't:1', kind: 'talk', title: 'X'}]});
        S.addChunk(st, {contrib: 'text', gen: 1, items: [{key: 'i:9', kind: 'issue', title: 'body X', grade: 3}]});
        return st;
      }
      var keys = function(g){ return (g || []).map(function(r){ return r.key; }); };
      var a = S.layout(mk('all', D[0])), b = S.layout(mk('body', D[1])), f = S.layout(mk('file', D[0]));
      var ae = mk('all', D[0]); S.expand(ae, 'branch');
      console.log(JSON.stringify({
        all: {top: keys(a.top), body: keys(a.body), branch: keys(a.branch), talk: keys(a.talk), more: a.more.branch},
        allOpen: keys(S.layout(ae).branch).length,
        body: {code: keys(b.code), branch: keys(b.branch), body: keys(b.body), more: b.more.branch},
        file: keys(f.branch).length}));""", [rows7, rows16])
    assert got["all"]["branch"] == [f"b:x:{i}" for i in range(5)] and got["all"]["more"] == 2
    assert got["all"]["body"] == ["c:1", "i:9"] and got["all"]["talk"] == ["t:1"]
    assert not [k for k in got["all"]["top"] if k.startswith("b:")]
    assert got["allOpen"] == 7
    assert got["body"]["branch"][0] == "b:y:ph" and len(got["body"]["branch"]) == 15 and got["body"]["more"] == 1
    assert got["body"]["code"] == ["c:1"]
    assert got["body"]["body"] == ["c:1"]                                 # 관제소 기록 본문은 본문 탭에 안 선다(#20646)
    assert got["file"] == 0                                                # 파일 탭에는 줄 행이 서지 않는다


def test_branch_group_rows_follow_rank_then_recent_place():
    got = _node("""
      var st = S.newView({q: 'X', tab: 'body', gen: 1});
      S.addChunk(st, {contrib: 'branch', gen: 1, items: D});
      console.log(JSON.stringify(S.layout(st).branch.map(function(r){ return r.key; })));""",
                [_br("b:old", when=10), _br("b:new", when=99), _br("b:mru", when=1, mru=0.5)])
    assert got == ["b:mru", "b:new", "b:old"]                              # 같은 열쇠 한 벌, 같으면 대표 자리가 최근(B11)


def test_phrase_order_code_branch_rec_talk():
    got = _node("""
      var st = S.newView({q: 'a b', tab: 'all', gen: 1});
      S.addChunk(st, {contrib: 'talk', gen: 1, items: [{key: 't:1', kind: 'talk', title: 'a b', phrase: true}]});
      S.addChunk(st, {contrib: 'text', gen: 1, items: [{key: 'i:1', kind: 'issue', title: 'a b', grade: 3, phrase: true}]});
      S.addChunk(st, {contrib: 'branch', gen: 1, items: [D]});
      S.addChunk(st, {contrib: 'code', gen: 1, items: [{key: 'c:1', kind: 'code', title: 'A:1', phrase: true}]});
      var lay = S.layout(st);
      console.log(JSON.stringify([lay.top.map(function(r){ return r.key; }), lay.branch.length]));""",
                _br("b:ph", phrase=True))
    assert got == [["c:1", "b:ph", "i:1", "t:1"], 0]


# ── 칩·자리 ────────────────────────────────────────────────────────────────────

def test_chip_label_middle_ellipsis():
    got = _node("""console.log(JSON.stringify(['for-acmebank-demo', 'i887-user-mgmt-defects', 'origin/DEMO',
      'abcdefghijklmn', 'abcdefghijklmno', '한글브랜치이름이아주길게늘어진것'].map(S.chipLabel)));""")
    assert got == ["for-acme…-demo", "i887-use…fects", "origin/DEMO", "abcdefghijklmn", "abcdefgh…klmno",
                   "한글브랜치이름이…게늘어진것"]


def test_place_word():
    got = _node("""console.log(JSON.stringify([S.placeWord({kind: 'worktree', ref: 'refs/heads/x'}),
      S.placeWord({kind: 'branch', ref: 'refs/heads/x'}), S.placeWord({kind: 'branch', ref: 'refs/remotes/origin/x'})]));""")
    assert got == ["미커밋", "로컬", "원격"]


def test_group_head_and_branch_note():
    got = _node("""console.log(JSON.stringify([S.groupHead({skip: 9}, 2), S.groupHead({skip: 9}, 0), S.groupHead({skip: 0}, 2),
      S.groupHead({skip: 0}, 0), S.branchNote(2, false), S.branchNote(2, true), S.branchNote(0, false)]));""")
    assert got == ["브랜치·워크트리 2 · 안 본 9곳", "브랜치·워크트리 0 · 찾은 곳에는 없음 · 안 본 9곳", "브랜치·워크트리 2",
                   "브랜치·워크트리 0 · 찾은 곳에는 없음", "· 아래 브랜치·워크트리에 2줄", "· 아래에 2줄", ""]


def _over(n_cap=8, n_nobase=1, wt=1, pending=0, pending_wt=0):
    over = [{"kind": "branch", "label": f"origin/big{i}", "ref": f"refs/remotes/origin/big{i}", "sha": "a" * 40,
             "aliases": [], "changed": 4428 + i, "reason": "cap"} for i in range(1, n_cap + 1)]
    over += [{"kind": "branch", "label": "origin/main", "ref": "refs/remotes/origin/main", "sha": "b" * 40, "aliases": [],
              "changed": None, "reason": "no-base"} for _ in range(n_nobase)]
    over += [{"kind": "worktree", "label": "wt-x", "dir": "wt-x", "ref": "refs/heads/wt-x", "changed": 401, "reason": "cap"}
             for _ in range(wt)]
    pend = [{"kind": "branch", "label": f"new{i}"} for i in range(pending)]
    pend += [{"kind": "worktree", "label": f"wnew{i}"} for i in range(pending_wt)]
    return {"contrib": "branch", "gen": 1, "done": True, "error": None, "asof": 1,
            "note": {"kind": "branch", "state": "ready", "built": 1, "searched": {"branch": 46, "worktree": 20},
                     "over": over, "pending": pend, "retry": None}, "items": []}


_INFO = """
  function info(ch){ var st = S.newView({q: 'X', gen: 1}); S.addChunk(st, ch); return S.branchInfo(st); }
"""


def test_branch_info_counts_all_skips():
    got = _node(_INFO + """
      var st = S.newView({q: 'X', gen: 1});
      console.log(JSON.stringify([info(D), S.branchInfo(st)]));""", _over(pending=2, pending_wt=1))
    i, none = got
    assert none is None
    assert i["skip"] == 9 + 1 + 3 and i["state"] == "ready" and i["searched"] == {"branch": 46, "worktree": 20}
    assert i["done"] is True and i["error"] is None and len(i["over"]) == 10 and len(i["pending"]) == 3


def test_skip_rows_chunk_by_nine_and_carry_knobs():
    got = _node(_INFO + """
      var rows = S.skipRows(info(D), 'X', {g: 'web', c: 's', w: '1', mode: 're'});
      console.log(JSON.stringify(rows.map(function(r){ return [r._skip, r.title, r.sub, r.tail || '', r.href, r.key,
        S.say(S.dest(r)), (r.refs || []).length]; })));""", _over(n_cap=9, n_nobase=1, pending=2))
    alls = [r for r in got if r[0] == "all"]
    refs = [r for r in got if r[0] == "ref"]
    wts = [r for r in got if r[0] == "wt"]
    assert [r[0] for r in got] == ["all", "all"] + ["ref"] * 10 + ["wt"]
    assert [a[1] for a in alls] == ["안 본 9곳 모두에서 「X」 찾기", "안 본 1곳 모두에서 「X」 찾기"]
    assert {a[2] for a in alls} == {"코드 화면 · 한 번에"} and [a[7] for a in alls] == [9, 1]
    rest = ",".join("origin%2Fbig" + str(i) for i in range(2, 10))
    assert alls[0][4] == "/code/edge/origin%2Fbig1?q=X&g=web&c=s&w=1&mode=re&refs=" + rest
    assert alls[1][4] == "/code/edge/origin%2Fmain?q=X&g=web&c=s&w=1&mode=re"
    assert alls[0][6] == "이 탭에서 코드 화면 9곳 동시 검색 열기"
    assert refs[0][1:5] == ["origin/big1", "코드 화면에서 찾기", "4,429개",
                            "/code/edge/origin%2Fbig1?q=X&g=web&c=s&w=1&mode=re"]
    assert refs[-1][1:4] == ["origin/main", "develop 과 공통 조상이 없다 · 코드 화면에서 찾기", ""]
    assert refs[0][6] == "이 탭에서 코드 화면 origin/big1 검색 열기"
    assert wts == [["wt", "wt-x 미커밋", "커밋 안 된 파일 401개 · 워크트리 화면에서 보기", "", "/live/wt-x", wts[0][5],
                    "이 탭에서 워크트리 화면 wt-x 열기", 0]]
    assert len({r[5] for r in got}) == len(got)                            # 행 열쇠가 겹치지 않는다


def test_skip_rows_without_knobs_and_special_query():
    got = _node(_INFO + """
      var rows = S.skipRows(info(D), 'a&b 「c」', null);
      console.log(JSON.stringify(rows.map(function(r){ return r.href; })));""", _over(n_cap=2, n_nobase=0, wt=0))
    assert got == ["/code/edge/origin%2Fbig1?q=a%26b%20%E3%80%8Cc%E3%80%8D&refs=origin%2Fbig2",
                   "/code/edge/origin%2Fbig1?q=a%26b%20%E3%80%8Cc%E3%80%8D",
                   "/code/edge/origin%2Fbig2?q=a%26b%20%E3%80%8Cc%E3%80%8D"]


def test_skip_head_counts():
    got = _node(_INFO + """
      console.log(JSON.stringify([D.map(function(ch){ return S.skipHead(info(ch)); })]));""",
                [_over(wt=0), _over(wt=0, pending=2), _over(wt=1, pending=1, pending_wt=1), _over(n_cap=0, n_nobase=0, wt=0)])
    a, b, c, d = got[0]
    assert a == {"title": "안 본 브랜치 9곳", "sub": "변경 파일 400개 넘음 8 · develop 과 공통 조상 없음 1"}
    assert b == {"title": "안 본 브랜치 11곳", "sub": "변경 파일 400개 넘음 8 · develop 과 공통 조상 없음 1 · 아직 모으지 못함 2"}
    assert c == {"title": "안 본 브랜치 10곳",                               # 워크트리 over·pending 은 제목 수에 안 든다(F8)
                 "sub": "변경 파일 400개 넘음 8 · develop 과 공통 조상 없음 1 · 커밋 안 된 파일 400개 넘음 1 · 아직 모으지 못함 2"}
    assert d is None


def test_skip_head_with_only_worktree_skips():
    got = _node(_INFO + """console.log(JSON.stringify(S.skipHead(info(D))));""",
                _over(n_cap=0, n_nobase=0, wt=1, pending_wt=1))
    assert got == {"title": "안 본 워크트리 2곳", "sub": "커밋 안 된 파일 400개 넘음 1 · 아직 모으지 못함 1"}


def test_a_worktree_that_left_files_out_says_which_and_why():
    ch = _over(n_cap=0, n_nobase=0, wt=1)
    ch["note"]["over"].append({"kind": "worktree", "label": "w1:i7", "dir": "w1:i7", "ref": None, "pc": "w1", "changed": 2, "reason": "link"})
    head, rows = _node(_INFO + """console.log(JSON.stringify([S.skipHead(info(D)), S.skipRows(info(D), 'X', null)]));""", ch)
    assert head["sub"] == "커밋 안 된 파일 400개 넘음 1 · 심링크 폴더 아래라 일부를 안 모음 1"
    assert [(r["title"], r["sub"], r["href"]) for r in rows] == [
        ("wt-x 미커밋", "커밋 안 된 파일 401개 · 워크트리 화면에서 보기", "/live/wt-x"),
        ("w1:i7 미커밋", "관제소 PC 에서 심링크인 폴더 아래의 새 파일 2개는 안 모았다 · 워크트리 화면에서 보기", "/live/w1%3Ai7")]


def test_branch_zero_copy():
    got = _node(_INFO + """
      var i = info(D[0]);
      console.log(JSON.stringify([S.branchZero(i, 'X'), S.skipRows(i, 'X', null)[0].href,
        S.branchZero(info(D[1]), 'X'), S.branchZero(null, 'X'), S.branchZero(info(D[2]), 'X')]));""",
                [_over(), _over(n_cap=0, n_nobase=0, wt=0), _over(n_cap=0, n_nobase=0, wt=0, pending=0, pending_wt=2)])
    z, first, none, none2, wt_only = got
    assert z == {"head": "「X」 — 찾은 곳에는 없다",
                 "items": ["develop 과 브랜치 46곳·워크트리 20곳의 변경분에 없다",
                           "큰 브랜치 9곳은 이 창이 찾지 않았다 — 코드 화면에서 한 번에 찾을 수 있다"],
                 "act": {"label": "안 본 9곳에서 찾기 — 코드 화면", "href": first}, "acts": []}
    assert none is None and none2 is None
    assert wt_only == {"head": "「X」 — 찾은 곳에는 없다",
                       "items": ["develop 과 브랜치 46곳·워크트리 20곳의 변경분에 없다", "아직 모으지 못함 2"], "act": None, "acts": []}


def test_branch_zero_keeps_zero_info_reasons():
    """I1 — 안 본 곳이 있는 0건도 결정 21 의 까닭(다른 종류의 수·사본의 수)과 그 단추를 잃지 않는다. 채운 단추는 B37 의
    「모두에서 찾기」 하나뿐이고 zeroInfo 단추는 채우지 않은 단추로 뒤에 선다. 안 본 곳이 워크트리뿐이면(채울 단추가 없으면)
    zeroInfo 의 첫 단추가 채운 단추다."""
    got = _node(_INFO + """
      var zi = S.zeroInfo({q: 'X', tab: 'body', inc: false, copies: 2, others: {name: 3}, building: true});
      console.log(JSON.stringify([S.branchZero(info(D[0]), 'X', null, zi), S.branchZero(info(D[1]), 'X', null, zi),
                                  S.skipRows(info(D[0]), 'X', null)[0].href]));""",
                [_over(), _over(n_cap=0, n_nobase=0, wt=0, pending=0, pending_wt=2)])
    z, wt_only, first = got
    assert z["head"] == "「X」 — 찾은 곳에는 없다"
    assert z["items"] == ["develop 과 브랜치 46곳·워크트리 20곳의 변경분에 없다",
                          "큰 브랜치 9곳은 이 창이 찾지 않았다 — 코드 화면에서 한 번에 찾을 수 있다",
                          "스냅샷 사본에는 2개 있다", "다른 종류에는 있다: 코드 이름 3",
                          "이름 색인을 짓는 중이다 — 몇 초 뒤에 다시 찾으면 이름이 나온다"]
    assert z["act"] == {"label": "안 본 9곳에서 찾기 — 코드 화면", "href": first}
    assert [(a["act"], a["label"], a["primary"]) for a in z["acts"]] == \
        [("inc", "사본까지 찾기", False), ("tab", "코드 이름에서 보기 (3)", False)]
    assert z["acts"][1]["tab"] == "name"
    assert wt_only["act"] is None
    assert [a["primary"] for a in wt_only["acts"]] == [True, False]       # 채운 단추는 늘 하나


def test_branch_zero_and_head_do_not_claim_absence_when_branch_lane_was_partial():
    """M1 — 처음 모으는 중(building)·상한에 닿음(error)이면 브랜치 칸은 다 찾지 않았다. 머리·0건 어디에도 「없」 을 쓰지 않는다
    (400 넘는 곳 항목과 단추는 남는다)."""
    err = "2분까지만 찾았다 — 일부만"
    got = _node(_INFO + """
      var e = info(D); e.error = %s;
      var b = info(D); b.state = 'building';
      console.log(JSON.stringify([S.groupHead({state: 'building', skip: 0}, 0), S.groupHead({error: %s, skip: 9}, 0),
                                  S.branchZero(e, 'X'), S.branchZero(b, 'X')]));""" % (repr(err), repr(err)), _over())
    gb, ge, ze, zb = got
    assert gb == "브랜치·워크트리 0" and ge == "브랜치·워크트리 0 · 안 본 9곳"
    for z in (ze, zb):
        text = z["head"] + " ".join(z["items"]) + z["act"]["label"]
        assert "없" not in text, z
        assert "큰 브랜치 9곳은 이 창이 찾지 않았다 — 코드 화면에서 한 번에 찾을 수 있다" in z["items"]
        assert z["act"]["label"] == "안 본 9곳에서 찾기 — 코드 화면"


def test_branch_zero_says_search_failed_not_partial_on_regex_or_glob_error():
    """누적 정리 — 브랜치 조각의 `error` 가 상한 글이 아니라 찾기 실패(정규식·glob 오류 — `branchsearch.grep_slots`)면
    0건 머리는 「일부만 찾았다」 가 아니라 「찾지 못했다 — <사정>」 이다. 「없」 단정도 쓰지 않는다. 상한은 「일부만」."""
    regex = "정규식 오류: rg: regex parse error:"
    glob = "glob 오류: rg: error parsing glob '[': unclosed character class; missing ']'"
    cut = "2분까지만 찾았다 — 일부만"
    got = _node(_INFO + """
      function z(err){ var e = info(D); e.error = err; return S.branchZero(e, 'X'); }
      console.log(JSON.stringify([z(%s), z(%s), z(%s), S.groupHead({error: %s, skip: 9}, 0)]));""" % (
        repr(regex), repr(glob), repr(cut), repr(regex)), _over())
    zr, zg, zc, gr = got
    assert zr["head"] == "「X」 — 브랜치·워크트리는 찾지 못했다 — 정규식 오류"
    assert zg["head"] == "「X」 — 브랜치·워크트리는 찾지 못했다 — glob 오류"
    assert zc["head"] == "「X」 — 브랜치·워크트리는 일부만 찾았다"
    for z in (zr, zg):
        text = z["head"] + " ".join(z["items"]) + z["act"]["label"]
        assert "일부만" not in text and "없" not in text, z
    assert gr == "브랜치·워크트리 0 · 안 본 9곳"


def test_state_lines():
    got = _node(_INFO + """
      var b = {contrib: 'branch', gen: 1, done: true, note: {kind: 'branch', state: 'building', built: null,
               searched: {branch: 0, worktree: 0}, over: [], pending: [], retry: null}, items: []};
      var built = new Date(2026, 10, 13, 14, 5, 0).getTime() / 1000;
      var s = JSON.parse(JSON.stringify(b)); s.note.state = 'stale'; s.note.built = built;
      var r = JSON.parse(JSON.stringify(b)); r.note.state = 'ready'; r.note.built = built;
      console.log(JSON.stringify([S.stateLine(info(b)), S.stateLine(info(s)), S.stateLine(info(r)), S.stateLine(null),
                                  S.clockLabel(built), S.clockLabel(new Date(2026, 0, 2, 9, 7).getTime() / 1000)]));""")
    building, stale, ready, none, clock, clock2 = got
    assert building["state"] == "building" and building["act"] == {"act": "retry", "label": "다시 찾기"}
    assert building["text"] + " " + building["act"]["label"] == \
        "브랜치·워크트리는 이번에 찾지 않았다 — 관제소가 뜬 뒤 변경분을 처음 모으는 중이다(1분 남짓). 다시 찾기"
    assert stale == {"state": "stale", "act": None,
                     "text": "브랜치·워크트리 결과는 14:05 에 모은 것이다 — 그 뒤 모으기가 실패했다. 그 뒤 바뀐 것은 빠졌을 수 있다"}
    assert ready is None and none is None and clock == "14:05" and clock2 == "09:07"


# ── Enter 가 여는 곳·자리 줄·자리 목록 ───────────────────────────────────────────

def test_dest_and_where_name_the_place():
    br = _place("for-acmebank-demo", line=6, aliases=["origin/for-acmebank-demo"])
    wt = _place("i887-user-mgmt-defects", kind="worktree", ref="refs/heads/i887-user-mgmt-defects", line=22,
                dir_="i887-user-mgmt-defects")
    det = _place("wt-det", kind="worktree", ref=None, line=3, dir_="wt-det")
    rows = [_br("b:1", places=[br]), _br("b:2", places=[wt]), _br("b:3", places=[det]),
            {"key": "bf:" + P, "kind": "file", "title": "B.java", "loc": P, "href": _place("for-site", line=None)["href"],
             "places": [_place("for-site", line=None)]}]
    got = _node("""
      var out = D.rows.map(function(r){ var d = S.dest(r); return [S.say(d), d.href, d.path]; });
      out.push([S.placeWhere(D.br, 'a/B.java'), S.placeWhere(D.wt, 'a/B.java', 22), S.placeWhere(D.det, 'a/B.java', 3)]);
      out.push([S.placeDest(D.br, 6), S.placeDest(D.wt), S.placeDest(D.det, 3)]);
      console.log(JSON.stringify(out));""", {"rows": rows, "br": br, "wt": wt, "det": det})
    assert got[0] == ["이 탭에서 코드 화면 for-acmebank-demo 6행 열기", br["href"], P + ":6"]
    assert got[1] == ["이 탭에서 코드 화면 i887-user-mgmt-defects 작업 트리 22행 열기", wt["href"], P + ":22"]
    assert got[2] == ["이 탭에서 워크트리 화면 wt-det 열기", det["href"], P]
    assert got[3] == ["이 탭에서 코드 화면 for-site 열기", rows[3]["href"], P]
    assert got[4] == ["edge · for-acmebank-demo (1b2db5f9) · a/B.java", "edge · i887-user-mgmt-defects 작업 트리 · a/B.java:22",
                      "edge · wt-det 작업 트리 · a/B.java:3"]
    assert got[5] == ["코드 화면 for-acmebank-demo 6행", "코드 화면 i887-user-mgmt-defects 작업 트리", "워크트리 화면 wt-det"]


def test_develop_rows_keep_their_old_dest():
    got = _node("""console.log(JSON.stringify(S.say(S.dest({key: 'c:1', kind: 'code', title: 'A.java:3',
      href: '/code/edge/develop/blob/a/A.java?q=X#L3'}))));""")
    assert got == "이 탭에서 코드 화면 3행 열기"


def test_place_rows():
    ps = [_place("wt-a", kind="worktree", ref="refs/heads/wt-a", line=4, when=300, dir_="wt-a"),
          _place("for-site", line=6, when=200, aliases=["origin/for-site"]),
          _place("origin/x", ref="refs/remotes/origin/x", line=9, when=100)]
    got = _node("""console.log(JSON.stringify([S.placeRows(D[0]), S.placeRows(D[1]), S.placeRows({key: 'c:1', kind: 'code'})]));""",
                [_br("b:1", places=ps), {"key": "bf:" + P, "kind": "file", "places": [_place("for-site", line=None)]}])
    lines, files, none = got
    assert [(p["label"], p["line"], p["word"], p["aliases"], p["when"], p["href"]) for p in lines] == [
        ("wt-a", 4, "미커밋", [], 300, ps[0]["href"]), ("for-site", 6, "로컬", ["origin/for-site"], 200, ps[1]["href"]),
        ("origin/x", 9, "원격", [], 100, ps[2]["href"])]
    assert lines[0]["kind"] == "worktree" and lines[0]["dir"] == "wt-a"
    assert [(p["label"], p["line"]) for p in files] == [("for-site", None)]
    assert none == []


def test_layer0_recent_branch_row_keeps_places():
    """#1722 B28·B3 — 0층 최근 행이 자리 목록(palette 가 `bf:` 행에 단다)을 실으면 행에 옮겨, 서버 행이 마감에 걸려
    안 와도 칩과 「브랜치·워크트리」 거르기가 선다. 자리 목록이 없는 최근 행에는 칸이 생기지 않는다."""
    got = _node("""
      console.log(JSON.stringify(S.layer0Rows(D, 'New', 'all', []).map(function(r){
        return [r.key, r.places || null]; })));""",
                {"screens": [], "issues": [], "jump": [],
                 "recent": [{"key": "bf:a/New.java", "kind": "file", "title": "New.java",
                             "href": "/code/edge/abc/blob/a/New.java", "places": [{"label": "for-x", "kind": "branch"}]},
                            {"key": "f:edge:a/NewDev.java", "kind": "file", "title": "NewDev.java",
                             "href": "/code/edge/develop/blob/a/NewDev.java"}]})
    assert got == [["bf:a/New.java", [{"label": "for-x", "kind": "branch"}]], ["f:edge:a/NewDev.java", None]]
