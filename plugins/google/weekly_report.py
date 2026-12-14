#!/usr/bin/env python3
"""목 08:20 — 주간 현황을 gmail 임시보관함 초안으로(수신자 비움, 발송은 사람).
실패는 알림 단일 경로(`notify.emit`)로 알린다 — 조용한 미생성은 '초안이 있겠지'라는 착각을 만든다.
가드는 DB 연결부터 gmail 호출까지 본문 전체를 감싼다 — 무인 잡의 최빈 실패는
gmail 이 아니라 DB·디스크 쪽이라, 거기서 끊으면 정작 가장 흔한 실패를 놓친다."""
import os
import subprocess
import sys
import tempfile

# 스크립트로 돌 때(`weekly-report.service` 가 배포 사본의 `plugins/google/weekly_report.py` 를 부른다)
# 관제소 루트(`tools/watchdog`)를 핵심 import 앞에 얹는다. 테스트 프로세스에서는 이미 있다.
_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import google_gapi  # noqa: E402
import notify  # noqa: E402
import report  # noqa: E402
import tracker  # noqa: E402

GAPI_DIR = google_gapi.GAPI_DIR      # gmail.py 의 자리(판 F) — 맨 python3 으로 부른다


def main():
    path = None
    try:
        conn = tracker.connect()
        try:
            # 보관분도 그대로 싣는다(이슈 #712) — 주간 보고는 지나온 일을
            # 세는 자리라 가리면 과거 총계가 보관 여부로 갈린다.
            rows = [dict(r) for r in conn.execute("SELECT * FROM issue_task")]
            last = {}
            for r in conn.execute(
                    "SELECT issue_id, text FROM issue_log ORDER BY id"):
                last[r["issue_id"]] = r["text"]     # 마지막 값이 남는다
        finally:
            conn.close()
        subject, body = report.build_report(rows, last, tracker.today_str())
        with tempfile.NamedTemporaryFile("w", suffix=".txt",
                                          delete=False) as f:
            path = f.name    # write 실패해도 finally 가 지울 수 있게 먼저 확보
            f.write(body)
        # 갈래 이름을 주면 지난 주 현황 초안이 휴지통으로 간다(이슈 #2137) — 제목에 날짜가 들어
        # 같은 제목 기본값으로는 안 묶인다.
        p = subprocess.run(["python3", "gmail.py", "send", "--draft",
                            "--family", "관제소 주간 업무 현황",
                            "--subject", subject, "--file", path],
                           cwd=GAPI_DIR, capture_output=True, text=True,
                           timeout=60)
        if p.returncode != 0:
            raise RuntimeError((p.stderr or p.stdout or "").strip()[-200:])
    except Exception as e:  # noqa: BLE001 — 어떤 실패든 알림으로
        # 사람이 알아야 하는 실패다 — 주소 없는 기타 종류는 기록 갈래라 폰에 안 가서 이상 갈래로 올린다(이슈 #20415 판 3).
        # 갈 화면은 없다(초안은 메일 임시보관함에 생긴다).
        notify.emit("other", "주간 현황 초안 실패", body=str(e)[:300], prio=4,
                    tags=["warning"], lane="alert", about="주간 현황 초안",
                    gist="메일 초안을 못 만들었다")
        sys.exit(1)
    finally:
        if path:
            os.unlink(path)


if __name__ == "__main__":
    main()
