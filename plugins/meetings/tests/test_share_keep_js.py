"""메일 공유 폼의 쓰던 것(이슈 #20683, web/keep.js) — 참석자 목록이 밀려도 고름과 주소가 다른 사람 칸에 서지 않고, 메일이 나갔으면 기록이
졌어도 초안이 없다. Playwright·node 가 없으면 건너뛴다."""
import json
import os
import sys

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_WD = os.path.dirname(os.path.dirname(_PLUGIN))
sys.path[:0] = [_PLUGIN, _WD, os.path.join(_WD, "tests")]

import meetings  # noqa: E402
import share  # noqa: E402
from test_decpanel_js import needs_browser  # noqa: E402
from test_keep_js import _drive, token  # noqa: E402,F401 — 브라우저 하네스와 콘솔 토큰

_SPK = r"""
      const M = '/meetings/_M_', F = 'form[data-draft="share:_M_"] ', p = await open(DESK, M);
      const show = async () => { await p.goto(BASE + M); await p.evaluate(() => document.querySelectorAll('details').forEach((d) => { d.open = true; })); };
      const rows = () => p.evaluate((f) => [...document.querySelectorAll(f + 'input[type=checkbox]')].map((x) => { const r = x.closest('div'); return [r.querySelector('span').textContent, x.checked, r.querySelector('input[type=text]').value]; }), F);
      const set = async (who, on, addr) => { const r = p.locator(F + 'div', { has: p.locator('span', { hasText: who }) }); await r.locator('input[type=checkbox]').setChecked(on); if (addr != null) await r.locator('input[type=text]').fill(addr); };
"""


def _meeting(names):
    mid = meetings.create_meeting("원문", "주간회의", "paste")
    d = os.path.join(meetings.MEETINGS_DIR, mid)
    with open(os.path.join(d, "notes.md"), "w", encoding="utf-8") as f:
        f.write("## 정리\n- 내용\n")
    _people(mid, names)
    return mid


def _people(mid, names):
    with open(os.path.join(meetings.MEETINGS_DIR, mid, "speakers.json"), "w", encoding="utf-8") as f:
        json.dump({"status": "ok", "clusters": [{"cid": i, "name": n, "minutes": 1, "score": 1, "emb": [1.0], "turns": []} for i, n in enumerate(names)]}, f)


@needs_browser
def test_a_shifted_attendee_list_never_moves_a_pick(token, tmp_path, monkeypatch):  # noqa: F811
    """정리가 다시 돌아 참석자가 앞에 하나 늘었다 — 끈 사람과 적은 주소는 그 사람 것이고, 새 사람은 처음 값이다. 한 명에서 두 명이 돼도 같다."""
    monkeypatch.setattr(share, "PEOPLE_PATH", str(tmp_path / "people.json"))
    share.people_update({"김": "kim@example.com", "박": "park@example.com", "이": "lee@example.com"})
    many, one = _meeting(["김", "박"]), _meeting(["최"])
    real = share.render_card

    def card(mid, meta, names, tok):      # 화면을 한 번 그린 뒤 목록이 밀린다
        html = real(mid, meta, names, tok)
        if names == ["김", "박"]:
            _people(many, ["이", "김", "박"])
        if names == ["최"]:
            _people(one, ["정", "최"])
        return html
    monkeypatch.setattr(share, "render_card", card)
    js = lambda mid, who, on, addr: "{" + _SPK.replace("_M_", mid) + f"""
      await p.evaluate(() => document.querySelectorAll('details').forEach((d) => {{ d.open = true; }}));
      const was = await rows(); await set('{who}', {on}, {json.dumps(addr)}); await show(); out['{who}'] = [was, await rows(), await lines(p)]; }}"""  # noqa: E731
    got = _drive(tmp_path, js(many, "박", "false", None) + js(one, "최", "true", "choi@example.com"))
    assert got["박"] == [[["김", True, "kim@example.com"], ["박", True, "park@example.com"]],
                        [["이", True, "lee@example.com"], ["김", True, "kim@example.com"], ["박", False, "park@example.com"]], 1]
    assert got["최"] == [[["최", False, ""]], [["정", False, ""], ["최", True, "choi@example.com"]], 1]


@needs_browser
def test_mail_that_went_out_lets_the_draft_go_even_when_the_record_failed(token, tmp_path, monkeypatch):  # noqa: F811
    """못 보냈으면 적은 것이 남고, 보냈는데 기록만 졌으면(200 화면) 초안이 없다 — 남으면 같은 메일을 또 보내게 한다."""
    monkeypatch.setattr(share, "PEOPLE_PATH", str(tmp_path / "people.json"))
    mid, sent = _meeting(["김"]), []
    monkeypatch.setattr(share, "send_mail", lambda to, *a: (sent.append(to), (0, "") if len(sent) > 1 else (1, "SMTP"))[1])

    def denied(*a):
        raise OSError("디스크 꽉 참")
    monkeypatch.setattr(meetings, "_write_meta", denied)
    got = _drive(tmp_path, _SPK.replace("_M_", mid) + r"""
      p.on('dialog', (d) => d.accept()); const K = 'share:_M_', send = () => moves(p, () => p.click(F + 'button[type=submit]'));
      await show(); await set('김', true, 'kim@example.com'); await send(); out.refused = [/발송 실패/.test(await p.innerText('body')), !!await kept(p, K)];
      await show(); out.back = await rows(); await send(); await p.waitForTimeout(200); out.taken = [/기록만 실패했다/.test(await p.innerText('body')), await kept(p, K)];
    """.replace("_M_", mid))
    assert got == {"refused": [True, True], "back": [["김", True, "kim@example.com"]], "taken": [True, None]} and sent == [["kim@example.com"]] * 2


@needs_browser
def test_the_question_says_who_gets_the_mail(token, tmp_path, monkeypatch):  # noqa: F811
    """확인 물음은 누구에게 가는지 말한다(이슈 #20802) — 고른 사람이나 추가 수신자가 있으면 종전 물음, 비었으면 나에게만. 취소하면 안 나간다."""
    monkeypatch.setattr(share, "PEOPLE_PATH", str(tmp_path / "people.json"))
    monkeypatch.setattr(share, "CC_SELF", "me@example.com")
    share.people_update({"김": "kim@example.com"})
    mid, sent = _meeting(["김"]), []
    monkeypatch.setattr(share, "send_mail", lambda to, *a: (sent.append(to), (0, ""))[1])
    got = _drive(tmp_path, _SPK.replace("_M_", mid) + r"""
      let ok = false; out.asked = []; p.on('dialog', (d) => { out.asked.push(d.message()); return ok ? d.accept() : d.dismiss(); });
      const extra = (v) => p.locator(F + 'input[name=extra]').fill(v), press = () => p.click(F + 'button[type=submit]');
      await show(); await press(); await set('김', false, null); await extra('a@example.com'); await press(); await extra(' , '); await press();
      ok = true; await moves(p, press);
    """)
    picked, mine = "선택한 수신자에게 발송할까요?", "받는 사람을 고르지 않았습니다. 나(me@example.com)에게만 보낼까요?"
    assert got["asked"] == [picked, picked, mine, mine] and sent == [["me@example.com"]]
