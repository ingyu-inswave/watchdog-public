"""웹 푸시 팀 선택 플러그인(이슈 #2406) — 관제소 알림을 표준 웹 푸시(VAPID)로도 보낸다.

팀 웹 푸시 서버(EdgeSquare 연계 API)가 구독을 들고 브라우저 푸시 서비스로 보낸다. 관제소는 그 서버를 대신 부르는 쪽이다 —
토큰(`WEB_PUSH` 범위)은 이 프로세스만 쥐고 화면·로그·응답에 싣지 않는다(`wpapi`).

- 화면 `/webpush`(「이 기기에 웹 푸시 받기」)와 설정 「도메인으로 열기」 카드의 알림 걸음 둘, 공개키·구독·해지·시험·거둔 표지 길, 서비스 워커 관측(`wppage`),
  전 화면 스크립트 `web/webpush.js`. 서비스 워커 자체는 코어가 고정 주소 `/sw.js` 로 낸다(`web/sw.js`).
- 발송처 `webpush` 와 거두기 함수(`wpsend`) — 거두기는 대기열에 두고 쓸기 끝의 맨 위 카드나 다음 발송의 `closeTags` 로 싣는다.
  맨 위 카드 글은 `wpcard` 가 짓는다(이슈 #20072).
- 사이트 설정 `[plugins.webpush]` 가 서버·업무 ID·웹 앱 ID·토큰 파일을 정한다. 켜려면 `[plugins] enabled` 와 `[notify] sinks` 에
  `"webpush"` 를 더한다. 자세한 것은 이 디렉터리 `README.md`.

콘솔 밖 프로세스(tick·배치)는 `plugin_registry.load_headless(("sinks", …))` 로 같은 발송처를 얻는다 — 그래서 이 파일은 화면
모듈을 맨 위에서 끌지 않는 가벼운 import 만 한다(`wppage` 는 `ui` 를 함수 안에서 싣는다).
"""
import wppage
import wpsend


def register(reg):
    reg.get(wppage.PATH, wppage.page)
    reg.get("/webpush/key", wppage.key)
    reg.post("/webpush/subscribe", wppage.subscribe, resp="json", max_bytes=wppage.MAX_POST)
    reg.post("/webpush/unsubscribe", wppage.unsubscribe, resp="json", max_bytes=wppage.MAX_POST)
    reg.post("/webpush/test", wppage.test, resp="json", max_bytes=wppage.MAX_POST)
    reg.get("/webpush/event", wppage.event)        # 서비스 워커 관측(토큰 없음 — 칸 고정·길이 자름)
    reg.post("/webpush/resolved", wppage.resolved, resp="json", max_bytes=wppage.MAX_POST)
    reg.post("/webpush/seen", wppage.seen, resp="json", max_bytes=wppage.MAX_POST)     # 본 때·답 카드 닫기(이슈 #20072)
    reg.sink("webpush", wpsend.send_note)
    reg.sink_clear("webpush", wpsend.clear)        # 해소된 알림 거두기 — 대기열에 두고 쓸기 끝의 맨 위 카드가 싣는다(`clear.flush`)
    reg.page_script("webpush.js")
    reg.link("webpush", "웹 푸시", wppage.PATH)
    reg.fragment("settings.domain", wppage.move_steps)      # 도메인으로 옮기는 차례의 알림 걸음 둘(이슈 #20149)
