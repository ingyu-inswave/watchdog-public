"""화면이 「이 세션은 어느 PC 의 것인가」를 말하는 꼴(이슈 #20676) — 이름 표지, 닿지 않는 PC 의 「모름」 글, 잠근 조작 곁의 까닭.

다른 PC 의 거울이 없으면 아무 글도 안 낸다. 이 PC 의 세션과 자기 자신의 거울(`mirror.LOOP`)에는 이름이 없다. 거절하는 글은
`sessguard.elsewhere_why` 가 정본이라 여기서 다시 짓지 않는다. DB 를 안 연다."""
import datetime as dt

import mirror
import sessguard
import ui

UNKNOWN = "모름"
LAST = "마지막 값"
NEVER = "받은 값이 없다"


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
    """끊긴 시간의 눈금 — 닿으면 빈 글. 기다리는 요청의 도장에 들어 「3분째」가 열어 둔 화면에서도 흐른다."""
    got = mirror.live(pc)
    age = _age(got)
    return "" if not got.lost else "?" if age is None else f"{int(age) // 10}t" if age < 60 else f"{int(age) // 60}m"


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


def talk_why(pc, live=True):
    """대화의 잠근 작성칸에 서는 까닭 — 닿는 PC 에서 도는 세션이면 거절 글 그대로다. 끝난 세션이면 「돈다」 대신 어디서 이을지를, 닿지 않는
    PC 면 끊긴 시간을 말한다(지금 줄의 「모름」 글과 같은 말로 시작한다)."""
    if not pc:
        return ""
    if got := lost_text(pc):
        return f"{got.split(' · ')[0]} — 여기서는 볼 수만 있다"
    if live:
        return sessguard.elsewhere_why(pc)
    return f"이 세션은 {pc} 에서 끝났다 — 여기서는 볼 수만 있다. 이어서 하려면 {pc} 에서 잇는다"


def why(pc):
    """잠근 조작 곁에 서는 까닭 한 줄, 빈 글이면 빈 글."""
    return f'<span class="pc-why">{ui.esc(talk_why(pc))}</span>' if pc else ""
