"""usagecalc — 모아 둔 토큰(`usage.db`)에 단가를 곱하고 이슈에 이어 합을 낸다(이슈 #20436 판 2, 설계서 2~4절).

읽기만 한다. CLI 와 화면(판 3)이 `report()` 하나를 함께 쓴다.

- **금액은 환산이다** — 공식 API 단가로 곱한 달러이고, 구독이라 실제 청구액이 아니다.
- **기간은 `since` 부터 `until` 앞까지다**(끝은 안 든다). 시간 칸까지만 보므로 `2026-12-15` 는 12-15 00시 앞까지다.
- **이슈는 `sessionlist.primary_issue` 하나가 정한다.** 하위 에이전트는 부모 세션의 이슈에 붙는다.
- **모르는 것을 0으로 내지 않는다** — 단가를 모르는 몫이나 못 센 회차가 있으면 `at_least` 가 서고, 아는 몫이 하나도 없으면
  `usd` 가 None 이다.
- 옛 회차(`old`)는 세션 합계와 금액만 남은 행이라 역할·effort·맥락 길이가 「모름」이고 요청 수는 0이다(모른다).
"""
import collections
import datetime as dt
import glob
import json
import math
import os
import sqlite3
import statistics
import sys
from typing import NamedTuple

import config
import dash_collect
import repos
import sessionlist
import tracker
import transcript
import usageprice
import usagerole
import usagescan

FEW = 20                                  # 이보다 적은 건수의 중앙값에는 「적다」를 붙인다(설계서 4절)
LAUNCH_BY_SINCE = "2026-12-08T12:55:00"   # 이 앞의 발사 행에는 누가 띄웠는지(`launch_by`)를 적지 않았다
DAYS = 7
TOP = 10                                  # 글 리포트에 싣는 이슈 줄 수

UNKNOWN = usagerole.UNKNOWN
MAIN_OF_ISSUE = "이슈 주 세션"
NO_ISSUE = "이슈 없음"
NO_REPO_TAG = "저장소 표시 없음"
WHO_REPAIR = "머지 수리와 배치"
WHO_ANSWER = "결정에 답해 이어짐"
WHO_EVENT = "세션이 연 이슈"
WHO_AUTO = "자동으로 이어짐"
WHO_HAND = "사람이 띄움"
WHO_BATCH = "예약 배치"
WHO_CALL = "짧은 자동 호출"
WHO_PERSON = "사람이 띄운 세션"
WHY_NOT_YET = "셈 전"
WHY_GONE = "이 PC 에 기록 없음"

_BY_LAUNCH = {"answer": WHO_ANSWER, "event": WHO_EVENT, "own": WHO_AUTO, "date": WHO_AUTO, "queue": WHO_AUTO,
              "hand": WHO_HAND}
_BANDS = ("10만 밑", "10만~20만", "20만~40만", "40만 넘게")     # `usagescan.BANDS` 의 칸 차례


class Cell(NamedTuple):
    file: object        # `file.id`. 옛 회차는 None
    sid: str
    agent: str          # 주 세션은 ''
    role: str
    entry: str
    hour: str
    model: str
    family: str
    effort: str
    band: object        # 옛 회차는 None
    n: int
    tok: tuple          # (새로 싣기, 되읽기, 쓰기) 토큰
    parts: object       # 같은 셋의 달러. 단가를 모르거나 옛 회차면 None
    usd: object         # 모르면 None
    old: bool
    raw: tuple = (0, 0, 0, 0)   # (새 입력, 캐시 쓰기 5분+1시간, 캐시 읽기, 출력) 토큰 — 팀 칸이 올린다(판 4)


class Sum(NamedTuple):
    usd: object         # 아는 몫의 합. 아는 몫이 없고 토큰은 있으면 None
    at_least: bool      # 모르는 몫이나 못 센 회차가 있다
    parts: object       # 셋의 나뉨. 옛 회차 몫은 나뉨이 없어 안 든다
    tok: tuple
    n: int
    sessions: int
    agents: int
    unpriced_tok: int
    unpriced_models: tuple
    missing: int


class Owner(NamedTuple):
    iid: object
    title: str
    repo: str
    who: str
    repair: bool


class IssueUse(NamedTuple):
    iid: int
    title: str
    repo: str
    total: Sum
    rounds_sum: Sum     # 수리를 뺀 회차 몫(못 센 수리 아닌 회차 포함)
    repair_sum: Sum     # 머지 수리 몫(못 센 수리 회차 포함)
    rounds: int         # 수리를 뺀 세션 수(못 센 회차는 `total.missing`)


class Missing(NamedTuple):
    iid: int
    bg: str
    created: str
    why: str
    repair: bool = False    # 주 이슈 행의 origin 이 수리


class Unit(NamedTuple):
    role: str
    family: str
    effort: str
    count: int
    median: float
    q1: float
    q3: float
    median_n: float     # 한 건의 요청 수 중앙값 — 일의 크기가 다른지 함께 본다
    total: float
    few: bool


# ── 칸 ─────────────────────────────────────────────────

def cells(uconn, since, until, sids=None):
    """기간(`since` ≤ 시간 칸 < `until`)의 칸에 단가를 곱한다. `sids` 를 주면 그 세션의 칸만 편다(이슈 하나의 화면)."""
    since, until = since[:13], until[:13]
    only_file = only_old = ""                              # 세션 거르개가 없으면 SQL 에 아무것도 더하지 않는다
    sid_args = ()
    if sids is not None:
        if not sids:
            return []
        marks = ",".join("?" * len(sids))
        only_file, only_old = f" AND f.sid IN ({marks})", f" AND o.sid IN ({marks})"
        sid_args = tuple(sorted(sids))
    out, rates = [], {}                                    # 사이트 덮기 표를 칸마다 다시 읽지 않게 (모델, 날, 10만 넘음) 별로 한 번만
    for r in uconn.execute(
            "SELECT u.*, f.sid, f.agent, f.role, f.entry FROM use u JOIN file f ON f.id = u.file"
            " WHERE u.hour >= ? AND u.hour < ?" + only_file + " ORDER BY u.hour, u.file", (since, until, *sid_args)):
        key = (r["model"], r["hour"][:10], r["band"] >= 1)
        if key not in rates:
            rates[key] = usageprice.rate(*key)
        parts = None if rates[key] is None else usageprice.apply_rate(
            rates[key], r["inp"], r["cw5"], r["cw1h"], r["cr"], r["out"], fast=bool(r["fast"]))
        out.append(Cell(r["file"], r["sid"], r["agent"], r["role"], r["entry"], r["hour"], r["model"],
                        usageprice.family(r["model"]) or UNKNOWN, r["effort"] or UNKNOWN, r["band"], r["n"],
                        (r["inp"] + r["cw5"] + r["cw1h"], r["cr"], r["out"]), parts,
                        math.fsum(parts) if parts is not None else None, False,
                        (r["inp"], r["cw5"] + r["cw1h"], r["cr"], r["out"])))
    # 대화 기록을 센 세션의 옛 합계는 같은 몫이라 뺀다
    for r in uconn.execute("SELECT * FROM old o WHERE substr(at, 1, 13) >= ? AND substr(at, 1, 13) < ?"
                           + only_old + " AND NOT EXISTS (SELECT 1 FROM file f WHERE f.sid = o.sid) ORDER BY at, sid",
                           (since, until, *sid_args)):
        for agent, usd, tok in (("", r["main_usd"], r["main_tok"]), ("하위 합계", r["sub_usd"], r["sub_tok"])):
            inp, cw, cr, outp = json.loads(tok)
            tok = (inp + cw, cr, outp)
            if usd == 0 and not any(tok):
                continue                                   # 하위를 안 쓴 회차
            out.append(Cell(None, r["sid"], agent, UNKNOWN, "", r["at"][:13], r["model"],
                            usageprice.family(r["model"]) or UNKNOWN, UNKNOWN, None, 0, tok, None, usd, True,
                            (inp, cw, cr, outp)))
    return out


def add(cells, missing=0):
    cells = list(cells)
    known = [c.usd for c in cells if c.usd is not None]
    parts = [c.parts for c in cells if c.parts is not None]
    # 옛 회차는 토큰이 0 이어도 금액을 모를 수 있다(하위 합 칸이 없던 행)
    blind = [c for c in cells if c.usd is None and (c.old or any(c.tok))]
    unpriced = [c for c in blind if any(c.tok)]
    return Sum(
        usd=None if (unpriced or missing) and not known else math.fsum(known),   # 센 것이 없는데 0 으로 내지 않는다
        at_least=bool(blind or missing),
        parts=None if cells and not parts else tuple(math.fsum(p[i] for p in parts) for i in range(3)),
        tok=tuple(sum(c.tok[i] for c in cells) for i in range(3)),
        n=sum(c.n for c in cells),
        sessions=len({c.sid for c in cells}),
        agents=len({c.file for c in cells if c.agent and not c.old}),
        unpriced_tok=sum(sum(c.tok) for c in unpriced),
        unpriced_models=tuple(sorted({c.model or UNKNOWN for c in unpriced})),
        missing=missing)


def by(cells, key):
    """`key`(칸 → 글자)마다 칸을 묶는다."""
    out = {}
    for c in cells:
        out.setdefault(key(c), []).append(c)
    return out


def axes(owners):
    """가르는 축(설계서 4절) — 이름 → `by` 에 주는 키 함수."""
    return {
        "역할": lambda c: c.role,
        "모델": lambda c: c.family,
        "effort": lambda c: c.effort,
        "저장소": lambda c: owners[c.sid].repo,
        "띄운 쪽": lambda c: owners[c.sid].who,
        "맥락 길이": lambda c: UNKNOWN if c.band is None else _BANDS[c.band],
        "날짜": lambda c: c.hour[:10],
    }


# ── 이슈에 잇기 ─────────────────────────────────────────

def _session_rows(tconn):
    """bg → 세션 행들(`tracker.issues_of_session` 과 같은 표·차례). 세션마다 물으면 매번 표를 훑어 한 번에 읽는다.
    일반 대화의 세션은 그 대화 번호에 붙는다(`issue_live`)."""
    out = collections.defaultdict(list)
    for r in tconn.execute("SELECT s.bg_id, s.issue_id, s.origin, s.created, s.launch_by FROM issue_session s JOIN issue_live t ON t.id = s.issue_id"
                           " WHERE s.bg_id <> '' ORDER BY s.attached_at, s.id"):
        out[r["bg_id"]].append(r)
    return out


def _primary_row(tconn, bg, rows):
    """주 이슈의 세션 행. 판정은 `sessionlist.primary_issue` 다 — 한 이슈에만 걸리고 커밋으로 붙은 행이 없으면 그
    답이 늘 그 이슈라 묻지 않는다(배치 덧붙임은 커밋 행만, 봉한 번호 넘기기는 이슈가 둘 이상일 때만 답을 바꾼다)."""
    if not rows:
        return None
    if len({r["issue_id"] for r in rows}) == 1 and all(r["origin"] != "commit" for r in rows):
        return rows[0]
    iid = sessionlist.primary_issue(tconn, bg)
    return next((r for r in rows if r["issue_id"] == iid), None)


def _batch_bgs(tconn):
    """배치가 띄운 세션의 bg — `tracker.batch_launched` 를 세션마다 부른 것과 같은 답을 한 번에."""
    out = {tracker.launch_bg_id(r["detail"]) for r in
           tconn.execute("SELECT detail FROM batch_run WHERE at <> '' AND detail LIKE '%세션 % 발사%'")}
    out.update(r["bg_id"] for r in tconn.execute("SELECT bg_id FROM bg_launch WHERE via LIKE 'batch-%'"))
    return out - {""}


def _who(row, batch):
    """이슈에 걸린 세션을 누가 띄웠나(설계서 4절 「띄운 쪽」)."""
    if batch or row["origin"] == "repair":
        return WHO_REPAIR
    if row["launch_by"]:
        return _BY_LAUNCH.get(row["launch_by"], UNKNOWN)
    if row["origin"] == "inherit":
        return WHO_AUTO
    if row["origin"] in ("launch", "promote") and row["created"] < LAUNCH_BY_SINCE:
        return UNKNOWN
    return WHO_HAND


def issue_name(tconn, iid):
    """(제목, 저장소 이름). 없는 번호면 제목이 빈 글자다."""
    r = tracker.get(tconn, iid)
    key = repos.tag_repo(r["tags"]) if r else ""
    return (r["title"] if r else ""), (repos.NO_REPO_NAME if key == repos.NO_REPO else key or NO_REPO_TAG)


class Shared:
    """기간이 달라도 같은 것 한 벌 — 세션 행, 주 이슈 판정, 이슈 이름, 센 세션, 이 PC 의 대화 기록(이슈 #20543).

    `owners` 와 `missing` 이 처음 쓸 때 읽어 쥔다. 여러 기간을 셀 때 하나를 함께 넘기면 표와 폴더를 기간마다 다시 읽지
    않는다. 읽은 뒤의 변화는 안 보이니 언제 버릴지는 쥔 쪽이 정한다(화면은 `usagewin.Book` 이 분마다). 연결은 쥐지
    않으므로 연결과 스레드가 달라도 함께 쓴다 — 둘이 같은 것을 동시에 처음 읽으면 두 번 읽을 뿐이다."""

    def __init__(self):
        self._kept = {}

    def _once(self, key, read):
        if key not in self._kept:
            self._kept[key] = read()
        return self._kept[key]

    def rows(self, tconn):
        return self._once("rows", lambda: _session_rows(tconn))

    def batch(self, tconn):
        return self._once("batch", lambda: _batch_bgs(tconn))

    def primary(self, tconn, bg):
        return self._once(("primary", bg), lambda: _primary_row(tconn, bg, self.rows(tconn).get(bg)))

    def name(self, tconn, iid):
        return self._once(("name", iid), lambda: issue_name(tconn, iid))

    def counted(self, uconn):
        """센 세션(대화 기록이나 옛 합계)의 앞 8자."""
        return self._once("counted", lambda: {r[0] for r in uconn.execute(
            "SELECT substr(sid, 1, 8) FROM file UNION SELECT substr(sid, 1, 8) FROM old")})

    def on_disk(self, root):
        """`root` 아래 대화 기록이 있는 세션의 앞 8자."""
        return self._once(("on_disk", root), lambda: {
            os.path.basename(p)[:8] for p in glob.glob(os.path.join(glob.escape(root), "*", "*.jsonl"))})


def owners(tconn, cells, shared=None):
    """sid → Owner. 칸에 나온 모든 세션이 든다. 여러 기간을 세면 `shared` 하나를 함께 넘긴다."""
    shared = shared or Shared()
    entry = {}
    for c in cells:
        if not c.agent or c.sid not in entry:              # 주 세션의 것이 먼저다(기간 안에 하위만 있으면 하위 것)
            entry[c.sid] = c.entry
    batch, out = shared.batch(tconn), {}
    for sid, ent in entry.items():
        bg = sid[:8]
        row = shared.primary(tconn, bg)
        if row is None:
            who = WHO_BATCH if bg in batch else WHO_CALL if ent == "sdk-cli" else WHO_PERSON
            out[sid] = Owner(None, "", NO_ISSUE, who, False)
            continue
        iid = row["issue_id"]
        out[sid] = Owner(iid, *shared.name(tconn, iid), _who(row, bg in batch), row["origin"] == "repair")
    return out


def issue_uses(cells, owners, missing):
    """이슈마다 합 = 회차 몫 + 머지 수리. 금액 큰 순. 못 센 회차만 있는 이슈도 들고, 그때 제목과 저장소는 빈 글자다."""
    missing = list(missing)
    lost = collections.Counter(m.iid for m in missing)
    mine = by((c for c in cells if owners[c.sid].iid is not None), lambda c: owners[c.sid].iid)
    out = []
    for iid in list(mine) + [i for i in lost if i not in mine]:
        cs = mine.get(iid, [])
        lost_repair = sum(1 for m in missing if m.iid == iid and m.repair)
        rounds = add((c for c in cs if not owners[c.sid].repair), lost[iid] - lost_repair)
        own = owners[cs[0].sid] if cs else Owner(iid, "", "", "", False)
        out.append(IssueUse(iid, own.title, own.repo, add(cs, lost[iid]), rounds,
                            add((c for c in cs if owners[c.sid].repair), lost_repair), rounds.sessions))
    return sorted(out, key=lambda x: (-(x.total.usd or 0), x.iid))


# ── 못 센 회차 ──────────────────────────────────────────

def scanned_at(uconn):
    r = uconn.execute("SELECT v FROM meta WHERE k = 'scanned_at'").fetchone()
    return r["v"] if r else ""


def _not_told_elsewhere(tconn, rows):
    """API 모델로 띄운 세션은 Claude 기록이 없는 것이 정상이라 못 센 회차가 아니다(이슈 #20686). 다만 실제 금액 줄이 말하는
    것(조각 자리 `usage.told`)만 뺀다. 부른 기록이 없는 API 세션까지 빼면 두 자리 어디에도 안 보인다."""
    import plugin_registry
    if not rows or not plugin_registry.FRAGMENTS.get("usage.told"):
        return rows
    got = plugin_registry.fragment_results("usage.told", conn=tconn, bgs={r["bg_id"][:8] for r in rows})
    told = set().union(*(x for x in got if isinstance(x, (set, frozenset))))
    return [r for r in rows if r["bg_id"][:8] not in told]


def missing(uconn, tconn, since, until, *, root=None, shared=None):
    """기간 안에 시작한 회차 가운데 센 것이 없는 것. bg 하나에 한 번, 주 이슈에만 적는다. `shared` 는 `owners` 와 같다."""
    since, until = since[:13], until[:13]
    shared = shared or Shared()
    counted = shared.counted(uconn)
    found = []
    for bg, rows in shared.rows(tconn).items():
        if bg[:8] in counted or not any(since <= r["created"] < until for r in rows):
            continue
        row = shared.primary(tconn, bg)
        if row is not None and since <= row["created"] < until:
            found.append(row)
    found = _not_told_elsewhere(tconn, found)
    if not found:
        return []
    scanned = scanned_at(uconn)
    on_disk = shared.on_disk(root or transcript.projects_root())
    return [Missing(r["issue_id"], r["bg_id"], r["created"],
                    WHY_NOT_YET if r["bg_id"][:8] in on_disk or r["created"] > scanned else WHY_GONE,
                    r["origin"] == "repair")
            for r in sorted(found, key=lambda r: (r["created"], r["bg_id"]))]


# ── 같은 일 비교 ────────────────────────────────────────

def same_work(cells, owners):
    """역할·모델·effort 마다 한 건(파일 하나)의 중앙값. 모델과 effort 는 그 파일에서 금액이 가장 큰 쪽이다.
    하위는 역할마다, 주 세션은 이슈가 있는 것만 센다. 옛 회차와, 단가를 모르는 몫이 든 파일은 뺀다(값이 모자란다)."""
    groups = collections.defaultdict(list)
    for cs in by((c for c in cells if not c.old), lambda c: c.file).values():
        first = cs[0]
        if any(c.usd is None for c in cs) or (not first.agent and owners[first.sid].iid is None):
            continue
        split = by(cs, lambda c: (c.family, c.effort))
        top = max(split, key=lambda k: math.fsum(c.usd for c in split[k]))
        groups[(first.role if first.agent else MAIN_OF_ISSUE, *top)].append(
            (math.fsum(c.usd for c in cs), sum(c.n for c in cs)))
    out = []
    for (role, family, effort), items in groups.items():
        usd = [x[0] for x in items]
        q1, mid, q3 = statistics.quantiles(usd, n=4, method="inclusive") if len(usd) > 1 else usd * 3
        out.append(Unit(role, family, effort, len(usd), mid, q1, q3, statistics.median(x[1] for x in items),
                        math.fsum(usd), len(usd) < FEW))
    order = {r: i for i, r in enumerate((MAIN_OF_ISSUE,) + usagerole.ROLES)}
    return sorted(out, key=lambda x: (order.get(x.role, len(order)), -x.total))


# ── 리포트 ──────────────────────────────────────────────

def _plain(x):
    """NamedTuple 을 이름 있는 dict 로 편다 — 그대로 JSON 이 된다."""
    if hasattr(x, "_asdict"):
        return {k: _plain(v) for k, v in x._asdict().items()}
    if isinstance(x, (list, tuple)):
        return [_plain(v) for v in x]
    return x


def _splits(cells, owners):
    out = {}
    for name, key in axes(owners).items():
        rows = [dict(name=k, **_plain(add(v))) for k, v in by(cells, key).items()]
        rows.sort(key=lambda r: r["name"] if name == "날짜" else -(r["usd"] or 0))
        out[name] = rows
    return out


def report(uconn, tconn, since, until, issues=()):
    """기간 하나의 모든 수. 값은 글자·수·목록·dict 뿐이라 그대로 JSON 이 된다. `issues` 는 축까지 펴 볼 이슈 번호다."""
    since, until = since[:13], until[:13]
    cs = cells(uconn, since, until)
    shared = Shared()
    own = owners(tconn, cs, shared)
    lost = missing(uconn, tconn, since, until, shared=shared)
    uses = [x if x.title else x._replace(**dict(zip(("title", "repo"), issue_name(tconn, x.iid))))
            for x in issue_uses(cs, own, lost)]
    none = [c for c in cs if own[c.sid].iid is None]
    picked = []
    for iid in issues:
        title, repo = issue_name(tconn, iid)
        use = next((x for x in uses if x.iid == iid), None)
        picked.append({"iid": iid, "title": title, "repo": repo, "use": _plain(use),
                       "axes": _splits([c for c in cs if own[c.sid].iid == iid], own),
                       "missing": [_plain(m) for m in lost if m.iid == iid]})
    return {
        "since": since, "until": until, "scanned_at": scanned_at(uconn),
        "problems": usageprice.problems(),
        "total": _plain(add(cs, len(lost))),
        "axes": _splits(cs, own),
        "issues": _plain(uses),
        "no_issue": {"total": _plain(add(none)),
                     "who": [dict(name=k, **_plain(add(v))) for k, v in by(none, lambda c: own[c.sid].who).items()]},
        "missing": _plain(lost),
        "same_work": _plain(same_work(cs, own)),
        "picked": picked,
    }


def _usd(v, at_least=False):
    return "단가 모름" if v is None else f"환산 {v:,.2f}달러" + (" 이상" if at_least else "")


def _sum_usd(s):
    if s["missing"] and not s["n"] and not any(s["tok"]):
        return "못 셌다"
    return _usd(s["usd"], s["at_least"])


def _axis_lines(splits, total):
    lines = []
    for name, rows in splits.items():
        lines.append(f"[{name}]")
        for r in rows:
            share = f" · {100 * r['usd'] / total:.1f}%" if total and r["usd"] is not None else ""
            lines.append(f"  {r['name']} — {_sum_usd(r)}{share}")
    return lines


def _issue_line(x):
    t = x["total"]
    lost = f" · 못 센 회차 {t['missing']}" if t["missing"] else ""
    return (f"  #{x['iid']} {x['title']} [{x['repo']}] — {_sum_usd(t)} · {x['rounds']}회차"
            f" (회차 몫 {_sum_usd(x['rounds_sum'])}, 머지 수리 {_sum_usd(x['repair_sum'])}){lost}")


def text(d):
    """리포트 dict → 짧은 글."""
    t = d["total"]
    lines = [f"토큰 사용량 {d['since'].replace('T', ' ')}시 ~ {d['until'].replace('T', ' ')}시 앞까지(한국 시간)",
             "금액은 공식 API 단가로 환산한 값이다 — 구독이라 실제 청구액이 아니다.",
             f"마지막으로 센 때 {d['scanned_at'] or '모름'}",
             f"합계 {_sum_usd(t)} · 요청 {t['n']:,} · 세션 {t['sessions']:,} · 하위 {t['agents']:,}"]
    if t["parts"]:
        lines.append("  " + " · ".join(f"{k} {_usd(v)}" for k, v in zip(("새로 싣기", "되읽기", "쓰기"), t["parts"])))
    if t["unpriced_tok"]:
        lines.append(f"  단가 모름 {t['unpriced_tok']:,}토큰 ({', '.join(t['unpriced_models'])})")
    lines += [f"  단가 설정 문제 — {p}" for p in d["problems"]]
    lines += [""] + _axis_lines(d["axes"], t["usd"])
    lines += ["", f"[많이 쓴 이슈] {len(d['issues'])}개 중 위 {min(TOP, len(d['issues']))}개"]
    lines += [_issue_line(x) for x in d["issues"][:TOP]]
    none = d["no_issue"]
    lines += ["", f"[이슈 없이] {_sum_usd(none['total'])}"]
    lines += [f"  {r['name']} — {_sum_usd(r)} · 세션 {r['sessions']}" for r in none["who"]]
    why = collections.Counter(m["why"] for m in d["missing"])
    lines += ["", f"[못 센 회차 {len(d['missing'])}]" + "".join(f" {k} {v}" for k, v in why.items())]
    lines += ["", "[같은 일 비교] 한 건의 중앙값(가운데 절반). 일이 서로 달랐을 수 있고 결과의 질은 재지 않았다."]
    lines += [f"  {x['role']} · {x['family']} {x['effort']} — {_usd(x['median'])}({_usd(x['q1'])} ~ {_usd(x['q3'])})"
              f" · 요청 {x['median_n']:g}번 · {x['count']}건{' · 적다' if x['few'] else ''}" for x in d["same_work"]]
    for p in d["picked"]:
        lines.append("")
        if p["use"] is None:
            lines.append(f"[이슈 #{p['iid']}] {p['title'] or '없는 번호'} — 이 기간에 센 것이 없다")
            continue
        lines += [f"[이슈 #{p['iid']}]", _issue_line(p["use"])]
        lines += ["  " + ln for ln in _axis_lines(p["axes"], p["use"]["total"]["usd"])]
        lines += [f"  못 센 회차 {m['bg']} {m['created']} — {m['why']}" for m in p["missing"]]
    return "\n".join(lines)


# ── 명령 ────────────────────────────────────────────────

USAGE = "사용법: usagecalc.py [--since YYYY-MM-DD] [--until YYYY-MM-DD] [--issue N]… [--json] (--until 날짜는 안 든다)"


def _today():
    return dt.date.fromisoformat(tracker._now()[:10])


def _open_tracker():
    conn = dash_collect.open_ro()
    conn.row_factory = sqlite3.Row
    return conn


def _args(argv):
    """(시작, 끝, 이슈 번호들, JSON 인가). 꼴이 틀리면 ValueError."""
    since = until = None
    issues, as_json, it = [], False, iter(argv)
    for a in it:
        if a == "--json":
            as_json = True
        elif a in ("--since", "--until", "--issue"):
            v = next(it, "")
            if a == "--issue":
                issues.append(int(v.lstrip("#")))
            elif a == "--since":
                since = dt.date.fromisoformat(v)
            else:
                until = dt.date.fromisoformat(v)
        else:
            raise ValueError(a)
    until = until or _today() + dt.timedelta(days=1)       # 끝은 안 들므로 내일이 「오늘까지」다
    since = since or until - dt.timedelta(days=DAYS)
    if since >= until:
        raise ValueError("기간")
    return f"{since}T00", f"{until}T00", issues, as_json


def main(argv):
    try:
        since, until, issues, as_json = _args(argv)
    except ValueError:
        print(USAGE, file=sys.stderr)
        return 2
    uconn = usagescan.open_ro(config.USAGE_DB_PATH)
    if uconn is None:
        print("아직 세지 않았다 — 배치 `usage-scan` 이 한 번 돌면 생긴다")
        return 1
    try:
        try:
            tconn = _open_tracker()
        except sqlite3.OperationalError as e:
            print(f"이슈 DB 를 못 열었다 — {e}", file=sys.stderr)
            return 1
        try:
            d = report(uconn, tconn, since, until, issues)
        finally:
            tconn.close()
    finally:
        uconn.close()
    print(json.dumps(d, ensure_ascii=False) if as_json else text(d))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
