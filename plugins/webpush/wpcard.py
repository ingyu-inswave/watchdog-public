"""맨 위 카드 모형과 글(이슈 #20072 Task 4) — 폰 알림판 맨 위 상태 카드(`wd.status`)가 무엇을 세고 어떻게 말하나.

`collect` 가 원장·열린 결정에서 모형을 짓고, `render` 가 그 모형을 카드 글로 바꾼다(순수). `count` 는 자기 연결로 `collect` 를
부르고 못 세면 None 이다. 보내는 일(본문 바이트 예산·표지)은 `wpsend` 몫이다.

- 판단 9: 안 본 = 끝나지 않은 할 일 가운데 마지막으로 관제소를 본 때(`seen_at`) 뒤에 왔고 그 알림을 누르거나 밀어 치우지 않은 것.
  대상마다 본 때(`_seen_of`)를 잰다 — 치운 장까지만 「봤다」이고, 그 뒤에 온 같은 대상의 할 일은 안 본 것이다.
- 판단 10: 본문 차례는 안 본 할 일 → 확인할 것 → 소식 → 본 할 일 → 확인 시각, 갈래 차례는 머지 실패 · 막힘 · 결정 · 권한 요청 · 확인 요청 · 감시 실패 · Claude 로그인.
- 판단 13: 같은 대상은 하나로 센다 — 결정은 이슈, 권한 요청은 요청 번호, 막힘·확인 요청은 이슈, 머지 실패는 이슈+브랜치, 감시 실패는 계정·점검 이름.
- 판단 15: 사람이 고른 것(받는 방식 끔·낮 묶음, 음소거, 최소 중요도)에 막힌 할 일은 빼고, 시스템이 고른 것(조용시간·몰림·간격 늘림·dedup)에 막힌 행은 센다.
  원장 할 일 행은 쓸기 시작점(`notify.clear_from_id`) 뒤만 센다 — `cleared_at` 은 그 뒤 행에만 적힌다. 시작점이 비면 원장 행은 안 센다.
- 판단 20: 세다가 예외·DB 잠김·`CARD_COUNT_SEC` 넘김이면 「할 일 수 확인 못 함」이다 — 「없음」이라 말하지 않는다.
"""
import datetime
import json
import re
import sqlite3
import sys
import time
import unicodedata

import notify
import recheck
import retract
import tracker

CARD_TODO_LINES = 3             # 안 본 할 일 줄 수 — 넘으면 「그 밖 N건」
CARD_FOLD_LINES = 5             # 확인할 것·소식 줄 수
CARD_COUNT_SEC = 2              # 셈 시간 상한(초) — 넘으면 못 셈
ISSUE_TITLE_MAX = 24            # 할 일 줄에 싣는 이슈 제목 글자 수
BUSY_MS = 2000                  # 카드 셈 연결의 잠김 대기(밀리초)

# 갈래(Item `cat`)와 카드에 쓰는 이름 — 이 차례가 제목·본문의 차례다(판단 10)
LANES = (("merge_fail", "머지 실패"), ("blocked", "막힘"), ("decision", "결정"), ("perm_ask", "권한 요청"),
         ("report_ask", "확인 요청"), ("watch_fail", "감시 실패"), ("login", "Claude 로그인"),
         # 챙길 차례(이슈 #20147 규칙 타)는 맨 끝 — 앞의 것들은 세션이나 관제소가 서서 사람을 기다린다
         ("recheck", "챙길 차례"))
LANE_NAME = dict(LANES)
_LANE_ORDER = [c for c, _ in LANES]

# 결정과 챙길 차례는 원장 행이 아니라 이슈에서 센다(열린 결정, 다시 챙길 날이 돌아온 이슈)
_ROW_KINDS = tuple(k for k in notify.TODO_KINDS if k not in ("decision", "recheck"))
RECHECK_AT = "08:30:00"         # 챙길 차례가 카드에 서는 때 — 목록에는 자정부터, 카드와 소리는 08:30 부터(규칙 타)
_USER_OFF = ("off", "digest")
_LOGIN_HEADS = ("claude-deadline:", "claude-relogin:")
_PERM_DEDUP = re.compile(r"perm_ask(?:_again|_expired)?:(\d+)\Z")
_ASCII_NAME = re.compile(r"[a-z0-9_.-]+\Z")
_ISSUE_REF = re.compile(r"#\d+")
WATCH_PREFIX = "감시 실패: "


def strip_glyphs(title, kind):
    """판단 8 — 제목 맨 앞의 기호(`S*`)·서식(`Cf`)·결합(`Mn`)·공백(`Zs`) 글자를 뗀다. 그 뒤 감시 실패이고 남은 제목이 점검
    이름 꼴(`^[a-z0-9_.-]+$`)이면 「감시 실패: 」를 붙인다. 고정 글자 목록은 두지 않는다."""
    s = str(title or "")
    i = 0
    while i < len(s):
        cat = unicodedata.category(s[i])
        if not (cat.startswith("S") or cat in ("Cf", "Mn", "Zs")):
            break
        i += 1
    s = s[i:]
    if kind == "watch_fail" and _ASCII_NAME.match(s):
        s = WATCH_PREFIX + s
    return s


def _local(value):
    """시각 글 → 원장 꼴 로컬 `YYYY-MM-DDTHH:MM:SS`. 시간대가 붙어 오면 로컬 벽시계로 바꾼다. 비거나 못 읽으면 빈 글."""
    if not value:
        return ""
    try:
        dt = datetime.datetime.fromisoformat(str(value))
    except ValueError:
        return ""
    if dt.tzinfo is not None:
        dt = dt.astimezone().replace(tzinfo=None)
    return dt.isoformat(timespec="seconds")


def _hm(value):
    return _local(value)[11:16]


def _cut(text, n):
    return text if len(text) <= n else text[:n - 1] + "…"


def _lane_key(item):
    cat = item.get("cat")
    return _LANE_ORDER.index(cat) if cat in _LANE_ORDER else len(_LANE_ORDER)


def target(row):
    """원장 할 일 행 → (갈래, 열쇠, 이슈) — 판단 13. 같은 대상의 앞 장을 찾는 `wpsend` 도 쓴다(결정 행은 이 열쇠로 세지 않는다)."""
    kind, rid, iid = row["kind"], row["id"], row["issue_id"]
    dedup, title = row["dedup"] or "", row["title"] or ""
    if kind == "perm_ask":
        m = _PERM_DEDUP.match(dedup)
        return kind, f"perm_ask:{m.group(1)}" if m else f"perm_ask:n{rid}", iid
    if kind == "merge_fail":
        m = retract._MERGE_TITLE.match(title)
        if m:
            return kind, f"merge_fail:#{m.group(2)}:{m.group(3)}", iid if iid is not None else int(m.group(2))
        return kind, f"merge_fail:n{rid}", iid
    if kind == "watch_fail":
        head, sep, rest = dedup.partition(":")
        acct = rest.split(":", 1)[0] if sep and head + ":" in _LOGIN_HEADS else ""
        if acct:
            return "login", f"login:{acct}", None
        return kind, f"watch_fail:{strip_glyphs(title, kind)}", None
    if iid is not None:
        return kind, f"{kind}:#{iid}", iid
    return kind, f"{kind}:{dedup}" if dedup else f"{kind}:n{rid}", None


def _what(cat, key, title):
    """이슈 없는 할 일 줄의 뒷말 — 계정·점검 이름, 제목의 `#번호`, 그도 없으면 갈래 이름을 뗀 제목."""
    if cat == "login":
        return key.split(":", 1)[1]
    s = strip_glyphs(title, "watch_fail" if cat == "watch_fail" else "")
    if cat == "watch_fail" and s.startswith(WATCH_PREFIX):
        return s[len(WATCH_PREFIX):]
    m = _ISSUE_REF.search(s)
    if m and cat != "watch_fail":
        return m.group()
    name = LANE_NAME.get(cat, "")
    if name and s.startswith(name):
        s = s[len(name):].lstrip(" :—-")
    return s


def _label(cat, n, issue, issue_title, what):
    lane = LANE_NAME.get(cat, cat)
    if issue is not None:
        head = f"#{issue} {lane}" + (f" {n}" if n > 1 else "")
        return f"{head} · {_cut(issue_title, ISSUE_TITLE_MAX)}" if issue_title else head
    return _cut(f"{lane} {what}".strip(), ISSUE_TITLE_MAX + len(lane) + 1)


def _todo_rows(conn, since, pref, sending=None):
    """할 일 원장 행 — 끝나지 않았고(`cleared_at` 없음) 창 안이고, 나갔거나 시스템 게이트에 막힌 것(판단 15). `sending` 은 지금
    카드로 나가는 할 일 행 번호다(이슈 #20176 — 발송이 끝나야 sent=1 이 되니 그 행만 미리 센다). 쓸기 시작점
    (`retract.FROM_KEY`) 뒤의 행만 센다 — 쓸기는 그 뒤 행에만 `cleared_at` 을 적어서 앞 행은 끝나도 영영 남는다. 시작점이
    비면 원장 할 일 행은 하나도 안 센다(열린 결정은 따로 센다)."""
    start = tracker.setting_get(conn, retract.FROM_KEY, "")
    if not start.isdigit():
        return []
    kinds = ",".join("?" * len(_ROW_KINDS))
    gates = ",".join("?" * len(retract.SYSTEM_GATES))
    rows = conn.execute(
        "SELECT id, at, kind, title, prio, issue_id, dedup, gate FROM notification"
        f" WHERE kind IN ({kinds}) AND cleared_at IS NULL AND at>=? AND id>? AND (sent=1 OR gate IN ({gates}) OR id=?)"
        " ORDER BY id", (*_ROW_KINDS, since, int(start), *retract.SYSTEM_GATES, int(sending or 0))).fetchall()
    min_prio = pref.get("min_prio", notify.DEFAULTS["min_prio"])
    return [r for r in rows
            if notify.deliver_of(r["kind"], pref) not in _USER_OFF and r["prio"] >= min_prio]


def _group(rows):
    """같은 대상의 행을 하나로 — 열쇠 → {cat, key, issue, at, tag, title, marks[(표지, 시각)]}. 가장 늦은 행이 시각·표지·제목을 정한다.
    같은 `dedup` 의 앞 행이 있는데 중복이나 조용시간으로 막힌 행은 같은 일을 또 알린 것이라 시각을 안 옮긴다 — 옮기면 이미 본 할 일이
    알림 없이 안 본 것이 된다. 조용시간 판정이 중복 판정보다 먼저라 밤의 중복은 `quiet` 으로 적힌다."""
    out, told = {}, set()
    for r in rows:
        cat, key, iid = target(r)
        g = out.setdefault(key, {"cat": cat, "key": key, "issue": None, "at": "", "tag": "", "title": "", "marks": [],
                                  "n": 1})
        g["marks"].append((f"n{r['id']}", r["at"]))
        if g["issue"] is None and iid is not None:
            g["issue"] = iid
        again = bool(r["dedup"]) and r["gate"] in ("dedup", "quiet") and (key, r["dedup"]) in told
        told.add((key, r["dedup"]))
        if r["at"] >= g["at"] and not again:
            g["at"], g["tag"], g["title"] = r["at"], f"n{r['id']}", r["title"] or ""
    return out


def _decision_groups(conn, since, pref):
    """열린 결정(밀어 두지 않은 것 — `issue_decision` 의 `state='open' AND deferred_at IS NULL`)을 이슈마다 하나로. `ats` 는 열린 결정마다
    만들어진 때(안 본·본을 결정마다 가른다), `n` 은 그 수다. 표지는 그 이슈의 결정 알림 행에서 — 밀어 치움 판정에 쓴다. 결정 종류가
    끔·낮 묶음이면 없다."""
    if notify.deliver_of("decision", pref) in _USER_OFF:
        return {}
    out = {}
    for r in conn.execute("SELECT issue_id, created FROM issue_decision WHERE state='open' AND deferred_at IS NULL"):
        key = f"decision:{r['issue_id']}"
        g = out.setdefault(key, {"cat": "decision", "key": key, "issue": r["issue_id"], "at": "", "ats": [],
                                 "tag": "", "title": "", "marks": [], "n": 0})
        g["ats"].append(_local(r["created"]) or r["created"])
        g["at"], g["n"] = max(g["ats"]), len(g["ats"])
    if out:
        ids = [g["issue"] for g in out.values()]
        for r in conn.execute(f"SELECT id, at, issue_id FROM notification WHERE kind='decision' AND at>=?"
                              f" AND issue_id IN ({','.join('?' * len(ids))}) ORDER BY id", (since, *ids)):
            g = out[f"decision:{r['issue_id']}"]
            g["marks"].append((f"n{r['id']}", r["at"]))
            g["tag"] = f"n{r['id']}"
    return out


def _recheck_groups(conn, now_l, pref):
    """다시 챙길 날이 돌아온 이슈를 하나씩(이슈 #20147 규칙 타). 그날 것은 08:30 부터 선다(`at` = 그날 08:30). 표지는 그 이슈를
    `refs` 에 실은 챙길 차례 알림 행 — 밀어 치움 판정에 쓴다. `ord` 는 갈래 안 차례(`recheck.order_key`, 목록과 같다). 챙길 차례
    종류가 끔·낮 묶음이면 없다."""
    if notify.deliver_of("recheck", pref) in _USER_OFF:
        return {}
    today = now_l[:10]
    ids = tracker.recheck_due_ids(conn, today)
    if not ids:
        return {}
    out = {}
    for r in conn.execute(f"SELECT id, state, archived_until, wait_since, wait_note FROM issue_task"
                          f" WHERE id IN ({','.join('?' * len(ids))})", tuple(ids)):
        rc = recheck.due(dict(r), today)
        at = f"{r['archived_until']}T{RECHECK_AT}"
        if rc is None or at > now_l:
            continue
        key = f"recheck:{r['id']}"
        out[key] = {"cat": "recheck", "key": key, "issue": r["id"], "at": at, "ats": [at], "tag": "", "title": "",
                    "marks": [], "n": 1, "ord": recheck.order_key(rc, r["id"])}
    if out:
        since = min(g["at"] for g in out.values())[:10]       # 그 첫날 자정부터 — 08:30 보다 앞서 찍힌 행도 표지로 본다
        for r in conn.execute("SELECT id, at, refs FROM notification WHERE kind='recheck' AND at>=? ORDER BY id", (since,)):
            try:
                got = (json.loads(r["refs"] or "") or {}).get("recheck")
            except (TypeError, ValueError, AttributeError):
                continue
            for iid in got if isinstance(got, dict) else ():
                g = out.get(f"recheck:{iid}")
                if g is not None:
                    g["marks"].append((f"n{r['id']}", r["at"]))
                    g["tag"] = f"n{r['id']}"
    return out


def _seen_of(g, seen, dismissed):
    """그 대상을 본 때 — 관제소를 본 때와, 누르거나 밀어 치운 가장 늦은 장이 온 때 가운데 늦은 것."""
    return max([seen] + [at for mark, at in g["marks"] if mark in dismissed])


def _split_seen(g, seen_at):
    """대상 → (안 본 묶음, 본 묶음), 빈 쪽은 None. 원장 할 일은 본 때 뒤에 행이 하나라도 왔으면 통째로 안 본 것이고, 결정은
    결정마다 만들어진 때로 갈라 한 이슈가 양쪽에 들 수 있다 — 재알림 행은 결정을 다시 안 본 것으로 만들지 않는다."""
    if "ats" not in g:
        return (g, None) if g["at"] > seen_at else (None, g)
    new, old = [a for a in g["ats"] if a > seen_at], [a for a in g["ats"] if a <= seen_at]
    return tuple(dict(g, at=max(ats), n=len(ats)) if ats else None for ats in (new, old))


def fold_line(cls, kind, title):
    """확인할 것·소식 한 줄 — 확인할 것은 `(종류 이름, 제목)`, 소식은 제목. 제목은 그림 글자를 뗀다(판단 8). 카드에 접히는 행을
    발송 순간에 싣는 `wpsend` 도 쓴다(그 행은 아직 원장에 sent=1 이 아니다)."""
    title = strip_glyphs(title, kind)
    if cls != "check":
        return title
    import notifications        # 지연 import — 화면 모듈을 끌고 온다(종류 이름 `KIND_LABEL` 만 쓴다)
    return notifications.KIND_LABEL.get(kind, kind), title


def _folded(conn, since, seen, pref):
    """확인할 것·소식 — 본 때 뒤에 나간 할 일 밖 행 가운데 갈래가 `check`·`info` 인 것(웹 푸시가 낱장 대신 카드에 접은 행), 최신이
    위. 원장에 갈래가 없어 행마다 `phone_class` 로 다시 잰다. 내 글에 온 답(`notify.is_reply` — 발송 때와 같은 판정)은 제 대화 장으로
    나갔으니 여기 안 든다. 그 판정을 못 읽으면 예외 그대로 — 카드가 못 셈이 된다(판단 20). 사람이 끔·낮 묶음으로 둔 종류는 그 전에
    나간 행이어도 뺀다(판단 15)."""
    marks = ",".join("?" * len(notify.TODO_KINDS))
    explicit = pref.get("deliver") or {}
    check, info = [], []
    for r in conn.execute(
            "SELECT kind, title, prio, issue_id, at FROM notification"
            f" WHERE sent=1 AND at>? AND at>=? AND kind NOT IN ({marks}) ORDER BY at DESC, id DESC",
            (seen, since, *notify.TODO_KINDS)):
        if notify.deliver_of(r["kind"], pref) in _USER_OFF:
            continue
        reply = r["kind"] == "other" and notify.is_reply(conn, r["issue_id"], r["at"])
        cls = notify.phone_class(r["kind"], r["prio"], explicit=explicit.get(r["kind"], ""), reply=reply)
        if cls == "check":
            check.append(fold_line(cls, r["kind"], r["title"]))
        elif cls == "info":
            info.append(fold_line(cls, r["kind"], r["title"]))
    return check, info


def collect(conn, now, *, seen_at, dismissed, pref, sending=None):
    """카드 모형 — `{"unseen": [Item], "seen": [Item], "check": [(종류 이름, 제목)], "info": [제목], "counted_at": now}`.

    Item 은 `{"cat", "key", "issue", "label", "at", "tag", "n"}` 이다. `n` 은 그 Item 이 세는 할 일 수 — 결정은 그 이슈의 열린
    결정 가운데 그쪽(안 본·본)에 드는 수, 나머지는 1. 대상마다 본 때(`_seen_of` — `seen_at` 과 누르거나 밀어 치운 장이 온 때 가운데
    늦은 것)를 재고 그 뒤에 온 것이 안 본 Item 이다(`_split_seen`). 목록은 갈래 차례, 같은 갈래는 늦은 것이 위.
    확인할 것·소식은 다 싣는다 — 「N건」의 N 이 전체 수여야 해서 줄 수(`CARD_FOLD_LINES`)는 `render` 가 자른다."""
    now_l = _local(now) or notify._now()
    seen = _local(seen_at)
    since = (datetime.datetime.fromisoformat(now_l)
             - datetime.timedelta(days=retract.WINDOW_DAYS)).isoformat(timespec="seconds")
    groups = _group(_todo_rows(conn, since, pref, sending))
    groups.update(_decision_groups(conn, since, pref))
    groups.update(_recheck_groups(conn, now_l, pref))
    titles = tracker.issue_titles(conn, [g["issue"] for g in groups.values() if g["issue"] is not None])
    unseen, rest = [], []
    for g in groups.values():
        for part, lst in zip(_split_seen(g, _seen_of(g, seen, dismissed)), (unseen, rest)):
            if part:
                lst.append({"cat": g["cat"], "key": g["key"], "issue": g["issue"],
                            "label": _label(g["cat"], part["n"], g["issue"], titles.get(g["issue"], ""),
                                            _what(g["cat"], g["key"], g["title"])),
                            "at": part["at"], "tag": g["tag"], "n": part["n"], **({"ord": g["ord"]} if "ord" in g else {})})
    for lst in (unseen, rest):
        lst.sort(key=lambda i: i["at"], reverse=True)
        lst.sort(key=lambda i: (_lane_key(i), i.get("ord", ())))     # 챙길 차례만 목록 차례(`ord`), 나머지는 늦은 것이 위
    check, info = _folded(conn, since, seen, pref)
    return {"unseen": unseen, "seen": rest, "check": check, "info": info, "counted_at": now}


def _lines(texts, limit):
    shown = list(texts[:limit])
    if len(texts) > limit:
        shown.append(f"그 밖 {len(texts) - limit}건")
    return " / ".join(shown)


def render(model, *, quiet_until="", last_at=""):
    """모형 → 카드 글 `{"title", "body", "state", "n", "url_path", "fold", "parts"}`. 순수 함수다.

    `parts` 는 본문 조각 `[(갈래, 글)…]`(갈래 `todo`·`check`·`info`·`seen`·`time`, 못 셈은 `open`·`time`)이고 `body` 는 그것을
    ` — ` 로 이은 것이다(서버가 줄바꿈을 공백으로 바꾼다). 예산을 넘으면 `wpsend.build` 가 뒤 조각부터 뗀다(판단 19).
    `model` 이 None(못 셈)이면 `last_at`(마지막으로 센 때)을 본문에 싣는다. `n` 은 안 본 할 일 수다(없으면 0)."""
    if model is None:
        parts = [("open", "관제소를 열어 보기")]
        if _hm(last_at):
            parts.append(("time", f"마지막으로 센 때 {_hm(last_at)}"))
        return _card("할 일 수 확인 못 함", parts, "unknown", 0, "/", False)
    unseen = sorted(model.get("unseen") or [], key=_lane_key)      # 갈래 차례(판단 10) — 같은 갈래 안 차례는 모형 그대로
    seen = sorted(model.get("seen") or [], key=_lane_key)
    check, info = model.get("check") or [], model.get("info") or []
    n_new = sum(i.get("n", 1) for i in unseen)
    n_seen = sum(i.get("n", 1) for i in seen)
    parts = []
    if unseen:
        parts.append(("todo", _lines([i["label"] for i in unseen], CARD_TODO_LINES)))
    if check:
        texts = [t if t.startswith(lab) else f"{lab} · {t}" for lab, t in check]
        parts.append(("check", f"확인할 것 {len(check)}건: {_lines(texts, CARD_FOLD_LINES)}"))
    if info:
        parts.append(("info", f"소식 {len(info)}건: {_lines(list(info), CARD_FOLD_LINES)}"))
    if seen:
        parts.append(("seen", f"본 할 일 {n_seen}건 남음" if unseen
                      else _lines([i["label"] for i in seen], CARD_TODO_LINES)))
    tail = f"확인 {_hm(model.get('counted_at'))}".rstrip()
    if quiet_until:
        tail += f" · 조용시간 — {quiet_until} 에 다시 센다"
    parts.append(("time", tail))
    fold = bool(check or info)
    if unseen:
        lanes = {}
        for i in unseen:
            name = LANE_NAME.get(i.get("cat"), i.get("cat"))
            lanes[name] = lanes.get(name, 0) + i.get("n", 1)
        title = " · ".join([f"할 일 {n_new}건"] + [f"{k} {v}" for k, v in lanes.items()])
        return _card(title, parts, "new", n_new, "/", fold)
    if seen:
        return _card(f"본 할 일 {n_seen}건 남음", parts, "calm", 0, "/", fold)
    return _card("할 일 없음", parts, "calm", 0, "/notifications", fold)


def _card(title, parts, state, n, url_path, fold):
    return {"title": title, "body": " — ".join(t for _, t in parts), "state": state, "n": n,
            "url_path": url_path, "fold": fold, "parts": parts}


def count(now, *, seen_at, dismissed, sending=None):
    """자기 연결로 `collect` 를 부른다. 예외(DB 잠김 `sqlite3.OperationalError` 포함)·`CARD_COUNT_SEC` 넘김이면 None(판단 20).
    셈이 상한을 넘으면 진행 처리기가 쿼리를 끊는다 — 끊긴 쿼리도 예외라 None 이다."""
    start = time.monotonic()
    deadline = start + CARD_COUNT_SEC
    conn = None
    try:
        conn = tracker.connect()
        conn.execute(f"PRAGMA busy_timeout={BUSY_MS}")
        conn.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 10000)
        model = collect(conn, now, seen_at=seen_at, dismissed=dismissed, pref=notify.load_pref(conn),
                        sending=sending)
    except Exception as e:  # noqa: BLE001 — 못 센 것은 「할 일 없음」이 아니라 「확인 못 함」이다
        kind = "DB 잠김" if isinstance(e, sqlite3.OperationalError) else "예외"
        print(f"[wpcard] 할 일 수를 못 셌다({kind}): {e}", file=sys.stderr)
        return None
    finally:
        if conn is not None:
            conn.close()
    if time.monotonic() - start > CARD_COUNT_SEC:
        print(f"[wpcard] 할 일 수 셈이 {CARD_COUNT_SEC}초를 넘었다", file=sys.stderr)
        return None
    return model
