"""migrate — 개인 콘솔의 업무 이슈를 팀 콘솔로 옮긴다(이슈 #1165, spec 2026-10-16-team-migration 4절).

걸음은 이렇다. 타워에서 `plan`(열린 이슈마다 옮김·남김·물음을 붙인 목록과 글 검사) → 사람이 목록을 고쳐 승인 →
`export`(승인한 이슈만 담은 묶음) → 143 에서 `import` → 타워에서 `seal`(같은 번호의 안내 행, 다음 번호 20001).
첫 착지 전까지는 `undo` 로 seal 을 되돌린다. `bin/migrate` 가 부른다 — 화면 몫은 이슈 상세의 두 줄(안내 행의
팀 링크, 옮겨 오지 않은 부모)뿐이고 `sealed_link`·`unmoved_parent` 가 그 값을 준다.

**옮기는 것은 열린(`open`·`doing`·`hold`) 업무 이슈뿐이다**(Z2). 닫힌 이슈, 세션 기록, 머지 기록은 남긴다.
사슬(`parent_id`·`issue_dep`)로 이어진 열린 이슈는 한 덩어리로 같은 쪽이다 — 한쪽만 옮겨지면 팀 콘솔의 선행이
영영 안 풀리거나 개인 콘솔의 후속이 팀으로 간 부모를 기다린다(4.1).

글 검사는 지우지 않는다. 걸린 줄을 목록에 보이고 사람이 이슈째 남기거나 그대로 옮길지 정한다(4.3)."""
import collections
import hashlib
import html
import json
import os
import re
import sqlite3
import tarfile
import urllib.parse

import config
import sitecfg
import teamrange
import tracker

HOLD_TAG = tracker.MIGRATE_HOLD_TAG
OPEN_STATES = ("open", "doing", "hold")
PROPOSALS = ("move", "keep", "question")
PROPOSAL_LABEL = {"move": "옮김", "keep": "남김", "question": "물음", "mixed": "엇갈림"}

# 신호(spec 4.1 표). 프로젝트는 `console-hub` 만 남기고 나머지 연결은 팀 프로젝트로 본다 — 고객사 프로젝트,
# 제품관리, 개발도구 같은 프로젝트가 팀 일이고 개인 층 프로젝트는 관제소 하나다.
KEEP_PROJECTS = ("console-hub",)
MOVE_TAGS = ("edgesquare", "화면결함")
KEEP_TAGS = ("console", "claude-home", "관제소", "kvm")
MOVE_REPOS = ("edge",)
KEEP_REPOS = ("claude",)


# ── 값 ────────────────────────────────────────────────────────────────────

def personal_values():
    """개인 site 의 `[migrate] personal_values` — 발행 게이트의 신원 값(홈·사용자·호스트·git 메일)에 없는 개인 층
    값(VPN 주소 같은 것). 없으면 []. 글 목록이 아니면 `SiteError` — 적은 값이 조용히 빠지면 검사가 비는 것이
    안 보인다."""
    v = sitecfg.get("migrate.personal_values")
    if v is None:
        return []
    if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
        raise sitecfg.SiteError(f"site.toml 의 migrate.personal_values 는 글 목록이어야 한다 — "
                                f"{sitecfg.site_path()}: {v!r}")
    return [x.strip() for x in v if x.strip()]


def customer_names():
    """고객사 이름 목록(발행 게이트와 같은 파일, site `[publish] customer_names_file`). 태그 신호에만 쓴다 — 글
    검사에는 걸지 않는다(업무 이슈라 고객사 이름은 당연히 있다, spec 4.3). 목록이 없으면 []."""
    import pubgate
    return pubgate.customer_names(pubgate._site_customer_file()) or []


def text_rules(identity=None, personal=None):
    """[(규칙, 정규식)] — 비밀값 패턴(scrub `PATTERNS`), 이 머신 신원 값, 개인 층 값. `identity`·`personal` 이 None
    이면 이 머신·이 site 의 값이다."""
    import pubgate
    scrub = pubgate.scrub_module()
    rules = [(pubgate._secret_rule(repl), pat) for pat, repl in scrub.PATTERNS]
    ident = pubgate.local_values() if identity is None else identity
    pers = personal_values() if personal is None else personal
    rx = pubgate.identity_rx(ident)
    if rx is not None:
        rules.append(("identity", rx))
    rx = pubgate.identity_rx(pers)
    if rx is not None:
        rules.append(("personal", rx))
    return rules


def _text_hits(where, text, rules):
    """한 글의 걸린 자리 — `<자리>: <규칙> 「<맞은 글>」`. 비밀값 규칙은 맞은 글을 싣지 않는다. HTML 이스케이프를 풀고
    훑는다 — 리포트를 인용한 글의 비밀번호 자리표시(`&lt;…&gt;`)는 `&lt` 가 값으로 잡혀 자리표시 제외를 못 탔다(이슈 #20303)."""
    out = []
    text = html.unescape(text or "")
    for name, rx in rules:
        for m in rx.finditer(text or ""):
            line = (text or "").count("\n", 0, m.start()) + 1
            at = f"{where} {line}줄" if (text or "").count("\n") else where
            shown = "" if name.startswith("secret") else f" 「{m.group(0)}」"
            hit = f"{at}: {name}{shown}"
            if hit not in out:
                out.append(hit)
    return out


def scan_issue(conn, row, rules, *, only=None):
    """옮길 이슈 한 건의 글(제목·본문·로그·결정·첨부 이름)에 건 결과 목록. `only`(`{"log"·"decision"·"file": 번호 집합}`)를 주면
    그 행만 훑는다 — 팀으로 올리기는 보낼 것만 본다."""
    def sent(table, r):
        return only is None or r["id"] in only[table]
    iid = row["id"]
    hits = _text_hits("제목", row["title"], rules) + _text_hits("본문", row["body"], rules)
    for lg in conn.execute("SELECT id, text FROM issue_log WHERE issue_id=? ORDER BY id", (iid,)):
        hits += _text_hits(f"로그 #{lg['id']}", lg["text"], rules) if sent("log", lg) else []
    for d in conn.execute("SELECT id, seq, title, body, options, answer FROM issue_decision WHERE issue_id=?"
                          " ORDER BY seq", (iid,)):
        text = "\n".join(d[k] or "" for k in ("title", "body", "options", "answer"))
        hits += _text_hits(f"결정 {iid}.{d['seq']}", text, rules) if sent("decision", d) else []
    for f in conn.execute("SELECT id, name FROM issue_file WHERE issue_id=? ORDER BY id", (iid,)):
        hits += _text_hits(f"첨부 이름 #{f['id']}", f["name"], rules) if sent("file", f) else []
    return hits


# ── plan ─────────────────────────────────────────────────────────────────

def open_issues(conn):
    """옮길 후보 — 열린 업무 이슈(조각 제외) {id: row}. 대화였던 이슈(이슈 #20544)도 뺀다 — 옮기기는 기록을 통째로 싣는다."""
    marks = ",".join("?" * len(OPEN_STATES))
    rows = conn.execute(f"SELECT * FROM issue_task WHERE state IN ({marks})"
                        " AND id NOT IN (SELECT issue_id FROM plain_chat) ORDER BY id", OPEN_STATES)
    return {r["id"]: dict(r) for r in rows}


def _signals(conn, row, customers):
    """(옮김 이유 목록, 남김 이유 목록) — spec 4.1 표의 신호."""
    move, keep = [], []
    iid = row["id"]
    for p in conn.execute("SELECT p.key FROM issue_project ip JOIN project p ON p.id = ip.project_id"
                          " WHERE ip.issue_id=? ORDER BY p.key", (iid,)):
        (keep if p["key"] in KEEP_PROJECTS else move).append(f"프로젝트 {p['key']}")
    custs = set(customers or ())
    for t in tracker.norm_tags(row["tags"]).split(","):
        low = t.lower()
        if low in MOVE_TAGS or t in MOVE_TAGS or t in custs:
            move.append(f"태그 {t}")
        elif low in KEEP_TAGS or t in KEEP_TAGS:
            keep.append(f"태그 {t}")
    for r in conn.execute("SELECT DISTINCT repo FROM merge_request WHERE issue_id=? ORDER BY repo", (iid,)):
        if r["repo"] in MOVE_REPOS:
            move.append(f"머지 저장소 {r['repo']}")
        elif r["repo"] in KEEP_REPOS:
            keep.append(f"머지 저장소 {r['repo']}")
    return move, keep


def _links(conn, cand):
    """열린 이슈끼리의 고리 [(a, b)]와 닫힌 고리 이유 {id: [글]} — spec 4.1 「닫힌 이슈와 이어진 고리」 표."""
    edges, notes = [], {i: [] for i in cand}
    for iid, row in cand.items():
        p = row.get("parent_id")
        if p is not None:
            if p in cand:
                edges.append((iid, p))
            else:
                prow = tracker.get(conn, p)
                what = "닫혀 남는다" if prow and prow["state"] == "done" else "옮기지 않는다"
                notes[iid].append(f"부모 #{p} 는 {what} — 번호만 둔다(팀 화면은 「개인 콘솔 #{p}(옮기지 않음)」)")
        for d in conn.execute("SELECT dep_id FROM issue_dep WHERE issue_id=? ORDER BY dep_id", (iid,)):
            dep = d["dep_id"]
            if dep in cand:
                edges.append((iid, dep))
            else:
                drow = tracker.get(conn, dep)
                if drow and drow["state"] == "done":
                    notes[iid].append(f"선행 #{dep} 는 닫혀 있다 — 옮기면 고리를 지운다")
                else:
                    notes[iid].append(f"선행 #{dep} 는 옮기지 않는다 — 옮기면 고리를 지운다")
    return edges, notes


def _groups(ids, edges):
    """고리로 이은 덩어리들 — 번호 순 목록의 목록."""
    root = {i: i for i in ids}

    def find(x):
        while root[x] != x:
            root[x] = root[root[x]]
            x = root[x]
        return x
    for a, b in edges:
        ra, rb = find(a), find(b)
        if ra != rb:
            root[max(ra, rb)] = min(ra, rb)
    out = {}
    for i in sorted(ids):
        out.setdefault(find(i), []).append(i)
    return list(out.values())


def plan(conn, *, identity=None, personal=None, customers=None):
    """[PlanRow] — 열린 업무 이슈마다 `{"id", "title", "proposal", "reason", "hits"}`(번호 순).

    `identity`·`personal`·`customers` 가 None 이면 이 머신·이 site 의 값이다(시험이 넘긴다)."""
    customers = customer_names() if customers is None else customers
    rules = text_rules(identity, personal)
    cand = open_issues(conn)
    own = {}
    for iid, row in cand.items():
        move, keep = _signals(conn, row, customers)
        if move and keep:     # 한 이슈 안에서 엇갈린 신호 — 덩어리 전체를 물음으로 만든다
            own[iid] = ("mixed", f"옮김 신호({', '.join(move)})와 남김 신호({', '.join(keep)})가 함께 있다")
        elif move:
            own[iid] = ("move", ", ".join(move))
        elif keep:
            own[iid] = ("keep", ", ".join(keep))
        else:
            own[iid] = ("question", "신호 없음")
    edges, notes = _links(conn, cand)
    final = {}
    for grp in _groups(cand, edges):
        sides = {own[i][0] for i in grp} - {"question"}
        if len(grp) == 1:
            side, why = own[grp[0]]
            final[grp[0]] = ("question" if side == "mixed" else side, why)
            continue
        chain = "·".join(f"#{i}" for i in grp)
        if not sides:
            for i in grp:
                final[i] = ("question", f"신호 없음 · 사슬 {chain} 한 덩어리")
        elif len(sides) == 1 and "mixed" not in sides:
            side = sides.pop()
            for i in grp:
                why = own[i][1] if own[i][0] == side else f"사슬 {chain} 를 따른다"
                final[i] = (side, f"{why} · 사슬 {chain} 한 덩어리")
        else:
            split = ", ".join(f"#{i} {PROPOSAL_LABEL[own[i][0]]}" for i in grp)
            for i in grp:
                final[i] = ("question", f"사슬이 엇갈린다({split}) — 덩어리째 정한다")
    out = []
    for iid, row in cand.items():
        side, why = final[iid]
        reason = " · ".join([why] + notes[iid])
        out.append({"id": iid, "title": row["title"], "proposal": side, "reason": reason,
                    "hits": scan_issue(conn, row, rules)})
    return out


def _cell(s):
    return re.sub(r"[\t\r\n]+", " ", str(s or "")).strip()


PLAN_HEADER = "# 번호\t제목\t제안\t이유\t검사"


def write_plan(rows, path):
    """TSV 다섯 칸(번호, 제목, 제안, 이유, 검사에 걸린 자리 ` · ` 로 이음). 사람이 제안 칸을 `move`·`keep` 으로 고친
    파일이 승인본이다. `#` 로 시작하는 줄은 읽을 때 건너뛴다."""
    lines = [PLAN_HEADER,
             "# 제안 칸을 move(옮김) 또는 keep(남김)으로 고쳐 승인한다. question 이 남으면 export 가 거절한다."]
    for r in rows:
        lines.append("\t".join([str(r["id"]), _cell(r["title"]), r["proposal"], _cell(r["reason"]),
                                _cell(" · ".join(r["hits"]))]))
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    os.replace(tmp, path)


def read_plan(path):
    """승인본 → [{"id", "proposal"}](파일 순). 칸이 모자라거나 번호가 정수가 아니거나 제안이 셋 밖이면
    ValueError(몇째 줄인지 싣는다). 같은 번호가 두 번 나와도 ValueError."""
    out, seen = [], set()
    with open(path, encoding="utf-8") as f:
        for n, line in enumerate(f, 1):
            line = line.rstrip("\n")
            if not line.strip() or line.startswith("#"):
                continue
            cols = line.split("\t")
            if len(cols) < 3:
                raise ValueError(f"{path}:{n} — 칸이 모자라다(번호·제목·제안이 있어야 한다)")
            try:
                iid = int(cols[0].strip().lstrip("#"))
            except ValueError:
                raise ValueError(f"{path}:{n} — 번호가 정수가 아니다: {cols[0]!r}") from None
            prop = cols[2].strip()
            if prop not in PROPOSALS:
                raise ValueError(f"{path}:{n} — 제안은 move·keep·question 중 하나다: {prop!r}")
            if iid in seen:
                raise ValueError(f"{path}:{n} — #{iid} 가 두 번 나온다")
            seen.add(iid)
            out.append({"id": iid, "proposal": prop})
    return out


def mark(conn, rows):
    """`move` 제안 이슈에 `hold:migrate` 를 단다 → 단 번호 목록(이미 달렸거나 닫힌 이슈는 빠진다). 전환일
    1단계다 — 그 뒤 그 이슈는 발사를 거절한다. 되돌리기는 태그를 떼는 것이다."""
    return [r["id"] for r in rows if r["proposal"] == "move" and tracker.add_issue_tag(conn, r["id"], HOLD_TAG)]


def summary(rows):
    n = {p: sum(1 for r in rows if r["proposal"] == p) for p in PROPOSALS}
    flagged = sum(1 for r in rows if r["hits"])
    return (f"옮김 {n['move']} · 남김 {n['keep']} · 물음 {n['question']} · 글 검사에 걸린 이슈 {flagged}")


# ── DB 열기 ────────────────────────────────────────────────────────────────

def connect_ro(path):
    """읽기 전용 연결(`mode=ro`) — 개인 DB 를 읽기만 하는 걸음(`plan` 표시만, `export`)이 쓴다. 스키마를 깔지
    않는다(`tracker.connect` 는 쓰기다)."""
    if not os.path.isfile(path):
        raise FileNotFoundError(f"DB 가 없다: {path}")
    conn = sqlite3.connect(f"file:{urllib.parse.quote(path)}?mode=ro", uri=True, timeout=tracker.BUSY_TIMEOUT_SEC)
    conn.row_factory = sqlite3.Row
    return conn


def db_path(arg=None):
    return arg or tracker.DB_PATH


# ── export·import(결정 D2 — 묶음) ────────────────────────────────────────────

class MigrateError(ValueError):
    """옮기기를 거절했다 — 아무것도 바꾸지 않았다. 글이 곧 사유다."""


class Dirs(collections.namedtuple("Dirs", "reports files project_files")):
    """리포트·첨부·프로젝트 첨부 파일이 사는 세 자리."""

    @classmethod
    def default(cls):
        import issue_file
        import issue_report
        import project_file
        return cls(issue_report.REPORTS_DIR, issue_file.FILES_DIR, project_file.FILES_DIR)


# 묶음에 담는 표(넣는 순서). 이슈 쪽 표는 `issue_id`, 프로젝트 쪽 표는 `project_id` 로 고른다.
BUNDLE_TABLES = ("project", "project_rev", "project_milestone", "project_person", "project_file",
                 "issue", "issue_log", "issue_decision", "issue_report", "issue_file", "issue_dep",
                 "issue_project", "issue_milestone")
_PROJECT_CHILDREN = ("project_rev", "project_milestone", "project_person", "project_file")
_ISSUE_CHILDREN = ("issue_log", "issue_decision", "issue_report", "issue_file", "issue_dep")
BUNDLE_DB, FILES_TAR, MANIFEST = "bundle.db", "files.tar", "manifest.json"
# 팀 DB 의 대응표(Ruling: data 는 A10 의 seal 행이 옮기기 직전 상태를 담는 JSON 자리). 넣기는 kind='issue' 행의
# data 에 묶음 지문(manifest sha256)을 적어 같은 묶음을 두 번 넣지 않는다.
MAP_SCHEMA = ("CREATE TABLE IF NOT EXISTS migrate_map (kind TEXT NOT NULL, old_id INTEGER NOT NULL,"
              " new_id INTEGER, data TEXT NOT NULL DEFAULT '', at TEXT NOT NULL, PRIMARY KEY (kind, old_id))")
# 묶음에 적는 개인 콘솔 주소의 꼴(`[console] url`, 끝 `/` 없음)
_URL = re.compile(r"https?://[^\s\"'<>/]+(?:/[^\s\"'<>]*)?")
# 사람이 답한 결정(`answered_by`)과 그 사람 칸 — 개인 모드의 그 사람은 팀 DB 의 `--me` 다.
_HUMAN_ANSWERS = ("user", "user-via-session")
_TAR_NAME = re.compile(r"(reports)/(\d+)/(\d+)(\.html|\.d/[^\x00]+)|(files)/(\d+)/(\d+)|(project-files)/(\d+)/(\d+)")


def ensure_map(conn):
    conn.execute(MAP_SCHEMA)
    conn.commit()


def personal_console_url():
    """묶음에 적을 개인 콘솔 주소 — 개인 site `[console] url`(끝 `/` 뗌). 적지 않았으면 None(묶음에 칸을 안 둔다 —
    바인드로 지은 기본 주소는 루프백이라 팀 화면에서 쓸 데가 없다). http(s) 주소 꼴이 아니면 `SiteError`."""
    v = sitecfg.get("console.url")
    if v is None:
        return None
    if not isinstance(v, str) or not _URL.fullmatch(v.strip()):
        raise sitecfg.SiteError(f"site.toml 의 console.url 은 http(s) 주소여야 한다 — {sitecfg.site_path()}: {v!r}")
    return v.strip().rstrip("/")


def _max_issue_id(conn, ids):
    """그날 최댓값 — 팀 콘솔이 그다음 번호부터 낸다(spec 4.2). 개인 콘솔 번호대(`PERSONAL_FIRST_ID` 부터) 아래에서
    잰다: seal → undo → 다시 묶기면 개인 DB 다음 번호가 20001 에 머물러 `sqlite_sequence` 를 그대로 쓰면 팀 콘솔
    다음 번호가 상한을 넘는다(리뷰 I2). `sqlite_sequence` 의 다음 번호가 그 아래면 그 값(지운 번호까지 센다), 아니면
    그 아래 실제 행의 최댓값이다 — seal 의 bump 는 sequence 를 정확히 `PERSONAL_FIRST_ID - 1` 에 두므로 「다음 번호 =
    개인 번호대 시작」도 버린다(새 이슈 없이 되돌려 다시 묶는 길). 옮길 번호가 그 위면 그 번호가 최댓값이 된다 —
    import 가 상한으로 거절한다."""
    seq = tracker._next_issue_seq(conn) - 1
    top = conn.execute("SELECT MAX(id) FROM issue WHERE id < ?", (PERSONAL_FIRST_ID,)).fetchone()[0] or 0
    return max([top, seq if seq + 1 < PERSONAL_FIRST_ID else 0, *ids])


def mapped_report(conn, iid, rid):
    """옛 리포트 번호 → 그 이슈의 새 리포트 번호(옮긴 리포트, `migrate_map` kind='report'). 대응이 없거나 대응표가
    없는 DB(옮기기를 하지 않은 콘솔)거나 새 리포트가 그 이슈 것이 아니면 None."""
    try:
        r = conn.execute("SELECT new_id FROM migrate_map WHERE kind='report' AND old_id=?", (int(rid),)).fetchone()
    except sqlite3.OperationalError:
        return None
    if r is None or tracker.get_report(conn, iid, r[0]) is None:
        return None
    return r[0]


def map_put(conn, kind, old_id, new_id, data=None):
    """대응 한 행을 넣거나 바꾼다(판 C 바꿔 달기 — 임시 번호 → 서버 번호, kind 는 `log`·`decision`·`report`·`file`).
    `data` 가 있으면 JSON 글로 적는다. **커밋하지 않는다** — `teamschema.applying` 안에서 불린다. 그래서 커밋하는
    `ensure_map` 대신 표 만들기 글만 돌린다(SQLite 의 표 만들기는 트랜잭션 안에서도 된다)."""
    conn.execute(MAP_SCHEMA)
    conn.execute("INSERT OR REPLACE INTO migrate_map(kind, old_id, new_id, data, at) VALUES(?, ?, ?, ?, ?)",
                 (kind, int(old_id), new_id, json.dumps(data, ensure_ascii=False) if data is not None else "",
                  tracker._now()))


def mapped_file(conn, iid, fid):
    """옛 첨부 번호 → 그 이슈의 새 첨부 번호(판 C 바꿔 달기, kind='file'). `mapped_report` 와 같은 꼴 — 대응이 없거나
    대응표가 없거나 새 첨부가 그 이슈 것이 아니면 None."""
    try:
        r = conn.execute("SELECT new_id FROM migrate_map WHERE kind='file' AND old_id=?", (int(fid),)).fetchone()
    except sqlite3.OperationalError:
        return None
    if r is None or tracker.get_file(conn, iid, r[0]) is None:
        return None
    return r[0]


def mapped_decision(conn, iid, seq):
    """옛 결정 주소 `iid.seq` → 새 주소의 `seq`(판 C 바꿔 달기, kind='decision' 행의 `data` 가 `{"issue_id", "seq_old",
    "seq_new"}`). 대응이 없거나 대응표가 없으면 None."""
    try:
        iid, seq = int(iid), int(seq)
        rows = conn.execute("SELECT data FROM migrate_map WHERE kind='decision'").fetchall()
    except (TypeError, ValueError, sqlite3.OperationalError):
        return None
    for (raw,) in rows:
        try:
            d = json.loads(raw or "{}")
        except ValueError:
            continue
        if isinstance(d, dict) and d.get("issue_id") == iid and d.get("seq_old") == seq:
            return d.get("seq_new")
    return None


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _rows(conn, sql, args=()):
    return [dict(r) for r in conn.execute(sql, args)]


def _split_problems(conn, moving):
    """승인본이 사슬을 가르는 자리 — 옮길 이슈와 남길 열린 이슈가 `parent_id`·`issue_dep` 로 이어졌다(spec 4.1)."""
    cand = open_issues(conn)
    out = []
    for iid, row in cand.items():
        links = [("부모", row.get("parent_id"))] + [
            ("선행", d["dep_id"]) for d in conn.execute("SELECT dep_id FROM issue_dep WHERE issue_id=?", (iid,))]
        for what, other in links:
            if other is None or other not in cand or (iid in moving) == (other in moving):
                continue
            mv, st = (iid, other) if iid in moving else (other, iid)
            out.append(f"#{iid} 의 {what} #{other} — 옮길 #{mv} 와 남길 열린 #{st} 가 이어져 있다")
    return out


_SITE = object()


def export(conn, approved, out_dir, *, dirs=None, now=None, console_url=_SITE):
    """승인본 행들(`read_plan`)의 `move` 이슈만 묶음 디렉터리에 담는다 → manifest dict. 개인 DB 는 읽기만 한다
    (`conn` 은 `connect_ro` 를 권한다). 거절은 `MigrateError` — 물음이 남았다, 열린 업무 이슈가 아니다, 사슬을
    가른다, 묶음 자리에 이미 묶음이 있다.

    읽기는 한 트랜잭션(WAL 스냅숏 하나)이다 — 개인 콘솔이 도는 중이어도 묶음이 한 시점의 모습이다(리뷰 A9 M2).
    `console_url` 은 manifest 에 적을 개인 콘솔 주소다. 안 주면 개인 site 에서 읽고(`personal_console_url`),
    None 이면 칸을 두지 않는다."""
    if console_url is _SITE:
        console_url = personal_console_url()
    own = not conn.in_transaction
    if own:
        conn.execute("BEGIN")
    try:
        return _export(conn, approved, out_dir, dirs=dirs, now=now, console_url=console_url)
    finally:
        if own:
            conn.rollback()


def _export(conn, approved, out_dir, *, dirs, now, console_url):
    dirs = dirs or Dirs.default()
    left = [r["id"] for r in approved if r["proposal"] not in ("move", "keep")]
    if left:
        raise MigrateError(f"물음이 남았다 — move·keep 으로 고쳐라: {', '.join(f'#{i}' for i in left)}")
    ids = sorted(r["id"] for r in approved if r["proposal"] == "move")
    if not ids:
        raise MigrateError("옮길(move) 이슈가 없다")
    cand = open_issues(conn)
    gone = [i for i in ids if i not in cand]
    if gone:
        raise MigrateError(f"열린 업무 이슈가 아니다(닫혔거나 없다): {', '.join(f'#{i}' for i in gone)}")
    split = _split_problems(conn, set(ids))
    if split:
        raise MigrateError("승인본이 사슬을 가른다 — 함께 옮기거나 고리를 정리해라:\n  " + "\n  ".join(split))
    os.makedirs(out_dir, exist_ok=True)
    if any(os.path.exists(os.path.join(out_dir, n)) for n in (BUNDLE_DB, FILES_TAR, MANIFEST)):
        raise MigrateError(f"묶음 자리에 이미 묶음이 있다 — 빈 디렉터리를 주라(앞 export 가 도중에 실패했으면 그 "
                           f"디렉터리를 지우고 다시 쳐라): {out_dir}")
    marks = ",".join("?" * len(KEEP_PROJECTS))
    pids = sorted({r["project_id"] for i in ids for r in conn.execute(
        f"SELECT ip.project_id FROM issue_project ip JOIN project p ON p.id = ip.project_id"
        f" WHERE ip.issue_id=? AND p.key NOT IN ({marks})", (i, *KEEP_PROJECTS))})
    data = {t: [] for t in BUNDLE_TABLES}
    for pid in pids:
        data["project"] += _rows(conn, "SELECT * FROM project WHERE id=?", (pid,))
        for t in _PROJECT_CHILDREN:
            data[t] += _rows(conn, f"SELECT * FROM {t} WHERE project_id=? ORDER BY id", (pid,))
    mids = {m["id"] for m in data["project_milestone"]}
    for i in ids:
        data["issue"] += _rows(conn, "SELECT * FROM issue_task WHERE id=?", (i,))
        for t in _ISSUE_CHILDREN:
            order = "dep_id" if t == "issue_dep" else "id"
            data[t] += _rows(conn, f"SELECT * FROM {t} WHERE issue_id=? ORDER BY {order}", (i,))
        data["issue_project"] += [r for r in _rows(conn, "SELECT * FROM issue_project WHERE issue_id=?", (i,))
                                  if r["project_id"] in pids]
        data["issue_milestone"] += [r for r in _rows(conn, "SELECT * FROM issue_milestone WHERE issue_id=?", (i,))
                                    if r["milestone_id"] in mids]
    # bundle.db — 개인 DB 의 표 정의 그대로(칸 순서까지)
    bpath = os.path.join(out_dir, BUNDLE_DB)
    b = sqlite3.connect(bpath)
    try:
        for t in BUNDLE_TABLES:
            sql = conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (t,)).fetchone()[0]
            b.execute(sql)
            for r in data[t]:
                cols = list(r)
                b.execute(f"INSERT INTO {t} ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                          [r[c] for c in cols])
        b.commit()
    finally:
        b.close()
    # files.tar — 리포트(묶음 디렉터리 포함)·첨부·프로젝트 첨부. 본문 파일이 없는 행은 manifest 에 적는다.
    missing = []
    tpath = os.path.join(out_dir, FILES_TAR)
    with tarfile.open(tpath, "w") as tf:
        def add(src, arc):
            if os.path.isfile(src):
                tf.add(src, arcname=arc, recursive=False)
            else:
                missing.append(arc)
        for r in data["issue_report"]:
            add(os.path.join(dirs.reports, str(r["issue_id"]), f"{r['id']}.html"),
                f"reports/{r['issue_id']}/{r['id']}.html")
            bdir = os.path.join(dirs.reports, str(r["issue_id"]), f"{r['id']}.d")
            for root, _ds, fs in sorted(os.walk(bdir)):
                for fn in sorted(fs):
                    p = os.path.join(root, fn)
                    rel = os.path.relpath(p, bdir).replace(os.sep, "/")
                    add(p, f"reports/{r['issue_id']}/{r['id']}.d/{rel}")
        for r in data["issue_file"]:
            add(os.path.join(dirs.files, str(r["issue_id"]), str(r["id"])), f"files/{r['issue_id']}/{r['id']}")
        for r in data["project_file"]:
            add(os.path.join(dirs.project_files, str(r["project_id"]), str(r["id"])),
                f"project-files/{r['project_id']}/{r['id']}")
    man = {
        "version": 1,
        "issues": ids,
        "max_issue_id": _max_issue_id(conn, ids),
        "created": now or tracker._now(),
        "sessions": {str(i): conn.execute("SELECT COUNT(*) FROM issue_session WHERE issue_id=?", (i,)).fetchone()[0]
                     for i in ids},
        "projects": [p["key"] for p in data["project"]],
        "missing": missing,
        "files": {BUNDLE_DB: _sha256(bpath), FILES_TAR: _sha256(tpath)},
    }
    if console_url:
        man["console_url"] = console_url
    tmp = os.path.join(out_dir, MANIFEST + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(man, f, ensure_ascii=False, indent=1)
        f.write("\n")
    os.replace(tmp, os.path.join(out_dir, MANIFEST))
    return man


def _cols(conn, table):
    return [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]


def _insert(conn, table, row, *, keep_id=False):
    row = {k: v for k, v in row.items() if keep_id or k != "id"}
    cur = conn.execute(f"INSERT INTO {table} ({','.join(row)}) VALUES ({','.join('?' * len(row))})", list(row.values()))
    return cur.lastrowid


def _write_file(path, data):
    """파일 하나(700/600) — 시험이 이 자리를 깨뜨려 되감기를 잰다."""
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)
    os.chmod(path, 0o600)


def _read_manifest(bundle_dir):
    mpath = os.path.join(bundle_dir, MANIFEST)
    try:
        with open(mpath, "rb") as f:
            raw = f.read()
        man = json.loads(raw.decode("utf-8"))
    except (OSError, ValueError) as e:
        raise MigrateError(f"manifest 를 못 읽었다 — {mpath}: {e}") from e
    if not isinstance(man, dict) or man.get("version") != 1 or not isinstance(man.get("issues"), list):
        raise MigrateError(f"manifest 꼴이 아니다 — {mpath}")
    for name in (BUNDLE_DB, FILES_TAR):
        want = (man.get("files") or {}).get(name)
        p = os.path.join(bundle_dir, name)
        if not os.path.isfile(p) or _sha256(p) != want:
            raise MigrateError(f"{name} 의 sha256 이 manifest 와 다르다 — 묶음을 다시 받아라")
    return man, hashlib.sha256(raw).hexdigest()


def _tar_target(name, dirs, m, moving):
    """묶음 안 이름 → 팀 쪽 자리. 대응(m)에 없는 행의 파일이면 None(그 행은 묶음에 없다). 옮기는 이슈 밖 자리,
    `..`, 모르는 꼴은 `MigrateError`."""
    g = _TAR_NAME.fullmatch(name)
    if not g or ".." in name.split("/") or (not g.group(8) and int(g.group(2) or g.group(6)) not in moving):
        raise MigrateError(f"files.tar 에 모르는 이름이 있다: {name!r}")
    if g.group(1):
        iid, old, rest = int(g.group(2)), int(g.group(3)), g.group(4)
        new = m["report"].get(old)
        if new is None:
            return None
        if rest == ".html":
            return os.path.join(dirs.reports, str(iid), f"{new}.html")
        return os.path.join(dirs.reports, str(iid), f"{new}.d", *rest[3:].split("/"))
    if g.group(5):
        iid, old = int(g.group(6)), int(g.group(7))
        new = m["file"].get(old)
        return None if new is None else os.path.join(dirs.files, str(iid), str(new))
    old_pid, old = int(g.group(9)), int(g.group(10))
    new_pid, new = m["project"].get(old_pid), m["project_file"].get(old)
    return None if new is None or new_pid is None else os.path.join(dirs.project_files, str(new_pid), str(new))


def import_bundle(conn, bundle_dir, me_login, *, dirs=None, now=None, dry_run=False):
    """묶음을 팀 DB 에 넣는다 → {"noop", "moved", "projects", "dropped_deps"}. 한 트랜잭션이다 — 이슈는 같은 번호로,
    로그·결정·리포트·첨부·프로젝트는 새 번호로 넣고 `migrate_map` 에 대응을 남긴다. 결정의 `log_id`, 사람 칸
    (`"me"`·`"user"` → `--me`), 닫힌 선행 고리(지우고 로그 한 줄)를 고친다. 마지막에 다음 이슈 번호를 개인 DB 의
    그날 최댓값 + 1 로 올린다.

    거절(`MigrateError`, 아무것도 안 바꿈 — 대응표도 만들지 않는다): 묶음이 깨졌다, `--me` 가 없다, 넣은 뒤 다음
    이슈 번호가 상한(팀 site `[issue] id_ceiling`, 없으면 20000)을 넘는다, manifest 의 개인 콘솔 주소가 주소 꼴이
    아니다, 이미 있는 이슈 번호·프로젝트 키, 파일 자리에 이미 파일이 있다. 첫 로그 「개인 콘솔 세션 N개 — 기록은
    개인 콘솔 #N」 에는 manifest 에 개인 콘솔 주소가 있으면 `<주소>/issues/<N>` 을 붙인다(spec 4.1). 같은
    묶음(manifest sha256)을 이미 넣었으면 아무것도 안 하고 `noop=True`. 넣는 도중 깨지면 DB 를 되감고 쓴 파일을
    지운 뒤 그 예외를 다시 올린다.

    `dry_run` 이면 같은 검사와 넣기를 트랜잭션 안에서 다 해 본 뒤 되감는다 — 파일은 쓰지 않고(자리가 비었는지만
    본다) 다음 번호도 올리지 않는다. 결과에 `dry_run=True`."""
    dirs = dirs or Dirs.default()
    now = now or tracker._now()
    import people
    man, sha = _read_manifest(bundle_dir)
    me = people.by_login(conn, me_login)
    if me is None or me["disabled"]:
        raise MigrateError(f"팀 DB 에 켜진 사람 {me_login!r} 이 없다 — 팀 서버에서 watchdog-server user add {me_login} 로 먼저 넣어라")
    me = me["id"]
    try:
        done = conn.execute("SELECT 1 FROM migrate_map WHERE kind='issue' AND data=? LIMIT 1", (sha,)).fetchone()
    except sqlite3.OperationalError:
        done = None                                    # 대응표가 없다 — 아직 아무것도 안 넣었다
    if done:
        return {"noop": True, "dry_run": bool(dry_run), "moved": [], "projects": [], "dropped_deps": []}
    # 팀 콘솔 다음 번호의 상한(리뷰 I2) — 넘으면 팀 콘솔이 새 이슈를 하나도 못 만들고 번호는 내려가지 않는다.
    # 팀 site 에 상한이 없으면 개인 콘솔 번호대 바로 아래(20000)를 쓴다.
    ceiling = config.issue_id_ceiling() or PERSONAL_FIRST_ID - 1
    nxt = max([int(man.get("max_issue_id") or 0), *map(int, man["issues"])]) + 1
    if nxt > ceiling:
        raise MigrateError(f"넣으면 팀 콘솔 다음 이슈 번호가 #{nxt} 가 되어 번호 상한 {ceiling} 을 넘는다 — 팀 콘솔이 새 "
                           f"이슈를 못 만든다. 아무것도 넣지 않았다. 옮길 이슈 번호가 상한 위면 승인본에서 빼고, 아니면 "
                           f"개인 콘솔에서 export 를 이 판으로 다시 쳐라")
    link = man.get("console_url")
    if link is not None and not (isinstance(link, str) and _URL.fullmatch(link)):
        raise MigrateError(f"manifest 의 console_url 이 http(s) 주소 꼴이 아니다: {link!r}")
    link = (link or "").rstrip("/")
    b = connect_ro(os.path.join(bundle_dir, BUNDLE_DB))
    try:
        data = {t: _rows(b, f"SELECT * FROM {t}") for t in BUNDLE_TABLES}
        for t in BUNDLE_TABLES:
            extra = [c for c in _cols(b, t) if c not in _cols(conn, t)]
            if extra:
                raise MigrateError(f"팀 DB 의 {t} 표에 없는 칸이 묶음에 있다: {extra} — 팀 콘솔을 같은 판으로 맞춰라")
    finally:
        b.close()
    ids = [r["id"] for r in data["issue"]]
    if sorted(ids) != sorted(man["issues"]):
        raise MigrateError("bundle.db 의 이슈와 manifest 의 이슈 목록이 다르다")
    taken = [i for i in ids if conn.execute("SELECT 1 FROM issue WHERE id=?", (i,)).fetchone()]
    if taken:
        raise MigrateError(f"팀 DB 에 이미 있는 이슈 번호다 — 덮어쓰지 않는다: {', '.join(f'#{i}' for i in taken)}")
    keys = [p["key"] for p in data["project"]
            if conn.execute("SELECT 1 FROM project WHERE key=?", (p["key"],)).fetchone()]
    if keys:
        raise MigrateError(f"팀 DB 에 이미 있는 프로젝트 키다: {', '.join(keys)}")
    busy = [d for i in ids for d in (os.path.join(dirs.reports, str(i)), os.path.join(dirs.files, str(i)))
            if os.path.exists(d)]
    if busy:
        raise MigrateError(f"파일 자리에 이미 무엇이 있다(리허설 잔재? 앞 import 가 도중에 죽었고 팀 DB 에 그 이슈가 "
                           f"없으면 그 디렉터리를 지우고 다시 쳐라): {', '.join(busy)}")
    moving = set(ids)
    m = {k: {} for k in ("project", "milestone", "project_file", "log", "decision", "report", "file")}
    written, dropped = [], []
    conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        conn.execute(MAP_SCHEMA)                       # 트랜잭션 안 — dry-run·되감기면 표도 남지 않는다(리뷰 A9 M1)
        for p in data["project"]:
            m["project"][p["id"]] = _insert(conn, "project", p)
        for t in _PROJECT_CHILDREN:
            for r in data[t]:
                new = _insert(conn, t, dict(r, project_id=m["project"][r["project_id"]]))
                if t == "project_milestone":
                    m["milestone"][r["id"]] = new
                elif t == "project_file":
                    m["project_file"][r["id"]] = new
        for r in data["issue"]:
            # 옮기는 중 표식(`hold:migrate`)은 개인 콘솔 몫이다 — 팀 콘솔로 가면 옮긴 이슈가 거기서도 발사를 거절한다.
            tags = [t for t in tracker.norm_tags(r.get("tags")).split(",") if t and t != HOLD_TAG]
            r = dict(r, tags=",".join(tags), created_by=r.get("created_by") or me)
            if "req_id" in r:
                r["req_id"] = None      # 요건 번호는 콘솔마다 다르다(이슈 #1556) — 옮기면 남의 요건을 가리킨다. is_req 는 유지
            if r.get("owner") == "me" and r.get("owner_user") is None:
                r["owner_user"] = me
            if r.get("project_id") is not None:
                r["project_id"] = m["project"].get(r["project_id"])
            _insert(conn, "issue", r, keep_id=True)
            n = int((man.get("sessions") or {}).get(str(r["id"]), 0))
            first = f"개인 콘솔 세션 {n}개 — 기록은 개인 콘솔 #{r['id']}"
            if link:
                first += f": {link}/issues/{r['id']}"                  # spec 4.1 「한 줄과 링크」
            _insert(conn, "issue_log", {"issue_id": r["id"], "at": r["created"],
                                        "text": first,
                                        "src_kind": "cli", "src_detail": "migrate import"})
        for r in data["issue_log"]:
            m["log"][r["id"]] = _insert(conn, "issue_log", r)
        for r in data["issue_decision"]:
            r = dict(r, log_id=m["log"].get(r["log_id"]) if r.get("log_id") is not None else None)
            if r.get("answered_by") in _HUMAN_ANSWERS and r.get("answered_user") is None:
                r["answered_user"] = me
            m["decision"][r["id"]] = _insert(conn, "issue_decision", dict(r, carried_from=None, carried_to=None))
        for r in data["issue_decision"]:
            # 이월 고리는 옮긴 결정끼리만 잇는다 — 옮기지 않은 결정의 옛 번호는 팀 DB 에서 남의 결정이다
            conn.execute("UPDATE issue_decision SET carried_from=?, carried_to=? WHERE id=?",
                         (m["decision"].get(r.get("carried_from")), m["decision"].get(r.get("carried_to")),
                          m["decision"][r["id"]]))
        for r in data["issue_report"]:
            m["report"][r["id"]] = _insert(conn, "issue_report", r)
        for r in data["issue_file"]:
            m["file"][r["id"]] = _insert(conn, "issue_file", r)
        for r in data["issue_dep"]:
            if r["dep_id"] in moving:
                _insert(conn, "issue_dep", r, keep_id=True)
            else:
                dropped.append((r["issue_id"], r["dep_id"]))
                _insert(conn, "issue_log", {
                    "issue_id": r["issue_id"], "at": now, "src_kind": "cli", "src_detail": "migrate import",
                    "text": f"선행 #{r['dep_id']} 고리를 지웠다 — 옮기지 않은(개인 콘솔에 남은) 이슈라 팀 콘솔에 없다"})
        for r in data["issue_project"]:
            _insert(conn, "issue_project", dict(r, project_id=m["project"][r["project_id"]]), keep_id=True)
        for r in data["issue_milestone"]:
            _insert(conn, "issue_milestone", dict(r, milestone_id=m["milestone"][r["milestone_id"]]), keep_id=True)
        for i in ids:
            conn.execute("INSERT INTO migrate_map(kind, old_id, new_id, data, at) VALUES('issue',?,?,?,?)",
                         (i, i, sha, now))
        for kind in ("project", "milestone", "project_file", "log", "decision", "report", "file"):
            conn.executemany("INSERT INTO migrate_map(kind, old_id, new_id, at) VALUES(?,?,?,?)",
                             [(kind, old, new, now) for old, new in m[kind].items()])
        with tarfile.open(os.path.join(bundle_dir, FILES_TAR)) as tf:
            for mem in tf.getmembers():
                if not mem.isfile():
                    raise MigrateError(f"files.tar 에 일반 파일이 아닌 것이 있다: {mem.name!r}")
                dest = _tar_target(mem.name, dirs, m, moving)
                if dest is None:
                    continue
                if os.path.exists(dest):
                    raise MigrateError(f"파일 자리에 이미 파일이 있다: {dest}")
                if dry_run:
                    continue
                written.append(dest)
                _write_file(dest, tf.extractfile(mem).read())
        if dry_run:
            conn.rollback()
        else:
            tracker.bump_next_issue_id(conn, int(man["max_issue_id"]) + 1)     # 이 함수가 커밋한다
            conn.commit()                                                     # 이미 높으면 안 하므로 여기서 한 번 더
    except BaseException:
        conn.rollback()
        for p in reversed(written):
            try:
                os.remove(p)
            except OSError:
                pass
        _prune_empty(dirs, ids, m)
        raise
    return {"noop": False, "dry_run": bool(dry_run), "moved": ids,
            "projects": [p["key"] for p in data["project"]], "dropped_deps": dropped}


def _prune_empty(dirs, ids, m):
    """되감은 뒤 이번 넣기가 만든 빈 디렉터리를 지운다(안이 빈 것만)."""
    cands = [os.path.join(dirs.reports, str(i)) for i in ids] + [os.path.join(dirs.files, str(i)) for i in ids]
    cands += [os.path.join(dirs.project_files, str(p)) for p in m["project"].values()]
    cands += [os.path.join(dirs.reports, str(i), f"{r}.d") for i in ids for r in m["report"].values()]
    for d in sorted(cands, key=len, reverse=True):
        for root, _ds, _fs in sorted(os.walk(d, topdown=False), reverse=True):
            try:
                os.rmdir(root)
            except OSError:
                pass


# ── seal·undo(타워 개인 DB — 안내 행과 되돌리기, spec 4.4·4.6) ─────────────────────

# 개인 콘솔 새 이슈의 첫 번호(Z1) — 팀 콘솔의 `issue.id_ceiling = 20000` 바로 위.
PERSONAL_FIRST_ID = 20001
SEAL_KIND, SEAL_PROJECT_KIND = "seal", "seal-project"
MOVED_LOG = "팀 콘솔로 옮김 — {url}"
UNDO_LOG = "옮기기 되돌림"
_TEAM_URL = re.compile(r"https?://[^\s\"'<>]+")


def _team_issue_url(team_url, iid):
    base = (team_url or "").strip().rstrip("/")
    if not _TEAM_URL.fullmatch(base):
        raise MigrateError(f"팀 콘솔 주소가 http(s):// 로 시작하는 주소가 아니다: {team_url!r}")
    return f"{base}/issues/{iid}"


def _map_row(conn, kind, old_id):
    try:
        r = conn.execute("SELECT data FROM migrate_map WHERE kind=? AND old_id=?", (kind, int(old_id))).fetchone()
    except sqlite3.OperationalError:          # 대응표가 없는 DB — 옮기기를 한 번도 하지 않았다
        return None
    if r is None:
        return None
    try:
        return json.loads(r[0] or "{}")
    except ValueError:
        return {}


def seal_state(conn, iid):
    """seal 이 적어 둔 옮기기 직전 상태 {"state", "end_kind", "tags", "url"} — 안내 행이 아니면 None."""
    return _map_row(conn, SEAL_KIND, iid)


def sealed_link(conn, iid):
    """안내 행이면 그 이슈가 간 곳의 주소, 아니면 None — 이슈 화면 맨 위 줄이 쓴다. 팀 콘솔로 옮긴 안내 행은 팀 콘솔의
    http(s) 주소, 팀으로 올린 안내 행(이슈 #2294 판 C 3.6, `seal_one`)은 이 콘솔의 로컬 경로 `/issues/<새 번호>` 다."""
    st = seal_state(conn, iid)
    url = (st or {}).get("url") or ""
    return url if _TEAM_URL.fullmatch(url) or _LOCAL_ISSUE.fullmatch(url) else None


_LOCAL_ISSUE = re.compile(r"/issues/\d+")
PROMOTED_LOG = "팀 이슈 #{new_id} 로 올림"


def seal_one(conn, old_id, new_id, link, *, log=None, at=None):
    """이슈 한 건을 안내 행으로 만든다 — `seal` 의 이슈 한 건 몸통(이슈 #2294 판 C 3.6 이 떼어 냈다). 대응표
    `migrate_map(kind='seal')` 행에 `new_id` 와 옮기기 직전 `state`·`end_kind`·`tags`·`url`(= `link`)을 적고, 상태
    `done`·종료 유형 `인계`, 태그에서 `hold:migrate` 를 떼고, 마지막 로그 `log`(없으면 「팀 이슈 #<새 번호> 로 올림」)를
    남긴다 — 한 트랜잭션이다(대응표 행·상태·로그가 같이 들어가거나 같이 안 들어간다). 이미 안내 행이면 아무것도 안
    한다(올리기를 다시 돌려도 두 번 봉하지 않는다). 커밋한다."""
    if seal_state(conn, old_id) is not None:
        return
    row = tracker.get(conn, old_id)
    if row is None:
        raise MigrateError(f"#{old_id} 는 없다")
    conn.execute(MAP_SCHEMA)                    # 커밋하지 않는 표 만들기 — 아래 한 트랜잭션에 든다
    data = {"state": row["state"], "end_kind": row.get("end_kind") or "", "tags": row["tags"] or "", "url": link}
    tags = ",".join(t for t in (row["tags"] or "").split(",") if t and t != HOLD_TAG)
    try:
        conn.execute("INSERT INTO migrate_map(kind, old_id, new_id, data, at) VALUES(?, ?, ?, ?, ?)",
                     (SEAL_KIND, int(old_id), int(new_id), json.dumps(data, ensure_ascii=False), at or tracker._now()))
        if not tracker.update(conn, old_id, state="done", end_kind="인계", tags=tags, commit=False):
            raise MigrateError(f"#{old_id} 의 상태를 못 바꿨다")
        if tracker.add_log(conn, old_id, log or PROMOTED_LOG.format(new_id=new_id)) is None:   # 커밋한다
            raise MigrateError(f"#{old_id} 에 로그를 못 남겼다")
    except BaseException:
        conn.rollback()
        raise


def unmoved_parent(conn, row):
    """팀 콘솔에서 넣은 이슈(`migrate_map` kind='issue')의 부모 번호가 이 DB 에 없으면 그 번호, 아니면 None.
    부모가 닫혀 개인 콘솔에 남은 경우다(spec 4.1 표) — 화면은 링크 대신 「개인 콘솔 #N(옮기지 않음)」 글을 쓴다.
    넣은 이슈가 아니면 None — 옮기기와 무관하게 끊긴 참조를 개인 콘솔 탓으로 지어내지 않는다."""
    pid = (row or {}).get("parent_id")
    if not pid or tracker.get(conn, pid) is not None:
        return None
    try:
        hit = conn.execute("SELECT 1 FROM migrate_map WHERE kind='issue' AND old_id=?", (row["id"],)).fetchone()
    except sqlite3.OperationalError:
        return None
    return pid if hit else None


def _refuse_team_db(conn, what):
    """seal·undo 는 타워의 개인 콘솔 DB 에서만 친다 — 팀 쪽이면 아무것도 쓰기 전에 `MigrateError`(리뷰 A10 I1).
    팀 DB 에서 seal 하면 방금 넣은 열린 이슈가 모두 닫히고 다음 번호가 20001 이 되어 팀 site 의 상한 20000 을
    넘는다 — 팀 콘솔은 새 이슈를 하나도 못 만들고, undo 는 번호를 내리지 않아 못 푼다. 그래서 둘을 본다:
    import 를 받은 DB(대응표 kind='issue' 행 — 팀 DB 사본을 `--db` 로 준 경우)인지, 팀 서버 DB(일지 표 `team_change`
    가 있다 — 이슈 #2294 판 B 의 서버 모듈이 만든다. 빈 서버 DB 도 대응표 행이 없으므로 이 조건이 막는다)인지 본다(팀 모드
    셸 조건은 팀 모드와 함께 걷었다, 이슈 #2294). 대응표 표를 만들기(`ensure_map`) 전에 부른다."""
    why = None
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='team_change'").fetchone():
        why = "이 DB 는 팀 서버 DB 다(team_change 표가 있다)"
    try:
        hit = conn.execute("SELECT 1 FROM migrate_map WHERE kind='issue' LIMIT 1").fetchone()
    except sqlite3.OperationalError:
        hit = None                                     # 대응표가 없다 — import 를 받은 적 없는 DB
    if hit and why is None:
        why = "이 DB 는 import 를 받은 팀 DB 다(migrate_map 에 kind='issue' 행)"
    if why:
        raise MigrateError(f"{what} 는 타워의 개인 콘솔 DB 에서 친다 — {why}. 팀 DB 에서 치면 다음 이슈 번호가 "
                           f"상한 20000 을 넘어 팀 콘솔이 새 이슈를 못 만든다. 아무것도 바꾸지 않았다")


def _moving_ids(approved):
    ids = [r["id"] for r in approved if r["proposal"] == "move"]
    if not ids:
        raise MigrateError("승인본에 move 이슈가 없다")
    return ids


def seal(conn, approved, team_url, *, now=None):
    """(타워 개인 DB) 승인본의 move 이슈를 같은 번호의 안내 행으로 만든다 → {"sealed", "already", "projects",
    "next_id"}.

    이슈마다 옮기기 직전 `state`·`end_kind`·태그를 `migrate_map(kind='seal')` 에 적고 상태 `done`·종료 유형 `인계`,
    태그에서 `hold:migrate` 를 떼고, 마지막 로그 「팀 콘솔로 옮김 — <팀 주소>/issues/<N>」 을 남긴다 — 한 이슈가 한
    트랜잭션이다(대응표 행, 상태, 로그가 같이 들어가거나 같이 안 들어간다). 본문과 로그는 지우지 않는다.
    연결 프로젝트(`console-hub` 밖)는 상태를 `moved`(「팀 콘솔로 옮김」)로, 직전 상태는 kind='seal-project' 에.
    마지막에 다음 번호를 20001 로 올린다.

    이미 안내 행인 이슈(대응표에 seal 행)는 건너뛴다 — 두 번 치면 아무것도 바뀌지 않는다. 그 밖에 없는 번호나
    열린 이슈가 아닌 번호가 있으면 아무것도 바꾸기 전에 `MigrateError`."""
    _refuse_team_db(conn, "seal")
    ids = _moving_ids(approved)
    _team_issue_url(team_url, 0)
    ensure_map(conn)
    already = [i for i in ids if seal_state(conn, i) is not None]
    bad = []
    for i in ids:
        if i in already:
            continue
        row = tracker.get(conn, i)
        if row is None:
            bad.append(f"#{i} 는 없다")
        elif row["state"] not in OPEN_STATES:
            bad.append(f"#{i} 는 열린 이슈가 아니다({row['state']})")
    if bad:
        raise MigrateError("안내 행으로 만들 수 없다 — " + "; ".join(bad))
    at = now or tracker._now()
    done = []
    for i in ids:
        if i in already:
            continue
        url = _team_issue_url(team_url, i)
        seal_one(conn, i, i, url, log=MOVED_LOG.format(url=url), at=at)
        done.append(i)
    projects = []
    for i in ids:
        for p in tracker.projects_of_issue(conn, i):
            if p["key"] in KEEP_PROJECTS or p["state"] == "moved" or _map_row(conn, SEAL_PROJECT_KIND, p["id"]):
                continue
            conn.execute("INSERT INTO migrate_map(kind, old_id, new_id, data, at) VALUES(?, ?, ?, ?, ?)",
                         (SEAL_PROJECT_KIND, p["id"], p["id"],
                          json.dumps({"state": p["state"], "key": p["key"]}, ensure_ascii=False), at))
            if not tracker.project_update(conn, p["id"], state="moved"):              # 커밋한다
                conn.rollback()
                raise MigrateError(f"프로젝트 {p['key']} 의 상태를 못 바꿨다")
            projects.append(p["key"])
    tracker.bump_next_issue_id(conn, PERSONAL_FIRST_ID)
    return {"sealed": done, "already": already, "projects": projects, "next_id": PERSONAL_FIRST_ID}


def undo(conn, approved):
    """(타워 개인 DB, 첫 착지 전까지) seal 을 되돌린다 → {"restored", "projects", "waits"}.

    seal 행이 있는 이슈마다 상태·종료 유형·태그를 옮기기 직전 값으로 되돌리고 「옮기기 되돌림」 한 줄을 더한 뒤
    그 행을 지운다(다시 치면 할 것이 없다, 다시 seal 할 수 있다). 마지막 로그 「팀 콘솔로 옮김 …」 은 지우지 않는다.
    태그 중 `hold:migrate` 는 되돌리지 않는다 — 되돌리기는 옮기기를 접는 것이라, 남기면 그 이슈가 발사를 계속
    거절한다(다시 옮기려면 `plan --mark` 부터). 프로젝트도 직전 상태로. 다음 번호(20001)는 되돌리지 않는다.
    `waits` 는 되살린 `wait:*` 태그(이슈 번호 → 목록)다 — 그 기다림이 풀리면 재개 세션이 다시 뜬다."""
    _refuse_team_db(conn, "undo")
    ids = _moving_ids(approved)
    restored, projects, waits = [], [], {}
    for i in ids:
        st = seal_state(conn, i)
        if st is None or tracker.get(conn, i) is None:
            continue
        tags = ",".join(t for t in (st.get("tags") or "").split(",") if t and t != HOLD_TAG)
        state = st.get("state") if st.get("state") in tracker.STATES else "open"
        fields = {"state": state, "tags": tags}
        if state == "done":
            fields["end_kind"] = st.get("end_kind") or ""
        try:
            if not tracker.update(conn, i, commit=False, **fields):
                raise MigrateError(f"#{i} 의 상태를 못 되돌렸다")
            conn.execute("DELETE FROM migrate_map WHERE kind=? AND old_id=?", (SEAL_KIND, i))
            if tracker.add_log(conn, i, UNDO_LOG) is None:                              # 커밋한다
                raise MigrateError(f"#{i} 에 로그를 못 남겼다")
        except BaseException:
            conn.rollback()
            raise
        restored.append(i)
        w = [t for t in tags.split(",") if t.startswith("wait:")]
        if w:
            waits[i] = w
    for i in ids:
        for p in tracker.projects_of_issue(conn, i):
            st = _map_row(conn, SEAL_PROJECT_KIND, p["id"])
            if st is None:
                continue
            prev = st.get("state") if st.get("state") in tracker.PROJECT_STATES else "active"
            conn.execute("DELETE FROM migrate_map WHERE kind=? AND old_id=?", (SEAL_PROJECT_KIND, p["id"]))
            if not tracker.project_update(conn, p["id"], state=prev):                  # 커밋한다
                conn.rollback()
                raise MigrateError(f"프로젝트 {p['key']} 의 상태를 못 되돌렸다")
            projects.append(p["key"])
    return {"restored": restored, "projects": projects, "waits": waits}


# ── 판 E 번호 맞추기(이슈 #2294, spec 2026-12-03-team-shape-pan-e-143-cutover 3.2) ─────────────────────

CUTOVER_KEY = "team.cutover_ids"


class CutoverRefused(ValueError):
    """번호 맞추기를 거절했다 — 아무것도 쓰지 않았다(상한을 넘는 표가 있다, 이미 합류한 콘솔이다)."""


def cutover_show(conn):
    """적어 둔 번호 맞추기 기록 `{"at", "first_ids", "personal_next"}` — 없으면 None. 읽기만 한다.

    행이 있는데 꼴이 깨졌으면 `CutoverRefused` 다 — 「없음」으로 읽으면 `cutover_ids` 가 다시 재고 덮는데, 이미 올린
    seq 는 규칙상 버리므로 그사이 지운 번호만큼 서버 첫 번호가 내려가 개인 번호와 겹칠 수 있다(판 E 리뷰 Minor 1·2)."""
    r = conn.execute("SELECT value FROM setting WHERE key=?", (CUTOVER_KEY,)).fetchone()
    if r is None:
        return None
    try:
        data = json.loads(r[0])
    except (TypeError, ValueError):
        data = None

    def _ids(v):
        return isinstance(v, dict) and bool(v) and all(isinstance(k, str) and type(n) is int for k, n in v.items())
    if not (isinstance(data, dict) and isinstance(data.get("at"), str)
            and _ids(data.get("first_ids")) and _ids(data.get("personal_next"))):
        raise CutoverRefused(f"설정 {CUTOVER_KEY} 의 기록이 깨졌다 — 손으로 고치기 전에는 다시 재지 않는다")
    return {k: data[k] for k in ("at", "first_ids", "personal_next")}


def _cutover_top(conn, table, start):
    """`table` 의 그날 최댓값 `M` — 번호대 시작 아래 실제 행의 최댓값과 `sqlite_sequence` 의 값 가운데 큰 것.
    `seq + 1` 이 번호대 시작보다 작을 때만 `seq` 를 센다(지운 번호까지 센다). 이미 올려 둔 값(`start - 1` 이상)은
    버린다 — `_max_issue_id` 의 규칙을 표 이름으로 일반화했다."""
    top = conn.execute(f"SELECT MAX(id) FROM {table} WHERE id < ?", (start,)).fetchone()[0] or 0
    r = conn.execute("SELECT seq FROM sqlite_sequence WHERE name=?", (table,)).fetchone()
    seq = int(r[0]) if r is not None and r[0] is not None else 0
    return max(top, seq if seq + 1 < start else 0)


def cutover_ids(conn, bands=None):
    """전환하는 날의 번호 순서(작성자 판단 11) — 서버 첫 번호를 재고 개인 다음 번호를 올린다, 한 트랜잭션으로.

    `bands` 는 표 → (개인 번호대 시작, 서버 상한). 기본은 `teamrange` 의 일곱 표. 차례: `BEGIN IMMEDIATE`(콘솔이
    쓰는 중이면 `tracker.BUSY_TIMEOUT_SEC` 기다린다) → 기록이 이미 있으면 바꾸지 않고 그 값(`new=False`) → 합류한
    콘솔이면 거절(팀 사본 행이 번호대 시작 아래에 있어 `M` 에 섞인다) → 표마다 `M` → `M + 1` 이 상한을 넘는 표가
    있으면 거절 → 표마다 `tracker.bump_next_id(..., commit=False)` → `team.cutover_ids` 에 JSON → 커밋.
    잠금 안에서 재고 올리므로 그 사이에 개인 행이 끼어들 틈이 없다. 거절·예외면 되돌리고 다시 던진다.

    호출자 트랜잭션 안에서는 부르지 않는다(`RuntimeError`) — 그 트랜잭션의 쓰기를 함께 커밋하게 된다.
    돌려주는 값 `{"at", "first_ids": {표: M+1}, "personal_next": {표: 시작}, "new": bool}`."""
    if bands is None:
        bands = {t: (teamrange.personal_first(t), teamrange.CEILINGS[t]) for t in teamrange.TABLES}
    if conn.in_transaction:
        raise RuntimeError("번호 맞추기는 호출자 트랜잭션 밖에서 부른다")
    unknown = sorted(set(bands) - tracker._table_names(conn))   # 표 이름이 SQL 글자로 들어간다
    if unknown:
        raise ValueError(f"없는 표다: {', '.join(unknown)}")
    conn.execute("BEGIN IMMEDIATE")
    try:
        prev = cutover_show(conn)
        if prev is not None:
            conn.rollback()
            return {**prev, "new": False}
        if teamrange.joined(conn):
            raise CutoverRefused("이미 합류한 콘솔이다 — 번호 맞추기는 합류 전에 한 번만 한다")
        tops = {t: _cutover_top(conn, t, start) for t, (start, _ceil) in bands.items()}
        over = [f"{t}(다음 {tops[t] + 1} > 상한 {ceil})" for t, (_start, ceil) in bands.items() if tops[t] + 1 > ceil]
        if over:
            raise CutoverRefused("서버 상한을 넘는 표가 있다 — " + ", ".join(over))
        for t, (start, _ceil) in bands.items():
            tracker.bump_next_id(conn, t, start, commit=False)
        result = {"at": tracker._now(), "first_ids": {t: tops[t] + 1 for t in bands},
                  "personal_next": {t: start for t, (start, _ceil) in bands.items()}}
        conn.execute("INSERT INTO setting(key, value, updated) VALUES(?, ?, ?) "
                     "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated=excluded.updated",
                     (CUTOVER_KEY, json.dumps(result, ensure_ascii=False), result["at"]))
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    return {**result, "new": True}


def first_ids_toml(result):
    """서버 사이트에 그대로 붙일 `[server.first_ids]` 절 — 주석 한 줄(개행 없음) 뒤 `teamrange.TABLES` 차례."""
    nxt = result.get("personal_next") or {}
    note = ", ".join(f"{t} {nxt[t]}" for t in teamrange.TABLES if t in nxt)
    head = " ".join(f"# 판 E 번호 맞추기 {result.get('at', '')} — 개인 다음 번호 {note}".split())
    first = result["first_ids"]
    order = [t for t in teamrange.TABLES if t in first] + [t for t in first if t not in teamrange.TABLES]
    return "\n".join([head, "[server.first_ids]", *(f"{t} = {int(first[t])}" for t in order)]) + "\n"
