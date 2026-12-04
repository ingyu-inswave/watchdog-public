"""ntfy 팀 선택 플러그인(이슈 #949) — 알림을 ntfy 로도 보낸다.

핵심 `notify._dispatch` 는 켠 발송처(`WATCHDOG_NOTIFY_SINKS`, 기본 `discord`) 모두에 note 를
넘긴다. 이 플러그인은 발송처 `ntfy` 를 하나 더 얹는다. 사용자 콘솔은 사이트 설정
`[notify] sinks` 에 `ntfy` 를 적어 이것을 켠다(env `WATCHDOG_NOTIFY_SINKS` 가 있으면 그것이 이긴다).

콘솔 밖 프로세스(tick·배치·폰 명령 채널 `subexec`)는 `plugin_registry.load_headless(("sinks", …))` 로
같은 발송처를 얻는다.
"""
import publish


def register(reg):
    reg.sink("ntfy", publish.send_note)
    reg.sink_clear("ntfy", publish.clear)      # 해소된 알림 거두기(이슈 #2354)
