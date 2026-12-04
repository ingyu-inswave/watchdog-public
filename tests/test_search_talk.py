"""검색 창 이슈 결과에서 대화 면을 연다(이슈 #2348 판 1, 판단 81) — Alt+T 와 미리보기 넷째 단추 「대화 면」.

순수 부분(`search.js` 의 `dest`·`keyAct`)은 node 로, 화면 층(`searchwin.js`)은 원문으로 대 본다. 대화 면은 `/issues/<id>/talk`
(앵커 없음 — 검색 결과는 sid 를 모른다)이고 이슈가 아닌 결과에서는 열지 않는다. Alt+Enter(복사)는 그대로다."""
import os

from test_search_js import _node

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _win():
    with open(os.path.join(HERE, "web", "searchwin.js"), encoding="utf-8") as f:
        return f.read()


def test_issue_result_dest_carries_the_talk_face():
    """① 이슈 결과(`/issues/<n>`, 번호 바로가기 포함)의 dest 에 `alt` 로 대화 면이 선다. 리포트·다른 결과는 없다."""
    got = _node("""
      var rows = [
        {kind: 'issue', key: 'i:12', href: '/issues/12'},
        {kind: 'jump', key: 'jump:issue:12', href: '/issues/12'},
        {kind: 'report', key: 'r:12:3', href: '/issues/12/report/3'},
        {kind: 'file', key: 'f:edge:src/A.java', href: '/code/edge/develop/blob/src/A.java'},
        {kind: 'type', key: 's:edge:src/A.java:65:A', href: '/code/edge/07cf70dc11ab/blob/src/A.java#L65', stale: true},
        {kind: 'act', key: 'a:/merge', title: '머지 큐', href: '/merge'}];
      console.log(JSON.stringify(rows.map(function(r){ var d = S.dest(r); return [d.label, d.href, d.alt || null]; })));""")
    talk = {"label": "대화 면", "href": "/issues/12/talk", "talk": True}
    assert got[0] == ["이슈 #12", "/issues/12", talk]
    assert got[1] == ["이슈 #12", "/issues/12", talk]
    assert got[2][2] is None                                              # 리포트 주소는 제외
    assert got[3][2] is None and got[5][2] is None
    assert got[4][2]["label"] == "develop 에서 열기" and "talk" not in got[4][2]   # 다른 결과의 alt 는 그대로


def test_talk_dest_decides_who_gets_the_talk_face():
    """③ 대화 면을 열 수 있는 결과인지의 판정은 순수 함수 `S.talkDest` 하나다 — 이슈·번호 바로가기는 `/issues/<n>/talk`,
    리포트·다른 결과·가짜 행·빈 값은 null(화면은 null 이면 이동 없이 알림만 띄운다)."""
    got = _node("""
      var rows = [
        {kind: 'issue', key: 'i:12', href: '/issues/12'},
        {kind: 'jump', key: 'jump:issue:7', href: '/issues/7'},
        {kind: 'issue', key: 'i:12#log', href: '/issues/12#log-3'},
        {kind: 'report', key: 'r:12:3', href: '/issues/12/report/3'},
        {kind: 'file', key: 'f:edge:src/A.java', href: '/code/edge/develop/blob/src/A.java'},
        {kind: 'type', key: 's:edge:A', href: '/code/edge/07cf70dc11ab/blob/src/A.java#L65', stale: true},
        {kind: 'act', key: 'a:/merge', title: '머지 큐', href: '/merge'},
        {kind: 'talk', key: 't:1', href: ''},
        {kind: 'jump', key: 'jump:url:http://x/', href: 'http://x/'},
        {_more: 'skip', title: '더 보기'}, {_rq: true, title: '합격선'}, null];
      console.log(JSON.stringify(rows.map(function(r){ return S.talkDest(r); })));""")
    assert got == ["/issues/12/talk", "/issues/7/talk", "/issues/12/talk"] + [None] * 9


def test_alt_t_is_the_talk_action_and_alt_enter_still_copies():
    """② Alt+T(물리 키 KeyT) → talk. ④ Alt+Enter 는 여전히 copy. Ctrl·Shift 가 섞이면 잡지 않는다."""
    got = _node("""
    function k(o){ return S.keyAct(Object.assign({key: '', code: '', altKey: false, ctrlKey: false, metaKey: false, shiftKey: false}, o)); }
    console.log(JSON.stringify([
      k({altKey: true, code: 'KeyT', key: 't'}), k({altKey: true, code: 'KeyT', key: 'ㅅ'}), k({altKey: true, code: 'KeyT', key: '†'}),
      k({altKey: true, key: 'Enter'}), k({key: 'Enter'}), k({altKey: true, ctrlKey: true, code: 'KeyT'}),
      k({altKey: true, shiftKey: true, code: 'KeyT'}), k({code: 'KeyT', key: 't'}), k({altKey: true, code: 'KeyT', isComposing: true})]));""")
    assert got == [{"act": "talk"}, {"act": "talk"}, {"act": "talk"}, {"act": "copy"}, {"act": "open"}, None, None, None, None]


def test_window_wires_the_talk_action():
    """③ 이슈가 아닌 결과의 Alt+T 는 이동 없이 알림만. 단추·바닥 줄·폰 시트·경로 칸 안의 키가 같은 동작 이름을 쓴다."""
    win = _win()
    assert "대화 면은 이슈 결과에서 연다" in win
    assert "S.talkDest(r)" in win and "if (how === 'talk' && !talk)" in win   # 활성화는 순수 판정이 null 이면 알림·중단
    assert "k === 'talk'" in win                                         # 클릭 위임이 같은 이름
    assert 'data-act="talk"' in win and "<kbd>Alt+T</kbd>" in win        # 미리보기 단추(키 표시는 시트에서 뺀다)
    assert "<kbd>Alt</kbd>+<kbd>T</kbd> ' + esc(d.alt.label)" in win         # 바닥 줄(글은 dest 의 「대화 면」)
    assert "talk: 1" in win                                              # 경로 칸 안에서도 같은 일(PATH_PASS)
    # 다른 결과의 d.alt(「develop 에서 열기」) 단추는 대화 면 alt 를 두 번 그리지 않는다
    assert "d.alt && !d.alt.talk" in win
