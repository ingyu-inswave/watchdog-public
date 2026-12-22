"""업데이트 화면의 팀 갈래 몫(이슈 #20574) — 팀에 든 관제소의 머리 한 줄, 버전 표의 「팀 버전」 줄, 확인 창의 「하는 일」, 그리고 어느 쪽 설치든
서는 「업데이트 기준」 묶음. 화면 `update_page` 가 부른다.

문구와 판단의 정본은 시안 `specs/2026-12-20-team-install-20569-mockups/update/decisions.md` 다(아래 「결정 n」은 그 2절). 어느 장면인지는
`updateinfo.team_case` 하나가 정하고, 여기는 그 이름을 글로 옮긴다. 망·git·DB 에 닿지 않는다 — 재료는 모두 `update_page.collect` 의 `v` 다.

- `v["case"]` 는 머리에 서는 장면, `v["base"]` 는 팀 연결을 빼고 다시 고른 장면이다. 서버가 이 버전을 안 받을 때(`blocked`)의 둘째 줄과
  단추, 표의 알약, 기록에서 뺄 발행은 `base` 를 따른다.
- 머리 dict 는 `update_page.head_state` 꼴(`k`·`h`·`p`)에 `acts`(데스크톱 단추 이름)·`phone`(폰 본문 단추 이름)·`tell`(알릴 글)을 더한다.
"""
import datetime as _dt
import urllib.parse

import config
import ui
import updateinfo

TAKEABLE = ("new", "early", "srvoff-new")                        # 「지금 업데이트」가 서는 장면
STOPPED = ("token", "ghoff", "bothoff", "missing", "mismatch")   # 손 명령을 쳐도 같은 까닭으로 멈추는 장면
UNTOLD = ("missing", "mismatch")                                 # 설치 전 발행의 기록을 싣지 않는 장면
_LOCAL = ("공개 클론 자리를 모른다", "디스크가 가득 찼다")       # 못 받는 까닭이 이 PC 에 있다 — 「닿지 못했다」가 아니다
PRESS = "누르면 관제소만 다시 켜진다 — 도는 이슈 세션은 끊기지 않는다"
_ONLY_TEAM = "그때까지 팀 이슈만 멈추고 이 관제소 안의 일은 그대로 된다"
_TELL = "관제소가 대신 알리지 않으니 「알릴 글 복사」로 팀 관리자에게 보낸다"


# ── 작은 조각 ────────────────────────────────────────────────────────────

def hm(at):
    """ISO 시각 → `MM-DD HH:MM`(로컬, 판단 29). 날짜만이면 `MM-DD`, 못 읽으면 앞 16자."""
    if not at or not isinstance(at, str):
        return ""
    try:
        d = _dt.datetime.fromisoformat(at)
    except ValueError:
        return at[:16]
    if d.tzinfo is not None:
        d = d.astimezone()
    return d.strftime("%m-%d") if len(at) <= 10 else d.strftime("%m-%d %H:%M")


def rel(n, a, b):
    """발행 번호 뒤 조사 — 「r97 을」·「r95 를」."""
    import repo_state
    return repo_state.josa(f"r{n}", a, b)


def follows_team(st):
    return st.get("channel") == updateinfo.TEAM


def case(st, link=""):
    """이 화면의 장면(`updateinfo.team_case`) — 팀 갈래가 아니거나 이 관제소의 버전을 모르면 ""."""
    if not follows_team(st) or not st.get("current"):
        return ""
    lat = st.get("latest") or {}
    return updateinfo.team_case(st["current"]["number"], {"latest": lat.get("number"), "team": st["team"]}, link)


def _facts(v):
    """(이 관제소 번호, 팀 버전|None, 팀 칸 사전)."""
    st = v["st"]
    return st["current"]["number"], (st["latest"] or {}).get("number"), st["team"] or {}


def _known(v):
    """서버가 팀 버전을 마지막으로 말한 시각 — 오늘이면 `HH:MM`, 아니면 날짜까지. 모르면 ""."""
    at, today = hm(_facts(v)[2].get("known_at")), hm(v["now"])
    return at[6:] if at[:6] == today[:6] else at


def _checked(v):
    lat, team = v["st"]["latest"] or {}, _facts(v)[2]
    if not lat.get("at"):
        return "아직 확인 안 함"
    tried = team.get("server") == "down" or team.get("take") == "down"
    return f"확인{' 시도' if tried else ''} {hm(lat['at'])}"


def _join(*xs):
    return " · ".join(x for x in xs if x)


# ── 머리 ────────────────────────────────────────────────────────────────

def _press(v):
    """머리 바로 밑의 「누르면 …」(결정 21) — 단추가 안 서면 그 까닭."""
    if v["go"]:
        return _join(PRESS, v["took"])
    if v["cmd"]:
        return f"{v['why']} — 관제소를 돌리는 PC 의 터미널에서 아래 명령을 친다"
    return "다른 배포가 돌고 있다 — 끝나면 「지금 업데이트」가 선다" if v.get("held") else ""


def _why_down(v):
    """둘 다 못 닿았을 때의 까닭 — 두 이름을 모두 못 찾았으면 이 PC 의 인터넷이다."""
    team = _facts(v)[2]
    a, b = team.get("server_error") or "", team.get("take_error") or ""
    if "이름을 찾지 못했다" in a and "이름을 찾지 못했다" in b:
        return "두 곳의 이름을 모두 찾지 못했다 — 이 PC 의 인터넷 연결을 본다"
    return _join(a, b)


def _why_not(v):
    """받을 수 없는 까닭 한 마디(`ghoff`·`bothoff`·`missing`)."""
    err = _facts(v)[2].get("take_error") or ""
    if v["base"] == "missing":
        return "공개 저장소에 그 발행이 없다"
    if err.startswith(_LOCAL):
        return err.split(" — ")[0]
    return "팀 서버와 공개 저장소에 모두 닿지 못했다" if v["base"] == "bothoff" else "공개 저장소에 닿지 못했다"


def _commits(v):
    """커밋 다름의 사실 `(제목 뒤쪽, 두 커밋 줄, 알릴 글의 가운데, 두 커밋이 실제로 다른가)`.

    두 커밋을 다 알고 서로 다를 때만 「팀 서버가 알려 준 커밋과 다르다」고 한다. 한쪽을 모르거나 둘이 같으면 어긋난 것은 이 PC 가 전에
    받아 둔 태그다(`teamtake.probe` 가 바뀐 태그를 거절당한 길) — 같은 커밋 둘을 다르다고 적지 않는다."""
    _cur, n, team = _facts(v)
    srv, pub = (team.get("commit") or "")[:8], (team.get("public_commit") or "")[:8]
    if srv and pub and team["commit"] != team["public_commit"]:
        return (f"공개 저장소의 {rel(n, '이', '가')} 팀 서버가 알려 준 커밋과 다르다", f"팀 서버 {srv} · 공개 저장소 {pub}",
                f"팀 서버가 알려 준 커밋은 {srv}, 공개 저장소 r{n} 의 커밋은 {pub} 입니다.", True)
    said = f"공개 저장소의 {rel(n, '이', '가')} 제 PC 가 전에 받은 {rel(n, '과', '와')} 다릅니다."
    if srv and pub:
        line, more = f"팀 서버와 공개 저장소는 모두 {srv}", f" 팀 서버와 공개 저장소의 커밋은 모두 {srv} 입니다."
    elif srv:
        line, more = f"팀 서버 {srv} · 공개 저장소의 커밋은 읽지 못함", f" 팀 서버가 알려 준 커밋은 {srv} 입니다."
    elif pub:
        line, more = f"팀 서버의 커밋은 모름 · 공개 저장소 {pub}", f" 공개 저장소 r{n} 의 커밋은 {pub} 입니다."
    else:
        line, more = "두 커밋은 모두 모름", ""
    return f"공개 저장소의 {rel(n, '이', '가')} 이 PC 가 전에 받은 {rel(n, '과', '와')} 다르다", line, said + more, False


def _tell(v):
    """「알릴 글 복사」가 담는 글(결정 10) — 관제소에는 팀 관리자에게 보내는 길이 없어 사람이 메신저에 붙인다."""
    cur, n, team = _facts(v)
    base = v["base"]
    if base == "mismatch":
        said = f"관제소 팀 버전 {rel(n, '을', '를')} 받지 못합니다. {_commits(v)[2]}"
    elif base == "missing":
        said = f"관제소 팀 버전 {rel(n, '을', '를')} 받지 못합니다. 공개 저장소에 r{n} 발행이 없습니다."
    elif base == "unknown" and team:
        said = "관제소가 팀 버전을 받지 못합니다. " + ("팀 서버가 버전 번호를 주지 않습니다." if team["server"] != "down"
                                             else "제 PC 가 팀 서버에 닿지 못합니다.")
    else:
        return ""
    return f"{said} 제 관제소는 r{cur} 이고 {hm((v['st']['latest'] or {}).get('at'))} 에 확인했습니다."


def stay_line(v):
    """실패한 뒤 지금은 다시 시도할 수 없을 때의 줄 — 실행 전 검사가 막고 손 명령도 같은 까닭으로 멈춘다(`STOPPED`)."""
    why = ("팀 연결이 끊겼다" if v["base"] == "token" else "공개 저장소의 커밋이 다르다" if v["base"] == "mismatch" else _why_not(v))
    return f"지금은 다시 시도할 수 없다({why}) · 고친 뒤 「업데이트 확인」을 누르면 「다시 시도」가 선다"


def _blocked(v, comes, chk):
    """서버가 이 버전을 안 받을 때의 아래 줄 — 올릴 수 있으면 올리면 맞는다는 글, 아니면 못 올리는 까닭(3절 차례 4)."""
    cur, n, team = _facts(v)
    base = v["base"]
    if base in TAKEABLE:
        return [f"팀 버전 {rel(n, '으로', '로')} 올리면 다시 맞는다. {_ONLY_TEAM}", _press(v), _join(comes, chk)]
    if base in ("ghoff", "bothoff"):
        why = _why_down(v) if base == "bothoff" else team["take_error"]
        return [f"팀 버전 {rel(n, '으로', '로')} 올려야 맞는데 {_why_not(v)}. 받을 수 있게 되면 「지금 업데이트」가 선다"
                if (team.get("take_error") or "").startswith(_LOCAL) else
                f"팀 버전 {rel(n, '으로', '로')} 올려야 맞는데 {_why_not(v)}. 닿으면 「지금 업데이트」가 선다",
                _ONLY_TEAM, _join(f"까닭: {why}", chk)]
    if base in UNTOLD:
        why = _commits(v)[0] if base == "mismatch" else _why_not(v)
        return [f"팀 버전 {rel(n, '으로', '로')} 올려야 맞는데 {why}. {_TELL}", _ONLY_TEAM,
                _join(_commits(v)[1] if base == "mismatch" else "", chk)]
    if base == "unknown":
        return [f"올릴 팀 버전을 아직 모른다. {_ONLY_TEAM}", chk]
    # 같음·앞섬 — 올리기 전에 거절당한 상태가 남은 것이다. 다시 물으면 풀린다
    return [f"이 관제소는 이미 팀 버전 r{n} 이상이다. 「업데이트 확인」을 누르면 다시 묻는다", _ONLY_TEAM, chk]


def head(v, comes, last):
    """팀 갈래의 머리 — `comes` 는 「발행 n개 · 이슈 m건이 들어온다」, `last` 는 「마지막으로 들어온 것 …」(없으면 "")."""
    cur, n, team = _facts(v)
    kind, base, s = v["case"], v["base"], v["st"]["settings"]
    chk = _checked(v)
    keep = f"이 관제소 {rel(cur, '은', '는')} 그대로 돈다"
    again = f"{s['check_every']}분마다 저절로 다시 묻는다" if s["auto_check"] else "저절로 확인이 꺼져 있다 — 업데이트 확인을 누른다"
    go = ("go",) if v["go"] else ()
    out = {"tell": "", "acts": ("check", *go), "phone": go}
    if kind == "token":
        return {**out, "k": "bad", "h": "팀 연결이 끊겼다 — 업데이트와 팀 이슈 맞추기가 멈췄다",
                "p": ["연결 토큰이 폐기됐거나 팀 서버에서 이 사람이 꺼졌다 · 이 관제소 안의 이슈와 세션은 그대로 된다",
                      "포털에서 명령을 받아 관제소를 돌리는 PC 의 터미널에 붙인 뒤 「업데이트 확인」을 누른다 · 혼자 쓰려면 아래 "
                      "「업데이트 기준」"], "acts": ("check", "portal"), "phone": ("portal", "check")}
    if base in UNTOLD:
        out.update(tell=_tell(v), acts=("check", "tell"), phone=("tell", "check"))
    elif base == "unknown":
        out.update(tell=_tell(v), acts=("check", "tell"), phone=("check", "tell"))
    elif base in ("srvoff", "ghoff", "bothoff"):
        out["phone"] = ("check",)
    if kind == "blocked":
        return {**out, "k": "bad", "h": f"팀 이슈 맞추기가 멈췄다 — 팀 서버가 이 관제소 {rel(cur, '을', '를')} 받지 않는다",
                "p": _blocked(v, comes, chk)}
    if kind == "unknown":
        if not team:
            return {**out, "k": "off", "h": "팀 버전을 아직 모른다 — 아직 묻지 않았다", "tell": "", "acts": ("check",), "phone": ("check",),
                    "p": [f"「업데이트 확인」을 누르면 팀 서버에 묻는다 · {keep}"]}
        if team["server"] == "down":
            tail = "팀 서버에 닿지 못했다" if team.get("known_at") else "팀 서버에 아직 닿은 적이 없다"
            return {**out, "k": "off", "h": f"팀 버전을 아직 모른다 — {tail}",
                    "p": [f"까닭: {team['server_error']}", _join(keep, again, chk)]}
        return {**out, "k": "off", "h": "팀 버전을 아직 모른다 — 팀 서버가 알려 준 버전이 없다",
                "p": ["팀 서버가 정식 발행본으로 돌지 않으면 번호를 주지 않는다 · 며칠째 그대로면 「알릴 글 복사」로 팀 관리자에게 보낸다",
                      _join(keep, again, chk)]}
    if kind == "ahead":
        return {**out, "k": "wait", "h": f"팀 버전보다 앞선 버전 — 이 관제소 r{cur}, 팀 버전 r{n}",
                "p": [f"지금 할 일은 없다. 버전은 낮추지 않고, 팀 버전이 {rel(cur, '을', '를')} 넘으면 「지금 업데이트」가 다시 선다", chk]}
    if kind == "same":
        return {**out, "k": "ok", "h": f"팀 버전과 같다 — r{cur}", "p": [last, chk]}
    if kind == "srvoff":
        when = f"{_known(v)} 까지는" if _known(v) else "마지막으로 물었을 때는"
        return {**out, "k": "off", "h": f"팀 서버에 닿지 못했다 — {when} 팀 버전과 같았다(r{cur})",
                "p": [f"이 관제소 안의 일은 그대로 된다 · {again}", _join(f"까닭: {team['server_error']}", chk)]}
    if kind in ("ghoff", "bothoff"):
        h = f"팀 버전 {rel(n, '을', '를')} 아직 받을 수 없다 — {_why_not(v)}"
        if kind == "bothoff":
            return {**out, "k": "off", "h": h, "p": [f"{keep} · {again}", _join(f"까닭: {_why_down(v)}", chk)]}
        host = urllib.parse.urlsplit((v["hist"] or {}).get("repo_url") or "").netloc
        return {**out, "k": "off", "h": h,
                "p": [f"버전은 팀 서버가 정하고 파일은 공개 저장소{f'({host})' if host else ''}에서 받는다 · {keep} · {again}",
                      _join(f"까닭: {team['take_error']}", chk)]}
    if kind == "mismatch":
        why, line, _said, _diff = _commits(v)
        stop = "업데이트를 받기 단계에서 멈췄다. " if v["stopped"] else ""        # 4절 답 20
        return {**out, "k": "bad", "h": f"팀 버전 {rel(n, '을', '를')} 받지 않는다 — {why}",
                "p": [f"{stop}내용이 바뀌었을 수 있어 깔지 않는다. {_TELL}", _join(line, keep, chk)]}
    if kind == "missing":
        return {**out, "k": "bad", "h": f"팀 버전 {rel(n, '을', '를')} 받을 수 없다 — {_why_not(v)}",
                "p": [f"팀 관리자가 번호를 고치거나 그 발행이 올라오면 이어진다. {_TELL}", _join(keep, chk)]}
    if kind == "srvoff-new":
        what = "버전과 커밋은" if team.get("commit") else "버전은"
        return {**out, "k": "go", "h": f"팀 버전 {rel(n, '을', '를')} 받을 수 있다 — 이 관제소는 r{cur}",
                "p": [_press(v), f"팀 서버에는 지금 닿지 않는다. {what} {_known(v) or '전'} 에 알려 준 것을 쓰고, 파일은 공개 저장소에서 받는다",
                      _join(comes, chk)]}
    early = (f"관리자가 먼저 받아 보라고 연 버전이다. 정식 발행본이고, 팀 서버(r{team['own']})는 그다음에 올라간다"
             if kind == "early" else "")
    return {**out, "k": "go", "h": f"팀이 새 버전 {rel(n, '을', '를')} 열었다 — 이 관제소는 r{cur}",
            "p": [_press(v), early, _join(comes, chk)]}


# ── 버전 표 ──────────────────────────────────────────────────────────────

def rows(v):
    """버전 표의 두 줄 — `(자리, 버전, 시각, 상태)`. 상태는 `(색 갈래, 글)` 이고 갈래가 "" 면 흐린 글, 없으면 None. 팀 버전과 팀 서버를
    한 줄로 적는다(결정 8)."""
    cur, n, team = _facts(v)
    base, rec = v["base"], v.get("run") or {}
    d = None if n is None else n - cur
    if v.get("running"):
        st = ("", "업데이트 중")
    elif v.get("fail") and rec.get("still") != "same":
        st = ("", "설치를 마치지 못함")
    elif d is None or base == "token":
        st = ("", "팀과 견줄 수 없음")
    elif base == "srvoff":
        st = ("", f"{_known(v)} 에는 팀과 같음" if _known(v) else "지금은 견줄 수 없음")
    elif d > 0:
        st = ("go", "팀보다 뒤" if base == "missing" else f"팀보다 발행 {d}개 뒤")
    elif d < 0:
        st = ("wait", f"팀보다 발행 {-d}개 앞")
    else:
        st = ("ok", "팀과 같음")
    here = ("이 관제소", f"r{cur}", f"{hm(v['st']['current']['published'])} 발행" if v["st"]["current"].get("published") else "", st)
    server, own = team.get("server"), team.get("own")
    known = hm(team.get("known_at"))
    if n is None:
        when = _join("팀 서버가 안 알려 줌" if server == "none" else "", _checked(v))
    elif server in ("down", "token") and known:
        when = f"{known} 에 마지막으로 앎"
    else:
        when = _join("" if own is None else f"관리자가 먼저 엶(팀 서버 r{own})" if n > own else f"팀 서버도 r{own}",
                     f"확인 {hm((v['st']['latest'] or {}).get('at'))}")
    if v.get("running") or v.get("fail"):
        pill = None
    elif base in ("ghoff", "bothoff"):
        pill = ("off", "아직 못 받음")
    elif base == "mismatch":
        pill = ("bad", "커밋 다름")
    elif base == "missing":
        pill = ("bad", "발행 없음")
    elif server == "token" or v["case"] == "token":
        pill = ("", "연결이 끊겨 못 물음")
    else:
        pill = ("", "지금은 못 물음") if server == "down" else None
    return [here, ("팀 버전", f"r{n}" if n is not None else "모름", when, pill)]


# ── 업데이트 기록 ───────────────────────────────────────────────────────

def hidden_note(v):
    """설치 전 발행의 기록을 뺀 까닭 한 줄 — 빼지 않았으면 ""."""
    n = _facts(v)[1]
    if v["base"] == "mismatch":
        than = "팀 서버가 알려 준 것과 달라" if _commits(v)[3] else "전에 받은 것과 달라"
        return f"r{n} 의 커밋이 {than} 설치 전 발행의 기록은 보이지 않는다"
    return f"{rel(n, '은', '는')} 공개 저장소에 없어 기록도 없다" if v["base"] == "missing" else ""


def known_until(v):
    """기록 필터의 빈 글 꼬리(4절 답 27) — 받을 팀 버전이 있으면 팀 버전, 아니면 이 관제소까지만 안다."""
    cur, n, _team = _facts(v)
    if n is not None and n > cur and v["base"] not in UNTOLD:
        return f"팀 버전 r{n} 까지의 기록만 안다 — 머지됐어도 팀이 그 발행을 열기 전이면 여기 없다"
    return f"이 관제소 r{cur} 까지의 기록만 안다 — 머지됐어도 다음 발행 전이면 여기 없다"


# ── 확인 창 ─────────────────────────────────────────────────────────────

def confirm_how(v):
    """확인 창의 「하는 일」 — 커밋을 견주는지까지 말한다(4절 답 19)."""
    _cur, n, team = _facts(v)
    if n is None:
        return "팀 서버에 팀 버전을 묻고, 공개 저장소에서 그 버전을 받아 이 PC 에 설치한다"
    if not team.get("commit"):
        return f"공개 저장소에서 {rel(n, '을', '를')} 받아 이 PC 에 설치한다. 팀 서버가 아직 r{n} 의 커밋을 몰라 견주지 않는다"
    when = f"{_known(v)} 에 " if team.get("server") == "down" and _known(v) else ""
    return f"공개 저장소에서 {rel(n, '을', '를')} 받고, 팀 서버가 {when}알려 준 커밋과 같은지 본 뒤 이 PC 에 설치한다"


# ── 업데이트 기준(결정 5·6·7) ────────────────────────────────────────────

def _fold(title, body, open_=False):
    return (f'<details class="up-chf"{" open" if open_ else ""}><summary><span class="up-ex">{ui.icon("expand_more")}</span>'
            f'<span class="up-ex1">{ui.icon("expand_less")}</span>{title}</summary><div class="up-chb">{body}</div></details>')


def leave_cmd():
    """팀을 떠나는 명령 — 이름 있는 벌은 `watchdog-<이름>` 이다. 맨 `watchdog` 은 기본 벌에 붙어 엉뚱한 관제소를 팀에서 뗀다."""
    return f"watchdog-{config.INSTANCE} team leave" if config.INSTANCE else "watchdog team leave"


def basis_html(v):
    """「업데이트 기준」 — 이 설치가 무엇을 최신으로 보나 한 줄과, 접힌 바꾸는 법. 토큰이 폐기됐을 때만 펴 둔다. 떠나기는 단추가 아니라
    명령이다(결정 7 — 새 실행 길을 만들지 않는다)."""
    if follows_team(v["st"]):
        cut = v["case"] == "token"
        srv = (v["st"].get("team_url") or "").split("://")[-1].rstrip("/")
        name = "팀 — 연결이 끊겨 지금은 팀 버전을 묻지 못한다" if cut else "팀 — 팀 버전을 받는다"
        head_ = (f'{ui.icon("group")}<div class="up-cht"><b>{name}</b><p class="up-num">{ui.esc(f"{srv} 의 팀 서버가" if srv else "팀 서버가")} '
                 '정한다 · 공개 저장소에 더 새 발행이 있어도 팀이 열기 전에는 새 버전으로 치지 않는다</p></div>')
        fold = _fold("혼자 쓰기로 바꾸려면",
                     '<p>관제소를 돌리는 PC 의 터미널에서 아래 명령을 친다. 팀 이슈 맞추기가 꺼지고 다음 업데이트부터 공개 저장소의 최신 '
                     '발행을 받는다. 다시 들려면 포털 「관제소 설치」에서 명령을 새로 받는다.</p>'
                     f'<div class="up-chc"><code class="up-code">{ui.esc(leave_cmd())}</code><button type="button" class="up-btn" '
                     f'data-up-copy="{ui.esc(leave_cmd())}">{ui.icon("content_copy")}명령 복사</button></div>', open_=cut)
    else:
        head_ = (f'{ui.icon("person")}<div class="up-cht"><b>혼자 쓴다 — 공개 저장소의 최신 발행을 받는다</b>'
                 '<p>팀 서버에 묻지 않는다</p></div>')
        fold = _fold("팀에 들려면", '<p>팀 관리자가 알려 준 포털의 「관제소 설치」에서 명령을 받아 관제소를 돌리는 PC 의 터미널에 붙인다. '
                                '이 관제소의 이슈와 설정은 그대로 옮겨 간다.</p>')
    return f'<h2 class="up-h2">업데이트 기준</h2><div class="up-ch"><div class="up-chr">{head_}</div>{fold}</div>'
