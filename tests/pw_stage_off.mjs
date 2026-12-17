/* 터치 창을 폰 단계 이동을 끈 화면으로 여는 Playwright(이슈 #20200 판 3) — 단계 이동이 기본 켬이라 쿠키 없는 터치 창은 껍데기(`?stage=1`, 화면은
   iframe 안)로 갈아탄다. 폰 시험은 거의 모두 화면 자체를 재므로 첫 문서 전에 쿠키 `wd_stage=0` 을 둔다(이미 있으면 그 값이 이긴다).
   쓰는 곳은 둘이다 — `tests/live/_playwright.mjs`(하네스)와 시험이 짓는 스크립트(`helpers.pw_stage_off(PW)` 가 이 파일 주소에 `?pw=<패키지
   디렉터리>` 를 붙인다). 쿠키 없는 기본 켬 자체를 잴 때만 창을 열기 전에 `process.env.LIVE_STAGE_DEFAULT = '1'`. */
import path from 'node:path';
import { pathToFileURL } from 'node:url';

export function stageOff(chromium) {
  const launch0 = chromium.launch.bind(chromium);
  chromium.launch = async (...a) => {
    const b = await launch0(...a), open0 = b.newContext.bind(b);
    b.newContext = async (o) => {
      const c = await open0(o);
      if (o && o.hasTouch && process.env.LIVE_STAGE_DEFAULT !== '1') await c.addInitScript(() => {
        try { if (!/(?:^|;\s*)wd_stage=/.test(document.cookie)) document.cookie = 'wd_stage=0; path=/'; } catch (e) { /* 쿠키를 못 읽는 문서(sandbox) */ }
      });
      return c;
    };
    return b;
  };
  return chromium;
}

const dir = new URL(import.meta.url).searchParams.get('pw');
export const chromium = dir ? stageOff((await import(pathToFileURL(path.join(dir, 'index.mjs')).href)).chromium) : undefined;
