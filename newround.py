"""이어 띄울 수 없는 대화에서 보낸 글이 새 회차를 띄운다(이슈 #20808).

대화 화면에서 쓴 글은 받는 세션에 간다 — 살아 있으면 소켓으로, 꺼졌으면 이어 띄워서. 이어 띄울 수 없는 세션도 있다: 작업 폴더(워크트리)가
머지 뒤 지워졌거나, 기록 파일이 없거나(보관 기간이 지나 지워졌다), 닫힌 이슈가 세션을 띄운 적이 없다. 예전에는 글 칸을 잠그고 이슈 정보 화면의 띄우기 자리로
가는 링크를 두었는데, 닫힌 이슈의 그 자리에는 단추가 없어 눌러도 아무 일이 없었다. 이제 글 칸은 열려 있고, 보내면 새 회차가 떠서 그 글부터 읽는다.

판정은 `need` 하나다 — 화면(`talkview`)과 보내기(`sessionchat._send`)가 같이 쓴다. 단계 행·받아 둔 글·실패 줄·콘솔 재기동 복구는 「새 세션으로
넘어가기」(`forcerelay`)의 것을 그대로 쓴다: 끌 옛 세션이 없는 넘기기(행 detail 의 `round`)다. 이슈 상태는 사람이 누른 띄우기의 규칙대로 바뀐다
(`issues._mark_doing` — 닫힌 이슈는 진행이 된다)."""
import os
import re
from typing import NamedTuple

import config
import coord
import driver
import forcerelay
import issues
import pcmark
import secretary
import secretary_ledger
import sessguard
import sessionchat
import sessionwake
import tracker
import transcript

NO_FOLDER = "작업 폴더가 지워져"
NO_RECORD = "대화 기록의 보관 기간이 지나"      # 지났다고 말할 수 있을 때만(`talkflow._mark_past`, 이슈 #20914)
LOST_RECORD = "대화 기록 파일을 찾지 못해"
CANT = "{n}회차는 {why} 이어 띄울 수 없다"
NEVER = "이 이슈는 세션을 띄운 적이 없다"
WILL = "보내면 {n}회차가 새로 뜬다"
WILL_OPEN = "보내면 {n}회차가 새로 뜨고 이슈가 진행으로 바뀐다"
PH = "보내면 {n}회차를 띄운다"
# 새 회차를 못 띄우는 까닭 — 다음에 누를 것까지 말한다
SHUT_LIVE = "지금 켜져 있는 세션이 따로 있다 — 받는 세션을 그 회차로 바꾼다"
SHUT_COORD = "조정 이슈는 대화에서 새 회차를 띄우지 않는다 — 이슈 정보의 「옵션 바꿔 띄우기」(폰은 ＋의 「더 보기」 안)에서 이슈 조정자를 부른다"
SHUT_SEC = "끝난 조수 대화다 — 새 부탁은 지금 조수에게 보낸다"
SHUT_SEC_OPEN = f"「{secretary.START_TITLE}」을 누르면 이 대화에 새 세션이 뜬다"      # 그 단추는 잠긴 보내기 자리에 선다(`Need.start`, 이슈 #20914)
SHUT_SEC_OTHER = "이 저장소의 조수는 #{n} 이다 — 새 부탁은 그 조수에게 보낸다"
SHUT_ASK = "팀원 요청의 대화다 — 물음은 요청 카드에서 답한다"
SHUT_IDEA = "아직 이슈가 아닌 조각이다 — 인박스에서 이슈로 올린 뒤 띄운다"
SHUT_MOVE = "팀 콘솔로 옮기는 중인 이슈다 — 옮긴 뒤 팀 이슈에서 보낸다"
AUDIT = "[새 회차]"


class Need(NamedTuple):
    """새 회차가 받아야 하는 대화 — `why` 는 받는 세션을 이어 띄울 수 없는 까닭 한 문장, `n` 은 뜰 회차, `shut` 은 지금 새 회차도 못 띄우는
    까닭(띄울 수 있으면 빈 글), `done` 은 닫힌 이슈인가."""
    why: str
    n_old: int
    n: int
    shut: str
    done: bool

    @property
    def start(self):
        """잠긴 자리에 「조수 시작」 단추를 세우나 — 세션만 꺼진 열린 조수다."""
        return self.shut == SHUT_SEC_OPEN

    def note(self):
        """글 칸 위 한 줄."""
        return f"{self.why}. " + (self.shut or (WILL_OPEN if self.done else WILL).format(n=self.n))


def folder_gone(sid):
    """꺼진 이 PC 세션의 작업 폴더가 지워졌나 — 이어 띄우기(`sessionchat._resolve`)가 그 까닭으로 거절할 세션이다. 폴더를 모르면 아니다."""
    cwd = transcript.start_cwd(sid)
    return bool(cwd) and not os.path.isdir(cwd)


_CD_FAIL = re.compile(r"\bcd: ")           # `bin/subexec-claude-run` 의 `cd "$CWD"` 가 진 줄 — 뒤의 말은 그 PC 의 언어를 따른다


def far_folder_gone(conn, iid, sid):
    """다른 PC 에서 돈 세션의 폴더가 지워졌나 — 여기서는 그 PC 의 폴더를 못 보니, 마지막으로 보낸 글의 이어 띄우기가 폴더에 못 들어가 졌으면 그렇다고 본다."""
    last = (tracker.session_chats(conn, iid, sid, limit=1) or [None])[-1] if sid else None
    return bool(last) and last["state"] == "failed" and last["mode"] == "resume" and bool(_CD_FAIL.search(last["reason"] or ""))


def why_of(conn, iid, th):
    """그 실(`talkflow.threads` 의 한 행)의 꺼진 세션을 이어 띄울 수 없는 까닭, 이어 띄울 수 있거나 닿지 않는 PC 의 것이면 빈 글(그 까닭은 `away` 가 말한다)."""
    pc = (th.get("row") or {}).get("pc") or sessguard.home_pc(th["sid"], th["bg"])
    if pc and sessguard.away_why(pc):
        return ""
    if not th["path"]:
        return "" if th.get("grace") else NO_RECORD if th.get("past") else LOST_RECORD
    return NO_FOLDER if (far_folder_gone(conn, iid, th["sid"]) if pc else folder_gone(th["sid"])) else ""


def need(conn, iid, issue, th, *, threads, registry):
    """보낸 글을 새 회차가 받아야 하면 `Need`, 받는 세션이 받을 수 있거나 아직 모르면 None. `th` 는 받는 세션의 실(없으면 None), `registry` 는
    등록부 행(못 읽었으면 None — 산 세션을 모르니 판정하지 않는다). 읽기만 한다."""
    if registry is None or not issue or tracker.is_chat(issue) or tracker.relay_active(conn, iid) or secretary_ledger.is_temp(issue):
        return None
    done = issue["state"] == "done"
    if th is None and not done:
        return None                        # 띄운 적 없는 열린 이슈 — 이슈 정보의 띄우기 자리에 단추가 있다
    n_old = int(th["n"]) if th else 0
    if th is not None:
        if sessionchat._reg_of(registry, th["sid"], th["bg"]) or th["sid"] and sessionwake.running(th["sid"]):
            return None
        if any(ls["new_bg"] and ls["new_bg"] == th["bg"] for ls in tracker.leases_open(conn, iid)):
            return None                    # 막 뜨는 새 세대다
        try:
            why = why_of(conn, iid, th)
        except sessguard.RegistryError:
            return None
        if not why:
            return None
        why = CANT.format(n=n_old, why=why)
    else:
        why = NEVER
    return Need(why, n_old, len(threads or ()) + 1, _shut(conn, iid, issue, registry), done)


def _shut(conn, iid, issue, registry):
    if sessguard.live_bound(conn, iid, registry):
        return SHUT_LIVE
    if coord.is_coord(issue):
        return SHUT_COORD
    if secretary_ledger.is_secretary(issue):
        if issue["state"] == "done":
            return SHUT_SEC
        now = secretary.find_open(conn, secretary.key_of(issue))
        return SHUT_SEC_OPEN if now is None or now["id"] == iid else SHUT_SEC_OTHER.format(n=now["id"])
    if issue.get("kind") == "idea":
        return SHUT_IDEA
    if tracker.is_ask(conn, iid):
        return SHUT_ASK
    if issues._migrate_hold_line(issue):
        return SHUT_MOVE
    try:
        pc = sessguard.launch_pc(conn, iid) if pcmark.far() else ""
    except sessguard.RegistryError as e:
        return str(e)
    return pcmark.talk_why(pc) or driver.refusal(conn, iid)


def of_send(conn, iid, sid, *, agents, registry=None):
    """보내기가 묻는 `need` — 받는 세션 `sid`(빈 글이면 이 이슈에 세션이 없다). 이 이슈의 세션이 아니면 None."""
    import talkflow                        # 늦은 import — talkflow 가 sessionchat 을 싣는다
    try:
        rows = (registry or sessguard.registry_rows)()
    except sessguard.RegistryError:
        return None
    ths = talkflow.threads(conn, iid, agents=agents, registry=rows)
    th = next((t for t in reversed(ths) if sid and t["sid"] == sid), None)
    if th is None and ths:
        if sid:
            return None
        th = ths[-1]                       # 세션 번호를 끝내 못 찾은 지난 회차 — 화면도 빈 번호로 보낸다
    return need(conn, iid, tracker.get(conn, iid), th, threads=ths, registry=rows)


def send(conn, iid, nd, *, text, ok_imgs, ok_files, old, now, reuse=(), resend_of=None, once="", spawn=None, mid=""):
    """글을 받아 두고 새 회차를 띄우는 일을 건다 → (코드, 응답). 못 띄울 까닭이 있으면 아무것도 쓰지 않고 409 로 그 까닭을 말한다. 뜨는 데 수십 초가
    걸려 곧바로 답하고, 뒤는 대화 화면의 지금 줄(「n회차 뜨는 중」, 실패면 까닭과 「다시 띄우기」)이 말한다."""
    mid = mid or sessionchat.new_mid()

    def park():
        return forcerelay.park_send(conn, iid, mid, text, ok_imgs, ok_files, old, now, reuse, resend_of=resend_of, once=once)
    if nd.shut:
        return 409, {"error": nd.shut, "code": "round"}
    if issues.launching(iid):
        return park()                      # 다른 누름이 이 이슈를 띄우는 중이다 — 뜬 세션이 받아 둔 글을 집는다(`issues._adopt_parked`)
    v = sessguard.check_start(conn, iid, there=None)
    if not v.ok and tracker.relay_active(conn, iid):
        return park()                      # 앞서 보낸 글이 그새 새 회차를 띄우고 있다
    if not v.ok:
        return 409, {"error": f"새 회차를 띄우지 못한다 — {v.reason}", "code": "round"}
    try:
        fids = sessionchat._attach(conn, iid, mid, text, ok_imgs, ok_files, old, now, reuse=reuse, say=False)[0]
    except sessionchat._SAVE_ERRORS as e:
        return sessionchat._save_fail(e)
    cid = tracker.park_chat(conn, iid, mid, text, fids, kind="first", resend_of=resend_of, once=once)
    begin(conn, iid, nd.n_old, nd.n, spawn=spawn)
    return 200, {"ok": True, "state": "held", "mid": mid, "chat_id": cid, "parked": 1, "round": nd.n}


def begin(conn, iid, n_old, n, *, spawn=None):
    """새 회차를 띄우는 일을 건다 → 걸었나. 이미 띄우는 중이면 그 일이 받아 둔 글까지 넘기니 False 다. 일을 못 걸면 실패 줄로 남긴다 — 받아 둔 글은
    그대로라 「다시 띄우기」나 다음 글이 이어받는다."""
    rid = tracker.relay_begin(conn, iid, {"round": 1, "olds": [], "n_old": n_old, "n_new": n, "user": tracker.src_user_now()})
    if rid is None:
        return False
    tracker.relay_set(conn, rid, "launching")          # 끄기 단계가 없다 — 지금 줄이 처음부터 「n회차 뜨는 중」이다
    try:
        (spawn or forcerelay._spawn)(rid)
    except Exception as e:  # noqa: BLE001 — 글은 받아 뒀다. 까닭은 지금 줄이 말한다
        _fail(conn, iid, rid, forcerelay._why(e))
        return False
    return True


def retry(conn, iid):
    """새 회차 띄우기가 실패한 채면 다시 건다 → 걸었나(이미 걸려 있으면 그것도 참), 실패한 것이 없으면 None."""
    if tracker.relay_active(conn, iid):
        return True
    fr = forcerelay.stage_of(conn, iid)
    if not fr or not fr.get("round") or fr["st"] != "failed":
        return None
    n = len(tracker.sessions_for(conn, iid))
    return begin(conn, iid, n, n + 1)


def _fail(conn, iid, rid, why):
    if tracker.relay_set(conn, rid, "failed", fail="launch", why=why):
        tracker.add_log(conn, iid, f"{AUDIT} 못 띄웠다 — {why}")


def note(conn, iid, issue):
    """발사문 끝에 붙는 절 — 이 회차가 왜 떴고 무엇부터 하나. 이슈 본문의 지침이 「처리하고 닫아라」라, 안 적으면 끝난 일을 처음부터 다시 한다."""
    rows = [r for r in tracker.sessions_for(conn, iid) if r.get("bg_id") or r.get("claude_sid")]
    sid = next((s for s, _r in sessionchat.issue_sids(rows, None)), "")
    end = str(issue.get("done_at") or "")[:16].replace("T", " ")
    state = f"이 이슈는 {end} 에 닫혔고 위 본문의 일은 그때 끝났다. " if issue["state"] == "done" else ""
    more = f"\n- 앞 회차의 대화는 `{config.CLI_BIN}/session-tail {sid}` 로 읽는다." if sid and transcript.path_for(sid) else ""
    back = ("\n- 그 글이 바란 것이 끝나면 `issue-close` 로 다시 닫는다. 답만 바란 글이면 답을 쓰고 닫되, 사람이 이어 물을 수 있으니 `--keep-session` 을 단다."
            if issue["state"] == "done" else "")
    return ("\n\n## 이번 회차가 뜬 까닭\n"
            f"사람이 대화 화면에서 글을 보내 이번 회차가 떴다. {state}위 지침보다 그 글이 먼저다.\n"
            "- 그 글은 곧 「[관제소 이슈 #… 대화 …]」 머리로 따로 온다. 오기 전에는 이슈 기록만 읽고 본문의 일을 다시 시작하지 않는다.\n"
            "- 앞 회차의 작업 폴더는 지워졌을 수 있다. 고칠 일이면 새 워크트리에서 한다." + more + back)


def run(conn, row, deps):
    """새 회차 띄우기 한 번(`forcerelay._run` 이 `round` 행을 넘긴다) → `done`·`failed`. 띄우고, 등록부에 서기를 기다려, 받아 둔 글을 넘긴다."""
    rid, iid = row["id"], int(row["issue_id"])
    try:
        if not tracker.parked_chats(conn, iid):          # 띄우기 앞에 되돌렸다 — 받을 글이 없는 회차를 띄우지 않는다
            tracker.relay_set(conn, rid, "done")
            return "done"
        issue = tracker.get(conn, iid)
        opts = issues.manual_launch_opts(conn, iid, issue, carry=True)
        # 사람이 누른 띄우기와 같은 선점을 지난다 — 이슈 화면의 「띄우기」와 겹쳐도 하나만 뜬다. 진 쪽의 글은 뜬 세션이 받는다
        res = issues._launch_once(conn, iid, issue, opts, issues.session_prompt(issue, opts["mode"]) + note(conn, iid, issue),
                                  relay_ok=True, core=deps.launch)
        if res.kind != "ok" or not res.bg:
            _fail(conn, iid, rid, forcerelay._not_up(conn, iid, forcerelay._first_line(res.reason) or "까닭을 모른다", res.maybe, deps))
            return "failed"
        try:
            hit, sock = forcerelay._wait_registered(res.bg, deps)
        except forcerelay._Fail as f:
            _fail(conn, iid, rid, f.why)
            return "failed"
        n = len(tracker.sessions_for(conn, iid))
        sid = hit.get("sid") or ""
        forcerelay.deliver(conn, iid, sid=sid, sock=sock, post=deps.post, n_new=n)
        tracker.relay_set(conn, rid, "done", new_bg=res.bg, new_sid=sid)
        forcerelay.deliver(conn, iid, sid=sid, sock=sock, post=deps.post, n_new=n)      # 끝을 적는 사이에 온 글
        return "done"
    except Exception as e:
        _fail(conn, iid, rid, forcerelay._why(e))
        raise
