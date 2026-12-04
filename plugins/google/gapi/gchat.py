#!/usr/bin/env python3
"""Google Chat 읽기 CLI — Gmail 안의 "채팅"(Google Chat) 공간·DM·메시지 조회.

사용법:
  gchat.py auth                          # 최초 인증 (브라우저 열림, 1회) — 부여 scope 를 찍는다
  gchat.py spaces [--type space|dm|group]   # 내가 속한 공간·DM 목록
  gchat.py members <space>               # 공간 구성원
  gchat.py messages <space> [--since 2026-09-01] [--before <시각>] [--limit 50]   # 메시지 (오래된 순)
  gchat.py dm <이메일> [--since ...]       # 그 사람과의 1:1 DM 메시지
  gchat.py search "<문자열>" [--since ...] [--limit-per-space 200]   # 전 공간 본문 검색 (공간마다 최근 N건)

<space> 는 `spaces/AAAA...` 전체 이름이거나 `spaces` 출력의 표시 이름(부분 일치).

사전 설정: GCP 프로젝트(gcal 과 동일)에서 Google Chat API 사용 설정 + Chat API
「구성」 탭에 앱 등록 후 auth. 클라이언트는 gcal_credentials.json 공유, 토큰은
gchat_token.json 별도(scope 를 섞으면 기존 gcal/gtasks 재동의가 필요 — gdrive 선례).
읽기 전용 scope 만 요청한다 — 이 도구로는 보낼 수 없다.
"""
import argparse
import json
import os
import sys
from datetime import datetime, timedelta, timezone

import gpaths

try:
    import google.auth  # noqa: F401
except ImportError:
    # 셸 python3 로 불렸다 — 구글 라이브러리는 google 전용 venv 에만 있다(자리 규칙은 gpaths.python)
    _venv = gpaths.python()
    # realpath 비교는 안 된다 — venv 의 python 은 시스템 인터프리터 심링크라 같아진다. 환경변수로 1회만.
    if os.path.exists(_venv) and not os.environ.get("GCHAT_REEXEC"):
        os.environ["GCHAT_REEXEC"] = "1"
        os.execv(_venv, [_venv, "-u", os.path.abspath(__file__)] + sys.argv[1:])
    raise

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

SCOPES = [
    "https://www.googleapis.com/auth/chat.spaces.readonly",
    "https://www.googleapis.com/auth/chat.messages.readonly",
    # 메시지 sender 에는 displayName 이 안 실린다(2026-09-15 실측: keys=name,type) —
    # 구성원 목록으로 이름을 채우려면 이 scope 가 필요하다(없으면 members.list 403)
    "https://www.googleapis.com/auth/chat.memberships.readonly",
    # 구성원 목록도 displayName 이 비어 온다(실측: name·type 뿐) — users/ID 는
    # People API people/ID 로 풀어야 한다. 도메인 프로필 조회 scope. People API 사용 설정 필요.
    "https://www.googleapis.com/auth/directory.readonly",
]

# 비밀값·토큰·캐시는 상태 자리에 있다(판 F) — 자리 규칙은 gpaths.py.
CREDENTIALS_PATH = gpaths.credentials_path()
TOKEN_PATH = os.environ.get("GCHAT_TOKEN") or gpaths.state_path("gchat_token.json")
NAMES_CACHE = gpaths.state_path("gchat_names.json")  # users/ID → 이름, People API 호출 절약
KST = timezone(timedelta(hours=9))

TYPE_LABEL = {"SPACE": "공간", "GROUP_CHAT": "그룹", "DIRECT_MESSAGE": "DM"}
TYPE_ARG = {"space": "SPACE", "group": "GROUP_CHAT", "dm": "DIRECT_MESSAGE"}


def get_credentials(interactive=True):
    creds = None
    if os.path.exists(TOKEN_PATH):
        creds = Credentials.from_authorized_user_file(TOKEN_PATH, SCOPES)
        # from_authorized_user_file 은 코드의 SCOPES 를 얹을 뿐 실제 부여 여부는
        # 안 본다(gcal 선례). 모자라면 재동의로 보낸다.
        granted = set(json.load(open(TOKEN_PATH)).get("scopes") or [])
        if not set(SCOPES) <= granted:
            print("토큰의 scope 가 모자랍니다 — 재인증합니다.", file=sys.stderr)
            creds = None
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not interactive:
                print("토큰 없음/무효 — gchat.py auth 필요", file=sys.stderr)
                sys.exit(1)
            if not os.path.exists(CREDENTIALS_PATH):
                print(f"OAuth 클라이언트 파일이 없습니다: {CREDENTIALS_PATH}", file=sys.stderr)
                sys.exit(1)
            flow = InstalledAppFlow.from_client_secrets_file(CREDENTIALS_PATH, SCOPES)
            creds = flow.run_local_server(port=0)
        gpaths.ensure_parent(TOKEN_PATH)
        with open(TOKEN_PATH, "w") as f:
            f.write(creds.to_json())
        os.chmod(TOKEN_PATH, 0o600)
    return creds


def get_service():
    return build("chat", "v1", credentials=get_credentials())


_names_cache = None


def _load_names():
    global _names_cache
    if _names_cache is None:
        try:
            _names_cache = json.load(open(NAMES_CACHE))
        except (OSError, ValueError):
            _names_cache = {}
    return _names_cache


def _save_names():
    gpaths.ensure_parent(NAMES_CACHE)
    with open(NAMES_CACHE, "w") as f:
        json.dump(_names_cache, f, ensure_ascii=False, indent=0)
    os.chmod(NAMES_CACHE, 0o600)


def resolve_names(uids):
    """users/ID 들을 People API 로 이름(이메일)에 매핑. 캐시 우선, 미해결은 200개씩 배치.
    People API 가 꺼져 있거나 scope 가 없으면 한 번 경고하고 ID 를 그대로 둔다."""
    cache = _load_names()
    todo = sorted({u for u in uids if u and u not in cache and u.startswith("users/")})
    if todo:
        people = build("people", "v1", credentials=get_credentials())
        for i in range(0, len(todo), 200):
            chunk = todo[i:i + 200]
            try:
                resp = people.people().getBatchGet(
                    resourceNames=[u.replace("users/", "people/") for u in chunk],
                    personFields="names,emailAddresses").execute()
            except HttpError as e:
                print(f"(People API 실패 {e.resp.status}: {e.reason} — 이름 대신 ID 표시. "
                      "People API 사용 설정·directory.readonly scope 를 확인)", file=sys.stderr)
                break
            for r in resp.get("responses", []):
                person = r.get("person") or {}
                uid = "users/" + (r.get("requestedResourceName") or "").replace("people/", "")
                names = person.get("names") or []
                emails = person.get("emailAddresses") or []
                label = (names[0].get("displayName") if names else "") or ""
                if emails:
                    label = f"{label} <{emails[0].get('value')}>" if label else emails[0].get("value")
                cache[uid] = label or uid
        _save_names()
    return {u: cache.get(u, u) for u in uids if u}


# ---------- 도우미 ----------

def _paged(request_fn, key, **kw):
    """pageToken 순회. request_fn(pageToken=..., **kw) 가 execute 가능한 요청을 돌려준다."""
    token = None
    while True:
        resp = request_fn(pageToken=token, **kw).execute()
        for item in resp.get(key, []):
            yield item
        token = resp.get("nextPageToken")
        if not token:
            return


def list_spaces(service, space_type=None):
    kw = {"pageSize": 1000}
    if space_type:
        kw["filter"] = f'spaceType = "{space_type}"'
    return list(_paged(service.spaces().list, "spaces", **kw))


def space_label(sp):
    name = sp.get("displayName") or ""
    if not name and sp.get("spaceType") == "DIRECT_MESSAGE":
        name = "(DM)"
    if not name and sp.get("spaceType") == "GROUP_CHAT":
        name = "(그룹 채팅)"
    return name


def resolve_space(service, ref):
    """`spaces/...` 전체 이름이면 그대로, 아니면 표시 이름 부분 일치(대소문자 무시)."""
    if ref.startswith("spaces/"):
        return ref
    cands = [sp for sp in list_spaces(service) if ref.lower() in space_label(sp).lower()]
    if not cands:
        sys.exit(f"'{ref}' 에 맞는 공간이 없습니다 — `gchat.py spaces` 로 확인하세요")
    if len(cands) > 1:
        print(f"'{ref}' 후보가 {len(cands)}개입니다 — 전체 이름으로 지정하세요:", file=sys.stderr)
        for sp in cands:
            print(f"  {sp['name']}  {space_label(sp)}", file=sys.stderr)
        sys.exit(2)
    return cands[0]["name"]


def parse_since(s):
    """YYYY-MM-DD 또는 ISO 시각(KST 기준) → RFC3339."""
    if not s:
        return None
    s = s.replace("Z", "+00:00")
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=KST)
    return dt.isoformat()


def list_messages(service, space, since=None, limit=None, before=None, newest=False):
    """오래된 순으로 최대 limit 건. since 만 있으면 그 뒤 첫 limit 건(ASC — 대화 창의 점프 뒤쪽).
    before 가 있거나 둘 다 없거나 newest 면 그 범위의 최신 limit 건을 DESC 로 받아 뒤집는다 —
    결과는 언제나 오래된 순. 둘 다면 구간 안의 최신 limit 건이다(관제소 대화 창의 「이전 더 보기」).
    newest 는 since 만 줄 때도 「그 뒤 최신 limit 건」을 원하는 호출(search)용이다(#1703)."""
    kw = {"parent": space, "pageSize": min(limit or 1000, 1000)}
    conds = []
    if since:
        conds.append(f'createTime > "{since}"')
    if before:
        conds.append(f'createTime < "{before}"')
    if conds:
        kw["filter"] = " AND ".join(conds)
    asc = bool(since) and not before and not newest
    kw["orderBy"] = "createTime ASC" if asc else "createTime DESC"
    out = []
    for m in _paged(service.spaces().messages().list, "messages", **kw):
        out.append(m)
        if limit and len(out) >= limit:
            break
    if not asc:
        out.reverse()
    return out


def fmt_time(rfc):
    try:
        return datetime.fromisoformat(rfc.replace("Z", "+00:00")).astimezone(KST).strftime("%m-%d %H:%M")
    except (ValueError, AttributeError):
        return rfc or "?"


def sender_of(m, names):
    s = m.get("sender") or {}
    uid = s.get("name", "?")
    return s.get("displayName") or names.get(uid) or uid


def member_names(service, space, exclude_self=False):
    """구성원 이름 사전(users/ID → 이름). Chat API 는 displayName 을 안 주므로 People API 로 푼다."""
    uids = []
    try:
        for mb in _paged(service.spaces().members().list, "memberships", parent=space, pageSize=1000):
            u = mb.get("member") or {}
            if u.get("name"):
                uids.append(u["name"])
    except HttpError as e:
        print(f"(구성원 조회 실패: {e.resp.status} — 발신자는 ID 로 표시)", file=sys.stderr)
        return {}
    names = resolve_names(uids)
    if exclude_self:
        me = _my_uid(service)
        names = {k: v for k, v in names.items() if k != me}
    return names


_me = None


def _my_email():
    try:
        return json.load(open(gpaths.state_path("config.json"))).get("email", "")
    except (OSError, ValueError):
        return ""


def _my_uid(service=None):
    """내 users/ID. people/me 는 `profile` scope 를 따로 요구해(실측 403) 안 쓴다 —
    DM 구성원을 이름으로 풀어 config.json 의 내 이메일과 맞는 ID 를 나로 잡고 캐시한다."""
    global _me
    if _me is None:
        cache = _load_names()
        _me = cache.get("__me__", "")
        email = _my_email().lower()
        if not _me and email and service is not None:
            for sp in list_spaces(service, "DIRECT_MESSAGE")[:5]:
                try:
                    uids = [(mb.get("member") or {}).get("name") for mb in
                            _paged(service.spaces().members().list, "memberships", parent=sp["name"], pageSize=10)]
                except HttpError:
                    continue
                for uid, label in resolve_names(uids).items():
                    if f"<{email}>" in label.lower():
                        _me = uid
                        break
                if _me:
                    cache["__me__"] = _me
                    _save_names()
                    break
    return _me


def space_json(sp, label):
    return {"name": sp.get("name", ""), "type": sp.get("spaceType", ""),
            "label": label, "last_active": sp.get("lastActiveTime", "")}


def message_json(m, names, me=""):
    """관제소용 JSON 한 줄. `mine` 은 내 메시지(내 ID 를 못 구했으면 늘 거짓),
    `thread_reply` 는 스레드 답글 — 대화 창이 오른쪽 정렬·꼬리표에 쓴다."""
    s = m.get("sender") or {}
    uid = s.get("name", "")
    return {"name": m.get("name", ""), "at": m.get("createTime", ""),
            "sender_id": uid, "sender": sender_of(m, names),
            "text": (m.get("text") or m.get("formattedText") or ""),
            "attachments": len(m.get("attachment") or []),
            "mine": bool(me) and uid == me,
            "thread_reply": bool(m.get("threadReply"))}


def print_messages(msgs, names, header=None):
    if header:
        print(header)
    for m in msgs:
        text = (m.get("text") or m.get("formattedText") or "").rstrip()
        att = m.get("attachment") or []
        if att:
            text += f"  [첨부 {len(att)}]"
        if not text:
            text = "(본문 없음 — 카드/이모지)"
        lines = text.split("\n")
        print(f"[{fmt_time(m.get('createTime'))}] {sender_of(m, names)}: {lines[0]}")
        for ln in lines[1:]:
            print(f"    {ln}")


# ---------- 명령 ----------

def cmd_auth(_args):
    creds = get_credentials()
    granted = sorted(creds.scopes or ())
    print(f"인증 완료 — 토큰 저장: {TOKEN_PATH}")
    print(f"부여된 scope {len(granted)}개:")
    for s in granted:
        print(f"  {s}")
    missing = [s for s in SCOPES if s not in granted]
    if missing:
        print("모자란 scope:", *missing, sep="\n  ")
        sys.exit(1)
    # 실호출 1건으로 API 사용 설정·앱 구성까지 확인 — "인증 완료" 만으론 거짓 성공과 구분이 안 된다
    try:
        n = len(list_spaces(get_service()))
        print(f"Chat API 호출 확인 — 공간 {n}개 보임")
    except HttpError as e:
        print(f"Chat API 호출 실패 {e.resp.status}: {e.reason}", file=sys.stderr)
        print("→ GCP 콘솔에서 Google Chat API 사용 설정과 「구성」 탭 앱 등록을 확인하세요", file=sys.stderr)
        sys.exit(1)
    me = _my_uid(get_service())
    if me:
        print(f"People API 호출 확인 — 내 ID {me} → {resolve_names([me])[me]}")
    else:
        print("People API 로 내 ID 를 못 찾았습니다 — DM 이 없거나 config.json 이메일이 디렉터리와 다름"
              "(위에 People API 실패 줄이 있으면 GCP 콘솔에서 People API 사용 설정 확인)", file=sys.stderr)
        sys.exit(1)


def cmd_spaces(args):
    service = get_service()
    st = TYPE_ARG.get(args.type) if args.type else None
    spaces = list_spaces(service, st)
    spaces.sort(key=lambda sp: (sp.get("spaceType", ""), space_label(sp)))
    for sp in spaces:
        label = space_label(sp)
        if sp.get("spaceType") == "DIRECT_MESSAGE" and not sp.get("displayName"):
            # DM 은 displayName 이 없다 — 상대 구성원 이름으로 채운다
            others = list(member_names(service, sp["name"], exclude_self=True).values())
            if others:
                label = "DM: " + ", ".join(others)
        if args.json:
            print(json.dumps(space_json(sp, label), ensure_ascii=False))
        else:
            print(f"{sp['name']}  [{TYPE_LABEL.get(sp.get('spaceType'), sp.get('spaceType'))}]  {label}")
    print(f"— {len(spaces)}개", file=sys.stderr)


def cmd_members(args):
    service = get_service()
    space = resolve_space(service, args.space)
    rows = [(mb.get("member") or {}, mb) for mb in
            _paged(service.spaces().members().list, "memberships", parent=space, pageSize=1000)]
    names = resolve_names([u.get("name") for u, _ in rows])
    for u, mb in rows:
        uid = u.get("name", "?")
        print(f"{uid}  {names.get(uid, '')}  [{u.get('type','')}] {mb.get('role','')}")


def cmd_messages(args):
    service = get_service()
    space = resolve_space(service, args.space)
    msgs = list_messages(service, space, parse_since(args.since), args.limit,
                         before=parse_since(args.before))
    names = member_names(service, space)
    if args.json:
        # 내 ID 는 `mine` 에만 쓴다 — 못 구해도(예외) 메시지 조회는 돼야 하니 "" 로 접는다.
        # 근거는 member_names(exclude_self=True) 와 같은 _my_uid(__me__ 캐시)다.
        try:
            me = _my_uid(service) or ""
        except Exception:  # noqa: BLE001
            me = ""
        for m in msgs:
            print(json.dumps(message_json(m, names, me), ensure_ascii=False))
        print(f"— {len(msgs)}건", file=sys.stderr)
        return
    print_messages(msgs, names, header=f"# {space} — {len(msgs)}건")


def cmd_dm(args):
    service = get_service()
    try:
        sp = service.spaces().findDirectMessage(name=f"users/{args.email}").execute()
    except HttpError as e:
        if e.resp.status == 404:
            sys.exit(f"{args.email} 과의 DM 이 없습니다")
        raise
    msgs = list_messages(service, sp["name"], parse_since(args.since), args.limit)
    names = member_names(service, sp["name"])
    print_messages(msgs, names, header=f"# DM {args.email} ({sp['name']}) — {len(msgs)}건")


def scanned_span(msgs, limit):
    """훑은 메시지의 첫·끝 시각 글. limit 를 다 채웠으면 그보다 앞은 안 훑었다고 붙인다."""
    if not msgs:
        return "훑은 0건"
    span = f"훑은 {len(msgs)}건 {fmt_time(msgs[0].get('createTime'))} ~ {fmt_time(msgs[-1].get('createTime'))}"
    if limit and len(msgs) >= limit:
        span += " · 그 앞은 안 훑음"
    return span


def cmd_search(args):
    """서버 검색(spaces.search)은 관리자 권한이 필요해 클라이언트에서 훑는다 —
    공간마다 (since 뒤) 최근 limit_per_space 건까지만 본다(전수 아님, 머리말에 훑은 시각 범위를 찍는다).
    since 를 줘도 최신 쪽부터 훑는다 — 옛날엔 그 날짜 뒤 가장 오래된 limit 건을 훑어 최근 메시지를 놓쳤다(#1703)."""
    service = get_service()
    needle = args.query.lower()
    since = parse_since(args.since)
    total = 0
    full = []  # limit 를 다 채운 공간 — 그보다 앞 메시지는 안 훑었다
    for sp in list_spaces(service):
        msgs = list_messages(service, sp["name"], since, args.limit_per_space, newest=True)
        if args.limit_per_space and len(msgs) >= args.limit_per_space:
            full.append(f"{space_label(sp) or sp['name']} {fmt_time(msgs[0].get('createTime'))}~")
        hits = [m for m in msgs if needle in (m.get("text") or "").lower()]
        if not hits:
            continue
        names = member_names(service, sp["name"])
        print_messages(hits, names, header=f"# {space_label(sp)} ({sp['name']}) — {len(hits)}건 / {scanned_span(msgs, args.limit_per_space)}")
        total += len(hits)
    tail = f" · {args.limit_per_space}건을 다 채워 그 앞을 안 훑은 공간 {len(full)}곳" if full else ""
    print(f"— 총 {total}건 (공간당 최근 {args.limit_per_space}건 범위{', ' + args.since + ' 이후' if args.since else ''}{tail})", file=sys.stderr)
    if full:
        # 걸린 메시지가 없는 공간은 머리말이 안 찍히니, 잘린 공간은 이름과 훑기 시작한 시각을 따로 다 적는다
        print(f"— 그 시각보다 앞은 안 훑음(늘리려면 --limit-per-space): {' · '.join(full)}", file=sys.stderr)


def main():
    p = argparse.ArgumentParser(description="Google Chat 읽기 CLI")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("auth").set_defaults(fn=cmd_auth)
    s = sub.add_parser("spaces"); s.add_argument("--type", choices=list(TYPE_ARG)); s.add_argument("--json", action="store_true"); s.set_defaults(fn=cmd_spaces)
    s = sub.add_parser("members"); s.add_argument("space"); s.set_defaults(fn=cmd_members)
    s = sub.add_parser("messages"); s.add_argument("space"); s.add_argument("--since"); s.add_argument("--before"); s.add_argument("--limit", type=int, default=50); s.add_argument("--json", action="store_true"); s.set_defaults(fn=cmd_messages)
    s = sub.add_parser("dm"); s.add_argument("email"); s.add_argument("--since"); s.add_argument("--limit", type=int, default=50); s.set_defaults(fn=cmd_dm)
    s = sub.add_parser("search"); s.add_argument("query"); s.add_argument("--since"); s.add_argument("--limit-per-space", type=int, default=200); s.set_defaults(fn=cmd_search)
    args = p.parse_args()
    try:
        args.fn(args)
    except HttpError as e:
        sys.exit(f"Chat API 오류 {e.resp.status}: {e.reason}")


if __name__ == "__main__":
    main()
