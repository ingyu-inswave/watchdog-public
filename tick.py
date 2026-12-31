"""주기 작업 자리(⑤)와 핵심 tick 러너(판 C) — 감시 timer 가 5분마다 `tick.main()` 을 돈다.

플러그인은 `reg.tick(이름, fn)` 으로 일을 건다. `fn(now)` 의 예외는 그 일만 실패로 적고 다음 일로
간다 — 한 플러그인의 점검이 뒤따르는 핵심 점검(조용시간 digest 등)을 삼키면 안 된다(옛
`check_latest_slot` 감싸기와 같은 이유). 실패 줄은 `run` 이 한 줄 찍고 러너는 다시 찍지 않는다.

`main` 의 순서: ① 켠 플러그인의 화면 밖 자리 적재(`HEADLESS`, 실패는 한 줄로 삼킨다) ② 플러그인
tick(등록 순) ③ 핵심 열넷 — 작업자마다의 다리 맞추기(`pclink.tend`, 작업자가 없으면 DB 도 안 연다) → 자체 점검(`selfcheck.run`, 백업 신선도와 TLS 만료, 보관 측정 신선도, 등록한 PC 의 `pc_up`·`pc_busy` 를 `pcs.json` 에서 읽어 재고 같은 관찰 두 번을 세는 `_streak` 키를 상태 파일에 두고, 규칙 화면의 고칠 것을 몫마다 알리는 `rules_round` 가 `run` 안 끝자리에 선다 — 점검 줄에는 싣지 않는다) → 세션 막힘·종료
(`check_agents`) → 막힌 자동 수리와 배치 세션(`check_repairs`) → 해소된 폰 알림 거두기(`retract.sweep`) → 답 없는 권한 요청 다시 알리기(`check_perm_asks`) → 대화의 폰 알림(`check_plain_chats`) →
일 끝남 그물(`workspan.sweep`, 닫기 처리기 밖에서 닫힌 이슈) → 조용시간
digest(곧이어 낮 통지 묶음) → 인계 잠금 정리 → 이슈가 된 대화 알리기(`tell_promoted`) → 멈춘 조각 감시 → 조정 사건 찌르기 → 새 버전 확인(`update_check` —
`updateinfo.tick_check`, 공개 설치에서 설정 간격이 지났을 때만 공개 저장소에 닿는다, 이슈 #20310) → 음성 메시지 소리 정리(`voice_prune`, 하루 한 번, 이슈 #20346) → 세션을 그만 받게 하는 PC 밀기(`pcleave.tend`, 그런 PC 가 없으면 DB 도 안 연다, 이슈 #20676) → 새 버전 저절로 깔기(`autoupdate.tick`, 공개 설치에서 켜 둔 시간대에만 띄운다, 이슈 #20877). 열넷은 하나씩 가둔다(`check_agents` 는 자체 격리). 멈춘 조각 감시가 찌르기 바로 앞이어야 그 회차에 쓴 우편이 같은 회차에
배달된다. 새 버전 확인은 점검 뒤에 선다 — fetch 가 20초까지 걸려도 앞의 점검을 늦추지 않는다(그 뒤는 급할 것 없는 소리 정리와, 한 걸음이 몇 분까지 걸리는 PC 빼기다).

timer 는 이 파일을 `__main__` 으로 돈다. 등록부가 `import tick` 으로 일을 넣으므로 같은 모듈을
가리키게 한다 — 안 그러면 표가 둘이 되어 넣은 일이 안 보인다(배치와 같은 이유)."""
import sys
if __name__ == "__main__":
    sys.modules.setdefault("tick", sys.modules[__name__])
import datetime
import hashlib
import json
import os
import time
from typing import NamedTuple

_WD = os.path.dirname(os.path.abspath(__file__))
if _WD not in sys.path:
    sys.path.insert(0, _WD)
import claude_run  # noqa: E402
import config  # noqa: E402
import hold  # noqa: E402
import notify  # noqa: E402
import plugin_registry  # noqa: E402
import state  # noqa: E402
import tracker  # noqa: E402

PERIOD_SEC = 300
TICKS = []      # [(이름, fn)] — 등록 순
# tick 프로세스가 싣는 화면 밖 자리 — 일, 발송처(알림), 동작 목록(인프라 tick 이 복구 티어를 읽는다), 알림 해소
# 판정(거두기 쓸기 `retract.sweep` 이 이 프로세스에서 돈다, 이슈 #2355).
HEADLESS = ("ticks", "sinks", "ops", "resolvers")


def check(pairs):
    pairs = list(pairs)
    have = {n for n, _ in TICKS}
    seen = set()
    for name, fn in pairs:
        if name in seen or (name in have and dict(TICKS)[name] is not fn):
            raise ValueError(f"tick 이름이 겹친다: {name}")
        seen.add(name)


def add(pairs):
    have = {n for n, _ in TICKS}
    TICKS.extend((n, f) for n, f in pairs if n not in have)


def run(now=None):
    """[(이름, ok, 한 줄)] — 등록 순으로 한 번씩 돈다."""
    now = int(time.time()) if now is None else now
    out = []
    for name, fn in list(TICKS):
        try:
            fn(now)
            out.append((name, True, ""))
        except Exception as e:  # noqa: BLE001
            line = f"{type(e).__name__}: {e}"[:200]
            print(f"[tick] {name} 실패: {line}", file=sys.stderr)
            out.append((name, False, line))
    return out


SESSION_END_GRACE_MIN = 10   # 이 안에 이슈가 닫혔으면 완주 알림이 대신 갔다


ASKED, STILL, MACHINE = "blocked", "still", "machine"     # 막힌 세션이 상태 맵에 서는 값 — 물음, 묻지 않고 멈춤, 알리지 않음
UNREAD_GIST = "무엇을 기다리는지 못 읽었다"
_WAIT_GIST = {"card": "질문 카드에 답을 기다린다", "perm": "권한 요청에서 멈췄다", "held": "대화 글 승인을 기다린다",
              "acct": "계정 확인 창에서 멈췄다"}


class Stop(NamedTuple):
    state: str               # ASKED · STILL · MACHINE
    gist: str = ""           # 알림 요지 — 물음이면 그 문장이나 결정 제목, 멈춤이면 세션이 남긴 상태 한 줄
    path: str = ""           # 답하는 자리(`/issues/<번호>…`), 비면 그 이슈

    def dedup(self, bg):
        """물음 알림의 중복 막이 열쇠 — 글로 물은 것과 다른 이슈의 결정은 그 문장의 표지가 든다. 같은 세션의 다른 물음은 다른 알림이다."""
        return f"blocked:{bg}" + (":" + hashlib.sha1(self.gist.encode()).hexdigest()[:8] if self.path else "")


def _stops(bg_ids):
    """막힌 세션 → `{bg: Stop}`(이슈 #20698). 화면과 같은 판정(`sessionlist.context_for`)으로 셋을 가른다. 「답 필요」로 온 알림을 누르면 답할
    것이 있어야 하고, 물음을 놓쳤을 수 있으니 묻지 않은 멈춤도 소리 없이 간다.

    - 알리지 않는다(`machine`): 기계가 깨울 것(머지·push, 이슈 #20142)과 다른 세션 기다림, 아직 도는 하위 작업, 계정 한도·로그인 끊김(한도
      카드 `limitcard` 가 한 판에 하나로 대신 알린다, 이슈 #20290 시안 판단 29), 권한 요청에 걸린 자동 수리 세션(`check_repairs` 가 그 잡
      줄을 여는 알림을 낸다, 이슈 #20277).
    - 물음(`blocked`): 열린 결정, 질문 카드·권한 요청·승인·계정 창, 글로 물은 문장(`stuck`), 다른 이슈의 열린 결정을 가리킨 것. 무엇을
      기다리는지 못 읽은 것도 여기 든다.
    - 묻지 않고 멈춤(`still`): 나머지."""
    import sessionlist
    out = {}
    conn = tracker.connect()
    try:
        for bg in bg_ids:
            try:
                got = sessionlist.context_for(conn, bg)
                out[bg] = _stop_of(conn, got[0]) if got is not None else Stop(ASKED, UNREAD_GIST)
            except Exception as e:  # noqa: BLE001 — 한 세션을 못 가른 것이 다른 세션의 판정을 버리면 안 된다
                print(f"[watch] 막힌 세션 판정 실패 {bg}: {type(e).__name__}: {e}", file=sys.stderr)
                out[bg] = Stop(ASKED, UNREAD_GIST)
        out.update(dict.fromkeys(_repair_perm_waits(conn, bg_ids), Stop(MACHINE)))
    finally:
        conn.close()
    return out


def _stop_of(conn, c):
    """판정 재료(`sessionlist._Ctx`) 하나 → `Stop`."""
    import machinewait
    import stuck
    import transcript
    sig, v, iid = c.sig, c.v, c.rnd.iid
    if v.kind in machinewait.WORD or sig.block == "limit":
        return Stop(MACHINE)
    if v.kind == "decision":
        asks = tracker.decisions(conn, iid, state="open")
        return Stop(ASKED, asks[0]["title"] if asks else "결정에 답을 기다린다")
    if v.kind in _WAIT_GIST:
        return Stop(ASKED, _WAIT_GIST[v.kind])
    want, ref = sig.want, sig.ref
    if sig.live is False:                    # 막힌 채 끝난 세션은 화면이 물음을 안 잰다. 묻고 꺼졌으면 그 물음은 남아 있다
        want, _p, ref = stuck.of_path(transcript.path_sure(c.rnd.sid) if c.rnd.sid else None)
    asks = tracker.decisions(conn, ref, state="open") if ref else ()
    if asks and not stuck.asktext.asks(want):          # 가리킨 결정이 열려 있으면 글 속의 부탁보다 그 카드가 답할 자리다
        return Stop(ASKED, asks[0]["title"], f"/issues/{ref}")
    if want:
        return Stop(ASKED, want, f"/issues/{iid}/talk" if iid else "")
    if v.group == "work" and v.kind not in ("quiet", "job"):
        return Stop(MACHINE)
    if want is None:
        return Stop(ASKED, UNREAD_GIST)
    return Stop(STILL, sig.needs or sig.detail)


def _repair_perm_waits(conn, bg_ids):
    """막힌 세션 가운데 자동 수리 이슈에 붙어 권한 요청을 기다리는 것. 등록부를 못 읽으면 자동 수리 세션을 다 미룬다 — 다음 회차에 물음으로
    갈리면 그때 「세션 막힘」이 간다. 여기서 던지면 다른 세션의 기계 대기 판정까지 버려지니 실패는 빈 집합이다."""
    try:
        mine = {r["bg_id"] for r in conn.execute(
            "SELECT s.bg_id FROM issue_session s JOIN issue_task i ON i.id=s.issue_id WHERE i.state<>'done'"
            f" AND (','||i.tags||',') LIKE ? AND s.bg_id IN ({','.join('?' * len(bg_ids))})",
            (f"%,{tracker.REPAIR_TAG},%", *bg_ids))}
        if not mine:
            return set()
        import autorepair
        live = autorepair.read_live()
        if live is None:
            return mine
        return mine & {x["sess"]["bg"] for x in autorepair.lines(conn, live=live, now=None) if x["state"] == "perm"}
    except Exception as e:  # noqa: BLE001
        print(f"[watch] 자동 수리 세션 판정 실패: {type(e).__name__}: {e}", file=sys.stderr)
        return set()


def _asked_anew(stops):
    """상태가 `blocked` 그대로인데 폰에 있는 알림과 다른 것을 묻는 세션들 — 5분 사이에 답을 받고 다시 물었다. 알린 적 없는 세션은
    뺀다(전이가 이미 처리했거나 알림을 안 켠 세션이다). 못 읽으면 없는 것이다."""
    if not stops:
        return []
    try:
        conn = tracker.connect()
        try:
            out = []
            for bg, st in stops.items():
                row = conn.execute("SELECT dedup FROM notification WHERE kind='blocked' AND (dedup=? OR dedup LIKE ?) AND cleared_at IS NULL"
                                   " AND (sent=1 OR gate<>'') ORDER BY id DESC LIMIT 1", (f"blocked:{bg}", f"blocked:{bg}:%")).fetchone()
                if row and row["dedup"] != st.dedup(bg):
                    out.append(bg)
            return sorted(out)
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001
        print(f"[watch] 새 물음 확인 실패: {type(e).__name__}: {e}", file=sys.stderr)
        return []


def check_agents(agents_fn, state_path, notify_fn, emit_fn=None, now=None, stop_fn=None):
    """opt-in 발사 세션의 blocked 진입 + 종료를 한 번에 본다.

    **스냅샷을 두 번 쓰지 않는다.** 검사마다 state 를 읽고 쓰면 뒤에 쓰는 쪽이
    앞의 전이를 덮어 알림이 통째로 사라진다. 그래서 전이 2종을 한 번에 뽑고
    저장은 tick 당 1회다. 5분 주기라 최대 5분 지연 — 알림 용도로 수용.

    수집 실패는 감시 본체를 막지 않고 **스냅샷도 갱신하지 않는다**(실패 후
    복귀 주기의 전이 오탐 방지).

    `stop_fn`(`_stops`)이 막힌 세션을 셋으로 갈라 상태 맵에 그 값을 적는다(이슈 #20698). `machine` 은 알리지 않고, 앞서 보낸 알림은 거두기가
    내리고(`retract._session_blocked`), 기다리던 머지가 실패해 사람 몫으로 돌아오면 `blocked` 로 바뀌어 그때 알린다. `still`(묻지 않고
    멈춤)은 소리 없는 「결과」 갈래로 가고 dedup 이 따로다 — `blocked:` 를 함께 쓰면 30일 중복 막이(`notify._seen`)가 뒤따르는 진짜 물음을
    삼킨다. 같은 까닭으로 글 물음의 dedup 에는 그 문장의 표지가 든다. 답하고 5분 안에 다른 것을 물어 상태가 `blocked` 그대로인 세션은
    `_asked_anew` 가 찾는다(앞 물음의 알림은 거두기가 내린다).
    가르지 못한 세션은 물음으로 알린다.

    막힘은 사람이 답해야 풀리는 요구라 결정과 같은 `prio=4` 다. 두 갈래 모두 `emit_detail` 의 사유를 보고,
    사유가 있으면(조용시간·dedup·음소거, 종료는 통지 보류 `notice` 까지 — 이슈 #1231) 발행 실패로 찍지 않는다 —
    밤마다 막힌 알림이 가짜 실패 줄로 쌓인다. `emit_fn`(테스트 대역)은 bool 만 돌려주므로 사유는 호출부가 건
    접음(`suppress`)뿐이다."""
    def emit_detail(**kw):
        if emit_fn is not None:
            return bool(emit_fn(**kw)), kw.get("suppress") or ""
        return notify.emit_detail(**kw)

    try:
        cur = {a["id"]: a.get("state", "") for a in agents_fn()}
    except Exception as e:  # noqa: BLE001
        print(f"[watch] agents 수집 실패 — 전이 감지 건너뜀: {e}",
              file=sys.stderr)
        return
    stuck = sorted(b for b, s in cur.items() if s == "blocked")
    stops = {}
    if stop_fn is not None and stuck:
        try:
            stops = stop_fn(stuck)
        except Exception as e:  # noqa: BLE001 — 못 가르면 사람 몫으로 알린다
            print(f"[watch] 막힌 세션 판정 실패: {e}", file=sys.stderr)
    cur.update({b: s.state for b, s in stops.items()})
    prev = state.load(state_path)
    blocked = claude_run.blocked_transitions(prev, cur)
    anew = _asked_anew({b: s for b, s in stops.items() if s.state == ASKED and s.path and b not in blocked})
    still = sorted(b for b, s in cur.items() if s == STILL and prev.get(b) != STILL)
    ended = claude_run.ended_transitions(prev, cur)
    try:
        # 전이가 없으면 조회 자체를 건너뛴다 — 대부분의 tick 은 아무 일도
        # 없는데 그때마다 DB 를 두 번 여는 것은 5분마다 내는 공짜 아닌 비용이다.
        for t in (notify_fn(blocked + anew) if blocked or anew else ()):
            st = stops.get(t["bg_id"]) or Stop(ASKED, UNREAD_GIST)
            sent, why = emit_detail(
                kind="blocked", prio=4,
                title=f"⏸ 세션 막힘: #{t['issue_id']} {t['title']}",
                body=st.gist,
                url=config.OPS_SVC_BASE + (st.path or f"/issues/{t['issue_id']}"),
                issue_id=t["issue_id"], tags=["pause_button"],
                about="", gist=st.gist,       # 이슈 제목은 꼴 손질이 짓는다
                burst=not st.path.endswith("/talk"),  # 글 물음은 이 알림이 전부다 — 방금 온 같은 이슈 알림에 묻히면 안 된다
                dedup=st.dedup(t["bg_id"]))
            if not sent and not why:
                print(f"[watch] blocked 알림 발행 실패: {t['bg_id']}",
                      file=sys.stderr)
        for t in (notify_fn(still) if still else ()):
            gist = "묻지 않고 멈췄다" + (f" — {stops[t['bg_id']].gist}" if stops[t["bg_id"]].gist else "")
            sent, why = emit_detail(
                kind="blocked", prio=3, lane="result",
                title=f"⏸ 세션 멈춤: #{t['issue_id']} {t['title']}",
                body=gist, url=f"{config.OPS_SVC_BASE}/issues/{t['issue_id']}/talk",
                issue_id=t["issue_id"], tags=["pause_button"],
                about="", gist=gist, dedup=f"still:{t['bg_id']}")
            if not sent and not why:
                print(f"[watch] 멈춤 알림 발행 실패: {t['bg_id']}", file=sys.stderr)
        for t in (notify_fn(ended) if ended else ()):
            # 이슈를 닫으며 끝난 세션은 완주 알림이 이미 갔다 — 겹쳐 내지 않되
            # **원장엔 사유를 남긴다**(독립 리뷰 I3). 그냥 continue 하면
            # "왜 종료 알림이 안 왔나"의 답이 아무 데도 없다. 이 접음도, 통지
            # 보류·조용시간 같은 게이트도 사유가 있으니 실패 줄은 사유 없이 못
            # 보낸 때만 찍는다.
            gap = ("superseded" if _superseded_by_close(t["issue_id"], now)
                   else "")
            sent, why = emit_detail(
                kind="session_end", suppress=gap,
                title=f"■ 세션 종료: #{t['issue_id']} {t['title']}",
                body=_with_card(t["issue_id"], f"{t['bg_id']} 이슈를 닫지 않고 끝났다"),
                url=f"{config.OPS_SVC_BASE}/issues/{t['issue_id']}",
                issue_id=t["issue_id"], tags=["stop_button"],
                dedup=f"session_end:{t['bg_id']}")
            if not sent and not why:
                print(f"[watch] 종료 알림 발행 실패: {t['bg_id']}",
                      file=sys.stderr)
    except Exception as e:  # noqa: BLE001 — 알림 실패가 스냅샷을 막지 않는다
        print(f"[watch] 전이 알림 실패: {e}", file=sys.stderr)
    # state.save 와 같은 원자적 쓰기(디렉터리 생성 + tmp + os.replace) — 직접
    # open(..., "w") 로 쓰면 프로세스가 중간에 죽었을 때 잘린 JSON 이 남고, 다음
    # 주기가 그걸 못 읽어 prev={} 로 떨어져 살아있는 모든 blocked 세션을 다시
    # 신규 등장으로 오탐한다(리뷰 지적, 스펙의 "전이 오탐 방지" 의도 위반).
    state.save(state_path, cur)


def _with_card(issue_id, body):
    """종료 알림 본문 머리에 세 줄 카드(합격선·판정·할 일, 이슈 #1478 — `todos.card_lines`)를 붙인다. 무엇에 관한
    세션이었는지 사람이 떠올리게 하는 자리다. 못 만들면 원래 본문 그대로 — 알림이 카드 때문에 실패하면 안 된다."""
    try:
        import todos
        conn = tracker.connect()
        try:
            return todos.with_card(conn, issue_id, body)
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001
        print(f"[watch] 종료 알림 카드 실패(본문만 낸다): {e}", file=sys.stderr)
        return body


def _superseded_by_close(issue_id, now=None):
    """이슈가 방금 닫혔으면 완주 알림이 대신 갔다.

    못 재면 **알림을 내는 쪽으로** 떨어진다 — 판정 실패로 알림을 삼키면
    조용한 실패가 되고, 겹쳐 오는 알림 한 건이 사라진 알림보다 낫다."""
    at = (datetime.datetime.fromisoformat(now) if now
          else datetime.datetime.now())
    since = (at - datetime.timedelta(minutes=SESSION_END_GRACE_MIN)
             ).isoformat(timespec="seconds")
    try:
        conn = tracker.connect()
        try:
            return tracker.recently_closed(conn, issue_id, since)
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001
        print(f"[watch] 닫힘 겹침 판정 실패(알림은 낸다): {e}", file=sys.stderr)
        return False


STUCK_ASK_S = 60        # 아침에 막힌 이슈를 콘솔에 물을 때의 시한 — 하루 한 번이고, 서버가 바쁘면 판정이 20초를 넘는다
STUCK_LINES = 3         # 알림 본문에 한 줄씩 적는 「내가 풀 것」의 수


def _stuck_checked(data):
    """`/issues/stuck.json` 의 답(`stucksheet.as_json`) 그대로 — 다른 프로세스가 지은 글이라 꼴이 어긋나면 던진다."""
    me, counts = data["me"], (data["asks"], data["auto"])
    if (not isinstance(me, list) or any(type(c) is not int for c in counts)
            or not all((x["iid"] is None or type(x["iid"]) is int) and isinstance(x["short"], str) and x["short"] for x in me)):
        raise ValueError("막힌 이슈 답의 꼴이 다르다")
    return data


def stuck_now():
    """콘솔에 막힌 이슈를 묻는다 — tick 은 세션 목록이 없는 딴 프로세스라 스스로 못 가른다. 못 물으면(시한, 503, 거절, 다른 꼴)
    stderr 한 줄과 None."""
    try:
        with config.cli_request("tick", "/issues/stuck.json", timeout=STUCK_ASK_S) as r:
            return _stuck_checked(json.loads(r.read().decode("utf-8")))
    except Exception as e:  # noqa: BLE001 — 아침 알림은 옛 꼴로라도 가야 한다
        print(f"[watch] 막힌 이슈를 못 물었다: {type(e).__name__}: {e}", file=sys.stderr)
        return None


def _stuck_note(data, night):
    """「내가 풀 것」 알림의 (제목, 본문 줄들). 내가 풀 것이 없으면 None. `night` 는 밤사이에 막힌 알림 수다. 폰에는 원장의 본문이
    아니라 요지가 가서(`notify.shape_note`) 줄 묶음을 요지로도 준다 — 이 알림만 폰에 여러 줄이다(결정 20795.3)."""
    me = _stuck_checked(data)["me"]
    if not me:
        return None
    lines = [x["short"] if x["iid"] is None else f"#{x['iid']} {x['short']}" for x in me[:STUCK_LINES]]
    if len(me) > STUCK_LINES:
        lines.append(f"그 밖 {len(me) - STUCK_LINES}건")
    tail = [f"{label} {c}건" for label, c in (("답할 결정", data["asks"]), ("밤사이 알림", night)) if c]
    if tail:
        lines.append(" · ".join(tail))
    return f"내가 풀 이슈 {len(me)}건", tuple(lines)


def check_quiet_release(conn, now=None, emit_fn=None, stuck_fn=None):
    """조용시간 → 평시 전이 때 한 번만, 억제분 건수를 digest 로.

    전이로만 낸다 — 매 tick 내면 아침 내내 같은 알림이 반복된다. 억제분이
    0이면 무발송(remind.py 와 같은 규율: 무해당은 조용하다).

    한 행은 한 묶음이다. 낮 묶음(`check_notice_digest`)이 돌 때(받는 방식이 낮 묶음인 갈래·종류가 있고 칸 `digest_at`
    이 있을 때, `notify.digest_on`)는 받는 방식이 낮 묶음인 행(`notify.digest_where`)의 밤 행(`gate='quiet'`)을 그쪽이
    세므로 여기선 나머지만 센다. 낮 묶음이 안 돌면 전부 여기서 센다 — 빼면 그 행은 어느 묶음에도 안 든다.
    알림함만으로 받는 행은 `gate='lane'` 이라 애초에 안 센다. 요약은 센 행들의 갈래 가운데 가장 앞을 따른다(`lane=`).

    아직 열린 권한 요청의 행도 안 센다 — 그 요청은 같은 회차에 제 알림이 따로 나간다(`check_perm_asks`). 밤에 막힌 `mainfix` 알림도
    같은 이슈의 막힘 알림이 나갔으면(`check_repairs`) 안 센다. 남는 것이 없으면 묶음도 없다.

    설정 `stuck.morning` 이 「싣는다」면 이 전이에서 콘솔에 막힌 이슈를 묻는다(`stuck_fn`, 이슈 #20795). 「내가 풀 것」이 있으면 밤사이 수가
    0 이어도 그 알림으로 갈아 보낸다. 없거나, 못 물었거나, 글을 짓다 던지면 옛 묶음 그대로다.

    `notify.quiet_last` 는 묻고 글을 지은 뒤, 보내기 바로 앞에서 내린다(보낼 것이 없어도 내린다). 콘솔에 묻는 데 60초까지 걸려,
    먼저 내리면 그 사이 끊긴 tick 이 그날 아침 알림을 잃는다. 내리기는 `tracker.setting_swap` 이라 내린 tick 하나만 보낸다 —
    타이머의 oneshot 유닛은 겹쳐 돌지 않지만 `tick.py` 에는 제 잠금이 없어 손으로 돌리면 겹친다."""
    import defaults
    import retract
    emit = emit_fn or notify.emit
    at = now or datetime.datetime.now().isoformat(timespec="seconds")
    pref = notify.load_pref(conn)
    start = notify._hm(pref["quiet_from"], 0)
    end = notify._hm(pref["quiet_to"], 0)
    quiet_now = notify.in_quiet(notify._hm(at[11:16], 0), start, end)
    was = tracker.setting_get(conn, "notify.quiet_last", "0") == "1"
    # 값이 바뀔 때만 쓴다 — 매 tick setting_set 을 부르면 5분마다 tracker.db
    # 를 여는 writer 가 하나 더 생긴다(WAL 이라 치명적이진 않지만 공짜도 아니다).
    if quiet_now and not was:
        tracker.setting_set(conn, "notify.quiet_last", "1")
    if quiet_now or not was:
        return
    since = (datetime.datetime.fromisoformat(at)
             - datetime.timedelta(days=1)).isoformat(timespec="seconds")
    skip, sargs = "", []
    if pref["digest_at"] and notify.digest_on(pref):
        where, sargs = notify.digest_where(pref)
        skip = f" AND NOT ({where})"
    own = [f"perm_ask:{r['id']}" for r in _perm_asks_to_phone(conn, pref, at)]
    got = conn.execute(
        f"SELECT {notify.LANE_SQL} AS lane, COUNT(*) c FROM notification WHERE gate='quiet' AND at>=?{skip}"
        f" AND dedup NOT IN ({','.join('?' * len(own))})"
        " AND NOT (kind='report_ask' AND EXISTS (SELECT 1 FROM notification n WHERE n.dedup LIKE ? AND n.sent=1 AND n.at>=?"
        " AND n.issue_id=notification.issue_id AND n.url=notification.url)) GROUP BY lane",
        (since, *sargs, *own, retract.REPAIR_HEAD + "%", since)).fetchall()
    n = sum(r["c"] for r in got)
    note = None
    try:
        if defaults.get(conn, "stuck.morning") == "1":
            data = (stuck_fn or stuck_now)()
            note = None if data is None else _stuck_note(data, n)
    except Exception as e:  # noqa: BLE001
        print(f"[watch] 막힌 이슈 알림을 못 지었다: {type(e).__name__}: {e}", file=sys.stderr)
    if not tracker.setting_swap(conn, "notify.quiet_last", "1", "0"):     # 겹쳐 돈 tick 이 먼저 내렸다
        return
    if note:
        title, lines = note
        emit(kind="quiet_digest", title=title, body="\n".join(lines), url=f"{config.OPS_SVC_BASE}/issues/stuck", tags=["mailbox"],
             lane="ask", about=title, gist=lines)
        return
    if not n:
        return
    emit(kind="quiet_digest", title=f"밤사이 {n}건", body="조용시간에 막힌 알림이 있다",
         url=f"{config.OPS_SVC_BASE}/notifications", tags=["mailbox"], lane=_front_lane(r["lane"] for r in got),
         about="밤사이 쌓인 알림", gist=f"조용시간에 막힌 알림 {n}건")


def _front_lane(lanes):
    """묶은 행들의 갈래 가운데 `notify.LANES` 차례로 가장 앞 — 요약 알림이 따르는 갈래(설계서와 다르게 간 것 9)."""
    have = set(lanes)
    return next((ln for ln in notify.LANES if ln in have), "log")     # 「log」는 방어용이다 — 부르는 두 곳 모두 행이 있을 때만 불러 갈래가 늘 하나 이상이다(공장값 기록=알림함만이라 폰엔 안 간다)


PERM_LAST_SEC = 300     # 마감이 이만큼도 안 남은 권한 요청은 다시 알리지 않는다(tick 한 주기) — 마감 알림과 나란히 울린다


def _perm_asks_to_phone(conn, pref, at):
    """지금 폰에 따로 알릴 수 있는 열린 권한 요청 행들. 조용시간·음소거·최소 중요도에 막히거나 낮 묶음·알림함만으로 받게 했으면 빈 목록이다.
    마감이 `PERM_LAST_SEC` 안인 요청도 뺀다 — 곧 마감 알림이 간다. 못 읽어도 빈 목록이다 — 밤사이 묶음은 그대로 나간다."""
    import permask
    mode = notify.deliver_of("perm_ask", pref)
    if mode in ("off", "digest", "inbox") or notify.gate_of("perm_ask", permask.AGAIN_PRIO, at[11:16], dict(pref, mute_kinds=())):
        return []
    here = datetime.datetime.fromisoformat(at[:19])
    last = (here + datetime.timedelta(seconds=PERM_LAST_SEC)).isoformat(timespec="seconds")
    try:
        return [r for r in permask.open_rows(conn, now=here) if r["expires_at"] > last]
    except Exception as e:  # noqa: BLE001
        print(f"[tick] 열린 권한 요청을 못 읽었다: {e}", file=sys.stderr)
        return []


def check_perm_asks(conn, now=None):
    """답이 없는 권한 요청을 폰에 알린다(이슈 #20020, `permask.notify_again`) → 로그 줄 목록.

    둘을 본다 — 첫 알림이 지금 폰에 없으면(조용시간·발송 실패로 안 갔거나 거둬졌다) 첫 알림을 낸다. 첫 알림이 닿은 지
    `permask.AGAIN_SEC`(30분)이 지났으면 다시 알림을 한 번 낸다. 그래서 밤에 선 요청도 조용시간 끝에 한 번, 30분 뒤 한 번 더 간다.
    맥박이 끊긴 요청과 닫힌 요청은 뺀다(`permask.open_rows`). 거둔 행은 안 센다 — 콘솔이 오래 쉬어
    거둬졌으면 맥박이 돌아온 뒤 거둘 때마다 한 번 되살린다.

    보낼 수 없는 때(조용시간·음소거 등)에는 시도하지 않는다 — 시도마다 원장에 막힌 행이 하나씩 남아 밤새 쌓이고, 막힌 시도는 보낸
    것도 아니다. 발송이 실패하면 `permask.AGAIN_SEC` 뒤에 다시 한다(발송처가 없는 자리에서 3일 동안 5분마다 행이 쌓이지 않게).
    갓 만든 요청은 첫 알림이 아직 나가는 중일 수 있어 1분은 기다린다.

    그 앞에서, 사람 답을 못 전한 채 닫힌 요청을 마감 알림으로 알린다(`permask.sweep_unsent`, 이슈 #20637)."""
    import permask
    at = now or datetime.datetime.now().isoformat(timespec="seconds")
    here = datetime.datetime.fromisoformat(at[:19])
    due = (here - datetime.timedelta(seconds=permask.AGAIN_SEC)).isoformat(timespec="seconds")
    fresh = (here - datetime.timedelta(seconds=60)).isoformat(timespec="seconds")
    out = [f"권한 요청 {rid} 마감 알림: 답을 못 전한 채 닫혔다" for rid in permask.sweep_unsent(conn, now=here)]
    for row in _perm_asks_to_phone(conn, notify.load_pref(conn), at):
        if row["created_at"] > fresh:
            continue
        first, again = (conn.execute("SELECT MAX(at) at FROM notification WHERE dedup=? AND sent=1 AND cleared_at IS NULL",
                                     (f"{head}:{row['id']}",)).fetchone()["at"] for head in ("perm_ask", "perm_ask_again"))
        if again or (first or "") > due:
            continue
        # 만든 뒤에 시도했다가 실패한 것(만들 때의 첫 시도는 빼고) — 30분 안이면 쉰다
        made = datetime.datetime.fromisoformat(row["created_at"])
        tried = conn.execute("SELECT MAX(at) at FROM notification WHERE dedup IN (?,?) AND sent=0 AND at > ?",
                             (f"perm_ask:{row['id']}", f"perm_ask_again:{row['id']}",
                              (made + datetime.timedelta(seconds=59)).isoformat(timespec="seconds"))).fetchone()["at"]
        if (tried or "") > due:
            continue
        # 다시 알림까지 갔다가 거둬진 요청은 다시 알림 하나로 되살린다 — 첫 알림부터 다시 세면 쉴 때마다 둘씩 간다
        told = conn.execute("SELECT 1 FROM notification WHERE dedup=? AND sent=1", (f"perm_ask_again:{row['id']}",)).fetchone()
        sent, why = permask.notify_again(conn, row, first=not first and told is None, now=here)
        out.append(f"권한 요청 {row['id']} 다시 알림: {'보냄' if sent else why or '발송 실패'}")
    return out


REPAIR_PRIO = 4              # 「세션 막힘」과 같다
REPAIR_RETRY_SEC = 1800      # 발송이 실패한 막힘 알림은 이만큼 뒤에 다시 한다(`permask.AGAIN_SEC` 와 같은 까닭)


def _stuck_repairs(conn, live, here):
    """지금 막힌 것 `{열쇠: 사건}` — 막힌 자동 수리 이슈는 `i<이슈>`, 이슈 없이 권한 요청에 걸린 배치 세션은 `s<bg>`, 글로 묻고 멈춘 배치
    세션은 `q<bg>`. 한 세션이 여러 이슈의 수리 세션이면 앞 이슈 하나만 든다(권한 요청은 하나다).

    글로 물은 배치 세션은 이슈에 안 묶여 「세션 막힘」도 결정 알림도 못 받는다. 질문 카드(`soft` 가 아닌 물음)는 승인 화면 알림이
    맡고, 머지를 올려 두고 기다리는 세션과 열린 결정으로 이미 물은 세션은 뺀다. 마지막 글에 물음이 없으면(이슈 #20698) 소리 없는 「결과」
    갈래다 — 이슈에 안 묶여 다른 그물이 없으니 빼지는 않는다."""
    import autorepair
    import batch
    import stuck
    import transcript
    out, held = {}, set()
    asks = tracker.open_decision_counts(conn)
    for line in autorepair.lines(conn, live=live, now=here):
        sess = line["sess"]
        if sess and sess["state"] == "ask" and (line["state"] != "ask" or asks.get(line["iid"])):
            held.add(sess["bg"])
        if not line["stuck"] or line["state"] == "perm" and sess["bg"] in held:
            continue
        if line["state"] == "perm":
            held.add(sess["bg"])
        out[f"i{line['iid']}"] = {
            "state": line["state"], "sess": sess, "iid": line["iid"], "path": autorepair.place_href(line), "why": line["why"],
            "title": f"⏸ 자동 수리 막힘: #{line['iid']} {line['title']}", "about": "", "gist": f"자동 수리 막힘 — {line['why']}"}
    for job, sess in autorepair.job_sessions(live, here).items():
        asked = sess["state"] == "ask" and sess["soft"]
        if sess["state"] != "perm" and not asked or sess["bg"] in held or asked and tracker.notify_sessions(conn, [sess["bg"]]):
            continue
        name = (batch.job_by_key(conn, job) or {}).get("name") or job
        if asked:
            want = stuck.of_path(transcript.path_sure(sess["sid"])).want
            why = want or ("묻지 않고 멈췄다" if want == "" else "세션이 묻고 답을 기다린다")
            out[f"q{sess['bg']}"] = {
                "state": "ask", "lane": "result" if want == "" else "ask", "sess": sess, "iid": None, "path": autorepair.job_href(conn, job),
                "why": why, "title": f"⏸ 배치 세션 {'멈춤' if want == '' else '답 기다림'}: {name}", "about": f"배치 세션: {name}", "gist": why}
            continue
        out[f"s{sess['bg']}"] = {
            "state": "perm", "sess": sess, "iid": None, "path": autorepair.job_href(conn, job), "why": "권한 요청",
            "title": f"⏸ 배치 세션 막힘: {name}", "about": f"배치 세션: {name}", "gist": "세션이 권한 요청에서 멈췄다"}
    return out


def _perm_told(conn, sess, here):
    """이 세션의 권한 요청을 `permask` 가 맡았나 — 열린 요청이 있거나(그 화면이 답하는 자리다), 이번 기다림의 요청을 이미 폰에 알렸다(마감이
    지나 터미널로 넘어간 것)."""
    import permask
    since = permask._stamp(here - datetime.timedelta(minutes=(sess["mins"] or 0) + 2))
    for r in permask.recent_of(conn, [sess["sid"]], now=here):
        if r["state"] == "pending":
            return True
        if r["created_at"] >= since and conn.execute(
                "SELECT 1 FROM notification WHERE sent=1 AND dedup IN (?,?,?)",
                [f"{head}:{r['id']}" for head in ("perm_ask", "perm_ask_again", "perm_ask_expired")]).fetchone():
            return True
    return False


def _mainfix_told(conn, ev, url):
    """`mainfix` 가 이 이슈의 수리 세션이 안 뜬 것을 이미 알렸나. `bin/notify` 는 늘 0 으로 끝나 `mainfix` 도 모르니 원장을 본다 — 같은
    이슈와 같은 자리의 확인 요청이 나갔거나 사람이 안 받기로 한 행이다. 조용시간에 막힌 행은 안 간 것이다."""
    import retract
    return ev["state"] == "none" and conn.execute(
        "SELECT 1 FROM notification WHERE kind='report_ask' AND issue_id=? AND url=?"
        f" AND (sent=1 OR gate NOT IN ('',{','.join('?' * len(retract.SYSTEM_GATES))}))",
        (ev["iid"], url, *retract.SYSTEM_GATES)).fetchone() is not None


def _repair_due(conn, ev, dedup, url, here):
    """이 막힘을 지금 알릴 차례인가."""
    row = conn.execute("SELECT MAX(sent=1 OR gate<>'') told, MAX(at) at FROM notification WHERE dedup=?", (dedup,)).fetchone()
    if row["told"]:
        return False
    if row["at"] and (here - datetime.datetime.fromisoformat(row["at"])).total_seconds() < REPAIR_RETRY_SEC:
        return False
    if ev["state"] == "perm":
        # 갓 선 요청은 훅이 첫 알림을 내거나 자동 승인하는 중일 수 있다
        return ev["sess"]["mins"] != 0 and not _perm_told(conn, ev["sess"], here)
    if ev["state"] == "ask":
        return ev["sess"]["mins"] != 0
    if ev["state"] == "over":
        # 막 띄운 세션은 등록부에 아직 없고, 이어 띄우는 사이에도 잠깐 없다 — 다음 회차에도 그러면 알린다
        return (here - datetime.datetime.fromisoformat(dedup[-19:])).total_seconds() >= PERIOD_SEC - 60
    return not _mainfix_told(conn, ev, url)


def check_repairs(conn, now=None):
    """막힌 자동 수리와, 권한 요청에 걸리거나 글로 묻고 멈춘 배치 세션을 막힘마다 한 번 알린다(이슈 #20277) → 로그 줄 목록. 누르면 그 잡 줄이 열린다.

    지금 막힌 것은 설정 `retract.REPAIR_KEY` 에 `{열쇠: dedup}` 으로 든다. dedup 에 처음 본 시각이 들어, 풀렸다가 다시 막히면 새
    알림이고 이어지는 동안은 하나다. 보냈는지는 원장이 안다. 풀린 막힘은 표에서 빠지고 뒤따르는 거두기가 폰에서 내린다.

    등록부를 못 읽은 회차(`unread` 줄이 나오는 유일한 때)는 표도 알림도 그대로 둔다. 조용시간에는 시도하지 않고, 끝났을 때 아직
    막혀 있으면 그때 알린다. 다른 알림이 이미 간 막힘은 건너뛴다(`_perm_told`·`_mainfix_told`). 이슈에 묶인
    세션의 물음은 결정 알림과 「세션 막힘」이 맡는다."""
    import autorepair
    import retract
    at = (now or datetime.datetime.now().isoformat(timespec="seconds"))[:19]
    here = datetime.datetime.fromisoformat(at)
    live = autorepair.read_live()
    if live is None:
        return []
    stuck = _stuck_repairs(conn, live, here)
    was = retract.repairs_stuck(conn) or {}
    # 이슈 없던 배치 세션에 이슈가 생기면 열쇠만 바뀐 같은 막힘이다
    seen = {k: was.get(k) or ev["sess"] and was.get(f"s{ev['sess']['bg']}") or f"{retract.REPAIR_HEAD}{k}:{at}"
            for k, ev in stuck.items()}
    if seen != was:
        tracker.setting_set(conn, retract.REPAIR_KEY, json.dumps(seen, sort_keys=True))
    if notify.gate_of("blocked", REPAIR_PRIO, at[11:16], dict(notify.load_pref(conn), mute_kinds=())) == "quiet":
        return []
    out = []
    for key, ev in stuck.items():
        url = config.OPS_SVC_BASE + ev["path"]
        if not _repair_due(conn, ev, seen[key], url, here):
            continue
        sent, why = notify.emit_detail(
            "blocked", ev["title"], body=ev["why"], url=url, prio=REPAIR_PRIO, issue_id=ev["iid"], tags=["pause_button"],
            lane=ev.get("lane", "alert"), about=ev["about"], gist=ev["gist"], dedup=seen[key], burst=False, now=at, conn=conn)
        out.append(f"{ev['title']} — {ev['why']}: {'보냄' if sent else why or '발송 실패'}")
    return out


def check_notice_digest(conn, now=None, emit_fn=None):
    """폰에 안 보내고 쌓아 둔 알림(이슈 #1231 — 받는 방식이 낮 묶음인 행, 이슈 #1236·#20415)을 낮 정해진 시각에 무음
    1건으로 묶어 낸다. 받는 방식은 갈래(`notify.lane.<갈래>`)와 종류 덮어쓰기가 정하고(`notify.deliver_of`),
    기록 갈래를 낮 묶음으로 고르면 기록이, 결과 갈래를 고르면 결과가 여기 모인다 — 묶음에 통지 아닌 종류가 하나라도
    섞이면 제목이 「통지」가 아니라 「알림」이다.

    칸은 설정 `notify.digest_at`(`load_pref`)이고, 오늘의 칸 가운데 지금 이하인 가장 늦은 칸을 본다.
    `notify.digest_last` 가 그 칸 이상이면 이미 처리한 것이라 돌아간다 — tick 이 5분마다라 같은 칸에 여러 번
    들어오고, 감시기가 늦게 떠도 지난 칸은 한 번만 따라잡는다(칸이 둘 지났어도 한 건). 건수는 마지막 묶음
    시각(`notify.digest_since`, 없으면 하루 전) 이후 쌓인 행이다: 폰 보류(`gate='notice'`)와, 조용시간에
    선 낮 묶음 행(`gate='quiet'` 이고 `notify.digest_where` — 조용시간 검사가 보류보다 앞이라 사유가 `quiet` 로
    남는다). 알림함만(`gate='lane'`)은 묶음 재료가 아니다. 0건이면 안 내고 `digest_since` 만 옮긴다(remind.py 와 같은
    규율). 묶음 끔(`digest_at` 빈 값)이나 낮 묶음으로 받는 갈래·종류가 하나도 없으면(`notify.digest_on` 거짓) 묶음을
    안 내고 `digest_since` 만 지금으로 옮긴다 — 그동안의 밤 행은 밤사이 묶음(`check_quiet_release`)이 세므로, 낮 묶음을
    되살린 첫 칸이 그 행을 다시 쓸어 담으면 안 된다.
    요약 알림은 묶은 행들의 갈래 가운데 가장 앞(`notify.LANES` 차례)을 따른다(`lane=`) — 할 일만 남은 묶음은 `result` 다(공장값 조용히 — 판 1 이 낮 묶음 요약을 소리 없이 보낸 것을 지킨다).
    앞에 선 할 일(이슈 #1478, `human_todo` — 접은 것은 뺀다, #20787)이 있으면 묶음 본문 첫 줄에 「리포트 할 일 N건」을 붙이고, 쌓인 알림이 0건이어도
    할 일이 있으면 그날 첫 칸에만 그 줄로 묶음 한 건(링크 `/todos`)을 낸다. 묶음이 쉬는 동안은 이 줄도 쉰다.
    이 갈래는 tick 마다 설정 한 칸을 쓴다."""
    emit = emit_fn or notify.emit
    at = now or datetime.datetime.now().isoformat(timespec="seconds")
    pref = notify.load_pref(conn)
    if not pref["digest_at"] or not notify.digest_on(pref):
        tracker.setting_set(conn, "notify.digest_since", at)
        return
    due = [s for s in pref["digest_at"] if s <= at[11:16]]
    if not due:
        return
    slot = f"{at[:10]}T{due[-1]}"
    last = tracker.setting_get(conn, "notify.digest_last", "")
    if last >= slot:
        return
    # 오늘 첫 칸(점심 묶음)을 아직 안 냈나 — 할 일만 남은 묶음은 그 칸에서만 낸다(따라잡기로 첫 칸을 건너뛰어도 한 번)
    first_of_day = last < f"{at[:10]}T{due[0]}"
    tracker.setting_set(conn, "notify.digest_last", slot)
    since = tracker.setting_get(conn, "notify.digest_since", "") or (
        datetime.datetime.fromisoformat(at) - datetime.timedelta(days=1)).isoformat(timespec="seconds")
    where, wargs = notify.digest_where(pref)
    got = conn.execute(
        f"SELECT kind, {notify.LANE_SQL} AS lane, COUNT(*) c FROM notification WHERE at>=? AND "
        f"(gate='notice' OR (gate='quiet' AND {where})) GROUP BY kind, lane", (since, *wargs)).fetchall()
    per = {}
    for r in got:
        per[r["kind"]] = per.get(r["kind"], 0) + r["c"]
    rows = [{"kind": k, "c": c} for k, c in sorted(per.items(), key=lambda kc: (-kc[1], kc[0]))]
    n = sum(r["c"] for r in rows)
    todo_n, todo = _todo_digest_line(conn, at)
    if n:
        try:
            from notifications import KIND_LABEL
        except Exception:  # noqa: BLE001 — 라벨이 없어도 종류 이름으로 낸다
            KIND_LABEL = {}
        head = "통지" if all(notify.is_notice(r["kind"]) for r in rows) else "알림"
        body = " · ".join(f"{KIND_LABEL.get(r['kind'], r['kind'])} {r['c']}" for r in rows[:4])
        emit(kind="notice_digest", title=f"{head} {n}건",
             body=f"{todo}\n{body}" if todo else body,
             url=f"{config.OPS_SVC_BASE}/notifications", prio=2, tags=["mailbox"],
             lane=_front_lane(r["lane"] for r in got),
             about="낮 묶음 알림", gist=f"쌓인 {head} {n}건 — {body}")
    elif todo and first_of_day:
        # 쌓인 알림은 없어도 남은 할 일이 있으면 그날 첫 칸에 묶음 한 건으로 떠올린다 — 가는 곳은 할 일 화면이다.
        # 칸마다 내면 같은 수가 하루 두세 번 울린다. 쌓인 알림이 있는 묶음에는 칸마다 그 줄이 붙는다.
        emit(kind="notice_digest", title=f"리포트 할 일 {todo_n}건", body=todo,
             url=f"{config.OPS_SVC_BASE}/todos", prio=2, tags=["mailbox"], lane="result",
             about="리포트 할 일", gist=f"남은 할 일 {todo_n}건")
    tracker.setting_set(conn, "notify.digest_since", at)


def _todo_digest_line(conn, at):
    """(남은 수, 낮 묶음 머리 줄) — 줄은 「리포트 할 일 N건」에 하루 넘은 것이 있으면 「(하루 넘은 M)」(이슈 #1478).
    없거나 못 세면 (0, '')."""
    try:
        import todos_model
        rows = todos_model.front_todos(conn, datetime.datetime.fromisoformat(at))     # 화면의 앞에 선 것만(이슈 #20787)
        n = len(rows)
        if not n:
            return 0, ""
        day_ago = (datetime.datetime.fromisoformat(at)
                   - datetime.timedelta(days=1)).isoformat(timespec="seconds")
        old = sum(1 for r in rows if r["created"] < day_ago)
    except Exception as e:  # noqa: BLE001 — 할 일 줄 때문에 묶음이 멈추면 안 된다
        print(f"[watch] 남은 할 일 세기 실패: {e}", file=sys.stderr)
        return 0, ""
    return n, f"리포트 할 일 {n}건" + (f"(하루 넘은 {old})" if old else "")


def poke_coord_mail(conn):
    """못 보낸 조각 사건이 있으면 콘솔을 찌른다(이슈 #841 spec 8절) — 찔렀으면 True. 보내기는
    콘솔이 한다(깨우기 자리가 콘솔 메모리다). 우편이 비었으면 찌르지 않는다 — 5분마다 빈 찌르기가
    콘솔 접근 기록(ops.log)에 한 줄씩 쌓인다."""
    import coord
    return bool(tracker.coord_events_pending(conn)) and coord.poke()


def _notify_targets(bg_ids):
    """세션 막힘·종료 알림의 대상 — 일반 대화는 뺀다. 대화의 물음·답·못 띄움은 `plainpush` 가 한 장으로 알린다(같은 물음이 둘로 가지 않게,
    이슈를 닫는다는 말이 없는 대화에 「이슈를 닫지 않고 끝났다」가 가지 않게)."""
    conn = tracker.connect()
    try:
        return [t for t in tracker.notify_sessions(conn, bg_ids)
                if not tracker.is_chat(conn.execute("SELECT kind FROM issue WHERE id=?", (t["issue_id"],)).fetchone())]
    finally:
        conn.close()


def check_plain_chats(conn, now=None, agents=None, agents_at=None):
    """대화의 폰 알림(이슈 #20544 판단 39, `plainpush.check`) → 알린 대화 번호들. `agents` 가 없으면 지금 산 세션 목록을 묻는다(못 읽으면 None —
    그때도 담아 둔 턴으로 물음과 못 띄움은 알린다). 콘솔 고리(`console._plain_push_step`)가 15초마다 같은 일을 하고, 여기는 콘솔이 꺼진 때의 그물이다."""
    import plainpush
    if agents is None:
        import dispatch
        try:
            agents = dispatch.agents()
        except Exception as e:  # noqa: BLE001
            print(f"[watch] 대화 알림: 세션 목록을 못 읽었다: {type(e).__name__}: {e}", file=sys.stderr)
            agents, agents_at = None, 0.0           # 목록을 모른다 — 결과는 한도까지 기다린다
    if isinstance(now, str):
        now = datetime.datetime.fromisoformat(now[:19])
    return plainpush.check(conn, agents=agents, agents_at=agents_at, now=now)


def deliver_parked():
    """5분 점검 몫 — `forcerelay.deliver_orphans`(받아 둔 글만, 넘기는 중인 relay 행은 건드리지 않는다) → 넘긴 수."""
    import forcerelay           # 늦은 import — forcerelay 는 issues 를 싣는다
    conn = tracker.connect()
    try:
        return forcerelay.deliver_orphans(conn)
    finally:
        conn.close()


def tell_promoted():
    """5분 점검 몫 — `plainchat.tell_all`(사람이 이슈로 바꾼 대화의 산 세션에 이슈 글) → 넣은 번호들."""
    import plainchat            # 늦은 import — 띄우기 모듈을 부를 때 싣는다
    conn = tracker.connect()
    try:
        return plainchat.tell_all(conn)
    finally:
        conn.close()


def voice_prune(now):
    """음성 메시지 소리 정리(`voicefile.prune`, 이슈 #20346) — 하루 한 번. 실패가 감시기를 죽이면 안 되고, 실패한 날은 마지막 돈
    때를 안 적어 다음 회차가 다시 한다."""
    try:
        import voicefile
        last = state.load(config.VOICE_PRUNE_STATE_PATH).get("at")
        if isinstance(last, (int, float)) and 0 <= now - last < 86400:
            return
        conn = tracker.connect()
        try:
            n = voicefile.prune(conn, now)
        finally:
            conn.close()
        state.save(config.VOICE_PRUNE_STATE_PATH, {"at": now})
        if n:
            print(f"[watch] 음성 메시지 소리 {n}개 지움", file=sys.stderr)
    except Exception as e:  # noqa: BLE001
        print(f"[watch] 음성 메시지 소리 정리 실패: {type(e).__name__}: {e}", file=sys.stderr)


def _held(said):
    """관제소가 멈춘 동안의 회차(이슈 #20676) — 이미 시킨 일의 끝만 묻는다. 그것마저 쉬면 「했는지 모른다」가 안 풀려 `hold.busy` 가 영영 안 빈다."""
    print(f"[watch] 관제소가 멈춰 있다({said}) — 이미 시킨 일의 끝만 본다", file=sys.stderr)
    try:
        import batch
        conn = tracker.connect()
        try:
            for line in batch.settle_asks(conn):
                print(f"[watch] 정산: {line}", file=sys.stderr)
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001
        print(f"[watch] 다른 PC 에 시킨 일 정산 실패: {e}", file=sys.stderr)


def main(now=None):
    """감시 timer 의 진입점. 로그 머리 `[watch]` 는 유닛 이름(`watchdog.service`)과 journal 습관을 따른다."""
    now = int(time.time()) if now is None else now
    if said := hold.why():
        return _held(said)
    try:
        plugin_registry.load_headless(HEADLESS)
    except Exception as e:  # noqa: BLE001 — 적재가 깨져도 이미 든 일과 핵심 다섯은 돈다
        print(f"[tick] 플러그인 적재 실패 — 등록된 일과 핵심 점검만 돈다: {type(e).__name__}: {e}",
              file=sys.stderr)
    run(now)
    # 작업자마다의 다리(이슈 #20676) — 머리의 `ensure` 는 적어 둔 목록만 본다. 여기서 등록 표와 맞춘다.
    try:
        import pclink
        pclink.tend(tracker.connect)
    except Exception as e:  # noqa: BLE001
        print(f"[watch] 작업자의 다리를 못 맞췄다: {type(e).__name__}: {e}", file=sys.stderr)
    # 핵심 자체 점검(이슈 #1051, 결정 1049.8) — 백업 신선도와 TLS 만료. 자리가 없으면 그 점검이 꺼진다.
    # 실패가 감시기를 죽이면 안 된다.
    try:
        import selfcheck
        selfcheck.run(now)
    except Exception as e:  # noqa: BLE001
        print(f"[watch] 자체 점검 실패: {type(e).__name__}: {e}", file=sys.stderr)
    import dispatch
    check_agents(dispatch.agents, config.AGENTS_STATE_PATH, _notify_targets, stop_fn=_stops)
    # 막힌 자동 수리와 배치 세션(이슈 #20277) — 거두기 앞이라야 이번 회차에 풀린 막힘의 알림이 같은 회차에 내려간다.
    try:
        conn = tracker.connect()
        try:
            for line in check_repairs(conn):
                print(f"[watch] {line}", file=sys.stderr)
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001
        print(f"[watch] 자동 수리 막힘 점검 실패: {type(e).__name__}: {e}", file=sys.stderr)
    # 해소된 폰 알림 거두기(이슈 #2354, retract.sweep) — `check_agents` 가 상태 맵을 이번 회차 값으로 갈아 쓴 뒤라야
    # 세션 막힘 판정이 최신이다. 실패가 감시기를 죽이면 안 된다.
    try:
        import retract
        conn = tracker.connect()
        try:
            for line in retract.sweep(conn):
                print(f"[watch] {line}", file=sys.stderr)
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001
        print(f"[watch] 알림 거두기 실패: {e}", file=sys.stderr)
    # 답 없는 권한 요청 다시 알리기(이슈 #20020) — 거두기 뒤라야 방금 내린 알림을 「폰에 없다」로 읽고, 조용시간 digest 앞이라야 밤에
    # 온 요청이 묶음보다 먼저 제 알림으로 간다.
    try:
        conn = tracker.connect()
        try:
            for line in check_perm_asks(conn):
                print(f"[watch] {line}", file=sys.stderr)
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001
        print(f"[watch] 권한 요청 다시 알리기 실패: {e}", file=sys.stderr)
    # 대화의 폰 알림(이슈 #20544) — 조용시간 digest 앞이라야 밤에 막힌 알림이 아침 묶음에 든다.
    try:
        conn = tracker.connect()
        try:
            for n in check_plain_chats(conn):
                print(f"[watch] 대화 {n} 알림", file=sys.stderr)
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001
        print(f"[watch] 대화 알림 실패: {type(e).__name__}: {e}", file=sys.stderr)
    # 비밀값 쓸어 지우기(이슈 #20726) — 이슈를 닫는 길이 여럿이라 닫기 처리기에 걸지 않고 여기서 닫힌 이슈와 시한 지난 값을 지운다.
    try:
        import secretask
        conn = tracker.connect()
        try:
            n = secretask.sweep(conn)
            if n:
                print(f"[watch] 비밀값 {n}건 지움", file=sys.stderr)
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001
        print(f"[watch] 비밀값 지우기 실패: {type(e).__name__}: {e}", file=sys.stderr)
    # 시한 넘긴 확인자 끝내기와, 띄우고 답을 못 적은 카드에 답 적기(이슈 #20731) — 화면이나 상자가 안 물으면 여기서만 된다.
    try:
        import proofask
        if n := proofask.sweep():
            print(f"[watch] 시한 넘긴 확인자 {n}건 끝냄", file=sys.stderr)
    except Exception as e:  # noqa: BLE001
        print(f"[watch] 확인자 끝내기 실패: {type(e).__name__}: {e}", file=sys.stderr)
    # 일 끝남 그물(이슈 #20134 판 B) — 닫기 처리기 밖의 닫기 길(동기화·관리인·화면 상태 바꾸기)로 일이 끝났을 때 「일 끝남」을
    # 보낸다. 같은 세대(다시 열림)는 dedup 이 막는다. 자리는 조용시간 digest 앞이다(계획서 Task 7). 실패가 감시기를 죽이면 안 된다.
    try:
        import workspan
        conn = tracker.connect()
        try:
            for line in workspan.sweep(conn):
                print(f"[watch] {line}", file=sys.stderr)
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001
        print(f"[watch] 일 끝남 그물 실패: {e}", file=sys.stderr)
    # 조용시간 해제 digest — 억제분이 있었을 때만 한 건. 이어서 낮 통지 묶음(칸마다 한 건, 쌓인 게 있을 때만).
    # 앞의 실패가 뒤를 삼키지 않게 따로 가둔다.
    try:
        conn = tracker.connect()
        try:
            check_quiet_release(conn)
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001 — digest 실패가 감시기를 죽이면 안 된다
        print(f"[watch] 조용시간 digest 실패: {e}", file=sys.stderr)
    try:
        conn = tracker.connect()
        try:
            check_notice_digest(conn)
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001
        print(f"[watch] 통지 묶음 실패: {e}", file=sys.stderr)
    # 다른 PC 에 시키고 답을 못 들은 일(이슈 #20676) — 잠금 정리 앞이다. 뜬 것으로 밝혀진 새 세대의 잠금이 여기서 선다.
    try:
        import batch
        conn = tracker.connect()
        try:
            for line in batch.settle_asks(conn):
                print(f"[watch] 정산: {line}", file=sys.stderr)
            batch.fill_far_sids(conn)
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001
        print(f"[watch] 다른 PC 에 시킨 일 정산 실패: {e}", file=sys.stderr)
    # 인계 잠금 정리(이슈 #841 spec 9.3, sessguard.resolve_leases) — 옛 세대가 사라졌으면 닫는다.
    # 120초가 지나도 새 세대가 살아 있지 않으면 정지·알림 없이 잠금만 닫고 옛 세대는 그대로 둔다.
    # 새 세대가 살아 있으면: 관제소가 띄운 옛 세대는 120초 지나 살아 있을 때 정지를 한 번, 정지 뒤
    # 60초가 지나도 살아 있으면 사람에게 한 번 알린다. 관제소가 띄우지 않은 옛 세대(사람 터미널 등)는
    # 정지하지 않고, 인계 시작 180초가 지나도 살아 있으면 사람에게 한 번 알린다. 실패가 감시기를
    # 죽이면 안 된다.
    try:
        import sessguard
        conn = tracker.connect()
        try:
            for line in sessguard.resolve_leases(conn):
                print(f"[watch] {line}", file=sys.stderr)
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001
        print(f"[watch] 인계 잠금 정리 실패: {e}", file=sys.stderr)
    # 받아 둔 글 넘기기(이슈 #20300 새 세션으로 넘어가기) — 넘기기 일이 새 세션 소켓을 못 보고 끝났거나 띄우기에 실패해 남은
    # 글을 지금 산 묶인 세션 소켓에 넘긴다(깨우기·이어 띄우기는 없다). 넘기는 중인 이슈는 건드리지 않는다(도는 일이 넘긴다).
    # 실패가 감시기를 죽이면 안 된다.
    try:
        n = deliver_parked()
        if n:
            print(f"[watch] 받아 둔 글 {n}개를 넘겼다", file=sys.stderr)
    except Exception as e:  # noqa: BLE001
        print(f"[watch] 받아 둔 글 넘기기 실패: {e}", file=sys.stderr)
    # 이슈가 된 대화 알리기(이슈 #20544) — 「이슈로 바꾸기」를 누르고 되돌릴 시간이 지난 대화의 산 세션에 합격선과 리포트 절차를 한 번
    # 넣는다. 보통은 콘솔이 단추 뒤에 건 타이머가 먼저 넣고, 콘솔이 다시 뜬 사이의 것을 여기서 줍는다. 실패가 감시기를 죽이면 안 된다.
    try:
        for iid in tell_promoted():
            print(f"[watch] 이슈가 된 대화 #{iid} 의 세션에 이슈 글을 넣었다", file=sys.stderr)
    except Exception as e:  # noqa: BLE001
        print(f"[watch] 이슈가 된 대화 알리기 실패: {e}", file=sys.stderr)
    # 멈춘 조각 감시(이슈 #883, coord.check_stalled) — 머지됐는데 열린 채 산 세션이 없는 조각이 15분 이어지면
    # 조정자 우편에 멈춤 사건 하나를 쓰고 사람에게 한 번 알린다. 우편만 쓰고 보내기는 바로 아래 찌르기가
    # 콘솔에 맡긴다 — 콘솔 밖인 여기서 배달하면 같은 세션에 `--resume` 이 두 번 나간다(#746). 그래서 이
    # 블록이 찌르기 앞이다(같은 회차에 배달된다). 실패가 감시기를 죽이면 안 된다.
    try:
        import coord
        conn = tracker.connect()
        try:
            for line in coord.check_stalled(conn):
                print(f"[watch] {line}", file=sys.stderr)
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001
        print(f"[watch] 멈춘 조정 하위 이슈 감시 실패: {e}", file=sys.stderr)
    # 못 보낸 조각 사건 재전송(이슈 #841 spec 8절) — 보내기는 콘솔이 한다(깨우기 자리가 콘솔
    # 메모리다). 여기서는 찌르기만. 실패가 감시기를 죽이면 안 된다.
    try:
        conn = tracker.connect()
        try:
            poke_coord_mail(conn)
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001
        print(f"[watch] 조정 사건 찌르기 실패: {e}", file=sys.stderr)
    # 새 버전 확인(`update_check`, 이슈 #20310) — 공개 설치에서 `update.auto_check` 가 켜져 있고 `check.json` 이 `update.check_every`
    # 분보다 오래됐을 때만 fetch 한다. `tick_check` 는 던지지 않지만, 싣기 실패도 감시기를 죽이면 안 된다.
    try:
        import updateinfo
        updateinfo.tick_check(now)
    except Exception as e:  # noqa: BLE001
        print(f"[watch] 새 버전 확인 실패: {e}", file=sys.stderr)
    voice_prune(now)
    # 끊긴 PC 의 이슈(이슈 #20676) — 옮기기 하나가 몇 분까지 걸려 알림보다 뒤다.
    try:
        import pcmove
        pcmove.tend(tracker.connect, now)
    except Exception as e:  # noqa: BLE001
        print(f"[watch] 끊긴 PC 의 이슈를 못 봤다: {type(e).__name__}: {e}", file=sys.stderr)
    # 세션을 그만 받게 하는 PC(이슈 #20676) — 한 걸음이 몇 분까지 걸려 뒤에 둔다.
    try:
        import pcleave
        pcleave.tend()
    except Exception as e:  # noqa: BLE001
        print(f"[watch] 빼는 중인 PC 를 못 밀었다: {type(e).__name__}: {e}", file=sys.stderr)
    # 새 버전 저절로 깔기(이슈 #20877) — 맨 끝이다. 도는 일이 없나를 잴 때 제 프로세스는 빼므로, 뒤에 일이 있으면 그 일이 설치와 겹친다.
    # `autoupdate.tick` 도 던지지 않지만 싣기 실패를 따로 가둔다.
    try:
        import autoupdate
        autoupdate.tick(now)
    except Exception as e:  # noqa: BLE001
        print(f"[watch] 새 버전 저절로 깔기 실패: {type(e).__name__}: {e}", file=sys.stderr)


if __name__ == "__main__":
    import owner
    import pclink
    owner.require("5분 점검")
    if not hold.why():      # 멈춘 동안에는 다리를 다시 안 놓는다 — 옮기는 명령이 방금 걷은 것일 수 있다
        pclink.ensure()     # DB 를 열기 앞이어야 한다 — 켜졌으면 이 프로그램도 문으로 연다(이슈 #20676)
    main()
