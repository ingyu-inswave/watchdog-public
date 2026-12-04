"""fragment 라우트의 핵심 계약 — 표가 모르는 조각 이름은 404, 페이지 셸의 로더(FRAG_JS)·가드 스크립트.

조각 아홉(오늘·비서)의 이름 분기·실패 접기·uid 검증은 google 플러그인으로 갔다(판 G 이사 커밋 3) —
`plugins/google/tests/test_fragments_google.py`."""
import ui
from helpers import LiveConsole, inline_assets


def test_unknown_name_404():
    """표에 없는 조각 이름은 핵심 사슬의 404 다(옛 `fragment_response` 의 마지막 갈래)."""
    with LiveConsole() as lc:
        code, body = lc.get("/fragment/no-such")
    assert code == 404


def test_page_shell_carries_loader_and_guard_scripts():
    html = inline_assets(ui.page("제목", "<p>x</p>", active="/"))
    assert "data-frag" in ui.FRAG_JS
    assert ui.FRAG_JS in html
    assert ui.SUBMIT_GUARD_JS in html
    assert ui.TOAST_URL_JS in html                  # ?added= 는 한 번 쓰고 지운다
    assert "e.submitter" in ui.SUBMIT_GUARD_JS      # 클릭된 버튼만 라벨 교체
    assert "setTimeout" in ui.SUBMIT_GUARD_JS       # 동기 disable 은 값 유실


def test_submit_guard_avoids_reviewed_regressions():
    """리뷰(2026-08-14) Important 1·2 의 회귀 핀 — 문자열 수준이지만, 이 세 줄이
    빠지면 confirm 취소가 버튼을 영구 잠그고(내비게이션이 없어 pageshow 미발화),
    pageshow(모든 로드에서 발화)가 서버 의도 disabled(relay 시작 버튼 가드)까지
    풀어버린다."""
    assert "e.defaultPrevented" in ui.SUBMIT_GUARD_JS   # confirm 취소는 잠그지 않음
    assert "if(b.disabled)return" in ui.SUBMIT_GUARD_JS  # 서버 disabled 는 안 건드림
    assert "data-guard" in ui.SUBMIT_GUARD_JS            # 가드가 잠근 것만 푼다
    assert "[disabled]" not in ui.SUBMIT_GUARD_JS        # 전체 disabled 해제 금지


def test_frag_js_supports_refetch_with_cap():
    """FRAG_JS 의 SWR 핀(리뷰 I-2·I-3 반영분 포함) — 상한이 없으면 IMAP 다운
    시 폴링이 무한히 돌고, backoff 가 없으면 창(16초)이 동기 타임아웃 꼬리
    (20초)보다 짧아 정작 꼬리 케이스에서 새 값이 영영 안 실린다."""
    assert "data-refetch" in ui.FRAG_JS
    assert "replaceWith" in ui.FRAG_JS   # outerHTML 은 재조회 걸 참조가 없다
    assert "n<4" in ui.FRAG_JS           # 폴링 상한
    assert "Math.pow(2,n)" in ui.FRAG_JS  # backoff 4/8/16/32 — 창 ~60초
    assert "if(n>0)return" in ui.FRAG_JS  # 재조회 실패가 스테일 카드를 안 덮음
    assert ".busy" in ui.FRAG_JS          # 상한 도달 시 '갱신 중…' 실토 교체


def test_collected_label_scales_to_hours():
    assert "방금" in ui.collected(None, "/")
    assert "2분 전" in ui.collected(150, "/")
    assert "3시간 전" in ui.collected(3 * 3600 + 100, "/")
    assert "갱신 중…" in ui.collected(150, "/", refreshing=True)
    # span.busy 로 감싸야 FRAG_JS 가 상한 도달 시 라벨을 바꿔 쓸 수 있다
    assert 'class="busy"' in ui.collected(150, "/", refreshing=True)
    assert "갱신 중" not in ui.collected(150, "/")
