"""바로 보내기(이슈 #20775) — 켜기·끄기·키 갈기·팀 서버로 물러서기 바꾸기와 폰 하나에 시험 알림.

- **길이 바뀌면 신호를 보낸다**: 글 `{"v":1,"op":"way"}`(높은 우선순위)를 받은 앱이 열지 않아도 새 길을 알린다. 신호는 데몬 스레드에서 보내고
  (시한 `apppush.SEND_SEC`) 결과는 폰 행에 적지 않는다 — 길을 바꾸는 중의 실패가 까닭을 덮는다. 끄기와 키 갈기는 **바꾸기 앞에** 길(`apppush.plan`,
  옛 키를 쥔다)을 골라 두어 옛 길로 보낸다.
- **사본 관제소(`is_copy`)는 아무것도 못 바꾼다**: 사본에서 세운 자리는 운영과 키 파일을 함께 쓸 수 있어, 켜기뿐 아니라 끄기·키 갈기도 운영 폰을 끊는다.
- 설정 고침과 폰 행 고침은 한 트랜잭션이고 쓰기 락을 먼저 쥔다(`BEGIN IMMEDIATE`) — 늦게 온 폰의 알림(`applink.set_push`)과 줄을 선다.
- 비밀 키·공개 키·폰 주소는 글로 남기지 않는다. `console` 을 import 하지 않는다."""
import contextlib
import datetime
import os
import sys
import threading

import app_view
import applink
import apppush
import config
import teamapi
import tracker
import wppush

COPY_WHY = "사본 관제소에서는 켤 수 없다"
OFF_WHY = "바로 보내기가 꺼져 있다"
KEY_FAIL = "알림 키를 만들지 못했다"
KEY_BUSY = "알림 키를 지금 읽지 못했다. 잠시 뒤 다시 한다"
FAIL_KEY = "app.direct_fail"
CLOCK_SEC = 5            # 폰 시계가 이만큼 늦어도 받은 것으로 본다
SIGNAL = {"v": 1, "op": "way"}
TEST_NOTE = {"title": "시험 알림", "body": "이 폰으로 알림이 온다", "url": app_view.BACK}
# 산 `wp:` 주소와 죽은 표지 `!wp:…` 를 함께 고른다(`wppush.is_wp` 와 같은 둘)
_WP_ROWS = f"(substr(addr,1,{len(wppush.HEAD)})='{wppush.HEAD}' OR substr(addr,1,{len(wppush.HEAD) + 1})='!{wppush.HEAD}')"


class Refused(Exception):
    """할 수 없는 일 — `args[0]` 이 사람에게 보일 한 줄이다."""


def note_fail(conn, text):
    """마지막에 누른 것이 안 된 까닭을 적는다(카드가 보인다). 빈 글이면 지운다."""
    if text or tracker.setting_get(conn, FAIL_KEY):
        tracker.setting_set(conn, FAIL_KEY, text)


def fail(conn):
    return tracker.setting_get(conn, FAIL_KEY)


def is_copy():
    """사본 관제소인가(`teamapi.is_copy`) — 시험 콘솔이 제 키 자리를 `apppush.WP_ENV` 로 주면 아니다."""
    return teamapi.is_copy(tracker.DB_PATH, wppush.AUDIENCE) and not os.environ.get(apppush.WP_ENV)


def _refuse_copy():
    if is_copy():
        raise Refused(COPY_WHY)


@contextlib.contextmanager
def _locked(conn):
    with applink.tx(conn):
        if not conn.in_transaction:
            conn.execute("BEGIN IMMEDIATE")
        yield


def _put(conn, key, value):
    conn.execute(tracker._SETTING_PUT, (key, value, tracker._now()))


def _require_on(conn):
    if not applink.direct_on(conn):
        raise Refused(OFF_WHY)


def _make_key():
    try:
        wppush.make_key(config.APP_PUSH_KEY)
    except Exception as e:  # noqa: BLE001 — 예외 글엔 키 자리가 들 수 있어 종류만 적는다
        print(f"[app] 알림 키를 못 만들었다: {type(e).__name__}", file=sys.stderr)
        raise Refused(KEY_FAIL) from e


def _signal(chosen, wait):
    """고른 길로 「길이 바뀌었다」를 보낸다. 예외는 밖으로 안 낸다."""
    def run():
        try:
            apppush.send(chosen, dict(SIGNAL), True)
        except Exception as e:  # noqa: BLE001 — 예외 글엔 비밀이 섞일 수 있다
            print(f"[app] 길 바뀜 신호: {type(e).__name__}", file=sys.stderr)
    if wait:
        run()
    else:
        threading.Thread(target=run, name="app-way", daemon=True).start()


def _key_gone():
    """새 키를 만들어야 하나 — 파일이 없거나 깨졌을 때만이다. 이번에 못 읽은 것이면 `Refused`(산 키를 버리면 모든 폰의 주소가 죽는다)."""
    why = applink.WP_SENDER.fault()
    if why == "push":
        raise Refused(KEY_BUSY)
    return bool(why)


def turn_on(conn, wait=False):
    """켠다 — 키가 있으면 그대로 쓰고 없으면 만든 뒤 지금 길로 신호를 보낸다. 이미 켜져 있고 키도 있으면 아무것도 안 한다. 켜진 채 키만 없으면
    `new_key` 다(옛 주소는 새 키로 못 쓴다)."""
    _refuse_copy()
    if applink.direct_on(conn):
        if _key_gone():
            new_key(conn, wait=wait)
        return
    with _locked(conn):
        if applink.direct_on(conn):      # 겹친 누름 — 먼저 온 쪽이 만든 키를 덮지 않는다
            return
        if _key_gone():
            _make_key()
        _put(conn, applink.DIRECT_KEY, "1")
    _signal(apppush.plan(conn), wait)


def turn_off(conn, wait=False):
    """끈다 — 설정 둘을 끄고 모든 폰의 `wp:` 주소(죽은 표지까지)와 그 오류를 비우고 키 파일을 지운다. 붙든 폰(`held`)의 표시는 둔다(제 `set_push` 만
    푼다). 고른 길이 옛 키를 메모리에 쥐고 있어 신호는 키를 지운 뒤에도 나간다 — 신호를 못 보내도 키는 지워진다."""
    _refuse_copy()
    chosen = apppush.plan(conn)
    with _locked(conn):
        _put(conn, applink.DIRECT_KEY, "")
        _put(conn, applink.FALLBACK_KEY, "")
        conn.execute(f"UPDATE app_phone SET addr='', push_err=CASE WHEN push_err='held' THEN push_err ELSE '' END WHERE {_WP_ROWS}")
        applink._write_switch(conn)
        wppush.drop_key(config.APP_PUSH_KEY)      # 락 안에서 — 끄는 사이 다른 창이 켜며 만든 키를 지우지 않는다
    _signal(chosen, wait)


def new_key(conn, wait=False):
    """키를 새로 만들고 모든 `wp:` 주소를 죽은 표지(`gone`)로 바꾼 뒤 옛 키로 신호를 보낸다. 물러서기를 켠 관제소의 허가증 있는 폰은
    `gone` 을 안 적는다 — 적으면 새 주소를 알릴 때까지 팀 서버 길도 끊긴다. 키는 쓰기 락을 쥔 채 써서, 그 사이 옛 주소를 알린 폰이
    산 주소로 남지 않는다. 키를 못 쓰면 되돌리고 `Refused` 다."""
    _refuse_copy()
    _require_on(conn)
    chosen = apppush.plan(conn)
    with _locked(conn):
        _require_on(conn)
        _make_key()
        rows = conn.execute(f"SELECT id, addr FROM app_phone WHERE substr(addr,1,{len(wppush.HEAD)})=?", (wppush.HEAD,)).fetchall()
        for r in rows:
            conn.execute("UPDATE app_phone SET addr=?, push_err=CASE WHEN permit<>'' AND ? THEN push_err ELSE 'gone' END WHERE id=?",
                         (wppush.dead_mark(r["addr"]), applink.fallback_on(conn), r["id"]))
        applink._write_switch(conn)
    _signal(chosen, wait)


def set_fallback(conn, on, wait=False):
    """「바로 보내기가 지면 팀 서버로」. 끄면 옮긴 폰의 허가증을 비운다. 켜면 신호를 보내 폰이 허가증을 다시 알리게 한다."""
    _refuse_copy()
    _require_on(conn)
    with _locked(conn):
        _require_on(conn)
        _put(conn, applink.FALLBACK_KEY, "1" if on else "")
        if not on:
            conn.execute(f"UPDATE app_phone SET server='', permit='' WHERE off_at='' AND {_WP_ROWS}")
            applink._write_switch(conn)
    if on:
        _signal(apppush.plan(conn), wait)


def _phone(conn, phone_id):
    for p in applink.phones(conn):
        if p["id"] == phone_id:
            return p
    raise KeyError(phone_id)


def got(conn, phone_id):
    """폰이 마지막으로 알림을 받았다고 알린 때(없으면 빈 글). 없는 폰이면 `KeyError`."""
    return _phone(conn, phone_id)["got_at"]


def test(conn, phone_id):
    """폰 하나에 실제 알림과 같은 길로 시험 알림을 보낸다 → `{"ok", "way", "why", "got", "since"}`. `since` 보다 이른 「받은 때」는 이 시험
    알림의 것이 아니다(폰이 앞의 알림을 받은 때를 늦게 알릴 수 있다). 결과는 폰 행에 적는다(진짜 보내기다). 선 장(`app_tag`)은
    안 적는다. 보낼 길이 없으면 카드가 그 폰에 적는 까닭과 같다. 없는 폰이면 `KeyError`."""
    p = _phone(conn, phone_id)
    fallback = applink.fallback_on(conn)
    since = datetime.datetime.now() - datetime.timedelta(seconds=CLOCK_SEC)
    out = {"ok": False, "way": p["way"], "why": "", "got": p["got_at"], "since": since.isoformat(timespec="seconds")}
    doc = apppush.compose(TEST_NOTE)
    doc["test"] = True
    results = apppush.send(apppush.plan(conn, phone_id), doc, True)
    if not results:
        out["why"] = app_view.push_text(p, fallback)[1] or (COPY_WHY if is_copy() else app_view.WHY_OTHER)
        return out
    apppush.record(results)
    word = results[0][3]
    if word:
        out["why"] = app_view.why_text(p["way"], "net" if word == "unreached" else word, p["moved"], fallback)
    out["ok"] = not word
    return out
