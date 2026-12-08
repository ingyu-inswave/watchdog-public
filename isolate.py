"""격리 머리 한 벌(이슈 #20059, 설계서 4.2) — 사외 `/screen/` 화면 미리보기와 판 2 의 `/show/` 가 같은 것을 쓴다.

격리된 문서는 `sandbox` 에 **`allow-same-origin` 이 없어** opaque origin 으로 돈다. 그래서 관제소 쿠키·DOM·같은 출처 fetch 에
닿지 못한다 — 이 한 낱말을 넣는 날 `codeview.PREVIEW_CSP` 주석의 사슬(`window.open` → 콘솔 DOM → 토큰 → 상태 변경 POST)이
되열린다. 대신 문서가 딸린 파일을 읽으려면(fetch·웹 글꼴·모듈 스크립트) 응답에 CORS 머리가 있어야 한다 — 그 머리는 표로 온
사외 응답에만 건다(`console.Handler._send_bytes`). 사내 콘솔은 로그인 없이 답하므로 거기까지 걸면 다른 웹 페이지가 저장소
파일을 읽는다."""


def csp(front):
    """격리 문서의 `Content-Security-Policy` — `front` 는 그 문서가 사는 바깥 절대 주소의 앞부분(끝 `/`, 표가 든 주소).

    - `sandbox …` — 슬롯의 확인 창(modals)·내려받기·「매뉴얼 새 탭」(popups)이 쓴다. 새 창도 격리를 물려받는다.
    - `default-src <앞부분> https: …` — 화면 미리보기·비교 화면이 인라인 스크립트다. 바깥 글꼴·CDN·그림은 허락한다(결정 20059.1).
    - `connect-src <앞부분>` — 바깥 주소로의 `fetch` 는 막는다.
    - `frame-src`·`form-action`·`base-uri` — 관제소 화면을 틀에 넣거나 관제소로 폼을 보내지 못한다."""
    return ("sandbox allow-scripts allow-forms allow-modals allow-downloads allow-popups; "
            f"default-src {front} https: 'unsafe-inline' 'unsafe-eval' data: blob:; "
            f"connect-src {front}; frame-src {front} blob:; form-action {front}; base-uri 'none'")


def cors_headers(header_names):
    """표로 온 사외 응답에 덧붙이는 CORS 머리 둘. 응답 머리 이름을 **모두** 공개 목록에 적는다 — 슬롯은 로그인 토큰을
    응답 머리로 주므로(설계서 4.2) 기본 공개 목록만으로는 격리된 문서가 그 값을 못 읽는다."""
    return (("Access-Control-Allow-Origin", "*"),
            ("Access-Control-Expose-Headers", ", ".join(header_names)))


def sandboxed(headers):
    """응답 머리에 `sandbox` 로 시작하는 `Content-Security-Policy` 가 있나 — 표로 온 응답이 격리 처리기(미리보기·시안 묶음·
    `/screen/`)의 정상 응답인지 가르는 기준이다(`console.Handler._send_bytes`). 콘솔 오류 화면·예외 화면은 이 머리가 없다."""
    for k, v in headers:
        if k.lower() == "content-security-policy" and v.lstrip().lower().startswith("sandbox"):
            return True
    return False
