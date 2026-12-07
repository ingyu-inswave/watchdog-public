"""ntfy 발행 — 핵심 note 를 ntfy payload 로 바꿔 보낸다(발송처 `ntfy`). 감시 알림의 복구
단추는 note 의 `actions` 로 온다(home 플러그인 `recovery`).
note 의 표지 `seq` 는 `sequence_id` 로 실리고, 해소된 알림은 거두기 함수 `clear` 가 그 값으로 폰 알림판에서 치운다(이슈 #2354).

**ntfy 불통 시의 대체 경로는 없다.** 예전엔 `fallback_tts`(노트북에 ssh → phone-say)가
있었으나 2026-08-11 제거했다 — 둘 다 실측으로 죽은 경로였다: ① 2026-07-31 TTS 폐지 후
`phone-say` 는 `--link`/`--alert` 없는 인자를 usage 로 떨어뜨려 항상 rc=1 이고, ② 살아
있었어도 phone-say 자신이 같은 ntfy 를 거치므로 ntfy 가 죽으면 함께 죽는다(순환).
발행 실패는 이제 stderr(journal)에만 남는다. 진짜 독립 경로가 필요하면 ntfy 를 안 타는
채널(예: 인터넷 경유 웹훅)을 새로 놓아야 한다 — 여기 되살리지 마라."""
import json
import os
import sys
import urllib.request

import sitecfg
from topics import TOPICS

# ntfy 서버 주소는 site.toml 절 `[plugins.ntfy] server` 가 갖는다(이슈 #1051) — env `WATCHDOG_NTFY`
# 가 이기고, 둘 다 없으면 빈 값이라 보내지 않는다. 상시 기동 머신에 둔다 — 듀얼부팅 노트북에
# 두었을 때(2026-08-11 이전 전) 꺼져 있거나 윈도우로 부팅된 동안 알림·명령 채널이 통째로 죽었다.
# home 플러그인의 점검 주소와 명령 채널 구독 주소(`homeconf._NTFY`)가 같은 env 와 같은 절을 읽는다
# — 플러그인 사이 import 가 금지라 두 벌이고, 바꿀 때는 둘을 함께 고친다(home `tests/test_homeconf.py`
# 가 대조한다).
NTFY_BASE = os.environ.get("WATCHDOG_NTFY") or sitecfg.section("ntfy").get("server", "")


def build_note(title, message, click_url=None, priority=3, tags=None):
    """note 한 건의 ntfy payload(스펙 2026-08-17 D). 주소(click_url)가 있을 때만 그 주소로 두 길을 단다 —
    알림 몸통 탭(`click`)과 「이슈 열기」 단추. 단추만 있으면 펼쳐서 눌러야 해 `phone-say --link` 의 「탭하면
    열리는」 링크가 관제소 길에서 사라졌다(이슈 #1231)."""
    p = {"topic": TOPICS["watch"], "priority": priority,
         "tags": tags or [], "title": title, "message": message}
    if click_url:
        p["click"] = click_url
        p["actions"] = [{"action": "view", "label": "이슈 열기",
                         "url": click_url}]
    return p


def publish(payload, ntfy_base=None, timeout=5):
    """payload 를 ntfy 서버로. `ntfy_base` 를 안 주면 부를 때 `NTFY_BASE` 를 읽는다. 주소가 없으면
    보내지 않고 False(stderr 한 줄)."""
    ntfy_base = NTFY_BASE if ntfy_base is None else ntfy_base
    if not ntfy_base:
        print("ntfy: 서버 주소가 없다 — site.toml [plugins.ntfy] server", file=sys.stderr)
        return False
    try:
        req = urllib.request.Request(
            ntfy_base, data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status == 200
    except Exception:
        return False


def send_note(note):
    """알림 발송처 `ntfy` — 핵심이 넘기는 note(여섯 키)를 ntfy payload 로 바꿔 보낸다.

    `notify._dispatch` 가 부른다. 반환값은 발송 성공 여부이고, 예외는 `_dispatch` 가
    삼킨다(발송처 하나의 실패가 다른 발송처와 본업을 막지 않는다).

    note 에 `"actions"` 키가 있으면(`notify.emit_detail(actions=…)`) 「이슈 열기」 단추를
    걷고 그 단추만 싣는다 — ntfy 상한인 3개까지, 빈 목록이면 `actions` 키 없이. 그 단추 가운데 note 주소를 여는
    `view` 단추가 있으면 몸통 탭(`click`)도 그 주소로 단다 — 권한 요청 알림(이슈 #1992)이 「열기」 단추와 몸통 탭
    둘 다로 화면을 연다. 복구 단추처럼 주소가 다른 단추만 있으면 몸통 탭은 옛것 그대로 없다."""
    has_actions = "actions" in note
    p = build_note(note["title"], note.get("body", ""),
                   click_url=None if has_actions else (note.get("url") or None),
                   priority=note.get("prio", 3), tags=note.get("tags") or [])
    if has_actions and note["actions"]:
        p["actions"] = list(note["actions"])[:3]
        url = note.get("url") or ""
        if url and any(a.get("action") == "view" and a.get("url") == url for a in p["actions"]):
            p["click"] = url
    if note.get("seq"):
        p["sequence_id"] = note["seq"]      # 표지(이슈 #2354) — 거두기(`clear`)가 이 값으로 가리킨다
    return bool(publish(p))


def clear(seq, ntfy_base=None, timeout=5):
    """거두기 함수(이슈 #2354) — 표지 `seq` 로 나간 알림을 폰 알림판에서 치운다(`PUT <서버>/<토픽>/<seq>/clear`).
    앱 안 기록은 읽음으로 남는다(`DELETE` 는 기록까지 지워 쓰지 않는다). 200 이면 True, 주소가 없거나 실패면 False —
    False 면 `retract.sweep` 이 다음 tick 에 다시 본다."""
    ntfy_base = NTFY_BASE if ntfy_base is None else ntfy_base
    if not ntfy_base or not seq:
        return False
    try:
        req = urllib.request.Request(f"{ntfy_base.rstrip('/')}/{TOPICS['watch']}/{seq}/clear",
                                     data=b"", method="PUT")
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status == 200
    except Exception:
        return False
