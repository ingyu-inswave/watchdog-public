"""서버 이슈 API 시험 도우미(이슈 #2294 판 B 작업 4·5) — 임시 서버 DB 위에 서버를 루프백 빈 포트에 띄운다.

사람 둘(alice·bob, 각자 연결 토큰 하나), 팀 프로젝트 `team`, 켜진 팀 레포 `edge`(꺼진 `old`)를 깔아 둔다. DB 는 루트
conftest 가 시험마다 임시로 돌린 `tracker.DB_PATH` 이고 리포트·첨부 트리도 임시다. 네트워크는 루프백뿐이다."""
import http.client
import itertools
import json
import threading

import release
import tracker

from server import app, conntoken, db, people_srv

_ops = itertools.count(1)


def op():
    return f"op-{next(_ops)}"


class Api:
    def __init__(self, port, tokens):
        self.port, self.tokens = port, tokens

    def call(self, method, path, body=None, *, who="alice", token=None, ctype=None, headers=None, raw=None):
        """→ (코드, 머리 사전, JSON 이면 사전 아니면 바이트). `body` 는 JSON 으로, `raw` 는 날 바이트로 싣는다."""
        h = dict(headers or {})
        h.setdefault("X-Watchdog-Version", f"{release.compat()}.{release.number()}")
        tok = token if token is not None else self.tokens.get(who)
        if tok:
            h["Authorization"] = f"Bearer {tok}"
        data = None
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            h.setdefault("Content-Type", ctype or "application/json; charset=utf-8")
        elif raw is not None:
            data = raw
            if ctype:
                h["Content-Type"] = ctype
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        try:
            c.request(method, "/api/v1" + path, body=data, headers=h)
            r = c.getresponse()
            payload = r.read()
            hdrs = dict(r.getheaders())
        finally:
            c.close()
        if (hdrs.get("Content-Type") or "").startswith("application/json"):
            payload = json.loads(payload)
        return r.status, hdrs, payload

    def get(self, path, **kw):
        return self.call("GET", path, **kw)

    def post(self, path, body=None, **kw):
        if body is not None and "op_id" not in body and kw.get("raw") is None:
            body = {"op_id": op(), **body}
        return self.call("POST", path, body, **kw)

    def new_issue(self, title="팀 일", *, projects=("team",), src=None, who="alice", **fields):
        fields = {"title": title, "size": "S", **fields}
        body = {"fields": fields, "projects": list(projects)}
        if src is not None:
            body["src"] = src
        code, _, out = self.post("/issues", body, who=who)
        assert code == 201, out
        return out["issue"]["id"]

    def changes(self, after=0, limit=None, **kw):
        q = f"/changes?after={after}" + (f"&limit={limit}" if limit is not None else "")
        return self.get(q, **kw)


def seed(conn):
    """사람 둘·토큰 둘·팀 프로젝트·팀 레포 — {이름: 평문 토큰}."""
    db.init(conn)
    tokens = {}
    for login in ("alice", "bob"):
        uid = people_srv.add(conn, login, name=login.title())["id"]
        tokens[login] = conntoken.issue(conn, uid, f"{login}-pc")[1]
    pid = tracker.project_create(conn, "team", "팀 프로젝트")
    tracker.project_create(conn, "other", "다른 프로젝트")
    now = tracker._now()
    conn.execute("UPDATE project SET team=1")
    conn.execute("INSERT INTO repo(key, label, github, base, project_id, enabled, created, updated, team)"
                 " VALUES ('edge', '엣지', 'org/edge', 'develop', ?, 1, ?, ?, 1)", (pid, now, now))
    conn.execute("INSERT INTO repo(key, label, github, base, project_id, enabled, created, updated, team)"
                 " VALUES ('old', '옛것', 'org/old', 'main', NULL, 0, ?, ?, 1)", (now, now))
    conn.commit()
    return tokens


class Running:
    def __init__(self):
        self.conn = db.connect()
        self.tokens = seed(self.conn)
        self.srv = app.make_server("127.0.0.1", 0, base="")
        self.thread = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.thread.start()
        self.api = Api(self.srv.server_address[1], self.tokens)

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.conn.close()

    def db(self):
        """새 읽기 연결(서버가 커밋한 것을 본다) — 부르는 쪽이 닫는다."""
        return db.connect()
