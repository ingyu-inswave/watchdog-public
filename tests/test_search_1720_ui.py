"""통합검색 — 문장 꼴 질의(이슈 #1720 ③⑤) 화면 몫의 원문 계약. 실행은 사본 콘솔에서 Playwright 로 쟀다(창에서 코드 행을
골라 닿은 줄의 선택·가운데·Ctrl+C — 리포트의 캡처). 순수 부분(`codeNote`·`layout`)은 `test_search_js.py` 가 node 로 돌린다."""
import ui


# ── ③ 창의 묶음 머리 · ⑤ 코드 화면의 닿은 줄 — 원문 계약(실행은 사본 콘솔 Playwright 로 쟀다, 이슈 #1720 리포트) ──

def test_window_draws_code_note_in_body_band_head():
    """본문 묶음 머리는 `S.codeNote` 가 말할 때 묶음이 비어도 선다. 세 문구가 원문에 있다."""
    w = ui.SEARCHWIN_JS
    assert "var cn = g.key === 'body' || g.key === 'code' ? S.codeNote(v) : null;" in w      # 본문 탭은 「코드 줄」 머리(#1720 D25)
    assert "if (!rows.length && !pend && !errs.length && !cn && !(br && binfo)) return;" in w   # 브랜치 묶음은 조각이 오면 늘(#1722 B14)
    for t in ("코드에는 없음", "코드에 정확히 맞는 줄은 없다 — 낱말이 모두 든 줄", "끝 문장부호를 떼고"):
        assert t in w


def test_code_view_selects_the_landed_line():
    """주소 `#L<n>` 으로 닿으면 그 줄을 커서·닿은 줄로 세우고 `q` 글자(없으면 줄 글자)를 진짜 DOM 선택으로 잡는다. 첫 싣기·
    popstate·hashchange 셋 다 받되, hashTo 가 손으로 쏜 hashchange(isTrusted 거짓)는 받지 않는다. 닿은 줄 표시는
    강조색 토큰이라 두 테마가 같이 따라간다."""
    b = ui.BLOB_JS
    assert "function land(){" in b and "sel.setBaseAndExtent(a[0],a[1],b[0],b[1])" in b
    assert "qcols(t,lo)||[lo,t.length]" in b                                # q 가 줄에 없으면 줄 글자 전체
    assert "function nav(e){if(e&&!e.isTrusted)return;" in b
    assert "window.addEventListener('popstate',nav);window.addEventListener('hashchange',nav);" in b
    css = ui.CSS
    assert ".code .l.qland{background:color-mix(in srgb,var(--accent)" in css
    assert css.index(".code .l:target{") < css.index(".code .l.qland{")         # 같은 특이도 — 뒤라야 이긴다
