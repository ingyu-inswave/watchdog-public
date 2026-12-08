"""신선도 마크업(이슈 #20004 설계 2.5·2.6·2.7) — 화면이 실제로 내는 속성을 LiveConsole 로 지나가며 잰다."""
import re

import pytest

import sessionlist
import tracker
from helpers import LiveConsole


@pytest.fixture
def seeded(monkeypatch):
    """결정 하나가 열린 이슈 — 세션 목록은 빈 채로 다 모았다(지금 화면 조각이 「모으는 중」 대신 행을 그린다)."""
    monkeypatch.setattr(sessionlist, "_assembled", lambda more, now, wait=True: (([], [], 0), ""))
    c = tracker.connect()
    iid = tracker.create(c, "결정 남은 일", size="S")
    did = tracker.add_decision(c, iid, title="고를 것", body="b", options=["가", "나"], default_opt=1)
    c.close()
    return iid, did


def _tags(html, pattern):
    return re.findall(pattern, html)


def test_detail_forms_stay_and_sheet_links_replace(seeded):
    iid, _did = seeded
    with LiveConsole() as lc:
        s, body = lc.get(f"/issues/{iid}")
    assert s == 200
    kv = _tags(body, r'<form[^>]*class="kvform"[^>]*>')
    assert kv and all("data-stay" in t for t in kv)
    log = _tags(body, rf'<form[^>]*action="[^"]*/issues/{iid}/log"[^>]*>')
    assert log and all("data-stay" in t for t in log)
    ans = _tags(body, r'<form[^>]*action="[^"]*/decisions/\d+/answer"[^>]*>')
    assert ans
    for t in ans:                                   # 그림 답(multipart)만 원래 제출로 남는다
        assert ("data-stay" in t) != ("multipart/form-data" in t), t
    opens = _tags(body, r'<a [^>]*href="#iset"[^>]*>')                 # 설정을 여는 자리 — 머리의 꼬리 줄
    assert opens and all("data-sheet" in t for t in opens)
    assert re.search(r'<a [^>]*href="#_"[^>]*data-sheet|<a [^>]*data-sheet[^>]*href="#_"', body)


def test_decisions_history_answer_forms_stay(seeded):
    with LiveConsole() as lc:
        s, body = lc.get("/decisions?f=all")
    assert s == 200
    ans = _tags(body, r'<form[^>]*action="[^"]*/decisions/\d+/answer"[^>]*>')
    assert ans and all(("data-stay" in t) != ("multipart/form-data" in t) for t in ans)


def test_decision_rows_carry_ask_iid(seeded):
    import next_view
    iid, _did = seeded
    with LiveConsole() as lc:
        for path in ("/decisions", next_view.PATH, "/issues/flow"):
            s, body = lc.get(path)
            assert s == 200, path
            assert f'data-ask-iid="{iid}"' in body, path
        _s, body = lc.get(f"/issues/{iid}")
    heads = re.findall(r'<div[^>]*class="dec-h"[^>]*>', body)
    assert heads and all("data-fr-head" in t for t in heads)


def _body_tag(html):
    return re.search(r"<body[^>]*>", html).group(0)


def test_screens_declare_what_they_watch(seeded):
    """설계 2.7 — 목록·결정·인박스·일정·이슈 상세는 볼 변경을 `data-fresh` 로 적고, 대화·머지 큐·설정은 적지 않는다
    (그래도 `data-fresh-seq` 는 다 낸다)."""
    iid, _did = seeded
    # 맨 `/issues` 는 차례별(flow_view), 쿼리가 실리면 상태별 목록(issues.render_issues_page) — 둘 다 목록이다
    # 권한 요청(`perms`, 이슈 #20020)은 세션 상태를 그리는 화면이 본다 — 지금은 스스로 다시 받는 때가 이것뿐이다
    want = {"/": "issues decisions perms", "/issues": "issues decisions perms", "/issues?view=list": "issues decisions perms",
            "/decisions": "decisions", "/todos": "perms",
            "/inbox": "issues decisions", "/plan": "issues", f"/issues/{iid}": f"issue:{iid}"}
    with LiveConsole() as lc:
        for path, words in want.items():
            s, body = lc.get(path)
            assert s == 200, path
            assert f'data-fresh="{words}"' in _body_tag(body), path
        for path in (f"/issues/{iid}/talk", "/merge", "/settings"):
            s, body = lc.get(path)
            assert s == 200 and "data-fresh=" not in _body_tag(body), path
            assert "data-fresh-seq=" in _body_tag(body), path


def test_now_fragments_refresh_through_the_hook():
    """지금 화면 조각은 fresh.js 가 부르는 `wdFresh.refresh` 로만 다시 받는다 — 제 pageshow 가 남으면 둘이 겹쳐 두 번 받는다."""
    import ui
    src = str(ui.NEXT_JS)
    assert "wdFresh" in src and ".refresh=" in src.replace(" ", "")
    assert "addEventListener('pageshow'" not in src


def test_flow_screen_refreshes_in_place_through_the_hook():
    """맨 `/issues`(차례별)는 reload 대신 제자리 갱신 hook 을 건다 — 고른 행이 주소에 없어 reload 하면 열린 패널이 첫 행으로
    돌아간다. 셸 번들이 뒤에 실리니 이름 공간을 잇는 꼴이다. 행동은 test_flow_refresh_js 가 잰다."""
    import ui
    src = str(ui.FLOW_JS).replace(" ", "")
    assert "(window.wdFresh=window.wdFresh||{}).refresh=function(){returnrefreshList();};" in src


def test_composer_tab_radios_are_ignored_but_their_text_is_not(seeded):
    """작성칸 탭 라디오는 `data-fresh-ignore` — 둘째 탭을 고른 화면이 「친 것 있음」으로 굳지 않게(최종 리뷰 I2). 감싸는
    `.composer` 에는 달지 않는다 — 그 안 textarea 에 친 글은 바쁨으로 남아야 reload 가 글을 날리지 않는다."""
    iid, _did = seeded
    with LiveConsole() as lc:
        s, body = lc.get(f"/issues/{iid}")
    assert s == 200
    radios = _tags(body, r'<input type="radio" class="ctab"[^>]*>')
    assert radios and all("data-fresh-ignore" in t for t in radios)
    comp = _tags(body, r'<div class="composer"[^>]*>')
    assert comp and not any("data-fresh-ignore" in t for t in comp)
    assert not re.search(r'<textarea[^>]*data-fresh-ignore', body)
    iset = _tags(body, r'<section[^>]*id="iset"[^>]*>')
    assert iset and "data-sheet-target" in iset[0]          # 폰 아래 시트 — fresh.js 가 열린 시트로 센다
    assert not re.search(r'id="idec"[^>]*data-sheet-target', body)   # 절 앵커는 시트가 아니다


def test_search_window_layers_are_ignored():
    """검색 창은 닫아도 칸 값이 남는다 — 셸 층이라 모든 화면이 「친 것 있음」으로 굳지 않게 층에 `data-fresh-ignore`(최종 리뷰 I2)."""
    import ui
    src = str(ui.SEARCHWIN_JS)
    assert "layer.className = 'sw-layer';" in src
    assert "layer.setAttribute('data-fresh-ignore', '')" in src
    assert "sh.setAttribute('data-fresh-ignore', '')" in src    # 폰 거르기 시트(경로 칸·체크)도 같은 꼴
