"""이 콘솔과 팀 서버의 버전 상태 한 자리(이슈 #2294 판 D 3.4) — 버전 머리를 싣고, 응답을 보고 상태를 정하고, 띠를 그린다.
사람에게 보이는 글은 「버전」이라 부른다(이슈 #20310, 판단 37 — 「판」은 이슈의 판 하나만 뜻한다).

망을 부르지 않는다. 상태 넷(`ok`·`behind`·`blocked`·`token`)은 설정 표 `team.link` 한 칸(JSON)에 두고, `teamapi.call` 이
콘솔 밖 프로세스(tick·머지 워커·CLI)에서도 불리므로 바뀌었는지는 DB 의 지금 값과 견준다. `team.state`(판 C, 보내기·받기가
도는가)와 겹치지 않는다.

- `ok` — 판 비교 표(3.2)의 첫 줄: Ck ≥ Sk 이고 Cn = 0(작업 레포 원본)이거나 Cn ≥ Sn.
- `behind` — 서버가 받았지만 Ck < Sk 이거나 0 < Cn < Sn. 옅은 띠.
- `blocked` — 426(또는 `me` 의 `version.ok` 가 거짓). 짙은 띠, 들어설 때 알림 한 건.
- `token` — 401 `bad_token`·`no_token`. 짙은 띠, 들어설 때 알림 한 건.

닿지 못함(코드 0)과 서버 오류(5xx)는 상태를 바꾸지 않는다. `tracker`·`notify`·`ui`·`teamapi` 는 함수 안에서 싣는다 —
`teamapi` 가 이 모듈을 머리에서 싣고, `tracker` 는 `work` 를 거쳐 여러 모듈을 끌어온다."""
import json
import os
import re
import shlex
import sys

import config
import release
import wdhome

KEY = "team.link"
STATES = ("ok", "behind", "blocked", "token")
_VERSION_RE = re.compile(r"^(\d+)\.(\d+)$")
_MINE = (release.compat(), release.number(config.WD_DIR))      # import 때 한 번

_TITLE = {"blocked": "팀 이슈 맞추기가 멈췄다 — 콘솔을 갱신하라",
          "token": "팀 연결이 끊겼다 — 연결 토큰을 새로 받아라"}


def mine():
    """이 콘솔의 판 짝 `(호환, 발행)` — import 때 읽은 값."""
    return _MINE


def mine_text():
    return f"{_MINE[0]}.{_MINE[1]}"


def headers():
    """요청마다 싣는 판 머리."""
    return {"X-Watchdog-Version": mine_text()}


def parse(text):
    """`<호환>.<발행>` → `(호환, 발행)`. 앞뒤 공백은 뗀다. 꼴이 아니면 None(서버 `version_gate.parse` 와 같은 규칙 —
    서버 모듈을 싣지 않으려고 따로 둔다)."""
    m = _VERSION_RE.match((text or "").strip()) if isinstance(text, str) else None
    return (int(m.group(1)), int(m.group(2))) if m else None


def judge(server, mine):
    """순수 — 서버 판 짝 `server`(모르면 None)와 내 판 짝 `mine` 으로 `ok`·`behind`."""
    if server is None:
        return "ok"
    sk, sn = server
    ck, cn = mine
    return "ok" if ck >= sk and (cn == 0 or cn >= sn) else "behind"


def _int_or_none(v):
    return v if isinstance(v, int) and not isinstance(v, bool) else None


def classify(code, headers, body, prev):
    """순수 — 응답 하나로 새 상태 `{"state", "server", "min"}` 또는 None(그대로 둔다). `prev` 는 `state()` 사전."""
    hdr = str((headers or {}).get("x-watchdog-server-version", "") or "").strip()
    b = body if isinstance(body, dict) else {}
    prev_server = prev.get("server") or ""
    prev_min = prev.get("min")
    if code == 0:
        return None
    if code == 401 and b.get("error") in ("bad_token", "no_token"):
        return {"state": "token", "server": prev_server or hdr, "min": prev_min}
    if code == 426:
        return {"state": "blocked", "server": str(b.get("server_version") or hdr or prev_server),
                "min": _int_or_none(b.get("min_version"))}
    if code == 200 and isinstance(b.get("version"), dict) and "ok" in b["version"]:
        # `me` 의 답 — `me` 는 판 문 밖이라 200 이 판이 맞다는 뜻이 아니다(3.3). `version.ok` 로 가른다.
        v = b["version"]
        server = str(v.get("server") or hdr or prev_server)
        st = "blocked" if v["ok"] is False else judge(parse(server), mine())
        return {"state": st, "server": server, "min": _int_or_none(v.get("min"))}
    if 500 <= code <= 599:
        return None
    if hdr:
        return {"state": judge(parse(hdr), mine()), "server": hdr, "min": prev_min}
    return None


def state(conn):
    """설정 `team.link` 의 사전 `{"state", "server", "min", "mine", "since"}` — 없거나 깨졌으면 빈 사전."""
    import tracker
    try:
        v = json.loads(tracker.setting_get(conn, KEY) or "{}")
    except ValueError:
        return {}
    return v if isinstance(v, dict) else {}


def _detail(st):
    """띠의 한 줄 글(HTML 없음) — 알림 본문도 이것이다."""
    ck, cn = mine()
    if st.get("state") == "token":
        import teamapi
        return f"포털의 내 연결 토큰({teamapi.portal_url()})에서 새로 받아 {teamapi.token_file()} 에 둔다"
    mn = st.get("min")
    return f"이 콘솔 호환 {ck}(r{cn}), 서버가 받는 최저 호환 {'모름' if mn is None else mn}"


def observe(code, headers, body, *, now=None):
    """응답 하나를 보고 상태를 고친다 → 새로 쓴 상태 이름, 안 썼으면 None. 상태·서버 판·허용 최저 가운데 하나라도
    바뀔 때만 쓰고 그때 `since` 를 지금으로 찍는다. `blocked`·`token` 에 들어서는 순간 `team_link` 알림 한 건.
    예외를 내지 않는다 — 판 상태 때문에 서버 요청이 넘어지면 안 된다."""
    try:
        import tracker
        c = tracker.connect()
        try:
            c.execute("PRAGMA busy_timeout=2000")
            prev = state(c)
            new = classify(code, headers, body, prev)
            if new is None or (new["state"], new["server"], new["min"]) == (
                    prev.get("state"), prev.get("server"), prev.get("min")):
                return None
            since = now or tracker._now()
            tracker.setting_set(c, KEY, json.dumps({**new, "mine": mine_text(), "since": since}, ensure_ascii=False))
        finally:
            c.close()
        if new["state"] in ("blocked", "token") and prev.get("state") != new["state"]:
            import notify
            notify.emit_detail("team_link", _TITLE[new["state"]], body=_detail(new),
                               url=f"{config.OPS_SVC_BASE}/team", prio=4,
                               dedup=f"team_link:{new['state']}:{new['server']}:{since}",
                               # 팀 서버가 거절해 팀 이슈가 멎는다 — 종류 기본은 기록이라 이상 갈래로 올린다(이슈 #20415 판 3)
                               lane="alert", about="팀 서버 연결",
                               gist="팀 이슈 맞추기가 멈췄다 — 콘솔 갱신" if new["state"] == "blocked"
                               else "연결이 끊겼다 — 연결 토큰을 새로 받는다")
        return new["state"]
    except Exception as e:  # noqa: BLE001
        print(f"[teamver] 판 상태를 못 고쳤다: {e}", file=sys.stderr)
        return None


def server_at_least(k):
    """마지막으로 본 서버 호환 번호가 `k` 이상인가 — 새 칸을 실을지(3.2). 모르면 거짓. 예외를 내지 않는다."""
    try:
        import tracker
        c = tracker.connect()
        try:
            s = parse(state(c).get("server") or "")
        finally:
            c.close()
        return s is not None and s[0] >= k
    except Exception:  # noqa: BLE001
        return False


def _update_cmd():
    """갱신 명령 한 줄 — 팀 갈래는 클론을 맞추는 일까지 실행기가 하니 `bin/install --update` 만 친다(이슈 #20574)."""
    try:
        with open(wdhome.path("install.json"), encoding="utf-8") as f:
            src = json.load(f)["src"]
    except Exception:  # noqa: BLE001
        src = ""
    if not (isinstance(src, str) and src):
        return "공개 클론에서 git pull --ff-only && bin/install --update"
    team = False
    try:
        import installrec
        team = installrec.channel() == installrec.TEAM
    except Exception:  # noqa: BLE001
        pass
    return f"cd {shlex.quote(src)} && " + ("" if team else "git pull --ff-only && ") + "bin/install --update"


def words(st):
    """경고 상태(`behind`·`blocked`·`token`)의 사전 → (한 줄, 까닭, 갱신 명령) 글. 없는 칸은 빈 글이다. 화면 머리 띠와 상태
    표시줄(이슈 #20109)이 같은 말을 쓴다."""
    kind = st.get("state")
    if kind == "token":
        return "팀 연결이 끊겼다 — 토큰이 폐기됐거나 사람이 꺼졌다", _detail(st), ""
    if kind == "blocked":
        return "팀 이슈 맞추기가 멈췄다 — 갱신", _detail(st), _update_cmd()
    s = parse(st.get("server") or "")
    if s and mine()[0] < s[0]:
        label = f"서버 API 가 바뀌었다(호환 {s[0]}) — 갱신"
    else:
        label = f"새 버전 r{s[1]} — 갱신" if s else "새 버전 — 갱신"       # 관제소의 「버전」(이슈 #20310, 판단 37) — 「판」은 이슈의 판이다
    return label, "", _update_cmd()


UPDATE_PATH = "/update"         # 업데이트 화면(이슈 #20310) — 띠가 잇는 곳. 상태 표시줄의 같은 이름과 같은 값이다

_TEAM_TAKE_WHY = {"missing": "공개 저장소에 그 발행이 없다",
                  "mismatch": "공개 저장소의 r{n} 이 팀 서버가 알려 준 커밋과 다르다"}


def _team_scene(st):
    """팀 갈래 공개 설치면 `(장면, 팀 버전)`, 아니면 None — 저장값(`release.json`·`check.json`·설치 기록)만 읽는다. 장면은 `updateinfo.team_case`
    한 곳이 고른다(화면·상태 표시줄과 같다)."""
    import updateinfo
    b = updateinfo.branch()
    if b["kind"] != updateinfo.PUBLIC or b["channel"] != updateinfo.TEAM:
        return None
    rel = updateinfo.read_release(b["deploy_dir"])
    chk = updateinfo.read_check()
    return updateinfo.team_case(rel["number"] if rel else None, chk, st.get("state") or ""), chk["latest"]


def _team_band(ui, st, active, scene, latest):
    """팀 갈래의 띠 — 할 일이 있을 때만 선다(받을 수 있다·멈췄다·끊겼다·받을 수 없다). 업데이트 화면에서는 머리 한 줄이 같은 말을 하니 안 세운다
    (시안 결정 16). 글은 시안 `words` 장면이 정본이다."""
    if active == UPDATE_PATH or scene not in ("new", "early", "srvoff-new", "blocked", "token", "missing", "mismatch"):
        return ""
    code = f"<code>{ui.esc(_update_cmd())}</code>"
    if scene in ("new", "early", "srvoff-new"):
        return (f'<details class="stalechip on-bar" role="status"><summary>{ui.icon("deployed_code_update")} '
                f'<a href="{ui.addr(UPDATE_PATH)}">팀 버전 r{latest} — 업데이트</a></summary><div class="stalechip-more">{code}</div></details>')
    if scene == "blocked":
        label, more = "팀 이슈 맞추기가 멈췄다 — 업데이트", [ui.esc(_detail(st)), code]
    elif scene == "token":
        label, more = "팀 연결이 끊겼다 — 다시 잇기", [ui.esc(_detail({"state": "token"}))]
    else:
        label, more = f"팀 버전 r{latest} 을 받을 수 없다", [ui.esc(_TEAM_TAKE_WHY[scene].format(n=latest))]
    role = "status" if scene in ("missing", "mismatch") else "alert"
    return (f'<details class="sinkband" role="{role}"><summary>{ui.icon("warning")} <a href="{ui.addr(UPDATE_PATH)}">{ui.esc(label)}</a></summary>'
            f'<div class="sinkband-more">{" — ".join(more)}</div></details>')


def band(active):
    """`ui.set_band_source` 에 꽂는 띠 — `behind` 는 옅은 칩, `blocked`·`token` 은 짙은 띠(셋 다
    상태 표시줄이 산 칸 문서에서는 `desk.css` 가 감춘다, 이슈 #20109). `[team] url` 이 비면 DB 를
    열기도 전에 빈 값, 어떤 실패도 빈 값이다(화면마다 도는 길). 팀 갈래 설치(이슈 #20574)는 `_team_band` 가 그린다."""
    try:
        import teamapi
        if not teamapi.url():
            return ""
        import tracker
        import ui
        c = tracker.connect()
        try:
            st = state(c)
            left = tracker.setting_get(c, "team.state") == "left"   # 떠나면 서버를 더 안 불러 막힘이 다시 관찰되지 않는다
        finally:
            c.close()
        if left:
            return ""
        team = _team_scene(st)
        if team is not None:
            return _team_band(ui, st, active, *team)
        kind = st.get("state")
        if kind not in ("behind", "blocked", "token"):
            return ""
        label, detail, cmd = (ui.esc(x) for x in words(st))
        code = f"<code>{cmd}</code>" if cmd else ""
        # 뒤처짐·멈춤은 이 관제소를 올릴 일이라 업데이트 화면(`/update`, 이슈 #20310)으로 잇는다 — 뒤처짐은 칩 글이, 멈춤은 펼친 줄의
        # 링크가 간다(명령은 펼침에 그대로). 끊김은 버전 일이 아니라 연결 일이라 잇지 않는다
        go = '/update'
        if kind == "behind":
            return (f'<details class="stalechip on-bar" role="status"><summary>{ui.icon("history")} <a href="{ui.addr(go)}">{label}</a></summary>'
                    f'<div class="stalechip-more">{code}</div></details>')
        more = [detail, code] + ([f'<a href="{ui.addr(go)}">업데이트 화면</a>'] if kind == "blocked" else [])
        return (f'<details class="sinkband" role="alert"><summary>{ui.icon("warning")} {label}</summary>'
                f'<div class="sinkband-more">{" — ".join(x for x in more if x)}</div></details>')
    except Exception:  # noqa: BLE001
        return ""
