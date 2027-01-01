"""termhosts — 연결된 PC 에 바로 붙기의 「어디에 붙나」(이슈 #20898, 설계서 `specs/2027-01-01-pc-attach-20898-design.md` 3·7절).

손으로 더한 서버와 윈도우 PC 의 표(`pc_link`)와 검증, 등록 PC(`pcs`)와 합친 목록(`places`), ssh 인자(`argv`)와 원격 데스크톱 주소(`rdp`),
터미널 연 기록(`term_log`)을 든다. 여기 더한 PC 는 시험도 세션도 받지 않는다 — 그래서 `pc` 표에 섞지 않는다. 이름은 등록 PC 와 겹치지 않는다.

**경계.** 대상 글은 ssh 의 인자로 간다. 주소와 사용자는 허용한 글자만 받고(`pcs` 의 ssh 대상 꼴), 표에서 읽은 값도 `argv`·`rdp` 가 다시 잰다.
거절 글에는 친 값을 싣지 않는다 — 엉뚱한 칸에 비밀번호를 쳤을 수 있다. 비밀번호와 키는 받지 않는다.

`now` 는 epoch 초이고 표에 적는 시각 글은 `pcs._stamp` 꼴이다.
"""
import os
import pwd
import re
import socket
import sqlite3

import config
import pcs

KINDS = {"linux": 22, "windows": 3389}          # 종류 → 빈 포트 칸의 값
MEMO_MAX = 200
_HOST_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9.-]{0,252}")          # `fullmatch` 로 쓴다 — `pcs` 의 ssh 대상의 두 조각
_USER_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,31}")
_MEMO_RE = re.compile(r"[^\x00-\x1f\x7f]{0,%d}" % MEMO_MAX)
_PORT_RE = re.compile(r"[0-9]{1,5}")
_SHOWN_RE = re.compile(r"[A-Za-z0-9._-]{1,253}")                    # 그 PC 가 말한 호스트 이름 가운데 화면에 싣는 꼴


class Refused(ValueError):
    """폼이나 표의 값이 규칙에 안 맞다. 메시지는 사람에게 그대로 보이는 한 줄, `field` 는 고칠 칸."""

    def __init__(self, message, field):
        super().__init__(message)
        self.field = field


def validate(form):
    """폼 글({칸: 글} 이나 `parse_qs` 사전) → `{"name","kind","host","port","user","memo"}`. 어긋나면 `Refused`.
    주소 칸에 `사용자@주소` 를 붙여 넣으면 나눠 담는다."""
    flat = pcs._flat(form)
    text = {k: flat.get(k, "") for k in ("name", "kind", "host", "port", "user", "memo")}
    for k, v in text.items():
        if not isinstance(v, str):
            raise Refused("칸 값이 글이 아니다", k)
    name, kind, host, port, user, memo = text.values()
    if not name:
        raise Refused("이름을 적는다", "name")
    if not pcs._NAME_RE.fullmatch(name):
        raise Refused("영문 소문자, 숫자, - 로 24자까지 쓴다", "name")
    if kind not in KINDS:
        raise Refused("종류를 고른다", "kind")
    if "@" in host:
        head, _, host = host.partition("@")
        if not _USER_RE.fullmatch(head) or not _HOST_RE.fullmatch(host):
            raise Refused("호스트 이름이나 IP 만 적는다", "host")
        if user and user != head:
            raise Refused("주소의 사용자와 사용자 칸이 다르다", "host")
        user = head
    if not host:
        raise Refused("주소를 적는다", "host")
    if not _HOST_RE.fullmatch(host):
        raise Refused("호스트 이름이나 IP 만 적는다", "host")
    if user and not _USER_RE.fullmatch(user):
        raise Refused("빈칸이나 셸 글자는 못 쓴다", "user")
    if not port:
        number = KINDS[kind]
    elif _PORT_RE.fullmatch(port) and 1 <= int(port) <= 65535:
        number = int(port)
    else:
        raise Refused("1부터 65535 까지 적는다", "port")
    if not _MEMO_RE.fullmatch(memo):
        raise Refused(f"메모는 한 줄, {MEMO_MAX}자까지 쓴다", "memo")
    return {"name": name, "kind": kind, "host": host, "port": number, "user": user, "memo": memo}


def save(conn, form, now):
    """더하거나 고친다 → 적은 칸 사전. 폼의 `old` 칸이 비면 더하기, 있으면 그 이름의 줄 고치기다(이름과 차례는 안 바뀐다)."""
    fields = validate(form)
    name, old, stamp = fields["name"], pcs._flat(form).get("old", ""), pcs._stamp(now)
    if old and old != name:
        raise Refused("이름은 못 바꾼다 — 지우고 다시 더한다", "name")
    if conn.execute("SELECT 1 FROM pc WHERE name=?", (name,)).fetchone():
        raise Refused("「PC」 카드에 등록한 이름과 같다", "name")
    cells = (fields["kind"], fields["host"], fields["port"], fields["user"], fields["memo"], stamp)
    if old:
        cur = conn.execute("UPDATE pc_link SET kind=?, host=?, port=?, user=?, memo=?, updated=? WHERE name=?", (*cells, name))
        if not cur.rowcount:
            conn.rollback()
            raise Refused("그런 줄이 없다", "name")
    else:
        try:
            conn.execute("INSERT INTO pc_link(kind, host, port, user, memo, updated, name, created, rank) "
                         "VALUES (?,?,?,?,?,?,?,?, (SELECT COALESCE(MAX(rank), 0) + 1 FROM pc_link))", (*cells, name, stamp))
        except sqlite3.IntegrityError:
            conn.rollback()
            raise Refused("이미 더한 이름이다", "name") from None
    conn.commit()
    return fields


def delete(conn, name):
    cur = conn.execute("DELETE FROM pc_link WHERE name=?", (name,))
    conn.commit()
    return cur.rowcount > 0


def links(conn):
    """손으로 더한 줄(더한 차례)."""
    return [dict(r) for r in conn.execute("SELECT * FROM pc_link ORDER BY rank, name")]


def _target(user, host):
    return f"{user}@{host}" if user else host


def _registered(row):
    """판의 줄(`pcs.board`) → 목록의 칸. `named` 는 호스트 이름을 아는가 — 못 쟀으면 ssh 대상의 주소를 대신 보이고 거짓이다."""
    target = row["ssh"]
    said = (row.get("sample") or {}).get("host")
    if not (isinstance(said, str) and _SHOWN_RE.fullmatch(said)):
        said = socket.gethostname() if target == "local" else ""
    return {"name": row["name"], "kind": "pc", "target": target, "host": said or target.rsplit("@", 1)[-1], "named": bool(said),
            "not_name": "", "port": 0, "user": "", "memo": ""}          # port 0 = ssh 설정대로


def places(conn, board):
    """붙을 수 있는 곳 — 등록 PC(판의 차례), 그 뒤에 더한 것. `not_name` 은 그 PC 의 호스트 이름이 품은 다른 PC 의 이름이다
    (호스트 이름 전체와, `-` 와 `.` 로 자른 조각과 견준다). 호스트 이름을 모르면 빈 글이다."""
    out = [_registered(row) for row in board]
    for r in links(conn):
        if r["kind"] not in KINDS:          # `pc` 로 적힌 줄이 이 PC 의 셸이 되지 않게
            continue
        out.append({"name": r["name"], "kind": r["kind"], "target": _target(r["user"], r["host"]), "host": r["host"], "named": False,
                    "not_name": "", "port": r["port"], "user": r["user"], "memo": r["memo"]})
    for p in out:
        if p["named"]:
            whole = p["host"].lower()
            parts = {whole, whole.split(".")[0], *re.split(r"[-.]", whole)}        # PC 이름에도 `-` 가 든다 — 조각만으로는 못 견준다
            p["not_name"] = ", ".join(q["name"] for q in out if q["name"] != p["name"] and q["name"] in parts)
    return out


def label(place):
    """이름 옆에 늘 서는 글(판단 31) — `호스트 box-beta · beta 아님`. 호스트 이름을 모르면 주소만, 주소가 이름과 같으면 빈 글."""
    if place["kind"] == "pc":
        if place["named"]:
            denied = f" · {place['not_name']} 아님" if place["not_name"] else ""
            return f"호스트 {place['host']}{denied}"
        addr = place["host"]
    else:
        windows = place["kind"] == "windows"
        addr = place["target"] + (f":{place['port']}" if windows or place["port"] != KINDS["linux"] else "")
    return "" if addr == place["name"] else addr


def _port_ok(port):
    return type(port) is int and 1 <= port <= 65535


def _login_shell():
    try:
        return pwd.getpwuid(os.getuid()).pw_shell or "/bin/bash"
    except KeyError:
        return "/bin/bash"


def argv(place):
    """터미널이 띄울 명령. 등록 PC 의 `local` 은 이 PC 의 로그인 셸, 나머지는 `config.PC_SSH_BIN -tt -o ConnectTimeout=15 [-p 포트] -- <대상>` 이다.
    꺼진 PC 를 몇 분씩 기다리지 않는다 — 주소 하나에 15초이고, 둘을 다 기다려도(30초) `termdoor.UNREACH_S` 안에 255 로 끝나 「안 닿음」이 된다.
    시험을 보내는 열쇠(`PC_SSH_KEY`)는 쓰지 않는다 — 이 PC 사용자의 보통 ssh 설정이 쓰인다. 22 번은 `-p` 를 안 붙여 ssh 설정에 맡긴다."""
    kind, target = place["kind"], place["target"]
    if kind == "windows":
        raise Refused("윈도우 PC 는 터미널로 붙지 않는다", "kind")
    if kind == "pc" and target == "local":
        return [_login_shell(), "-l"]
    if kind not in ("pc", "linux") or not pcs._SSH_RE.fullmatch(target):
        raise Refused("ssh 대상이 `[사용자@]호스트` 꼴이 아니다", "host")
    extra = []
    if kind == "linux" and place["port"] != KINDS["linux"]:
        if not _port_ok(place["port"]):
            raise Refused("포트가 1~65535 의 수가 아니다", "port")
        extra = ["-p", str(place["port"])]
    return [config.PC_SSH_BIN, "-tt", "-o", "ConnectTimeout=15", *extra, "--", target]


def rdp(place):
    """윈도우 PC → `{"remmina": 리눅스용 링크, "ms": 마이크로소프트 프로그램용 링크, "addr": 복사할 주소}`(설계서 7절). 사용자가 비면 그 조각을 뺀다.
    마이크로소프트 문서의 보기는 `s:` 를 그대로 적지만 크롬은 그 콜론을 포트로 읽어 주소가 아니라며 안 연다(`location.href` 가 던진다). 그래서 `%3A` 로 적는다."""
    host, user, port = place["host"], place["user"], place["port"]
    if place["kind"] != "windows":
        raise Refused("원격 데스크톱은 윈도우 PC 만이다", "kind")
    if not _HOST_RE.fullmatch(host) or (user and not _USER_RE.fullmatch(user)):
        raise Refused("주소나 사용자가 링크에 실을 꼴이 아니다", "host")
    if not _port_ok(port):
        raise Refused("포트가 1~65535 의 수가 아니다", "port")
    addr = f"{host}:{port}"
    return {"remmina": f"rdp://{_target(user, addr)}",
            "ms": f"rdp://full%20address=s%3A{host}%3A{port}" + (f"&username=s%3A{user}" if user else ""),
            "addr": addr}


def log_open(conn, place, dev, label, way, now):
    """터미널을 연 것을 적는다 → 그 줄 번호. `dev` 는 기기 번호, `label` 은 그때의 기기 이름, `way` 는 연 길. 넘겨받기는 새 줄이다."""
    cur = conn.execute("INSERT INTO term_log(pc, dev, dev_label, way, opened) VALUES (?,?,?,?,?)",
                       (place["name"], dev, label, way, pcs._stamp(now)))
    conn.commit()
    return cur.lastrowid


def log_close(conn, id, why, now):
    """닫힌 때와 까닭. 이미 닫힌 줄은 그대로 둔다 — 먼저 적은 까닭이 맞다."""
    conn.execute("UPDATE term_log SET closed=?, why=? WHERE id=? AND closed=''", (pcs._stamp(now), why, id))
    conn.commit()


def log_rows(conn, now, days=30):
    """최근 `days` 일에 연 줄(새것부터). 콘솔은 먼저 `termdoor.shells()` 나 `termdoor.reap()` 을 부른다 — 안 부르면 창 없이 끝난 셸이 열린 것으로 보인다."""
    return [dict(r) for r in conn.execute("SELECT * FROM term_log WHERE opened >= ? ORDER BY id DESC", (pcs._stamp(now - days * 86400),))]


def last_used(conn):
    """{기기 번호: 마지막으로 쓴 때(적힌 시각 글)} — 닫힌 줄은 닫힌 때, 열린 줄은 연 때다. 지금 쥔 셸의 「글이 오간 때」는 `termdoor.shells` 가 안다."""
    return {r[0]: r[1] for r in conn.execute("SELECT dev, MAX(CASE WHEN closed='' THEN opened ELSE closed END) FROM term_log GROUP BY dev")}
