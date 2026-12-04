"""발사 전 프리플라이트 — 기계적 도달성 검사(이슈 #107 5항 a층).

전수 점검(2026-08-19) 실측: 환경·권한 차단 6회(#69 ssh 키·#85 VM 꺼짐·
#81/#82 워크트리 격리 등)가 전부 **착수 시점에 알 수 있는 제약**인데 세션
끝에서 발견됐고, 그 시점의 남은 예산은 인계문 쓰기에 쓰였다. 이 모듈은 이슈
본문에서 필요 자원을 뽑아 발사 전에 두드린다 — 세션 하나를 통째로 버리는
것보다 몇 초의 TCP 검사가 싸다.

구조는 checks/collectors 와 같은 원칙: 추출(extract_resources)은 순수,
두드리기(probe)만 I/O 다. 추출이 완벽할 필요는 없다 — 못 뽑은 자원은 검사가
없던 종전과 같을 뿐이고, 잘못 뽑은 자원은 검사 실패로 사람 눈에 띈다(force
탈출구가 있다).
"""
import os
import re
import socket
import subprocess
import urllib.parse

from config import OPS_SVC_BASE

# 본문 하나에서 두드릴 자원 상한 — 발사 버튼의 응답 시간(상한 × TIMEOUT)을
# 사람이 기다릴 수 있는 범위로 묶는다.
RESOURCE_MAX = 8
TCP_TIMEOUT_SEC = 2.0

_URL_RE = re.compile(r"https?://([\w.\-]+)(?::(\d+))?", re.ASCII)
# 유니코드 \w 로 묶으면 "127.0.0.1:18097에" 를 못 뽑는다(경계가 안 선다) —
# 실측 후 그대로 두기로 결정했다(이슈 #579 논의). ASCII 로 묶지 마라.
_IPPORT_RE = re.compile(r"(?<![\d.])((?:\d{1,3}\.){3}\d{1,3}):(\d{2,5})\b")
# ssh 뒤 나머지를 통째로 lookahead 로 들여다본다(소비 안 함) — 한 줄에 ssh 가
# 두 번(산문 설명 + 실제 명령) 나오면, 소비형 매치는 첫 매치가 줄 전체를
# 삼켜 뒤의 진짜 대상을 놓친다. 대상 판정 자체는 _ssh_destination 이 한다 —
# 여기서 정규식으로 다 걸러내려 하면 한글 조사·옵션 값을 못 가른다.
_SSH_RE = re.compile(r"\bssh[ \t]+(?=([^\n]+))", re.ASCII)
_SSH_ARG_OPTS = frozenset("BbcDEeFIiJLlmOoPpQRSWw")  # 값을 받는 옵션(OpenSSH 10.0p2)
_SSH_DEST_RE = re.compile(r"(?:[\w.\-]+@)?([A-Za-z0-9][\w.\-]*)", re.ASCII)
_PROXY_OPTION_KEYS = ("proxyjump", "proxycommand")  # -o 뒤 옵션 이름, 대소문자 무관
_PATH_RE = re.compile(r"(?:^|[\s`'\"(])(~/[\w./\-+@]+|/home/[\w./\-+@]+)")
_PATH_GLOB_CHARS = "*?[{…"  # 매치 바로 뒤 이 문자가 오면 마지막 세그먼트가 글롭이다
_HOME_DIR_RE = re.compile(r"^/home/([^/]+)")
# 생략 표시 마디(이슈 #1580) — 「~/.claude/projects/.../memory/」처럼 설명용 예시 경로의 한 마디가 `...`(점 셋
# 이상)이나 `…` 뿐이면 자리표시자다. `…` 는 `_PATH_RE` 문자 집합 밖이라 매치가 그 앞에서 끊기므로, 매치 뒤로
# 경로 글자(+ `…`)를 더 이어 붙인 원문 토큰을 마디로 나눠 본다. 마디 안에 섞인 점(`a...b`·`.claude`·`..`)은 실경로다.
_PATH_TOKEN_TAIL_RE = re.compile(r"[\w./\-+@…]*")
_ELLIPSIS_SEG_RE = re.compile(r"\.{3,}|…+")
# `~/` 경로가 다른 머신의 홈을 가리킨다는 표지(이슈 #1525) — 경로가 든 문단(빈 줄로 끊는다)에서 찾는다.
# 「143 `~/kbbank-manager/bin/current.war` build.time …」처럼 원격 경로는 대개 머신 이름·주소와 한 문단에
# 쓰이는데, `expanduser` 는 그 경로를 관제소 머신 홈에서 재 늘 「경로 없음」 거짓 차단을 냈다(#1390 push 재개
# 3회 차단 → `wait:push` 끔). 표지는 넷이다: `ssh` 낱말, `사용자@호스트`, 이 머신이 아닌 IPv4·URL 호스트,
# 본문 어디서든 나온 원격 IPv4 끝자리(세 자리)나 ssh 대상 이름이 맨 낱말로 선 것(「143」). 잘못 짚어도 이미
# 있는 경로는 「있음」이 먼저라 그대로고, 없는 경로가 차단 대신 「못 잼」으로 접힐 뿐이다(fail-open).
_PARA_BREAK_RE = re.compile(r"\n[ \t]*\n")
_LIST_ITEM_RE = re.compile(r"(?m)^[ \t]*(?:[-*+]|\d+[.)])[ \t]")
_SSH_WORD_RE = re.compile(r"(?<![\w\-./])ssh(?![\w\-/])", re.ASCII)  # `~/.ssh/` 는 낱말이 아니다
_USER_AT_HOST_RE = re.compile(r"[\w.\-]+@([A-Za-z0-9][\w.\-]*)", re.ASCII)
# 이 머신 자신을 가리키는 주소 — 자동 발사 경로는 이 주소의 tcp 실패를 차단이 아니라
# 경고로 낮춘다(이슈 #1459). 본문의 localhost URL 은 대개 다른 PC(교육 PC 의 내장
# Tomcat 등)를 설명하는 예시라 발사 머신에서 두드리면 늘 거짓 실패다. 추출에서 빼지
# 않는 이유: 「슬롯 http://localhost:8082/esq/ 를 띄운 채 확인」 같은 판은 수동 발사
# 화면에서 이 검사가 여전히 쓸모 있다(1안 기각).
LOCAL_HOSTS = ("localhost", "127.0.0.1")


def _ssh_destination(rest):
    """ssh 뒤 나머지 토큰에서 (접속 대상, 프록시 여부) 를 뽑는다 — 옵션(값이
    다음 토큰이든 붙어 있든)을 건너뛰고 첫 비-옵션 토큰을 대상으로 본다.
    한글 조사·자리표시자·순수 알파벳 산문 한 단어는 host=None(자원 없음,
    fail-open) — 틀린 검사가 발사를 막는 것보다 없는 검사가 낫다.

    `-J <값>`·`-J<값>`·`-o ProxyJump=<값>`·`-o ProxyCommand=<값>`(붙여 쓴
    `-oProxyJump=<값>` 형 포함, 옵션 이름은 대소문자 무관)를 만나면
    proxied=True 를 함께 돌린다 — 값이 "none"(대소문자 무관)이면 프록시를
    끄는 관용구라 아니다(#579 최종 리뷰 I2, `ssh -G` 가 이 대상의 alias 를
    못 찾아 프록시를 못 읽는 틈을 명령줄에서 직접 메운다)."""
    toks = rest.split()
    i = 0
    proxied = False
    while i < len(toks):
        t = toks[i]
        if t.startswith("-") and len(t) > 1:
            body = t[1:]
            head = body[0]
            if head == "J":
                if len(body) > 1:
                    value = body[1:]
                else:
                    value = toks[i + 1] if i + 1 < len(toks) else ""
                    i += 1
                if value and value.lower() != "none":
                    proxied = True
                i += 1
                continue
            if head == "o":
                if len(body) > 1:
                    optval = body[1:]
                else:
                    optval = toks[i + 1] if i + 1 < len(toks) else ""
                    i += 1
                key, _, value = optval.partition("=")
                if key.lower() in _PROXY_OPTION_KEYS and value.lower() != "none":
                    proxied = True
                i += 1
                continue
            for j, ch in enumerate(body):
                if ch in _SSH_ARG_OPTS:
                    if j == len(body) - 1:   # 값이 다음 토큰이다
                        i += 1
                    break
            i += 1
            continue
        # 구두점(닫는 백틱 등)을 먼저 걷어낸 뒤 따옴표류를 벗긴다 — 순서가
        # 반대면 "…45`," 처럼 백틱 뒤에 쉼표가 바로 붙은 토큰은 rstrip 이
        # 쉼표만 지우고 끝 백틱은 strip 차례를 못 만나 그대로 남아
        # fullmatch 가 실패한다(자원 자체가 안 뽑히는 이월 minor — #579
        # 최종 리뷰 이월 minor #6, I2 의 프록시 표식과 같은 웨이브에서만
        # 고친다).
        m = _SSH_DEST_RE.fullmatch(t.rstrip(".,;:)").strip("`'\""))
        if not m:
            return None, proxied      # 한글 조사·자리표시자 등
        h = m.group(1)
        if h.isdigit() or re.fullmatch(r"[A-Za-z]+", h):
            return None, proxied      # 옵션 값·산문 한 단어
        return h, proxied
    return None, proxied


def _own_host():
    try:
        return urllib.parse.urlsplit(OPS_SVC_BASE).hostname or ""
    except ValueError:
        return ""


def _tcp_item(host, port):
    """tcp 자원 한 건. 로컬 주소면 `local` 표식을 단다 — 값이 없는(기존) 자원과
    모양을 다르게 두어 기존 정확 일치 단언을 건드리지 않는다(`proxied` 와 같은 방식)."""
    item = {"kind": "tcp", "label": f"{host}:{port}", "host": host, "port": port}
    if host.lower() in LOCAL_HOSTS:
        item["local"] = True
    return item


def extract_resources(text):
    """본문 → [{'kind','label','host','port'} | {'kind':'path','label','path'}]
    (순서 유지·중복 제거·RESOURCE_MAX 재단). 관제소 자신(OPS_SVC_BASE 호스트)
    은 뺀다 — 이 검사를 실행하는 서버가 곧 그 호스트라 항상 초록 잡음이다."""
    text = text or ""
    own = _own_host()
    out, seen = [], set()

    def add(item, key):
        if key in seen:
            return
        seen.add(key)
        out.append(item)

    for m in _URL_RE.finditer(text):
        host, port = m.group(1), int(m.group(2) or
                                     (443 if m.group(0).startswith("https")
                                      else 80))
        if host == own:
            continue
        add(_tcp_item(host, port), ("tcp", host, port))
    for m in _IPPORT_RE.finditer(text):
        host, port = m.group(1), int(m.group(2))
        if host == own:
            continue
        add(_tcp_item(host, port), ("tcp", host, port))
    for m in _SSH_RE.finditer(text):
        host, proxied = _ssh_destination(m.group(1))
        if not host:
            continue
        if host in LOCAL_HOSTS or host == own:
            continue
        # kind 는 "tcp" 가 아니라 "ssh" 다 — probe 가 ssh -G 로 프록시를
        # 먼저 확인하게 하려면 여기서 갈래를 갈라 둬야 한다. 중복 키
        # 네임스페이스는 종전 그대로 "tcp" 다(URL·IP:포트와 같은 자리를
        # 두드리면 한 번만 검사하면 된다).
        item = {"kind": "ssh", "label": f"ssh {host} (22)", "host": host,
                "port": 22}
        if proxied:
            # 명령줄 프록시(-J·-o ProxyJump·-o ProxyCommand)가 있었다는
            # 표식 — 값이 없는(기존) 자원과 모양을 다르게 두어 기존 정확
            # 일치 단언을 건드리지 않는다.
            item["proxied"] = True
        add(item, ("tcp", host, 22))
    remote_names = _remote_names(text, own)
    for m in _PATH_RE.finditer(text):
        p = m.group(1)
        token = p + _PATH_TOKEN_TAIL_RE.match(text, m.end()).group(0)
        if any(_ELLIPSIS_SEG_RE.fullmatch(seg) for seg in token.split("/")):
            continue                 # 생략 표시 마디가 든 예시 경로 — 자리표시자다(#1580)
        nxt = text[m.end():m.end() + 1]
        if nxt and nxt in _PATH_GLOB_CHARS:
            # 글롭 꼬리("*.json" 등) 앞은 실재 파일이 아니다 — 마지막 "/"
            # 까지 잘라 디렉터리만 남긴다. 매치가 본문 끝에서 끝나면
            # nxt == "" 인데, 빈 문자열은 모든 문자열의 부분 문자열이라
            # `nxt in _PATH_GLOB_CHARS` 만으로는 "" 도 True 로 걸린다 — 본문
            # 끝 경로까지 디렉터리로 잘리던 결함(최종 리뷰 I1(a)). `nxt`
            # 자체가 있을 때만 자른다.
            p = p[:p.rfind("/") + 1]
        p = p.rstrip(".,;:")
        if p in ("~/", "/home/"):
            continue                 # 잘라내고 남은 게 자리표시자뿐이다
        item = {"kind": "path", "label": p, "path": p}
        if p.startswith("~/"):
            marker = _remote_marker(_paragraph(text, m.start(1)), own, remote_names)
            if marker:
                # 값이 없는(기존) 자원과 모양을 다르게 두어 기존 정확 일치 단언을 건드리지 않는다(`proxied` 와 같은 방식).
                item["remote"] = marker
        add(item, ("path", p))
    return out[:RESOURCE_MAX]


def _is_remote_host(host, own):
    h = host.lower()
    return bool(h) and h not in LOCAL_HOSTS and not h.startswith("127.") and host != own


def _remote_names(text, own):
    """본문 전체에서 원격 머신의 짧은 이름을 모은다 — 원격 IPv4 의 끝자리(세 자리만: 한두 자리는 「3회」 같은
    산문 숫자와 너무 자주 겹친다)와 ssh 대상 이름(첫 마디, 세 글자 이상). 「143 의 ~/x」처럼 주소 없이 이름만
    쓴 문단을 원격으로 읽는 데 쓴다."""
    names = set()
    for m in re.finditer(r"(?<![\d.])((?:\d{1,3}\.){3}(\d{1,3}))(?![\d.]*\d)", text):
        if _is_remote_host(m.group(1), own) and len(m.group(2)) == 3:
            names.add(m.group(2))
    for m in _SSH_RE.finditer(text):
        host, _ = _ssh_destination(m.group(1))
        if host and _is_remote_host(host, own):
            first = host.split(".")[0]
            if len(first) >= 3 and not first.isdigit():
                names.add(first)
    return names


def _paragraph(text, pos):
    """pos 를 품은 문단(앞뒤 빈 줄 사이). 목록이면 그 항목 하나로 좁힌다 — 빈 줄 없이 이어진 목록은 통째로 한
    문단이라, 앞 항목의 `ssh` 가 뒤 항목의 이 머신 경로까지 원격으로 접던 것(#278 재생)을 막는다."""
    start = 0
    for b in _PARA_BREAK_RE.finditer(text, 0, pos):
        start = b.end()
    nxt = _PARA_BREAK_RE.search(text, pos)
    end = nxt.start() if nxt else len(text)
    for b in _LIST_ITEM_RE.finditer(text, start, pos):
        if b.start() > start:
            start = b.start()
    nxt = _LIST_ITEM_RE.search(text, pos, end)
    return text[start:nxt.start() if nxt else end]


def _remote_marker(para, own, names):
    """문단에서 원격 표지 하나를 찾아 사람이 읽을 글로 돌린다('' = 없음)."""
    if _SSH_WORD_RE.search(para):
        return "ssh"
    for m in _USER_AT_HOST_RE.finditer(para):
        if _is_remote_host(m.group(1), own):
            return m.group(0)
    for rx in (_URL_RE, _IPPORT_RE):
        for m in rx.finditer(para):
            if _is_remote_host(m.group(1), own):
                return m.group(1)
    for m in re.finditer(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.]*\d)", para):
        if _is_remote_host(m.group(0), own):
            return m.group(0)
    for name in sorted(names):
        if re.search(rf"(?<![A-Za-z0-9_.\-]){re.escape(name)}(?![A-Za-z0-9_\-]|\.\d)", para):
            return name
    return ""


def probe(resources, timeout=TCP_TIMEOUT_SEC):
    """자원 목록을 실제로 두드린다 — [{'label','ok','detail'}]. I/O 는 여기뿐."""
    results = []
    for r in resources:
        if r["kind"] == "tcp":
            try:
                with socket.create_connection((r["host"], r["port"]),
                                              timeout=timeout):
                    res = {"label": r["label"], "ok": True, "detail": "도달"}
            except OSError as e:
                res = {"label": r["label"], "ok": False,
                       "detail": str(e) or e.__class__.__name__}
            if r.get("local"):
                res["local"] = True     # 자동 발사가 경고로 낮출 몫(`local_only`)
            results.append(res)
        elif r["kind"] == "ssh":
            results.append(_probe_ssh(r, timeout))
        else:
            results.append(_probe_path(r))
    return results


def _probe_ssh(r, timeout):
    """`ssh -G` 로 실제 접속 설정을 먼저 읽는다 — 별칭이 ProxyCommand 뒤에
    있으면 별칭 자체로 TCP 를 두드려 봐야 항상 거짓 실패다. ssh 가 없거나
    (OSError) 시간을 넘기거나(TimeoutExpired) rc≠0 이면 설정을 못 읽은
    것으로 보고 종전처럼 원본 (host, 22) 로 두드린다.

    명령줄에 프록시 옵션(-J·-o ProxyJump·-o ProxyCommand)이 실려 있었으면
    (`extract_resources` 가 실은 "proxied" 표식) `ssh -G` 조차 부르지 않고
    바로 접는다 — 그 대상은 대개 alias 가 아니라 실제 호스트라 설정에 없고
    (#579 최종 리뷰 I2), TCP 로 직접 두드리면 프록시 뒤에 있는 사설망이라
    거짓 차단을 낸다."""
    if r.get("proxied"):
        return {"label": r["label"], "ok": True, "detail": "프록시 경유 — 못 잼"}
    cfg = {}
    try:
        cp = subprocess.run(["ssh", "-G", r["host"]], capture_output=True,
                            text=True, timeout=timeout)
        if cp.returncode == 0:
            for line in cp.stdout.splitlines():
                k, _, v = line.partition(" ")
                cfg[k.lower()] = v
    except (OSError, subprocess.SubprocessError):
        pass                          # cfg 는 빈 채로 — 아래서 원본으로 접는다
    proxy = cfg.get("proxycommand") or cfg.get("proxyjump")
    if proxy and proxy.lower() != "none":
        return {"label": r["label"], "ok": True, "detail": "프록시 경유 — 못 잼"}
    if cfg:
        host = cfg.get("hostname", r["host"])
        try:
            port = int(cfg.get("port", r["port"]))
        except ValueError:
            port = 22
    else:
        host, port = r["host"], r["port"]
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return {"label": r["label"], "ok": True, "detail": "도달"}
    except OSError as e:
        return {"label": r["label"], "ok": False,
                "detail": str(e) or e.__class__.__name__}


def _probe_path(r):
    """있음 → 부모 있음(작업이 만들 자리) → 다른 머신 홈(못 잼) → 원격 표지가 붙은 `~/`(못 잼) → 없음
    순서로 접는다. 부모는 꼬리 "/" 를 먼저 지우고 잰다 — 안 그러면
    "~/.watchdog/jdbc/" 의 부모가 "jdbc" 자기 자신으로 잘못 나온다."""
    path = r["path"]
    expanded = os.path.expanduser(path)
    if os.path.exists(expanded):
        return {"label": r["label"], "ok": True, "detail": "있음"}
    parent = os.path.dirname(expanded.rstrip("/"))
    if os.path.exists(parent):
        return {"label": r["label"], "ok": True,
                "detail": "없음 — 부모 있음(작업이 만들 자리)"}
    m = _HOME_DIR_RE.match(path)
    if m and not os.path.exists(f"/home/{m.group(1)}"):
        return {"label": r["label"], "ok": True,
                "detail": "이 머신에 없는 홈 — 못 잼"}
    if r.get("remote"):
        return {"label": r["label"], "ok": True,
                "detail": f"원격 머신 경로로 보임({r['remote'][:40]}) — 못 잼"}
    return {"label": r["label"], "ok": False, "detail": "경로 없음"}


def failures(results):
    return [r for r in results if not r["ok"]]


def local_only(results):
    """실패가 있고 그 실패가 전부 로컬 주소(`LOCAL_HOSTS`) tcp 면 True(이슈 #1459).
    자동 발사 경로는 이때 발사를 막지 않고 경고만 남긴다. 실패가 없거나 로컬 아닌
    실패가 하나라도 섞이면 False — 섞이면 종전대로 막는다."""
    bad = failures(results)
    return bool(bad) and all(r.get("local") for r in bad)


def summary(results):
    """실패 요약 한 줄('' = 전부 초록) — 로그·알림·응답 줄에 싣는 형태."""
    bad = failures(results)
    if not bad:
        return ""
    return " · ".join(f'{r["label"]}: {r["detail"]}'[:80] for r in bad)


def check_body(text):
    """추출→두드리기 한 번에 — (results, 실패 요약). 자원이 없으면 ([], '')."""
    res = probe(extract_resources(text))
    return res, summary(res)
