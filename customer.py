"""고객 이름표와 판정(이슈 #20789, 설계 3.1절) — 일정·회의록·이슈의 제목에 든 이름으로 어느 고객 일인지 정한다.
고객 화면(이슈 #20796, 설계 3절)의 기록은 `KINDS` 여섯 종류이고, 이슈의 고객은 `IssueBook` 한 자리에서 정한다.

이름표와 사람이 고친 연결은 이 관제소에만 있고 팀 서버로 보내지 않는다. 프로젝트 화면과 google 플러그인이 함께 쓰므로 핵심이다.
판정은 틀리느니 비워 둔다: 이름이 없거나 고객이 둘이면 정하지 않고, 사람이 고친 연결이 늘 제목을 이긴다."""
import collections
import re
import unicodedata

import repo_state
import tracker

# why: "title" | "hand" | "none"(이름이 없다) | "two"(둘 이상, others 에 고객 id 들 — 제목에 나온 차례) | "not"(사람이 고객 아님)
# matched 는 제목에서 걸린, 이름표에 적은 그대로의 이름이다(제목으로 정했을 때만).
Verdict = collections.namedtuple("Verdict", "customer_id matched why others")

# 되풀이 일정의 회차 id 꼬리(`_R<때>` 는 「이후 모든 일정」을 고쳐 갈라진 줄) — 떼면 한 번 고친 연결이 다음 회차에도 이어진다.
_REPEAT_RE = re.compile(r"(_R\d{8}(T\d{6}Z?)?)?(_\d{8}(T\d{6}Z?)?)?$")
_GAP = r"[\s_]*"
KINDS = ("meeting", "event", "project", "issue", "mail", "site")     # `customer_fix.kind`


def _fold(text):
    return unicodedata.normalize("NFKC", text or "").lower()


def _norm(name):
    return "".join(_fold(name).split())


def _pattern(name):
    """이름 하나를 제목에서 찾는 식. 네 글자부터는 글자 사이의 빈칸·밑줄을 넘는다 — 두세 글자에 허용하면 「추가 온도」가 「가온」이 된다.
    앞이 글자면 딴 낱말의 꼬리다(「산마루」). 뒤는 조사가 붙는 한글은 안 보고 영문·숫자로 끝나는 이름만 본다(「MRI」)."""
    norm = _norm(name)
    parts = norm if len(norm) >= 4 else _fold(name).split()
    tail = r"(?![0-9a-z])" if re.match(r"[0-9a-z]", norm[-1]) else ""
    return re.compile(r"(?<![가-힣0-9a-z])" + _GAP.join(map(re.escape, parts)) + tail)


def event_key(event_id):
    return _REPEAT_RE.sub("", event_id)


class Book:
    """이름표와 고친 연결의 한때 모습 — 요청마다 하나 읽어 여러 제목을 판정한다."""

    def __init__(self, customers, names, fixes):
        self._customers = customers                     # {id: 이름}
        self._aliases = collections.defaultdict(list)
        for cid, name in names:
            if _norm(name) != _norm(customers[cid]):
                self._aliases[cid].append(name)
        # 긴 이름부터 — 긴 이름 속의 짧은 이름이 다른 고객을 부르지 않게.
        # 첫 글자를 함께 든다 — 목록은 제목 수천 개를 가리는데, 그 글자가 없는 제목은 식을 돌리지 않아도 된다.
        self._names = [(_norm(name)[0], _pattern(name), name, cid)
                       for cid, name in sorted(names, key=lambda r: (-len(_norm(r[1])), _norm(r[1])))]
        self._fixes = fixes                             # {(kind, key): 고객 id, 0 이면 고객 아님}

    def judge(self, text):
        rest, hit, at = _fold(text), {}, {}
        for head, pattern, name, cid in self._names:
            found = head in rest and pattern.search(rest)
            if found:
                hit.setdefault(cid, name)
                at[cid] = min(found.start(), at.get(cid, found.start()))
                rest = pattern.sub(lambda m: "\0" * len(m[0]), rest)       # 길이를 지켜야 뒤에 찾은 이름의 자리도 제목의 자리다
        if len(hit) == 1:
            (cid, name), = hit.items()
            return Verdict(cid, name, "title", ())
        return Verdict(0, "", "two" if hit else "none", tuple(sorted(hit, key=at.get)))

    def of(self, kind, key, text):
        cid = self._fixes.get((kind, key))
        if cid == 0:
            return Verdict(0, "", "not", ())
        if cid in self._customers:                      # 이제 없는 고객을 가리키는 연결은 없는 것이다
            return Verdict(cid, "", "hand", ())
        return self.judge(text)

    def name(self, cid):
        return self._customers.get(cid, "")

    def all(self):
        return [{"id": cid, "name": name, "aliases": list(self._aliases.get(cid, ()))}
                for cid, name in sorted(self._customers.items(), key=lambda r: r[1])]


def book(conn):
    # 고객과 이름은 한 문장으로 읽는다 — 둘로 나누면 그 사이에 저장한 새 고객의 이름이 주인 없이 온다. 고객마다 본 이름 행이 있다.
    rows = conn.execute("SELECT c.id, c.name, n.name FROM customer c JOIN customer_name n ON n.customer_id=c.id "
                        "ORDER BY n.rowid").fetchall()
    fixes = {(r[0], r[1]): r[2] for r in conn.execute("SELECT kind, key, customer_id FROM customer_fix")}
    return Book({r[0]: r[1] for r in rows}, [(r[0], r[2]) for r in rows], fixes)


def project_of(book, row):
    """프로젝트의 고객 — 고친 연결, 없으면 이름. `row` 는 key, name 을 든 프로젝트 행."""
    return book.of("project", row["key"], row["name"])


def issue_book(conn, book, rows, ids=None):
    """회의록 제공자의 `titles()` 줄로 만든 `IssueBook`. 합친 회의록의 `parts`(이슈 #20811, 없을 수 있다)에서 나온 이슈는 합친 것을 따른다."""
    rows = list(rows)
    parts = {part: m["id"] for m in rows for part in m.get("parts") or ()}

    def whole(mid):
        return parts.get(mid, mid)
    return IssueBook(conn, book, {m["id"]: m["text"] for m in rows}, ids, whole)


class IssueBook:
    """이슈의 고객을 정하는 하나뿐인 자리. 요청마다 하나 — 프로젝트 이어짐과 봉한 옛 번호의 source 를 만들 때 한 번에 읽는다.
    `notes` 는 {회의록 id: 고객을 가릴 글}. `ids` 를 주면 그 이슈들 것만 읽는다(이슈 상세) — 그 밖의 이슈는 묻지 않는다.
    `whole` 은 회의록 id 를 그것을 합친 회의록의 id 로 바꾸는 함수다(합치지 않았으면 그대로)."""

    def __init__(self, conn, book, notes, ids=None, whole=None):
        self._book, self._notes, self._whole = book, notes, whole
        ids = None if ids is None else [int(i) for i in ids]

        def rows(sql, col):
            if ids is None:
                return conn.execute(sql).fetchall()
            return conn.execute(f"{sql} AND {col} IN ({','.join('?' * len(ids))})", ids).fetchall()

        self._projects, judged = collections.defaultdict(list), {}       # {이슈 번호: [프로젝트의 Verdict]}
        links = rows("SELECT ip.issue_id, p.id, p.key, p.name FROM issue_project ip JOIN project p ON p.id=ip.project_id"
                     " WHERE 1", "ip.issue_id")
        for r in sorted(links, key=lambda r: r["id"]):                   # 고객 둘의 차례가 늘 같게
            if r["key"] not in judged:
                judged[r["key"]] = project_of(book, r)
            self._projects[r["issue_id"]].append(judged[r["key"]])
        self._sealed = {}                                                # {새 번호: 봉한 옛 번호의 회의록 source}
        if tracker._has_table(conn, "migrate_map"):
            for r in rows("SELECT m.new_id, i.source FROM migrate_map m JOIN issue_task i ON i.id=m.old_id"
                          " WHERE m.kind='seal' AND m.new_id<>m.old_id AND i.source LIKE 'meeting:%'", "m.new_id"):
                self._sealed[r["new_id"]] = r["source"]

    def of(self, row):
        """`(고객 id 튜플, why)`. 차례는 고친 것, 제목, 프로젝트의 고객, 나온 회의록의 고객이고 앞 단계가 이긴다. why 는
        "hand"·"not"·"title"·"two"·"project"·"meeting"·"none". 튜플이 둘 이상인 것은 고객이 다른 프로젝트에 함께 단 이슈뿐이다.
        `row` 는 id, title, source 를 든 이슈 행."""
        return self._steps(self._book.of("issue", str(row["id"]), row["title"]), row)

    def auto(self, row):
        """고친 연결이 없다면 정해질 고객 id 튜플 — `pin` 에 넘긴다."""
        return self._steps(self._book.judge(row["title"]), row)[0]

    def _steps(self, first, row):
        """`first` 는 고친 연결과 제목까지의 판정 — 거기서 안 정해졌을 때만 프로젝트, 회의록으로 간다."""
        if first.why != "none":
            return ((first.customer_id,) if first.customer_id else ()), first.why
        projects = self._projects.get(row["id"], ())
        ids = tuple(dict.fromkeys(v.customer_id for v in projects if v.customer_id))
        if ids:
            return ids, "project"
        if any(v.why == "two" for v in projects):
            return (), "two"
        source = row["source"] or ""
        if not source.startswith("meeting:"):
            source = self._sealed.get(row["id"], "")
        mid = source.partition(":")[2].rpartition("#")[0]
        mid = self._whole(mid) if self._whole and mid else mid
        if mid in self._notes:
            v = self._book.of("meeting", mid, self._notes[mid])
            if v.customer_id:
                return (v.customer_id,), "meeting"
            if v.why == "two":
                return (), "two"
        return (), "none"


def save(conn, cid, name, aliases):
    """고객 하나의 이름과 달리 부르는 이름을 통째로 바꿔 적는다. `cid` 0 이면 새 고객이다. 거절하면 아무것도 안 바뀐다."""
    names = {}                                          # {norm: 적은 그대로} — 첫째가 고객 이름
    for raw in (name, *aliases):
        clean = " ".join(raw.split())
        if clean:
            names.setdefault(_norm(clean), clean)
    name = " ".join(name.split())
    if not name:
        raise ValueError("고객 이름을 적어야 한다")
    if any(len(n) < 2 for n in names):
        raise ValueError("한 글자 이름은 아무 제목에나 걸려서 못 쓴다")
    with conn:
        conn.execute("BEGIN IMMEDIATE")                 # 겹침을 본 뒤 적기 전에 다른 저장이 끼지 않게
        if cid and not conn.execute("SELECT 1 FROM customer WHERE id=?", (cid,)).fetchone():
            raise ValueError("없는 고객이다")
        for norm, said in names.items():
            owner = conn.execute("SELECT c.name FROM customer_name n JOIN customer c ON c.id=n.customer_id "
                                 "WHERE n.norm=? AND n.customer_id<>?", (norm, cid)).fetchone()
            if owner:
                topic = repo_state.josa(said, "은", "는")[len(said):].strip()
                raise ValueError(f"「{said}」{topic} {repo_state.josa(owner[0], '이', '가')} 이미 쓴다")
        if cid:
            conn.execute("UPDATE customer SET name=? WHERE id=?", (name, cid))
            conn.execute("DELETE FROM customer_name WHERE customer_id=?", (cid,))
        else:
            cid = conn.execute("INSERT INTO customer(name, created) VALUES(?, ?)", (name, tracker._now())).lastrowid
        conn.executemany("INSERT INTO customer_name(norm, customer_id, name) VALUES(?, ?, ?)",
                         [(norm, cid, said) for norm, said in names.items()])
    return cid


def remove(conn, cid):
    """고객과 그 이름, 메일, 그 고객을 가리키는 고친 연결, 그 고객에게서 뺀 줄을 지운다 — 뺀 줄을 남기면 되돌릴 자리(그 고객의
    뺀 기록) 없이 그 기록이 어느 고객에도 못 붙는다. 일정의 「고객 아님」은 사람의 말로 남는다. 이 고객을 가리키면서 다른
    고객에게서 뺀 줄은 「고객 아님」으로 바꿔 남긴다 — 지우면 뺀 고객에 되살아난다. 이슈의 「고객 아님」도 `was` 만 비워 남긴다:
    이슈의 고객은 여러 단계로 정해져서, 지우면 다음 단계를 타고 사람이 뺀 이슈가 남은 고객에 선다."""
    with conn:
        if not conn.execute("DELETE FROM customer WHERE id=?", (cid,)).rowcount:
            return False                                # 0 은 「고객 아님」 줄의 값이라 없는 번호로는 아무것도 안 지운다
        conn.execute("DELETE FROM customer_name WHERE customer_id=?", (cid,))
        conn.execute("DELETE FROM customer_mail WHERE customer_id=?", (cid,))
        conn.execute("UPDATE customer_fix SET customer_id=0 WHERE customer_id=? AND was NOT IN (0, ?)", (cid, cid))
        conn.execute("UPDATE customer_fix SET was=0 WHERE kind='issue' AND customer_id=0 AND was=?", (cid,))
        conn.execute("DELETE FROM customer_fix WHERE customer_id=? OR (was=? AND NOT (kind='event' AND customer_id=0))",
                     (cid, cid))
    return True


def _put(conn, kind, key, cid, was, title, at):
    # 있나 보기와 적기가 한 문장이다 — 그 사이에 고객이 지워지지 않는다.
    conn.execute("INSERT OR REPLACE INTO customer_fix(kind, key, customer_id, was, title, at) VALUES(?1, ?2,"
                 " CASE WHEN ?4<>0 AND NOT EXISTS(SELECT 1 FROM customer WHERE id=?3) THEN 0 ELSE ?3 END, ?4, ?5, ?6)",
                 (kind, key, cid, was, title, at))


def _drop(conn, kind, key):
    return conn.execute("DELETE FROM customer_fix WHERE kind=? AND key=?", (kind, key)).rowcount > 0


def fix(conn, kind, key, cid, title="", was=0):
    """사람이 고친 연결. `cid` 0 이면 고객 아님이고, `was` 는 빠진 고객, `title` 은 그 목록에 보일 제목이다. 빼면서 남길 고객
    `cid` 가 그새 지워졌으면 0 으로 적는다 — 없는 번호의 연결은 없는 셈이라 뺀 고객에 되살아난다."""
    if kind not in KINDS:
        raise ValueError("무엇을 고칠지 모른다")
    with conn:
        _put(conn, kind, key, cid, was, title, tracker._now())


def pinned(cid, auto, title):
    """`cid` 의 것으로 정할 때 적을 줄 `(고객, 뺀 고객, 제목)`. 저절로 정해질 튜플 `auto` 가 이미 그 고객이면 None — 줄을 걷는다."""
    return None if auto == ((cid,) if cid else ()) else (cid, 0, title)


def pin(conn, kind, key, cid, text, title=""):
    """「다른 고객의 것이다」와 「이 고객 것이다」. 저절로 정해지는 값이 `cid` 면 연결을 적지 않고 있던 것을 걷는다 — 이름표가
    바뀌면 따라가게. `text` 는 저절로 정할 때 보는 글이고, 이슈는 제목만으로 안 정해지므로 `IssueBook.auto` 의 튜플을 넘긴다."""
    auto = text
    if isinstance(text, str):
        said = book(conn).judge(text).customer_id
        auto = (said,) if said else ()
    if pinned(cid, auto, title) is None:
        unfix(conn, kind, key)
    else:
        fix(conn, kind, key, cid, title)


# ── 한 걸음씩 고치고 되돌리기 ───────────────────────────────────────────
# 되돌릴 값은 고치기 앞뒤의 줄이다. `unfix` 로 되돌리면 두 번 뺀 이슈가 한 번에 두 고객에게 돌아간다.

def fixed(conn, kind, key):
    """고친 연결의 지금 줄 `[고객, 뺀 고객, 제목, 때]`, 없으면 None."""
    row = conn.execute("SELECT customer_id, was, title, at FROM customer_fix WHERE kind=? AND key=?", (kind, key)).fetchone()
    return list(row) if row else None


KEEP = object()     # `step` 의 `decide` 가 주면 아무것도 안 적는다


def step(conn, kind, key, decide):
    """`decide(지금 줄)` 이 준 줄 `(고객, 뺀 고객, 제목)` 로 바꾸고 `(앞, 뒤)` 를 준다. None 이면 줄을 걷고, `KEEP` 이면 그대로 두고 None 을 준다. 보고 적는 동안 쓰기 잠금을
    쥐어, `decide` 가 본 고객이 적을 때까지 그대로다. `decide` 가 던지면 아무것도 안 바뀐다."""
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        before = fixed(conn, kind, key)
        row = decide(before)
        if row is KEEP:
            return None
        if row is None:
            _drop(conn, kind, key)
        else:
            _put(conn, kind, key, *row, tracker._now())
        return before, fixed(conn, kind, key)


def back(conn, kind, key, before, after):
    """`step` 이 준 앞뒤로 되돌린다. 못 되돌리면 사람이 읽을 까닭으로 `ValueError` — 지금 줄이 그때 적은 `after` 가 아니거나, `before` 의 고객이
    그새 없어졌거나, 이슈 번호가 그새 팀으로 올라가 봉해졌다. `before` 의 때까지 되살려, 그 앞의 고치기도 이어서 되돌릴 수 있다."""
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        if kind == "issue" and tracker.sealed_to(conn, int(key)) is not None:
            raise ValueError("그새 이슈 번호가 바뀌었다. 화면을 다시 읽는다")
        if fixed(conn, kind, key) != after:
            raise ValueError("그새 다시 고쳤다. 화면을 다시 읽는다")
        if before is None:
            _drop(conn, kind, key)
            return
        have = {r[0] for r in conn.execute("SELECT id FROM customer")} | {0}
        if not {before[0], before[1]} <= have:
            raise ValueError("그 고객이 그새 없어져서 되돌릴 수 없다")
        _put(conn, kind, key, *before)


def moved(conn, old, new):
    """이슈 번호가 바뀌면 고친 연결의 열쇠를 옮긴다. 새 번호에 이미 있으면 그것이 남는다. 커밋하지 않는다."""
    if int(old) == int(new):
        return
    conn.execute("UPDATE OR IGNORE customer_fix SET key=? WHERE kind='issue' AND key=?", (str(new), str(old)))
    conn.execute("DELETE FROM customer_fix WHERE kind='issue' AND key=?", (str(old),))


def unfix(conn, kind, key):
    with conn:
        return _drop(conn, kind, key)


def inherit(conn, kind, key, chains):
    """여럿을 합쳐 생긴 `key` 에 사람이 고친 연결을 이어 준다. `chains` 는 든 것마다 `(먼저 볼 열쇠, 다음, …)` 이고 처음 있는 줄이 그것의
    뜻이다. 고친 것들이 같은 고객을 가리킬 때만 적고, `key` 에 이미 고친 것이 있으면 그대로 둔다."""
    with conn:
        rows = {r[0]: tuple(r[1:]) for r in conn.execute("SELECT key, at, customer_id, was, title FROM customer_fix WHERE kind=?", (kind,))}
        said = [r for r in (next((rows[k] for k in chain if k in rows), None) for chain in chains) if r]
        if key not in rows and len({cid for _at, cid, _was, _title in said}) == 1:
            _at, cid, was, title = max(said)
            conn.execute("INSERT OR IGNORE INTO customer_fix(kind, key, customer_id, was, title, at) VALUES(?, ?, ?, ?, ?, ?)",
                         (kind, key, cid, was, title, tracker._now()))


def dropped(conn):
    """고객마다 뺀 기록 `{고객 id: [{"kind","key","title"}]}` — 새로 뺀 것부터. 어느 고객에게서 뺐는지(`was`) 없는 줄은 안 든다."""
    out = {}
    for was, kind, key, title in conn.execute(
            "SELECT was, kind, key, title FROM customer_fix WHERE was<>0 ORDER BY at DESC, kind, key"):
        out.setdefault(was, []).append({"kind": kind, "key": key, "title": title})
    return out
