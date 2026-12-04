"""현황(`/infra`) 이슈 #2350 — 점검 접기·「디스크」 절·순서·맨 아래 접힌 「모든 화면」.

합격선(결정 2350.3): ① 화면 칩 묶음을 맨 아래 접힌 한 줄로 ② 점검 모두 정상이면 접힌 한 줄, 실패가 있으면 펼침
③ 「디스크」 — 디스크마다 사용률·남은 자리(statvfs) + #2325 마지막 측정의 큰 자리 다섯(크기순·주간 증가), 기록이 없으면
「아직 측정 전」 한 줄 ④ 점검 → 디스크 → 워크스페이스 → 기계 → 슬롯·팀 콘솔·relay → 모든 화면.
"""
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import config
import console
import plugin_registry
import retention


class _FakeInfra:
    def snapshot(self):
        return None


@pytest.fixture(autouse=True)
def _frags(monkeypatch):
    monkeypatch.setitem(plugin_registry.PROVIDERS, "infra", _FakeInfra())
    monkeypatch.setitem(plugin_registry.FRAGMENTS, "infra.hub", [("t", lambda: '<div class="card">조각-워크스페이스</div>')])
    monkeypatch.setitem(plugin_registry.FRAGMENTS, "infra.body",
                        [("t", lambda snap, host: '<div class="card">조각-기계</div>')])
    monkeypatch.setitem(plugin_registry.FRAGMENTS, "infra.row", [("t", lambda host: '<div class="card">조각-슬롯</div>')])


def _snap(*oks):
    return {"ts": int(time.time()),
            "checks": [{"name": f"c{i}", "ok": ok, "detail": "d"} for i, ok in enumerate(oks)]}


def _write_rounds(rounds):
    os.makedirs(os.path.dirname(config.RETENTION_LOG_PATH), exist_ok=True)
    with open(config.RETENTION_LOG_PATH, "w", encoding="utf-8") as f:
        for r in rounds:
            f.write(json.dumps(r) + "\n")


# ① ② ④

def test_order_is_checks_disk_workspace_machines_slots_relay_screens():
    out = console.render_dashboard(_snap(True, True), [], None)
    marks = ['data-infra-fold="checks"', '<span class="card-title">디스크</span>', "조각-워크스페이스", "조각-기계",
             "조각-슬롯", "relay 트랙", 'data-infra-fold="screens"']
    pos = [out.index(m) for m in marks]
    assert pos == sorted(pos), list(zip(marks, pos))


def test_checks_fold_when_all_ok_and_open_card_when_any_fails():
    ok = console.render_dashboard(_snap(True, True, True), [], None)
    assert re.search(r'<details class="card infra-fold" data-infra-fold="checks">', ok)
    assert ">3개<" in ok and ">모두 정상<" in ok
    bad = console.render_dashboard(_snap(True, False, True), [], None)
    assert 'data-infra-fold="checks"' not in bad
    assert "1건 실패" in bad and 'class="row bad"' in bad


def test_all_screens_fold_holds_every_chip_of_the_screen_list():
    """접힌 「모든 화면」은 지금 칩 목록(`screen_tiles`) 그대로다 — 개수와 주소가 같다."""
    out = console.render_dashboard(_snap(True), [], None)
    fold = out[out.index('data-infra-fold="screens"'):]
    fold = fold[:fold.index("</details>")]
    want = re.findall(r'<a class="chip" href="([^"]+)"', console.screen_tiles())
    got = re.findall(r'<a class="chip" href="([^"]+)"', fold)
    assert want and got == want
    assert f">{len(want)}개<" in fold
    # 칩 묶음은 맨 위에 펼친 카드로 서지 않는다.
    assert '<span class="card-title">화면</span>' not in out


def test_without_provider_still_orders_and_folds_screens(monkeypatch):
    monkeypatch.delitem(plugin_registry.PROVIDERS, "infra", raising=False)
    for given in (None, _snap(True)):
        out = console.render_dashboard(given, [], None)
        assert out.index("조각-워크스페이스") < out.index("조각-슬롯") < out.index('data-infra-fold="screens"')
        assert "조각-기계" not in out and 'data-infra-fold="checks"' not in out


def test_fold_state_survives_meta_refresh_via_script():
    out = console.render_dashboard(_snap(True), [], None)
    assert "wd:infra-fold" in out and 'http-equiv="refresh"' in out


# ③

def test_disk_without_measurement_says_not_measured_yet():
    out = console.render_disk()
    assert "아직 측정 전" in out and "03:50" in out
    assert "% 사용" in out          # statvfs 사용률은 측정 없이도 선다
    assert 'href="/retention"' in out


def test_disk_top_five_by_size_with_weekly_growth():
    now = int(time.time())
    week = retention.WEEK_SEC
    old = {"ts": now - week - 60, "places": {"a": {"path": "/x/a", "bytes": 100}},
           "unlisted": [{"path": "/x/u1", "bytes": 900}], "df": [{"path": "/"}]}
    sizes = {"a": 300, "b": 50, "c": 700, "d": 10}
    last = {"ts": now, "places": {k: {"path": f"/x/{k}", "bytes": v} for k, v in sizes.items()}
            | {"gone": {"path": "/x/gone", "bytes": None}},
            "unlisted": [{"path": "/x/u1", "bytes": 1000}, {"path": "/x/u2", "bytes": 20}], "df": [{"path": "/"}]}
    _write_rounds([old, {"ts": now - 30, "error": "실패 줄"}, last])
    out = console.render_disk()
    names = re.findall(r'<div class="row-name">(/x/[^<]+)</div>', out)
    assert names == ["/x/u1", "/x/c", "/x/a", "/x/b", "/x/u2"]
    assert "주간 +100B" in out          # u1: 1000 − 900 (대장 밖 자리도 경로로 맞춘다)
    assert "주간 +200B" in out          # a: 300 − 100
    assert "아직 측정 전" not in out
    assert time.strftime("%m-%d %H:%M", time.localtime(now)) + " 측정" in out


def test_disk_warns_past_threshold(monkeypatch):
    monkeypatch.setattr(retention, "df_rows", lambda paths: [
        {"path": "/", "pct": console.DISK_WARN_PCT + 1, "used": 9, "size": 10, "avail": 1},
        {"path": "/data", "pct": console.DISK_WARN_PCT, "used": 5, "size": 10, "avail": 5}])
    out = console.render_disk()
    assert f'<span class="pill warn">{console.DISK_WARN_PCT + 1}% 사용</span>' in out
    assert f'<span class="pill ok">{console.DISK_WARN_PCT}% 사용</span>' in out


def test_recent_rounds_reads_only_enough_tail(monkeypatch):
    """끝 조각이 기간을 못 덮으면 넓혀 읽는다 — 첫 조각이 작아도 7일 전 회차까지 닿는다."""
    now = 10 ** 9
    rounds = [{"ts": now - d * retention.DAY, "places": {}, "pad": "x" * 500} for d in range(60, -1, -1)]
    _write_rounds(rounds)
    got = retention.recent_rounds(retention.WEEK_SEC, chunk=1024)
    assert min(r["ts"] for r in got) <= now - retention.WEEK_SEC
    assert max(r["ts"] for r in got) == now
    assert len(got) < len(rounds)
    assert retention.recent_rounds(retention.WEEK_SEC) == rounds   # 큰 조각은 한 번에 다 읽는다


def test_disk_mounts_lists_real_disks_only(tmp_path):
    """측정 자리가 없는 디스크도 행으로 선다(독립 확인 1회차 — 타워 `/mnt/hparchive` 가 빠졌다). loop·snap·부팅은 뺀다."""
    m = tmp_path / "mounts"
    m.write_text("\n".join([
        "/dev/nvme0n1p2 / ext4 rw 0 0",
        "/dev/loop1 /snap/core20/2922 squashfs ro 0 0",
        "/dev/nvme0n1p1 /boot/efi vfat rw 0 0",
        "/dev/sda4 /mnt/hparchive ext4 rw 0 0",
        "/dev/sdb1 /mnt/my\\040disk ext4 rw 0 0",
        "tmpfs /run tmpfs rw 0 0",
        "proc /proc proc rw 0 0"]))
    assert console.disk_mounts(str(m)) == ["/", "/mnt/hparchive", "/mnt/my disk"]
    assert console.disk_mounts(str(tmp_path / "없음")) == []


def test_disk_section_includes_every_mounted_disk(monkeypatch):
    seen = []
    monkeypatch.setattr(console, "disk_mounts", lambda: ["/", "/mnt/archive"])
    monkeypatch.setattr(retention, "df_rows", lambda paths: seen.append(list(paths)) or [])
    console.render_disk()
    assert seen and seen[0][:2] == ["/", "/mnt/archive"]
