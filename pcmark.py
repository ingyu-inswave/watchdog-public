"""화면이 「이 세션은 어느 PC 의 것인가」를 말하는 꼴(이슈 #20676) — 이름 표지, 닿지 않는 PC 의 「모름」 글, 잠근 조작 곁의 까닭.

다른 PC 의 거울이 없으면 아무 글도 안 낸다. 이 PC 의 세션과 자기 자신의 거울(`mirror.LOOP`)에는 이름이 없다. 닿는 PC 의 세션은 이 PC 의 것과 같이
쓴다 — 닿나는 `sessguard.away_why` 하나로 잰다. DB 를 안 연다(`where` 만 받은 연결로 읽는다).

관제소 PC 의 이름은 따로다(이슈 #20908) — `where` 가 등록부의 이름과 사람의 설정 셋을 함께 주고, 대화와 이슈 목록이 그것으로 「여기서 돈다」를 말한다."""
import datetime as dt
from typing import NamedTuple

import mirror
import sessguard
import ui

UNKNOWN = "모름"
LAST = "마지막 값"
NEVER = "받은 값이 없다"
BACK = "다시 닿으면 풀린다"


def _ago(age):
    """「12초째」·「3분째」."""
    import sessionlist          # 함수 안 — 그쪽이 이 모듈을 싣는다
    return f"{int(age)}초째" if age < 60 else sessionlist.dur_text(int(age) // 60) + "째"


def _ga(pc):
    import repo_state           # 함수 안 — 조사 도우미만 쓴다
    return repo_state.josa(pc, "이", "가")


def _age(got):
    """마지막으로 들은 지 몇 초인가, 들은 적이 없으면 None. 앞날인 파일은 0 이다."""
    return None if got.age is None or got.rows is None else max(0, got.age)


def lost_text(pc):
    """모르는 PC 면 「w1 이 3분째 닿지 않는다 · 마지막 값」, 닿으면 빈 글."""
    got = mirror.live(pc)
    if not got.lost:
        return ""
    age = _age(got)
    return f"{_ga(pc)} 닿지 않는다 · {NEVER}" if age is None else f"{_ga(pc)} {_ago(age)} 닿지 않는다 · {LAST}"


def lost_short(pc):
    """폰 한 줄에 서는 짧은 꼴 「w1 3분째 안 닿음」, 닿으면 빈 글."""
    got = mirror.live(pc)
    if not got.lost:
        return ""
    age = _age(got)
    return f"{pc} 안 닿음" if age is None else f"{pc} {_ago(age)} 안 닿음"


def lost_home(repo):
    """그 저장소의 집이 모르는 작업자 PC 면 `lost_text`, 닿거나 집이 이 PC 면 빈 글 — 거기서 도는 머지를 「도는 중」이라 할 수 있나."""
    import config
    home = (config.MERGE_REPOS.get(repo) or {}).get("home")
    return lost_text(home) if home else ""


def lost_pcs():
    """모르는 PC 의 이름들(차례대로, 자기 자신의 거울은 뺀다). 거울을 못 훑으면 `["?"]` — 이름이 아닌 값 하나로 「바뀌었다」만 알린다. 이 모음이
    바뀔 때만 지어 둔 화면을 다시 짓고 열린 화면을 부른다(`changes.lost_from`, `console._pb_state`)."""
    try:
        return [pc for pc in mirror.lost() if pc != mirror.LOOP]
    except mirror.Unreadable:
        return ["?"]


def lost_line():
    """모르는 PC 를 모두 말하는 한 줄, 없으면 빈 글 — 「w1 이 3분째, w2 가 12초째 닿지 않는다 · 마지막 값」. 거울을 못 훑으면 빈 글이다(등록부
    알림이 말한다)."""
    try:
        pcs = [pc for pc in mirror.lost() if pc != mirror.LOOP]
    except mirror.Unreadable:
        return ""
    heard, never = [], []
    for pc in pcs:
        age = _age(mirror.live(pc))
        (never if age is None else heard).append((pc, age))
    return " · ".join(t for t in (
        ", ".join(f"{_ga(pc)} {_ago(age)}" for pc, age in heard) + f" 닿지 않는다 · {LAST}" if heard else "",
        ", ".join(_ga(pc) for pc, _a in never) + f" 닿지 않는다 · {NEVER}" if never else "") if t)


def tick(pc):
    """끊긴 시간의 눈금, 산 목록은 오는데 길만 닫혔으면 그 까닭 — 닿으면 빈 글. 기다리는 요청의 도장에 들어 열어 둔 화면에서도 「3분째」가 흐르고, 닿고
    끊기는 대로 작성칸이 풀리고 잠긴다."""
    got = mirror.live(pc)
    age = _age(got)
    return sessguard.away_why(pc) if not got.lost else "?" if age is None else f"{int(age) // 10}t" if age < 60 else f"{int(age) // 60}m"


def shut():
    """지금 일을 못 시키는 다른 PC 의 이름들 — 산 세션이 없는 대화의 도장에 든다. 그 화면의 잠금과 「다시 띄우기」는 어느 PC 에 뜰지를 따르고, 그것을 물으면
    도장마다 SQL 이다."""
    try:
        return tuple(pc for pc in mirror.pcs() if pc != mirror.LOOP and sessguard.away_why(pc))
    except mirror.Unreadable:
        return ("?",)


def as_of(pc, now):
    """그 PC 의 값을 잰 때 — 모르는 PC 면 마지막으로 들은 때, 닿거나 이 PC(빈 글)면 `now`. 안 오는 기록으로 「조용함 20분째」를 세지 않는다."""
    got = mirror.live(pc) if pc else None
    age = _age(got) if got is not None and got.lost else None
    return now if age is None else now - dt.timedelta(seconds=int(age))


def far():
    """다른 PC 의 거울이 있나. 못 훑으면 참이다 — 이미 아는 이름을 지우지 않는다."""
    try:
        return sessguard.has_far()
    except sessguard.RegistryError:
        return True


def label(pc):
    """PC 이름 표지, 빈 글이면 빈 글."""
    return f'<span class="pc-n">{ui.esc(pc)}</span>' if pc else ""


class Where(NamedTuple):
    """세션이 도는 PC 를 말하는 법 — `hub` 는 관제소 PC 의 등록 이름(다른 PC 를 등록하지 않았으면 빈 글), `talk`·`list` 는 설정 `pc.talk`·`pc.list` 의 값,
    `sent` 는 다른 PC 에 보낸 시험을 말하나."""
    hub: str = ""
    talk: str = "always"
    list: str = "head"
    sent: bool = True

    def talk_name(self, far_pc):
        """대화에 설 이름 — 다른 PC 면 그 이름, 관제소 PC 면 늘 보일 때만 그 이름."""
        return far_pc or (self.hub if self.talk == "always" else "")


def where(conn):
    """등록부와 설정을 읽어 `Where` 를 낸다. 못 읽으면 이름 없이 공장값이다 — 표지 하나가 화면을 못 세우면 안 된다."""
    import auth
    import defaults
    try:
        rows = conn.execute("SELECT name, ssh FROM pc").fetchall()
        hub = next((r[0] for r in rows if r[1] == "local"), "") if any(r[1] != "local" for r in rows) else ""
        user = auth.acting_user()
        talk, lst, sent = (defaults.get(conn, k, user) for k in ("pc.talk", "pc.list", "pc.sent"))
    except Exception as e:  # noqa: BLE001
        print(f"pcmark.where: 세션이 도는 PC 를 못 읽었다({type(e).__name__}: {e})", flush=True)
        return Where()
    return Where(hub, talk, lst, sent == "1")


def talk_why(pc):
    """그 PC 의 세션을 지금 못 건드리는 까닭 — 작성칸과 단추를 잠근다. PC 이름으로 시작하고(지금 줄의 「모름」 글과 같은 말이다), 닿거나 이 PC 면 빈
    글이다."""
    if not pc:
        return ""
    if got := lost_text(pc):
        return f"{got.split(' · ')[0]} — {BACK}"
    return sessguard.away_why(pc)


def why(text):
    """잠근 조작 곁에 서는 까닭(`talk_why`) 한 줄, 빈 글이면 빈 글."""
    return f'<span class="pc-why">{ui.esc(text)}</span>' if text else ""
