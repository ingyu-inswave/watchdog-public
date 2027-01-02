"""linewords — 무거운 시험 줄의 글(이슈 #2669). 순수 — DB·시계·네트워크를 열지 않는다.

머지 큐의 블록, 이슈 행, PC 카드가 같은 사실을 같은 글로 말하도록 글은 여기서만 짓는다. 글의 정본은
`specs/2026-12-25-heavy-line-2669-mockups/decisions.md` 3~9절이다. 차례와 갈 수 있는 PC 는 `heavyline` 에 묻는다.

줄의 모습(`line`)은 부르는 쪽이 원장에서 짓는다. 거절, 2분 넘게 갈 곳이 없음(`alone`), 물러섬(`late`), 다른 PC 로만 가는 머지가
이 머신을 받음(`fallback`)은 이미 판정해 담아 온다 — 여기서 시한과 다시 견주지 않는다."""
import math
import re
import time

import heavyline

# 이 모듈이 돌려주는 아이콘 이름. `ui.icon("…")` 스캔이 못 줍는 이름이라 `icon_scan` 이 이 표를 읽는다.
ICONS = ("progress_activity", "play_arrow", "dns", "priority_high", "handyman")

_CLS = {"merge": "머지", "batch": "배치", "session": "세션"}
_WORD = {"off": "빼 둠", "unseen": "재는 중", "down": "닿지 않음", "auth": "손볼 것", "agent": "손볼 것",
         "power": "전원에 안 꽂힘", "net": "사내망 밖", "closed": "PC 에서 닫음", "noheavy": "무거운 시험 안 받음", "busy": "과부하",
         "cap_day": "하루 트래픽 넘음", "cap_hour": "1시간 트래픽 넘음"}
_OWN_ICON = {"busy": "priority_high", "down": "priority_high", "auth": "handyman", "agent": "handyman"}   # 제 줄을 갖는 상태
# 도는 행이 「다음부터」를 말하는 까닭 — 사람·조건이 뺀 것(`pcs.TAKEN_OUT`)과 트래픽 한도. 뒤의 것은 `TAKEN_OUT` 이 아니라 도는 시험을 안 옮긴다
_TAKEN_OUT = ("off", "power", "net", "closed", "cap_day", "cap_hour")


# 받침 뒤의 꼴. 판단서의 글은 받침 없는 꼴(「lg 가」, 「tower 로」)이다
_AFTER = {"가": "이", "를": "을", "는": "은", "와": "과", "로": "으로"}


def josa(word, particle):
    """`word` 와 조사 — 숫자로 끝나는 PC 이름·큐 번호는 읽는 끝소리를 따른다. 「로」는 ㄹ(1·7·8) 뒤에도 「로」다."""
    closed = "036" if particle == "로" else "013678"
    last = str(word)[-1:]
    return f"{word} {_AFTER[particle] if last and last in closed else particle}"


def mins(sec):
    """돈·기다린 시간. 1분이 안 되면 「방금」, 120분부터 시간으로 적는다. 초는 적지 않는다 — 4초마다 받는 화면에서 늘 틀린다."""
    m = int(sec // 60)
    if m < 1:
        return "방금"
    if m < 120:
        return f"{m}분"
    return f"{m // 60}시간" + (f" {m % 60}분" if m % 60 else "")


def ago(sec):
    """`mins` 에 「째」를 붙인 것 — 아직 이어지는 시간이다."""
    t = mins(sec)
    return t if t == "방금" else t + "째"


def hm(t, now):
    """때 한 조각 — 오늘이면 시각만(`pcs.hm` 과 같은 꼴)."""
    d = time.localtime(t)
    return time.strftime("%H:%M" if d[:3] == time.localtime(now)[:3] else "%m-%d %H:%M", d)


def here_gate(row):
    """배치 게이트 가운데 이 머신에서만 도는 몫인가."""
    return row["label"].startswith("batch-gate") and row["here_only"]


def batch_name(row, here="tower"):
    """배치 시험의 이름. `here` 는 이 머신의 등록 이름이다."""
    if row["waiter"].startswith("publish:"):
        return "공개 발행 시험"
    if row["label"].startswith("main-check"):
        return "main 전체 시험"
    if row["label"].startswith("batch-gate"):
        return f"배치 게이트 {here} 몫" if here_gate(row) else "배치 게이트"
    return row["label"] or row["kind"]


def who(row, bare=False):
    """부른 쪽 — 「EdgeSquare 머지 3건 함께」. `bare` 면 저장소를 뺀다(저장소를 골랐을 때)."""
    n = len(row["reqs"]) if len(row["reqs"]) > 1 else row["riders"] + 1 if row["riders"] else 0
    return ("" if bare else row["repo_label"] + " ") + _CLS[row["cls"]] + (f" {n}건 함께" if n else "")


def name(row, here="tower"):
    """이슈가 없는 행의 이름."""
    if row["cls"] == "batch":
        return batch_name(row, here)
    return row["label"] or "이슈 없는 세션 시험"


def _codes(p):
    return [r["code"] for r in p["reasons"]]


def _word(p):
    """PC 상태 낱말 — 까닭이 여럿이면 앞의 것 하나다."""
    if not p["reasons"]:
        return "비어 있음" if p.get("slots") != 0 else _WORD["noheavy"]       # 세션만 받는 PC
    code = p["reasons"][0]["code"]
    if code == "off":
        until = re.search(r"— (.+) 까지", p["reasons"][0]["text"])
        return f"{until[1]} 까지 빼 둠" if until else _WORD["off"]
    if word := p["reasons"][0].get("word"):          # 이름이 안 풀리는 것과 PC 가 답이 없는 것(`pcs.lost_word`, 이슈 #20797)
        return word
    return _WORD[code] if code in _WORD else p["reasons"][0].get("text", "")      # 모르는 까닭은 제 글을 그대로 말한다


UNREAD = "못 읽음"      # 줄 자료를 못 읽었다(8절) — `linestate.for_view` 는 `{"unread": True}` 를 넘긴다


def _gates(rows, repo):
    """그 저장소 배치 게이트의 몫들."""
    return [r for r in rows if r["cls"] == "batch" and r["repo"] == repo and r["label"].startswith("batch-gate")]


def gate_cell(line, repo):
    """저장소별 머지 표의 배치 게이트 칸(9절) — 도는 몫 「lg 8분째」, 기다리는 몫 「줄 3·4번째」. 그 게이트가 줄에 없으면 빈 글
    (칸은 마지막 회차를 말한다)."""
    if not line:
        return ""
    if line.get("unread"):
        return UNREAD
    got = [f"{r['pc']} " + ("시작하는 중" if r["state"] == "called" else ago(line["now"] - r["started"]))
           for r in _gates(line["running"], repo)]
    waits = _gates(line["waiting"], repo)
    if waits:
        got.append("줄 " + "·".join(str(r["no"]) for r in waits) + "번째")
    return " · ".join(got)


def gate_reason(line, repo):
    """내보내기 까닭의 기다림 → `(「시험 줄 4번째 · 11분째」, 온 때 epoch)`, 그 저장소 게이트가 줄에서 기다리지 않거나 줄을 못 읽었으면 None."""
    if not line or line.get("unread"):
        return None
    waits = _gates(line["waiting"], repo)
    if not waits:
        return None
    r = waits[0]
    said = "멈춤" if line["halted"] else f"{r['no']}번째"
    return f"시험 줄 {said} · {ago(line['now'] - r['came'])}", r["came"]


_PLACE = re.compile(r"\S가 시험 (?:줄 (\d+번째)|(줄 멈춤))( · (?:방금|(?:\d+시간 ?)?(?:\d+분)?째))?")


def gate_phone(text):
    """「EdgeSquare 배치 게이트가 시험 줄 4번째 · 11분째」(`codestage._push` 가 `gate_reason` 을 끼운 까닭)의 폰 꼴 「시험 4번째 · 11분째」 —
    이슈 행의 폰 글과 같은 꼴이다. 그 까닭이 아니면 빈 글."""
    m = _PLACE.search(text or "")
    return f"시험 {m[1] or m[2]}{m[3] or ''}" if m else ""


def pc_state(p, now, *, hot_wait=1200):
    """도는 시험이 없는 PC 의 상태 → `{"word", "own": 제 줄을 갖나, "icon", "text": 그 줄의 글}`. `hot_wait` 은 초(설정 `line.hot_wait`)."""
    code = p["reasons"][0]["code"] if p["reasons"] else ""
    word = _word(p)
    text = f"{p['name']} {word}".rstrip()
    if code == "busy":
        text = f"{p['name']} 비어 있음 · 과부하라 머지 아닌 시험은 {hot_wait // 60}분 기다린 뒤 받는다"
    elif code == "down" and p["last_ok_at"]:
        text += f" · 마지막 {hm(p['last_ok_at'], now)}"
    elif code in ("auth", "agent"):
        text += " · " + p["reasons"][0]["text"].split(" — ")[0]     # 고치는 명령은 PC 탭이 말한다
    return {"word": word, "own": code in _OWN_ICON, "icon": _OWN_ICON.get(code, "dns"), "text": text}


def _group(pcs):
    """PC 까닭 묶음 — 「lg·x1 빼 둠」, 까닭이 다르면 「lg 닿지 않음, x1 빼 둠」."""
    words = {}
    for p in pcs:
        words.setdefault(_word(p), []).append(p["name"])
    return ", ".join(f"{'·'.join(names)} {word}".rstrip() for word, names in words.items())


def _and(names):
    return f"{josa(names[0], '와')} {names[1]}" if len(names) == 2 else "·".join(names)


def _calls(line, skip_ahead):
    """지금 `heavyline` 이 부를 행 → `{행 id: PC}`. 기다리는 행은 이미 차례대로라, 그 순번을 온 때로 주어 차례를 그대로 지킨다."""
    now = line["now"]
    rows = [{"id": r["id"], "cls": r["cls"], "repo": r["repo"], "kind": r["kind"], "came": r["came"], "pc": r["pc"],
             "called": now, "running": r["state"] == "run", "can": (), "same": r["same"]} for r in line["running"]]
    rows += [{"id": r["id"], "cls": r["cls"], "repo": r["repo"], "kind": r["kind"], "came": i,
              "pc": r["pc"] if r["late"] else "", "called": now - heavyline.CALL_S if r["late"] else 0, "running": False,
              "can": r["can"], "same": r["same"], "away": r.get("away", "")} for i, r in enumerate(line["waiting"])]
    return heavyline.next_calls(rows, heavyline.open_pcs(line["pcs"]), now, skip_ahead=skip_ahead, after_merge="came",
                                speed=line["speed"])


def _blocker(line, i):
    """설정 「기다린다」에서 `i` 번째 기다림을 붙드는 앞 행 — `next_calls` 가 멈추는 자리다. 없거나 설정 때문이 아니면 None.

    같은 PC 가 비기를 함께 기다리는 것은 설정 때문이 아니다. 앞 행과 나눠 갖는 PC 가 없거나, 이 행에 빈 PC 가 있는데도 서 있을 때 말한다."""
    calls = _calls(line, False)
    held = line["running"]
    lanes = {r["repo"] for r in held if r["cls"] == "merge"}
    keys = {r["same"] for r in held if r["state"] == "called" and r["same"]}
    busy = {r["pc"] for r in held}
    for x in line["waiting"][:i]:
        if x["id"] in calls:
            busy.add(calls[x["id"]])
            if x["cls"] == "merge":
                lanes.add(x["repo"])
        elif not x.get("away") and not (x["cls"] == "merge" and x["repo"] in lanes) and x["same"] not in keys:
            mine = line["waiting"][i]["can"]
            return x if any(n not in busy for n in mine) or not set(x["can"]) & set(mine) else None
        if x["same"]:
            keys.add(x["same"])
    return None


CALLED = "시작하는 중"      # 불렸고 아직 시작 전


def _said(code, text, long, *, vf="", phone=""):
    return {"code": code, "text": text, "vf": vf, "phone": phone, "long": long}


def _reason(row, line):
    """판단서 3절의 표 — 위에서부터 처음 맞는 하나."""
    now, pcs, can = line["now"], line["pcs"], row["can"]
    i = next(n for n, r in enumerate(line["waiting"]) if r["id"] == row["id"])
    ahead = line["waiting"][:i]
    cands = [p for p in pcs if p["name"] in row["cands"]]
    names = [p["name"] for p in cands]
    out = [p for p in cands if p["reasons"]]
    here = next((p["name"] for p in pcs if p["ssh"] == "local"), "")
    to = "·".join(can)

    if line["halted"]:
        return _said("halted", "줄이 멈춰 있음",
                     f"시험을 차례로 부르는 일이 {hm(line['halted'], now)} 부터 멈췄다. 차례는 그대로 남고, 다시 돌면 이어진다",
                     phone="줄 멈춤")
    hold = row["cls"] == "merge" and next((r for r in line["running"] if r["cls"] == "merge" and r["repo"] == row["repo"]), None)
    if hold:
        q = hold["reqs"][0]["id"] if hold["reqs"] else 0           # 0 은 요청 번호를 모르는 머지 실행이다
        what = "머지가" if not q else f"큐 {q} 묶음이" if len(hold["reqs"]) > 1 else josa(f"큐 {q}", "가")
        return _said("lane", "같은 저장소 앞 요청을 기다림",
                     f"{row['repo_label']} 의 머지는 한 번에 하나만 돈다. {hold['pc']} 에서 도는 {what} 끝나야 시작한다",
                     vf=f" (큐 {q})" if q else "")
    if row["same"]:
        # 불려서 채비하는 것은 번호가 없고 차례와 상관없이 앞이다 — 코드를 읽을 때 기다리는 같은 시험을 함께 맨다
        called = any(r["state"] == "called" and r["same"] == row["same"] for r in line["running"])
        twin = next((x for x in ahead if x["same"] == row["same"]), None)
        if called or twin:
            return _said("same", "시작하는 같은 시험과 함께 시작" if called else f"{twin['no']}번째와 함께 시작",
                         "같은 워크트리의 같은 시험이라 한 번만 돌고 결과를 함께 받는다")
    if row.get("away"):
        return _said("none", row["away"], f"{row['away']}. 풀리면 제 차례로 돌아온다", phone="머지 섰음")
    if not can:
        if any("unseen" in _codes(p) for p in cands):
            return _said("unseen", "PC 를 재는 중", "관제소가 막 떠서 PC 를 재고 있다. 30초 안에 정해진다")
        if row["refused"]:
            no = "·".join(p["name"] for p in pcs if p["name"] in row["refused"])
            return _said("refused", f"{josa(no, '가')} 받지 않음 · 곧 다시 보냄",
                         f"{josa(no, '가')} 메모리가 모자라 이 시험을 돌려보냈다. 2분 안에 다시 보낸다", phone="갈 PC 없음")
        if row["alone"]:
            return _said("alone", f"{_group(out)} · {josa(here, '가')} 비면 그래도 시작",
                         f"받는 PC 가 없어 {here} 에서 도는 시험이 끝나면 차례 없이 시작한다", phone="갈 PC 없음")
        rest = [p["name"] for p in pcs if p["takes"] and p.get("slots") != 0 and p["name"] not in row["cands"]]
        text = " · ".join(filter(None, [_group(out), rest and f"{'·'.join(rest)} 에선 안 돈다"]))
        # 갈 수 있는 PC 가 등록부에 하나도 없으면 이름을 댈 문장이 없다
        long = f"이 시험은 {_and(names)} 에서만 돈다. {'하나라도 ' if len(names) > 1 else ''}다시 받으면 시작한다" if names else ""
        return _said("none", text or "갈 PC 없음", long, phone="갈 PC 없음")
    if row["fallback"]:
        gone = [p["name"] for p in out]
        return _said("fallback", f"{_group(out)} · {josa(to, '가')} 비면 시작",
                     f"원래 {_and(gone)} 에서 도는 시험인데 {'둘 다 ' if len(gone) == 2 else ''}안 받아 {josa(to, '로')} 보낸다")
    if row["late"]:
        return _said("retry", f"{row['pc'] or to} 에서 시작 못 함 · 다시 부름",
                     "불렀는데 3분 안에 시작하지 않아 다음 시험을 먼저 보냈다. 제자리로 돌아와 다시 불린다")
    call = _calls(line, line["skip_ahead"]).get(row["id"])
    if call:
        return _said("soon", "곧 시작", f"{josa(call, '가')} 비어 있어 10초 안에 불린다")
    if row["ride"]:
        return _said("ride", f"{row['ride']}번째와 함께 시작할 수 있음",
                     f"같은 저장소의 머지는 {line['bundle']}건까지 한 게이트로 간다. 몇 건이 함께 갈지는 불릴 때 정해진다")
    block = None if line["skip_ahead"] else _blocker(line, i)
    if block:
        return _said("skip", f"{block['no']}번째가 떠나야 시작", "앞 시험이 못 떠나면 뒤도 기다리는 설정이다")
    before = sum(1 for x in ahead if set(x["can"]) & set(can))
    if before:
        order = "머지가 먼저이고 나머지는 온 차례다" if line["after_merge"] == "came" else "머지, 배치, 세션 순서이고 같은 급은 온 차례다"
        said = _said("after", f"앞 {before}건 다음" + (" 빈 PC 에서 시작" if len(can) > 1 else f"에 {to} 에서 시작"),
                     f"앞의 {before}건이 먼저다. {order}")
    else:
        said = _said("next", f"{to} 중 하나가 비면 시작" if len(can) > 1 else f"{josa(to, '가')} 비면 시작",
                     f"{to} 에서 도는 시험이 끝나면 바로 시작한다")
    tail, more = _tail(row, line, names)
    if tail:
        said["text"] += f" · {tail}"
        said["long"] += f". {more}"
    return said


def _tail(row, line, names):
    """「다음에 시작」 뒤의 덧말 하나 → `(글, 펼친 문장)`. 없으면 `("", "")`."""
    waited = line["now"] - row["came"]
    for p in line["pcs"]:
        if (p["ssh"] == "local" and _codes(p) == ["busy"] and row["cls"] != "merge" and p["name"] in row["cands"]
                and p["name"] not in row["can"] and p["name"] not in row["refused"] and waited < line["hot_wait"]):
            left = math.ceil((line["hot_wait"] - waited) / 60)
            return (f"{left}분 뒤엔 {p['name']} 도",
                    f"{josa(p['name'], '가')} 과부하라 온 지 {line['hot_wait'] // 60}분까지는 다른 PC 를 먼저 기다린다")
    if row["same"] and any(r["state"] == "run" and r["same"] == row["same"] for r in line["running"]):
        return "도는 것보다 늦게 옴", "도는 시험은 이 호출보다 먼저 시작해 그 뒤에 고친 코드를 재지 않았다. 그래서 따로 돈다"
    busy = {r["pc"] for r in line["running"]}
    idle = "·".join(p["name"] for p in line["pcs"]
                    if p["takes"] and p.get("slots") != 0 and p["name"] not in busy and p["name"] not in row["cands"])
    if idle:
        return f"{idle} 에선 안 돈다", f"{josa(idle, '는')} 비어 있지만 이 시험은 {_and(names)} 에서만 돈다"
    return "", ""


def _pc_lines(row, line):
    """펼친 자리의 PC 마다 한 줄 `[(이름, 글)]`."""
    busy = {r["pc"] for r in line["running"]}
    waited = line["now"] - row["came"]
    out = []
    for p in line["pcs"]:
        if p["name"] in row["refused"]:
            text = "받지 않음 · 곧 다시 보냄"
        elif p["name"] not in row["cands"] and p["name"] not in row["can"]:    # 마지막에 이 머신을 받은 머지는 후보 밖으로 간다
            text = "이 시험은 안 돈다"
        elif p["name"] in row["can"] or not p["reasons"]:
            text = "도는 시험이 끝나면" if p["name"] in busy else "비어 있음"
        elif _codes(p) == ["busy"] and waited < line["hot_wait"]:
            text = f"{math.ceil((line['hot_wait'] - waited) / 60)}분 뒤부터"
        else:
            text = p["reasons"][0].get("text", "")
        out.append((p["name"], text))
    return out


def why(row, line):
    """기다리는 행이 왜 서 있나 → `{"code", "text": 줄의 글, "vf": 데스크톱에만 붙는 덧글, "phone": 이슈 행 폰 꼬리에 끼우는 말,
    "long": 펼친 자리의 문장, "pcs": [(이름, 글)]}`."""
    return {**_reason(row, line), "pcs": _pc_lines(row, line)}


def state(row, line):
    """도는 행(`line["running"]`)의 상태 → `{"code": "run"|"called", "icon", "text", "time"}`."""
    now = line["now"]
    pc = next((p for p in line["pcs"] if p["name"] == row["pc"] and p["reasons"]), None)
    code = pc["reasons"][0]["code"] if pc else ""
    # 과부하는 안 덧붙인다 — 도는 시험이 낸 부하일 때가 많다
    end = f" · 다음부터 {_WORD[code]}" if code in (*_TAKEN_OUT, "noheavy") else f" · 지금 {_word(pc)}" if code == "down" else ""
    if row["state"] == "called":
        return {"code": "called", "icon": "play_arrow", "text": CALLED + end, "time": ago(now - row["called"])}
    ran = now - row["started"]
    text = "도는 중"
    # 배치 게이트의 이 머신 몫은 보통 시간이 없다 — 같은 종류 이름으로 잰 값은 다른 일의 것이다
    usual = 0 if here_gate(row) else round(line["speed"].get((row["kind"], row["pc"]), 0))
    if usual:
        m = int(ran // 60)
        text += f" · 보통보다 {m - usual}분 넘김" if m > usual else f" · {max(1, usual - m)}분쯤 남음"
    return {"code": "run", "icon": "progress_activity", "text": text + end, "time": ago(ran)}


def turn(row, line, said=None):
    """기다리는 행의 차례와 까닭 한 마디 — 「시험 줄 2번째 · 같은 저장소 앞 요청을 기다림」, 펌프가 멈췄으면 「시험 줄 멈춤」. 이슈 행과 저장소별
    머지, 도는 중 · 차례 목록이 같은 말을 한다. `said` 는 이미 지은 `why` 다."""
    said = said or why(row, line)
    return "시험 줄 멈춤" if said["code"] == "halted" else f"시험 줄 {row['no']}번째 · {said['text']}"


def issue_words(iid, line):
    """이슈 행의 꼬리 → `{"text": 데스크톱, "phone", "work": 도나}`. 그 이슈가 줄에 없으면 None.

    대표는 도는 것, 시작하는 것, 가장 앞의 기다림 차례다."""
    runs = sorted((r for r in line["running"] if iid in r["issue_ids"]), key=lambda r: r["state"] != "run")
    waits = [r for r in line["waiting"] if iid in r["issue_ids"]]
    if runs:
        r = runs[0]
        kind = "게이트" if r["cls"] == "merge" else "시험"
        if r["state"] == "called":
            text, phone = f"{r['pc']} 에서 시험 시작하는 중", "시험 시작하는 중"
        else:
            t = ago(line["now"] - r["started"])
            text, phone = f"{r['pc']} 에서 {kind} 도는 중 · {t}", f"{kind} {t}"
        if waits:
            text += f" · 하나 더 {waits[0]['no']}번째"
        return {"text": text, "phone": phone, "work": True}
    if not waits:
        return None
    r = waits[0]
    said, t = why(r, line), ago(line["now"] - r["came"])
    text = f"{turn(r, line, said)} · {t}"
    # 까닭이 서면 시간은 뺀다 — 390 폭에서 잘린다
    phone = text if said["code"] == "halted" else f"시험 {r['no']}번째 · {said['phone'] or t}"
    return {"text": text, "phone": phone, "work": False}


def sent_runs(iid, line):
    """그 이슈의 세션이 보내 지금 도는 시험들 → `[{"pc", "row": 이슈 목록의 글, "talk": 대화의 글}]`. 도는 것이 앞이고 시작하는 것이 뒤다. 머지 게이트와 줄에서
    기다리는 것은 뺀다. 대화의 글은 지난 시간이 아니라 시작한 때를 말한다 — 분이 넘어갈 때마다 열린 대화를 다시 그리지 않는다."""
    out = []
    for r in sorted((r for r in line["running"] if r["cls"] == "session" and iid in r["issue_ids"]), key=lambda r: r["state"] != "run"):
        if r["state"] == "called":
            row = talk = f"{r['pc']} 에서 시험 시작하는 중"
        else:
            row, talk = f"{r['pc']} 에서 시험 {ago(line['now'] - r['started'])}", f"{r['pc']} 에서 시험 도는 중 · {hm(r['started'], line['now'])} 부터"
        out.append({"pc": r["pc"], "row": row, "talk": talk})
    return out


def sent_text(runs, own, key):
    """`sent_runs` 가운데 세션이 있는 PC(`own`) 밖에서 도는 것의 글, 없으면 빈 글. 여럿이면 첫 것에 「외 n건」을 붙인다."""
    away = [r for r in runs or () if r["pc"] != own]
    return away[0][key] + (f" 외 {len(away) - 1}건" if len(away) > 1 else "") if away else ""


def head(line, only=""):
    """블록 머리. `only` 는 고른 저장소 — 기다림만 그 저장소 것을 세고 전체를 곁에 적는다. 도는 것은 PC 를 쥐고 있어 다 센다."""
    ran = sum(r["state"] == "run" for r in line["running"])
    called = len(line["running"]) - ran
    total = len(line["waiting"])
    shown = sum(not only or r["repo"] == only for r in line["waiting"])
    parts = []
    if ran:
        parts.append(f"도는 중 {ran}")
    if called:
        parts.append(f"시작하는 중 {called}")
    if total:
        parts.append(f"기다림 {shown}" + (f" (전체 {total})" if shown < total else ""))
    return " · ".join(parts) or "쉼"
