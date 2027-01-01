"""상자(API 세션)의 독립 확인(이슈 #20731) — 항목표를 받아 발사문을 그리고, 사람이 읽고 누르면 Claude 확인자를 한 번 띄운다.

항목표는 상자가 쓴 글이고 확인자는 거기 적힌 명령을 상자 **밖에서** 돌린다. 그래서 받는 것만으로는 아무것도 안 뜬다. 관제소가 규칙대로
재서(`proof.validate_ask`) 상자 밖에 두고, 카드 한 장을 올리고, 사람이 발사문 전부를 본 화면(`proof_page`)에서 누른 때만 그 글 그대로 띄운다.

    <상태 뿌리>/proof-ask/<이슈>/<회차>/      증거 자리 하나(`diff-report/PROOF.md`) — 세션의 판정과 증거는 없다
        items.json                            요청 원문과 `proof._ITEM_KEYS`
        ask.json                              결정 번호 `did`, 카드가 보인 발사문의 sha256 `sum`
        launch.json                           뜬 세션 번호 `sid`. 이 파일이 곧 「한 번만」의 자물쇠이고, 카드의 답보다 먼저 서는 사실이다. 답을 못 적고 끊겼으면
                                              다음에 본 쪽이 적는다(`_settle_up`). `launching` 이 있으면 띄우는 부름이 아직 안 돌아왔다
        verdict.json                          끝난 뒤 한 번 적는 판정 — 세션 기록이 지워져도 남는다
        check/1/                              확인자의 자리(prompt.json, result.json, 캡처)

상자에 돌려줄 것(`told`)과 관제소가 셀 것(`boxreport`)은 `outcome` 하나가 낸다. 상자가 만든 리포트의 글은 읽지 않는다.
"""
import contextlib
import glob
import json
import os
import re
import shutil
import signal
import sqlite3
import stat
import sys
import tempfile
import threading
import time
import unicodedata
import uuid

import boxreport
import claude_run
import config
import decisions
import defaults
import dispatch
import driver
import gitlog  # noqa: F401 — diff-report 를 싣는 길을 연다
import launchmode
import prompt_pieces
import repos
import teampromote
import tracker
import wdhome

import proof    # diff-report/

ROUNDS_MAX = 10                 # 이슈 하나가 청할 수 있는 회차
ITEMS_MAX = 40
WIDTHS_MAX = 4
PROMPT_MAX = 32 * 1024          # 발사문(바이트) — 사람이 다 읽을 글이고, 명령줄 인자 하나로 간다
AGENT, MODEL, EFFORT = proof.CHECKER_TYPE, "opus", "high"       # `claude-plugin/agents/independent-checker.md` 와 같다
START_S = 20                    # 띄운 직후 프로세스가 안 보여도 도는 것으로 치는 초. 띄우는 부름이 돌아온 때부터 센다
BOOT_MAX_S = 120                # 띄우는 부름을 기다리는 초 — 넘으면 부른 콘솔이 그새 죽은 것이다
RUN_MAX_S = 2 * 3600            # 확인자가 이 시간을 넘겨 살아 있으면 끝낸다 — 안 끝나는 확인자가 계정을 쓰고 새 회차를 막는다
OVERDUE = f"확인자가 {RUN_MAX_S // 3600}시간 안에 끝나지 않아 끝냈다"
TITLE = "확인자 띄우기: 항목 {n}개"
WHY = "API 세션이 마쳤다고 한 일을 Claude 확인자가 확인한다. 발사문은 API 세션이 쓴 항목표로 관제소가 만들었다"

HAND_ONLY = "확인자를 띄우고 안 띄우는 것은 사람이 관제소 화면에서만 정한다"
NO_CARD = "그런 확인자 카드가 없다"
NOT_HERE = "API 구동기를 켠 관제소에서만 받는다"
ELSEWHERE = "이 관제소가 청한 확인이 아니다"
CLOSED = "이슈나 카드가 닫혀 띄우지 않는다"
UP = "이미 띄웠다"
_CLOSED_NOTE = "발사문이 바뀌거나 새로 청해 이 카드를 닫는다"
_CARRY_NOTE = "이슈를 닫아 이 카드도 닫는다. 후속 이슈에서 새로 청한다"

_LOCK = threading.Lock()        # 회차 만들기와 카드 바꾸기를 한 줄로 세운다


class Refused(Exception):
    """받지 않거나 띄우지 않는 까닭. `code` 는 HTTP 코드다."""

    def __init__(self, code, why):
        super().__init__(why)
        self.code = code


def root():
    return wdhome.path(proof.ASK_DIR)


# ---- 받을 수 있나 ----------------------------------------------------------------

def refusal(conn):
    """지금 확인자를 못 띄우는 까닭 `(코드, 글)`, 띄울 수 있으면 None."""
    if driver.missing(driver.API):
        return 404, NOT_HERE
    tail = "독립 확인 없이 마치고 리포트에 「독립 확인 없음」으로 남긴다"
    if driver.CLAUDE not in driver.enabled(conn):
        return 409, f"설정 「쓸 구동기」 가 Claude 를 켜지 않아 확인자를 못 띄운다. {tail}"
    if not config.CLAUDE_RUN_LOCAL:
        return 409, f"이 관제소는 Claude 를 다른 PC 에서 띄워 확인자의 기록을 못 읽는다. {tail}"
    if not shutil.which(os.path.expanduser(config.CLAUDE_BIN)):
        return 409, f"이 PC 에 Claude 가 없어 확인자를 못 띄운다. {tail}"
    return None


def _hidden(text):
    """화면에 안 보이거나 차례를 바꿔 보이는 글자의 이름, 없으면 빈 글. 사람이 읽은 글과 확인자가 받는 글이 같아야 한다."""
    ch = next((c for c in text if c not in "\n\t" and boxreport.unseen(c)), "")
    if not ch:
        return ""
    return f"U+{ord(ch):04X} {unicodedata.name(ch, '')}".strip() + (", 이모지에 딸려 오니 이모지를 뺀다" if ch == "\ufe0f" else "")


def read_doc(raw):
    """상자가 보낸 JSON → `{"request", "items", "widths"?}`. 모르는 칸, `proof` 의 규칙에 어긋난 것, 안 보이는 글자, 너무 긴 것은 `Refused`."""
    try:
        doc = json.loads(raw)
    except (ValueError, RecursionError) as e:
        raise Refused(400, "본문이 JSON 이 아니다") from e
    if not isinstance(doc, dict):
        raise Refused(400, "본문은 JSON 객체여야 한다")
    if extra := sorted(set(doc) - {"request", "items", "widths"}):
        raise Refused(400, f"모르는 칸이다: {', '.join(extra)[:80]} — request, items, widths 만 받는다")
    try:
        proof.validate_ask(doc)
    except proof.ProofError as e:
        raise Refused(400, "\n".join(e.errors)[:2000]) from e
    if len(doc["items"]) > ITEMS_MAX:
        raise Refused(400, f"항목은 {ITEMS_MAX}개까지다")
    if why := _hidden(doc["request"]):
        raise Refused(400, f"request 에 안 보이는 글자가 있다({why})")
    for it in doc["items"]:
        if extra := sorted(set(it) - set(proof._ITEM_KEYS)):
            raise Refused(400, f"{it['id']}번: 모르는 칸이다: {', '.join(extra)[:80]} — {', '.join(proof._ITEM_KEYS)} 만 받는다")
        for key, val in it.items():
            if isinstance(val, str) and ((why := _hidden(val)) or "\n" in val):      # 줄바꿈이면 발사문의 다른 줄을 흉내 낼 수 있다
                raise Refused(400, f"{it['id']}번: {key} 는 한 줄이어야 한다" if not why else f"{it['id']}번: {key} 에 안 보이는 글자가 있다({why})")
    widths = doc.get("widths")
    if widths is not None and not (proof.widths_ok(widths) and len(widths) <= WIDTHS_MAX and max(widths) < 10000):
        raise Refused(400, f"widths 는 폭(양의 정수) {WIDTHS_MAX}개까지의 목록이다")
    out = {"request": doc["request"], "items": [{k: it.get(k) for k in proof._ITEM_KEYS} for it in doc["items"]]}
    return {**out, "widths": widths} if widths else out


def warnings(raw):
    """받은 항목표의 자리(`where`)가 증거 자리를 가리키면 그 경고 줄들 — 확인자가 거기 닿으면 회차 전체가 「독립성 깨짐」이다."""
    return proof.where_warnings(json.loads(raw), root())


# ---- 회차 ------------------------------------------------------------------------

def _read(path):
    d, _err = proof._read_json(path)
    return d if isinstance(d, dict) else None


def _write(path, d):
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".tmp-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
    except BaseException:
        os.unlink(tmp)
        raise


def _ids(conn, iid):
    """이슈의 번호들 — 팀으로 올린 이슈면 올리기 전 번호까지. 회차 폴더는 청할 때의 번호에 남는다."""
    return launchmode._numbers(conn, teampromote.promoted_to(conn, iid) or iid)


def rounds(conn, iid):
    """이 이슈의 회차들, 오래된 것부터 — `ask.json` 에 `dir` 과 `n` 을 더한 사전."""
    out = []
    for i in _ids(conn, iid):
        base = os.path.join(root(), str(i))
        for n in sorted(int(x) for x in (os.listdir(base) if os.path.isdir(base) else ()) if x.isdigit()):
            d = os.path.join(base, str(n))
            if (a := _read(os.path.join(d, "ask.json"))) and isinstance(a.get("did"), int):
                out.append({**a, "dir": d, "n": n})
    return sorted(out, key=lambda r: str(r.get("at") or ""))


def _text(r):
    """그 회차의 지금 발사문, 못 읽으면 빈 글."""
    d = _read(os.path.join(r["dir"], "check", "1", "prompt.json"))
    try:
        return proof.render_prompt(d) if d else ""
    except (KeyError, TypeError, AttributeError):
        return ""


def _launch(r):
    return _read(os.path.join(r["dir"], proof.LAUNCH))


def _booting(run):
    """띄우는 부름이 아직 안 돌아왔나."""
    return bool(run.get("launching")) and _age(run) < BOOT_MAX_S


def _age(run):
    return time.time() - float(run.get("at") or 0)


def _decision(conn, did):
    now = launchmode._current(conn, did)
    return teampromote.moved_decision(conn, now) or tracker.get_decision(conn, now)


def _card(conn, did):
    """(결정 행, 회차) — 확인자 카드가 아니면 (None, None), 이 관제소가 청한 것이 아니면 둘째가 None 이다."""
    d = _decision(conn, did)
    if d is None or not tracker.is_proof_opts(tracker.decision_options(d)):
        return None, None
    for r in reversed(rounds(conn, d["issue_id"])):
        own = _decision(conn, r["did"])
        if own is not None and own["id"] == d["id"]:
            return d, r
    return d, None


# ---- 청하기 ----------------------------------------------------------------------

def ask(conn, iid, raw):
    """항목표를 받아 회차와 카드를 만든다 → (결정 번호, 새로 만들었나). 못 받으면 `Refused`. 커밋한다."""
    if no := refusal(conn):
        raise Refused(*no)
    row = tracker.get(conn, iid)
    if row is None:
        raise Refused(404, "없는 이슈다")
    if row["state"] == "done":
        raise Refused(409, "닫힌 이슈다 — 독립 확인은 열린 이슈에서만 청한다")
    if tracker.is_ask(conn, iid):
        raise Refused(409, "팀원 요청 이슈에서는 독립 확인을 청하지 못한다 — 일하는 이슈에서 청한다")
    doc = read_doc(raw)
    with _LOCK:
        return _ask(conn, iid, doc)


def _ask(conn, iid, doc):
    had = rounds(conn, iid)
    last = had[-1] if had else None
    for old in had:
        _settle_up(conn, old)
    if last is not None:
        if _state(conn, last)[0] == "running":
            raise Refused(409, "확인자가 도는 중이다 — 끝난 뒤 다시 청한다")
        d = _decision(conn, last["did"])
        if d is not None and d["state"] == "open" and _launch(last) is None:
            if _read(os.path.join(last["dir"], "items.json")) == doc and proof.prompt_sum(_text(last)) == last["sum"]:
                return d["id"], False
        _end_late(last["dir"], _launch(last))
    if len(had) >= ROUNDS_MAX:
        raise Refused(409, f"이 이슈에서 청할 수 있는 독립 확인은 {ROUNDS_MAX}번까지다")
    r, text = _new_round(iid, doc)
    try:
        if len(text.encode()) > PROMPT_MAX:
            raise Refused(413, f"발사문이 너무 길다({len(text.encode())}바이트) — {PROMPT_MAX}바이트까지다. 사람이 다 읽고 누르는 글이다")
        did = _raise_card(conn, iid, len(doc["items"]))
        try:
            _write(os.path.join(r, "ask.json"), {"did": did, "sum": proof.prompt_sum(text), "at": tracker._now()})
        except OSError:                 # 회차를 못 찾는 카드는 아무도 못 누른다
            decisions._undo_decision(conn, did)
            raise
    except BaseException:
        shutil.rmtree(r, ignore_errors=True)
        raise
    for old in had:                     # 새 카드가 선 뒤에 옛 카드를 닫는다
        _drop(conn, old)
    return did, True


def _new_round(iid, doc):
    base = os.path.join(root(), str(int(iid)))
    os.makedirs(base, mode=0o700, exist_ok=True)
    n = max((int(x) for x in os.listdir(base) if x.isdigit()), default=0) + 1
    d = os.path.join(base, str(n))
    os.mkdir(d, 0o700)
    _write(os.path.join(d, "items.json"), doc)
    return d, proof.write_round(doc, d, doc.get("widths"))[1]


def _raise_card(conn, iid, n):
    title, options = TITLE.format(n=n), [tracker.PROOF_GO_LABEL, tracker.PROOF_NO_LABEL]
    text = f"{tracker.DECISION_PREFIX} {title} — {WHY} — 1) {options[0]} 2) {options[1]}"
    lid = tracker.add_log(conn, iid, text, src_mid=tracker.src_mid_now())
    return tracker.add_decision(conn, iid, log_id=lid, title=title, body=text, options=options)


def _drop(conn, r, note=_CLOSED_NOTE):
    """답을 기다리던 카드를 닫는다. 띄운 회차의 카드는 안 건드린다."""
    d = _decision(conn, r["did"])
    if d is not None and _launch(r) is None and tracker.set_decision_state(conn, d["id"], "dropped", expect_state="open"):
        tracker.add_log(conn, d["issue_id"], f"[결정] {d['title']} → {note}")


def put_away(conn, did):
    """이슈를 닫으며 열린 카드를 후속으로 넘기는 대신 거둔다 — 회차 폴더와 항목표가 닫는 이슈의 것이라 후속에서는 못 띄운다. 이미 띄웠으면 그
    답을 적되 닫는 이슈의 상자는 안 깨운다."""
    with _LOCK:
        d, r = _card(conn, did)
        if r is not None:
            _settle_up(conn, r, wake=False)
            _drop(conn, r, _CARRY_NOTE)
        elif d is not None and tracker.set_decision_state(conn, d["id"], "dropped", expect_state="open"):
            tracker.add_log(conn, d["issue_id"], f"[결정] {d['title']} → {_CARRY_NOTE}")


# ---- 카드의 지금 ------------------------------------------------------------------

def state(conn, did):
    """화면이 그릴 카드의 지금, 확인자 카드가 아니면 None. `kind` 는 wait·closed·elsewhere 이거나 `outcome` 의 상태(refused·running·done·failed)다.
    `why` 는 못 띄우는 까닭(wait 일 때)이고 `text` 는 지금 발사문이다."""
    d, r = _card(conn, did)
    if d is None:
        return None
    out = {"did": d["id"], "issue_id": d["issue_id"], "title": d["title"], "text": "", "sum": "", "why": "", "got": None,
           "open": d["state"] == "open" and _issue_open(conn, d["issue_id"])}
    if r is None:
        return {**out, "kind": "refused" if d["state"] == "answered" and d["answer_opt"] == 2 else "elsewhere"}
    text = _text(r)
    out.update(text=text, sum=proof.prompt_sum(text))
    if _launch(r) is not None or d["state"] == "answered":
        got = _outcome(conn, r)
        return {**out, "kind": got["state"], "got": got}
    if not out["open"]:
        return {**out, "kind": "closed"}
    return {**out, "kind": "wait", "why": (refusal(conn) or (0, ""))[1]}


def _issue_open(conn, iid):
    row = tracker.get(conn, iid)
    return row is not None and row["state"] != "done"


# ---- 사람이 하는 일 ----------------------------------------------------------------

def press(conn, did, shown):
    """「확인자 띄우기」 → 갈 카드의 결정 번호. `shown` 은 화면이 보인 발사문의 sha256 이다. 못 띄우면 `Refused`.

    둔 발사문이 카드를 올릴 때와 달라졌으면 아무것도 안 띄우고 지금 글로 새 카드를 올려 그 번호를 낸다."""
    if not tracker.by_hand_now():
        raise Refused(403, HAND_ONLY)
    with _LOCK:
        d, r = _card(conn, did)
        if d is None:
            raise Refused(404, NO_CARD)
        if r is None:
            raise Refused(409, ELSEWHERE)
        if _settle_up(conn, r):
            return d["id"]
        if _launch(r) is not None:
            raise Refused(409, UP)
        if d["state"] != "open" or not _issue_open(conn, d["issue_id"]):
            raise Refused(409, CLOSED)
        text = _text(r)
        now = proof.prompt_sum(text)
        if now != r["sum"]:
            return _again(conn, d, r)
        if shown != now:
            raise Refused(409, "보던 발사문이 지금 것과 다르다 — 다시 읽고 누른다")
        if no := refusal(conn):
            raise Refused(*no)
        _start(conn, d["issue_id"], r, text, now)
        _settle_up(conn, r)
    return d["id"]


def _again(conn, d, r):
    """둔 글이 바뀐 회차를 닫고, 지금 둔 항목표로 새 회차와 카드를 만든다 → 새 결정 번호."""
    p = _read(os.path.join(r["dir"], "check", "1", "prompt.json")) or {}
    try:
        doc = read_doc(json.dumps({k: p[k] for k in ("request", "items", "widths") if k in p}))
        did, _new = _ask(conn, d["issue_id"], doc)
    except Refused as e:
        _drop(conn, r)
        raise Refused(409, f"발사문이 카드를 올린 뒤 바뀌어 띄우지 않았다. 새 카드도 못 올렸다 — {e}") from e
    return did


def _start(conn, iid, r, text, digest):
    """발사문 그대로 한 번 띄운다. 띄우기 앞에 `launch.json` 을 먼저 세운다 — 두 창이 함께 눌러도 하나만 지난다."""
    sid, seq = str(uuid.uuid4()), int(time.time())
    at = os.path.join(r["dir"], proof.LAUNCH)
    note = {"sid": sid, "n": 1, "sum": digest, "at": time.time(), "log": wdhome.path(f"once-{claude_run.session_name(seq, text)}.log")}
    try:
        with open(at, "x", encoding="utf-8") as f:
            json.dump({**note, "launching": True}, f, ensure_ascii=False, indent=1)
    except FileExistsError:
        raise Refused(409, UP) from None
    own = os.path.join(r["dir"], "check", "1")
    # 가두지 않는다(`shut`, 결정 20882.1) — 아무 명령이나 돌려 보는 것이 일이라 규칙이 막을 것이 없다. 사람이 발사문을 다 읽고 누른다
    try:
        with driver.requiring(driver.CLAUDE):
            res = dispatch.run_claude(
                prompt_pieces.protect(text), seq, cwd=repos.launch_cwd_open(None, repo=repos.NO_REPO), model=MODEL, once=True, display=f"#{iid} 독립 확인",
                effort=EFFORT, skip_perms=bool(defaults.get(conn, "launch.skip_perms")), issue_id=iid, pc=dispatch.CONSOLE_PC,
                allow=[f"Read(/{own}/**)", f"Edit(/{own}/**)", f"Bash({proof.CAPTURE_CMD}:*)"], agent=AGENT, sid=sid)
        why = "" if res[1] == 0 else str(res[2]).removeprefix("refused: ")[:300]
        up = res[1] == 0
    except dispatch.subprocess.TimeoutExpired:
        up = True                       # 떴는지 모른다 — 자물쇠를 두고 `outcome` 이 가른다
    except Exception as e:  # noqa: BLE001 — 까닭을 화면에 말하고 카드를 남긴다
        up, why = _alive(sid), str(e) or type(e).__name__       # 뜬 뒤에 진 것이면 띄운 것이다
        print(f"[proofask] 확인자를 띄우다 졌다: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
    if not up:
        os.unlink(at)
        raise Refused(409, f"띄우지 못했다 — {why}")
    try:
        _write(at, {**note, "at": time.time()})
    except OSError as e:                # `launching` 은 `BOOT_MAX_S` 뒤에 저절로 풀린다
        print(f"[proofask] 띄운 때를 못 적었다: {e}", file=sys.stderr, flush=True)


def decline(conn, did):
    """「안 띄운다」 → 결정 번호. 두 번 눌러도 답은 하나다."""
    if not tracker.by_hand_now():
        raise Refused(403, HAND_ONLY)
    with _LOCK:
        d, r = _card(conn, did)
        if d is None:
            raise Refused(404, NO_CARD)
        if r is not None and _launch(r) is not None:
            _settle_up(conn, r)
            raise Refused(409, UP)
        if d["state"] == "answered" and d["answer_opt"] == 2:
            return d["id"]
        if d["state"] != "open" or not _issue_open(conn, d["issue_id"]):
            raise Refused(409, CLOSED)
        _settle(conn, d, 2, tracker.PROOF_OUT)
    return d["id"]


def _settle(conn, d, opt, text, wake=True):
    """카드에 답을 적고 상자를 깨운다 → 적었나. 다른 쪽이 먼저 적었으면 깨우는 것도 그쪽이다."""
    if not decisions._save_answer(conn, d, opt, text, by="user", expect_state="open"):
        return False
    if wake:
        decisions.after_answer(conn, d, opt, "user")
    return True


def _settle_up(conn, r, wake=True):
    """띄운 회차의 카드가 아직 열려 있으면 「띄웠다」로 닫는다 → 닫았나. 누른 뒤 콘솔이 다시 뜨거나 DB 가 잠기면 답 없이 띄운 것만 남는다.
    지금도 못 적으면 다음에 본 쪽이나 tick(`sweep`)이 적는다."""
    try:
        d = _decision(conn, r["did"]) if _launch(r) is not None else None
        return d is not None and d["state"] == "open" and _settle(conn, d, 1, f"{tracker.PROOF_IN} — 끝나면 판정이 리포트의 셈에 든다", wake)
    except sqlite3.Error as e:
        if conn.in_transaction:
            conn.rollback()
        print(f"[proofask] 띄운 카드에 답을 못 적었다({r['did']}): {e}", file=sys.stderr, flush=True)
        return False


# ---- 결과 ------------------------------------------------------------------------

def outcome(conn, iid):
    """이 이슈의 마지막 회차 — 관제소가 상자 밖에 둔 것만 읽는다. 청한 적이 없으면 None.

    `{"state", "reason", "n", "did", "at", "dir", "counts", "items", "missing", "sum"}`. `state` 는 asked(사람을 기다린다)·refused(안 띄운다)·
    running·done·failed(뜨지 못했거나 출처 확인에 걸렸다)다. `counts` 는 `{"total", "done", "not_done", "unverified"}` 이고 done 이 아닌
    상태에서는 total 만 0 이 아니다. `items` 는 항목마다 `{"id", "ask", "kind", "verdict", "why", "saw", "reason", "before", "after"}` 이고
    `verdict` 는 출처와 증거를 본 뒤의 값(done·not_done·unverified, 판정이 없으면 None), 뒤 둘은 확인자가 남긴 파일의 절대경로다. `sum` 은 확인받은
    항목표의 sha256(`proof.ask_sum`)이다."""
    had = rounds(conn, iid)
    return _outcome(conn, had[-1]) if had else None


def _outcome(conn, r):
    name, why, got = _state(conn, r)
    doc = _read(os.path.join(r["dir"], "items.json")) or {}
    own, by = os.path.join(r["dir"], "check", "1"), {e.get("id"): e for e in got.get("items") or []}
    items = []
    for it in doc.get("items") or []:
        e = by.get(it["id"], {})
        items.append({**{k: it[k] for k in ("id", "ask", "kind")}, **{k: e.get(k) for k in ("verdict", "why", "saw", "reason")},
                      **{side: proof._abs_files(own, e.get(side)) for side in ("before", "after")}})
    count = {"total": len(items), **{v: sum(i["verdict"] == v for i in items) for v in proof.VERDICTS}}
    return {"state": name, "reason": why, "n": r["n"], "did": r["did"], "at": r["at"], "dir": r["dir"], "counts": count, "items": items,
            "missing": got.get("missing") or [], "sum": proof.ask_sum(doc) if doc else ""}


CAPTURES_MAX = 40               # 상자에 주는 캡처의 장수와 바이트
CAPTURE_BYTES, CAPTURES_BYTES = 6 * 1024 * 1024, 24 * 1024 * 1024
NOT_YOURS = "이 이슈에 묶인 세션이 아니다"
NO_ROUND = "독립 확인을 청한 적이 없다"


def _bound(conn, iid, id8):
    import sessguard    # 함수 안 — 화면만 여는 길에 안 싣는다
    return bool(id8) and any(r["issue_id"] == iid and r["origin"] in sessguard.BOUND_ORIGINS for r in tracker.issues_of_session(conn, id8))


def _picture(path):
    """그림 파일의 (형식, 바이트). 그림이 아니거나 링크이거나 너무 크면 None. 확인자가 돌린 명령도 그 폴더에 쓴다."""
    import sessionchat  # 함수 안 — 화면 모듈까지 싣는다
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
        with os.fdopen(fd, "rb") as f:
            if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
                return None
            data = f.read(CAPTURE_BYTES + 1)
    except OSError:
        return None
    kind = sessionchat.sniff(data)
    return (kind, data) if kind in sessionchat.RASTER_TYPES and len(data) <= CAPTURE_BYTES else None


def _pictures(got):
    """`outcome` 의 캡처 → ({이름: (경로, 형식)}, 뺀 수). 이름은 관제소가 짓는다. 그림이 아닌 증거(명령 출력)는 세지 않는다."""
    out, lost, room = {}, 0, CAPTURES_BYTES
    for it in got["items"]:
        for side in ("before", "after"):
            k = 0
            for p in it[side]:
                if proof.evidence_type(p) != "image":
                    continue
                k, pic = k + 1, _picture(p)
                if pic is None or len(out) >= CAPTURES_MAX or len(pic[1]) > room:
                    lost += 1
                    continue
                room -= len(pic[1])
                out[f"{it['id']}-{side}-{k}.{pic[0]}"] = (p, pic[0])
    return out, lost


def told(conn, iid, id8):
    """상자에 줄 마지막 회차 — `outcome` 에서 상자 밖의 경로를 빼고 캡처를 이름으로 바꾼 것. `lost` 는 못 주는 캡처의 수다."""
    if not _bound(conn, iid, id8):
        raise Refused(403, NOT_YOURS)
    got = outcome(conn, iid)
    if got is None:
        raise Refused(404, NO_ROUND)
    pics, lost = _pictures(got)
    names = [{**it, **{side: [n for n in pics if n.startswith(f"{it['id']}-{side}-")] for side in ("before", "after")}} for it in got["items"]]
    return {**{k: v for k, v in got.items() if k not in ("dir", "did")}, "items": names, "lost": lost}


def picture(conn, iid, id8, n, name):
    """`told` 가 말한 캡처 하나의 (형식, 바이트)."""
    if not _bound(conn, iid, id8):
        raise Refused(403, NOT_YOURS)
    r = next((r for r in reversed(rounds(conn, iid)) if r["n"] == n), None)      # 올리기 전 번호에도 같은 회차가 있을 수 있다. `told` 는 마지막 것이다
    at = _pictures(_outcome(conn, r))[0].get(name) if r else None
    pic = _picture(at[0]) if at else None
    if pic is None:
        raise Refused(404, "없는 캡처다")
    return pic


def _state(conn, r):
    """그 회차의 (상태, 까닭, 판정 사전)."""
    run = _launch(r)
    if run is None:
        d = _decision(conn, r["did"])
        if d is not None and d["state"] == "open":
            return "asked", "", {}
        said = d is not None and d["state"] == "answered" and d["answer_opt"] == 2
        return "refused", "사람이 안 띄우기로 했다" if said else "카드가 닫혀 띄우지 않았다", {}
    kept = os.path.join(r["dir"], "verdict.json")
    got = _read(kept)
    if got is None or got.get("state") not in ("done", "failed"):
        age, alive = _age(run), _alive(run.get("sid"))
        if age < START_S or _booting(run) or alive and age <= RUN_MAX_S:
            return "running", "", {}
        if alive:
            got = _overdue(r, run)
        else:
            got = _judge(r, run)
            _keep(r, got)
    return got["state"], got.get("reason") or "", got


def _keep(r, got):
    try:
        _write(os.path.join(r["dir"], "verdict.json"), got)
    except OSError as e:                # 다음에 다시 잰다
        print(f"[proofask] 판정을 못 적었다: {e}", file=sys.stderr, flush=True)


def _overdue(r, run):
    """시한을 넘긴 확인자를 끝내고 그 회차를 「확인 못 함」으로 적는다 → 판정 사전."""
    _end(run.get("sid"))
    got = {"state": "failed", "reason": OVERDUE}
    _keep(r, got)
    return got


def _end_late(d, run):
    """「확인 못 함」으로 적은 회차의 확인자가 살아 있으면 끝낸다 → 끝냈나. 늦게 뜬 것이다 — 결과를 아무도 안 세고 새 회차와 겹친다. 오래된 회차는
    이미 여러 번 봤으니 다시 안 본다."""
    if run is None or _age(run) > 2 * RUN_MAX_S or (_read(os.path.join(d, "verdict.json")) or {}).get("state") != "failed" or not _alive(run.get("sid")):
        return False
    _end(run.get("sid"))
    return True


def sweep():
    """시한 지난 확인자와 늦게 뜬 확인자를 끝내고 → 끝낸 수(tick 이 부른다), 띄우고도 열려 있는 카드에 답을 적는다. 아무도 결과를 안 물어도 되어야
    한다. DB 는 띄운 회차가 있을 때만 연다."""
    n, runs = 0, [(d, run) for d in glob.glob(os.path.join(glob.escape(root()), "*", "*")) if (run := _launch({"dir": d}))]
    for d, run in runs:
        if os.path.exists(os.path.join(d, "verdict.json")):
            n += _end_late(d, run)
        elif _age(run) > RUN_MAX_S and _alive(run.get("sid")):
            _overdue({"dir": d}, run)
            n += 1
    if runs:
        with contextlib.closing(tracker.connect()) as conn:
            for row in conn.execute("SELECT id, options FROM issue_decision WHERE state='open'").fetchall():
                r = _card(conn, row["id"])[1] if tracker.is_proof_opts(tracker.decision_options(row)) else None
                run = _launch(r) if r is not None else None
                if run is not None and not _booting(run):       # 띄우는 중이면 그 콘솔이 적는다
                    _settle_up(conn, r)
    return n


def _judge(r, run):
    """끝난 회차의 판정 — 출처 확인(`proof.provenance`)과 항목마다의 증거 규칙(`proof._checker_view`)을 리포트와 같은 함수로 잰다."""
    rnd, prov = proof.load_round(r["dir"], 1), proof.provenance(r["dir"], 1)
    if not prov["ok"]:
        tail = _last_line(run.get("log")) if rnd["result"] is None else ""
        return {"state": "failed", "reason": prov["reason"] + (f" — {tail}" if tail else "")}
    items, own = [], os.path.realpath(rnd["dir"])
    for it in (_read(os.path.join(r["dir"], "items.json")) or {}).get("items") or []:
        verdict, view = proof._checker_view(it, rnd, prov)
        items.append({"id": it["id"], "verdict": verdict, **{k: view[k] for k in ("why", "saw", "reason")},
                      **{side: [os.path.relpath(p, own) for p in view[side]] for side in ("before", "after")}})
    return {"state": "done", "reason": "", "items": items, "missing": [m for m in rnd["result"].get("missing") or [] if proof._text(m)]}


def _last_line(path):
    try:
        with open(path or "", encoding="utf-8", errors="replace") as f:
            return (f.read()[-2000:].strip().splitlines() or [""])[-1][:200]
    except OSError:
        return ""


_PID = re.compile(r"[0-9]+")


def _pids(sid):
    """그 번호로 띄운 이 PC 의 프로세스들. 래퍼와 Claude 가 `--session-id <번호>` 로 떠 있다."""
    if not sid:
        return
    want = (b"--session-id", str(sid).encode())
    for pid in filter(_PID.fullmatch, os.listdir("/proc")):
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                args = f.read().split(b"\0")
        except OSError:
            continue
        if want in zip(args, args[1:]):
            yield int(pid)


def _alive(sid):
    return any(_pids(sid))


def _end(sid):
    """그 번호의 프로세스만 끝낸다. 래퍼가 `setsid` 로 띄운 무리의 우두머리면 무리째라, 확인자가 돌리던 명령도 함께 끝난다."""
    for pid in list(_pids(sid)):
        try:
            if os.getpgid(pid) == pid:
                os.killpg(pid, signal.SIGKILL)
            else:
                os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        except OSError as e:
            print(f"[proofask] 확인자를 못 끝냈다(pid {pid}): {e}", file=sys.stderr, flush=True)
