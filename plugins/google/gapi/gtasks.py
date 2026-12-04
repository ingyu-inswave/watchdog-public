#!/usr/bin/env python3
"""Google Tasks CLI — 관제소 트래커 단방향 미러(sync)와 점검 명령.

사용법:
  gtasks.py auth                # 최초 인증 (브라우저 열림, 1회)
  gtasks.py lists               # tasklist 목록 (점검용)
  gtasks.py list                # "관제소" 목록의 task 나열 (점검용)
  gtasks.py sync                # tracker.db → Google Tasks 조정 1사이클
  gtasks.py sync --dry-run      # 실행 없이 작업 목록만 출력
  gtasks.py quarantine          # 격리(같은 모양 4xx 3연속 → 안 보내는) 레코드 목록
  gtasks.py quarantine --clear 466 | --clear-all   # 격리 해제(다음 사이클 재시도)

사전 설정: GCP 프로젝트(gcal 과 동일)에서 Tasks API 활성화 후 auth.
클라이언트는 gcal_credentials.json 공유, 토큰은 gtasks_token.json 별도
(scope 가 달라 토큰을 섞으면 기존 gcal 재동의가 필요해진다 — gdrive 선례).
"""
import argparse
import fcntl
import os
import sys

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

import gpaths
import gtasks_core

SCOPES = ["https://www.googleapis.com/auth/tasks"]

# 비밀값과 토큰은 상태 자리에 있다(판 F) — 자리 규칙은 gpaths.py.
CREDENTIALS_PATH = gpaths.credentials_path()
TOKEN_PATH = gpaths.state_path("gtasks_token.json")

TRACKER_DB = os.path.expanduser("~/.watchdog/tracker.db")
MAP_DB = os.path.expanduser("~/.watchdog/gtasks-map.db")
LOCK_PATH = os.path.expanduser("~/.watchdog/gtasks-sync.lock")
LIST_NAME = "관제소"


def get_credentials(interactive=True):
    creds = None
    if os.path.exists(TOKEN_PATH):
        creds = Credentials.from_authorized_user_file(TOKEN_PATH, SCOPES)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not interactive:
                # systemd 환경에서 대화형 flow 는 3분 감금+랜덤 포트 리슨을
                # 5분마다 반복하는 조용한 실패가 된다.
                print("토큰 없음/무효 — gtasks.py auth 필요")
                sys.exit(1)
            if not os.path.exists(CREDENTIALS_PATH):
                print(f"OAuth 클라이언트 파일이 없습니다: {CREDENTIALS_PATH}")
                sys.exit(1)
            flow = InstalledAppFlow.from_client_secrets_file(
                CREDENTIALS_PATH, SCOPES)
            creds = flow.run_local_server(port=0)
        gpaths.ensure_parent(TOKEN_PATH)
        with open(TOKEN_PATH, "w") as f:
            f.write(creds.to_json())
        os.chmod(TOKEN_PATH, 0o600)
    return creds


def get_service(interactive=True):
    return build("tasks", "v1",
                 credentials=get_credentials(interactive=interactive))


def cmd_auth(_args):
    get_credentials()
    print(f"인증 완료 — 토큰 저장: {TOKEN_PATH}")


def cmd_lists(_args):
    service = get_service()
    resp = service.tasklists().list(maxResults=100).execute()
    for tl in resp.get("items", []):
        print(f"{tl['id']}  {tl['title']}")


def ensure_tasklist(service, mconn, name, dry=False):
    """매핑 db 캐시 → 실존 검증 → 이름 재발견 → 생성. 사용자가 목록을 통째로
    지워도 다음 사이클에 되살아난다(자가 치유).
    dry=True 는 쓰기 0 을 보장한다(조회는 허용) — 첫 실행의 --dry-run 이 실제
    목록을 만들면 dry-run 의 존재 이유(첫 실행 보호)가 무너진다. 목록이 없으면
    None 을 돌려 호출자가 '없음'으로 계획하게 한다."""
    tlid = gtasks_core.meta_get(mconn, "tasklist_id")
    if tlid:
        try:
            service.tasklists().get(tasklist=tlid).execute()
            return tlid
        except HttpError as e:
            if e.resp.status != 404:
                raise
    resp = service.tasklists().list(maxResults=100).execute()
    for tl in resp.get("items", []):
        if tl["title"] == name:
            if not dry:
                gtasks_core.meta_set(mconn, "tasklist_id", tl["id"])
            return tl["id"]
    if dry:
        return None
    created = service.tasklists().insert(body={"title": name}).execute()
    gtasks_core.meta_set(mconn, "tasklist_id", created["id"])
    return created["id"]


def fetch_tasks(service, tlid):
    """전량 로드(완료·숨김 포함) — 조정은 전체 상태를 봐야 한다."""
    out, token = {}, None
    while True:
        resp = service.tasks().list(
            tasklist=tlid, maxResults=100, pageToken=token,
            showCompleted=True, showHidden=True).execute()
        for t in resp.get("items", []):
            out[t["id"]] = t
        token = resp.get("nextPageToken")
        if not token:
            return out


def cmd_list(_args):
    service = get_service()
    mconn = gtasks_core.map_connect(MAP_DB)
    tlid = ensure_tasklist(service, mconn, LIST_NAME, dry=True)
    if tlid is None:
        print("목록 없음")
        return
    for t in fetch_tasks(service, tlid).values():
        mark = "✔" if t.get("status") == "completed" else "·"
        due = (t.get("due") or "")[:10]
        print(f"{mark} {t['id']}  {due:10s}  {t.get('title', '')}")


def cmd_sync(args):
    lock_f = open(LOCK_PATH, "w")
    try:
        fcntl.flock(lock_f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        # 수동 sync 와 timer 가 겹치면 중복 insert 가 매핑 없는 영구 task 를 남긴다.
        print("다른 sync 실행 중 — 건너뜀")
        sys.exit(0)
    service = get_service(interactive=False)
    mconn = gtasks_core.map_connect(MAP_DB)
    issues = gtasks_core.read_issues(TRACKER_DB)
    tlid = ensure_tasklist(service, mconn, LIST_NAME, dry=args.dry_run)
    if tlid is None:
        # dry 첫 실행 — 목록이 아직 없다. 빈 상태로 계획해 insert 목록을 보인다.
        print(f"[dry] 목록 '{LIST_NAME}' 없음 — 실제 실행 시 생성")
        tasks = {}
    else:
        tasks = fetch_tasks(service, tlid)
    ops = gtasks_core.plan_ops(issues, tasks, gtasks_core.map_load(mconn))
    result = gtasks_core.execute_ops(service, tlid, mconn, ops,
                                     dry=args.dry_run)
    print(gtasks_core.summary_line(result, len(ops), len(issues), len(tasks)))
    # 빨강은 신규 실패에만 — 격리 skip 은 이미 아는 고장이라 유닛을 안 물들인다
    # (한 레코드의 영구 400 이 5분마다 유닛을 빨갛게 해 새 실패를 가렸다, #551).
    sys.exit(gtasks_core.exit_code(result))


def cmd_quarantine(args):
    """구글 없이 매핑 db 만 본다 — 격리 표 열람·해제."""
    mconn = gtasks_core.map_connect(MAP_DB)
    if args.clear_all:
        print(f"격리 해제 {gtasks_core.quarantine_clear(mconn)}건")
        return
    if args.clear is not None:
        if args.clear not in gtasks_core.quarantine_load(mconn):
            print(f"격리에 없음 issue={args.clear}")
            sys.exit(1)
        gtasks_core.quarantine_drop(mconn, args.clear)
        print(f"격리 해제 issue={args.clear} — 다음 사이클에 재시도")
        return
    rows = gtasks_core.quarantine_list(mconn)
    if not rows:
        print("격리 없음")
        return
    for r in rows:
        state = ("격리" if r["count"] >= gtasks_core.QUARANTINE_AFTER
                 else f"strike {r['count']}/{gtasks_core.QUARANTINE_AFTER}")
        print(f"issue={r['iid']}  {state}  4xx {r['count']}회"
              f"  skip {r['skips']}회  since {r['first_seen']}"
              f"  last {r['last_seen']}\n    {r['err']}")


def main():
    ap = argparse.ArgumentParser(description="Google Tasks 관제소 미러")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("auth").set_defaults(fn=cmd_auth)
    sub.add_parser("lists").set_defaults(fn=cmd_lists)
    sub.add_parser("list").set_defaults(fn=cmd_list)
    sp = sub.add_parser("sync")
    sp.add_argument("--dry-run", action="store_true",
                    help="실행 없이 작업 목록만 출력")
    sp.set_defaults(fn=cmd_sync)
    qp = sub.add_parser("quarantine", help="격리 레코드 목록/해제")
    qp.add_argument("--clear", type=int, metavar="IID", help="한 건 격리 해제")
    qp.add_argument("--clear-all", action="store_true", help="전부 격리 해제")
    qp.set_defaults(fn=cmd_quarantine)
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
