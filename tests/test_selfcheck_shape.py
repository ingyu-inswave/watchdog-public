"""핵심 자체 점검 알림과 home 인프라 알림은 같은 점검에 폰에서 같은 모양이다(이슈 #20415 판 3).

home(`watch.py`)은 `about`·`gist` 칸 없이 `notify.emit_detail` 을 불러 손질이 제목·본문에서 짓게 둔다. 핵심 `selfcheck._publish`
도 같은 값이 나와야 한다. 개인 플러그인을 import 하지 않으니 home 쪽 note 는 손으로 짓는다(`recovery.note` 와 같은 제목 꼴).
"""
import config
import notify
import selfcheck
from helpers import capture_notes, notices_to_phone

URL = f"{config.OPS_SVC_BASE}/infra/check"


def _home_note(event, name, detail, prio, tags):
    ok = event == "to_ok"
    return {"kind": "watch_ok" if ok else "watch_fail", "title": f"✅ 복구: {name}" if ok else f"🔴 {name}",
            "body": detail, "url": URL, "prio": prio, "tags": tags, "actions": []}


def test_selfcheck_and_home_shape_the_same_note(monkeypatch):
    sent = capture_notes(monkeypatch)
    notices_to_phone()
    for detail in ("죽음", "인증서가 7일 뒤 만료\n둘째 줄", "n12345 끊김 a45f1d94", ""):
        for event in ("to_fail", "to_ok"):
            res = {"name": "tls_cert", "ok": event == "to_ok", "severity": "urgent", "detail": detail}
            sent.clear()
            selfcheck._publish(event, res)
            assert len(sent) == 1, (event, detail)
            got = sent[0]
            home = _home_note(event, "tls_cert", detail, got["prio"], got["tags"])
            home["lane"] = got["lane"]
            want = notify.shape_note(home)
            assert (got["title"], got["body"]) == (want["title"], want["body"]), (event, detail)
