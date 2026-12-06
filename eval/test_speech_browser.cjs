// 브라우저 음성 인식 이벤트를 모의한다. 실제 마이크/음성 서비스는 사용하지 않는다.
const assert = require('node:assert/strict');
const http = require('node:http');
const fs = require('node:fs/promises');
const path = require('node:path');
const { chromium } = require('playwright');
const root = path.resolve(__dirname, '../frontend');
const server = http.createServer(async (req, res) => {
  const file = path.resolve(root, '.' + new URL(req.url, 'http://localhost').pathname);
  if (!file.startsWith(root + path.sep)) return res.writeHead(404).end();
  try {
    const types = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript', '.css': 'text/css' };
    res.writeHead(200, { 'Content-Type': types[path.extname(file)] || 'application/octet-stream' }).end(await fs.readFile(file));
  } catch { res.writeHead(404).end(); }
});

function mockSpeech(prefixed) {
  window.recognitions = [];
  class Recognition {
    constructor() { if (window.failConstructor) throw new Error('unavailable'); window.recognitions.push(this); }
    start() { if (window.failStart) throw new Error('blocked'); this.onstart?.(); }
    stop() { this.stopped = true; }
    abort() { this.aborted = true; this.onerror?.({ error: 'aborted' }); this.onend?.(); }
  }
  window.SpeechRecognition = prefixed ? undefined : Recognition;
  window.webkitSpeechRecognition = prefixed ? Recognition : undefined;
  window.voiceResult = (parts, index = window.recognitions.length - 1) => {
    const results = parts.map(([transcript, isFinal]) => Object.assign([{ transcript }], { isFinal }));
    window.recognitions[index].onresult?.({ results });
  };
  window.voiceEnd = () => window.recognitions.at(-1).onend?.();
}

(async () => {
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const base = `http://127.0.0.1:${server.address().port}`;
  let browser;
  try {
    browser = await chromium.launch({ headless: true, ...(process.env.PLAYWRIGHT_CHANNEL ? { channel: process.env.PLAYWRIGHT_CHANNEL } : {}) });
    const context = await browser.newContext({ viewport: { width: 360, height: 800 } });
    await context.route('**/*', route => route.request().url().startsWith(base) ? route.continue() : route.abort());
    await context.addInitScript(mockSpeech, false);
    const page = await context.newPage();
    const errors = [], requests = [];
    page.on('pageerror', error => errors.push(error.message));
    let pending;
    await page.route('**/api/chat', route => { requests.push(route.request().postDataJSON()); pending = route; });
    await page.goto(base + '/chat.html');
    const voice = page.locator('#speech-input'), input = page.locator('#message'), status = page.locator('#speech-status');
    await input.fill('어제부터');
    await voice.click();
    assert.deepEqual(await page.evaluate(() => {
      const r = recognitions.at(-1); return [r.lang, r.continuous, r.interimResults];
    }), ['ko-KR', false, true]);
    assert.equal(await input.evaluate(node => node.readOnly), true);
    assert.equal(await page.locator('#send').isDisabled(), true);
    await page.evaluate(() => voiceResult([['무릎', false]]));
    assert.equal(await input.inputValue(), '어제부터');
    assert.match(await status.innerText(), /인식 중: 무릎/);
    for (let i = 0; i < 2; i++) await page.evaluate(() => voiceResult([['무릎이 시큰거려요', true]]));
    assert.equal(await input.inputValue(), '어제부터 무릎이 시큰거려요');
    await page.evaluate(() => document.querySelector('#chat-form').dispatchEvent(new Event('submit', { cancelable: true })));
    assert.equal(requests.length, 0);
    await page.evaluate(() => voiceEnd());
    assert.equal(await voice.getAttribute('aria-pressed'), 'false');
    assert.equal(await input.evaluate(node => node.readOnly), false);
    assert.equal(requests.length, 0); // 인식 완료는 전송이 아니다.
    await input.fill('수정한 증상');
    await page.locator('#send').click();
    await page.waitForFunction(() => document.querySelector('#message').disabled);
    assert.equal(await voice.isDisabled(), true);
    await page.waitForTimeout(30);
    assert.equal(requests[0].message, '수정한 증상');
    await pending.fulfill({ contentType: 'application/json', body: JSON.stringify({ reply: '확인', emergency: false, need_more_info: false, departments: [], hospitals: [] }) });
    await page.waitForFunction(() => !document.querySelector('#message').disabled);
    console.log('PASS Korean recognition, interim/final results, no duplication/autosend, editable confirmation and busy guard');

    await voice.click();
    await voice.click();
    assert.equal(await voice.isDisabled(), true);
    assert.equal(await page.evaluate(() => recognitions.at(-1).stopped), true);
    await page.evaluate(() => { voiceResult([['중지 직후 확정된 문장', true]]); voiceEnd(); });
    assert.equal(await input.inputValue(), '중지 직후 확정된 문장');
    await voice.click();
    const oldIndex = await page.evaluate(() => recognitions.length - 1);
    await page.locator('#new-chat').click();
    await page.evaluate(index => voiceResult([['늦게 도착한 결과', true]], index), oldIndex);
    assert.equal(await input.inputValue(), '');
    assert.equal(await page.evaluate(index => recognitions[index].aborted, oldIndex), true);
    console.log('PASS stop finalization and reset discarding late events');

    for (const error of ['not-allowed', 'service-not-allowed', 'audio-capture', 'no-speech', 'network', 'language-not-supported']) {
      await input.fill('기존 입력');
      await voice.click();
      await page.evaluate(error => recognitions.at(-1).onerror({ error }), error);
      assert.equal(await input.inputValue(), '기존 입력');
      assert.equal(await voice.isDisabled(), false);
      assert.equal(await page.locator('#send').isDisabled(), false);
      assert.match(await status.innerText(), /직접 입력/);
    }
    for (const flag of ['failConstructor', 'failStart']) {
      await page.evaluate(flag => { window[flag] = true; }, flag);
      await voice.click();
      assert.match(await status.innerText(), /시작할 수 없습니다/);
      assert.equal(await input.evaluate(node => node.readOnly), false);
      await page.evaluate(flag => { window[flag] = false; }, flag);
    }
    await page.locator('#new-chat').click();
    await voice.click();
    await page.evaluate(() => { voiceResult([['가'.repeat(501), true]]); voiceEnd(); });
    assert.equal((await input.inputValue()).length, 501);
    await page.locator('#send').click();
    assert.match(await page.locator('#chat-status').innerText(), /500자/);
    assert.equal(requests.length, 1);
    await page.locator('#new-chat').click();
    await voice.click();
    await page.evaluate(() => { Object.defineProperty(document, 'hidden', { configurable: true, value: true }); document.dispatchEvent(new Event('visibilitychange')); });
    assert.equal(await page.evaluate(() => recognitions.at(-1).aborted), true);
    assert.equal(await voice.getAttribute('aria-pressed'), 'false');
    await page.evaluate(() => { Object.defineProperty(document, 'hidden', { configurable: true, value: false }); });
    await voice.click();
    await page.evaluate(() => window.dispatchEvent(new Event('pagehide')));
    assert.equal(await page.evaluate(() => recognitions.at(-1).aborted), true);
    await page.clock.install();
    await voice.click();
    await page.clock.fastForward(30001);
    assert.equal(await page.evaluate(() => recognitions.at(-1).aborted), true);
    assert.match(await status.innerText(), /시간이 끝났습니다/);
    await voice.click();
    await voice.click();
    await page.clock.fastForward(3001);
    assert.equal(await voice.isDisabled(), false);
    assert.equal(await page.evaluate(() => recognitions.at(-1).aborted), true);
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await fs.mkdir(path.resolve(__dirname, '../test-results'), { recursive: true });
    await page.screenshot({ path: path.resolve(__dirname, '../test-results/speech-mobile.png'), fullPage: true });
    assert.deepEqual(errors, []);
    console.log('PASS permission/network/microphone errors, retry, length guard, tab/page exit and mobile');

    const fallback = await browser.newContext();
    await fallback.route('**/*', route => route.request().url().startsWith(base) ? route.continue() : route.abort());
    await fallback.addInitScript(() => { window.SpeechRecognition = undefined; window.webkitSpeechRecognition = undefined; });
    const unsupported = await fallback.newPage();
    await unsupported.goto(base + '/chat.html');
    assert.equal(await unsupported.locator('#speech-input').isDisabled(), true);
    await unsupported.locator('#message').fill('직접 입력 가능');
    assert.equal(await unsupported.locator('#send').isDisabled(), false);
    assert.match(await unsupported.locator('#speech-status').innerText(), /지원하지 않습니다/);
    const prefixed = await browser.newContext();
    await prefixed.route('**/*', route => route.request().url().startsWith(base) ? route.continue() : route.abort());
    await prefixed.addInitScript(mockSpeech, true);
    const webkit = await prefixed.newPage();
    await webkit.goto(base + '/chat.html');
    await webkit.locator('#speech-input').click();
    await webkit.evaluate(() => { voiceResult([['음성 입력 확인', true]]); voiceEnd(); });
    assert.equal(await webkit.locator('#message').inputValue(), '음성 입력 확인');
    await webkit.evaluate(() => Object.defineProperty(window, 'isSecureContext', { configurable: true, value: false }));
    // 별도 페이지에서 초기화 시점의 비보안 환경을 재현한다.
    await prefixed.addInitScript(() => Object.defineProperty(window, 'isSecureContext', { configurable: true, value: false }));
    await webkit.reload();
    assert.equal(await webkit.locator('#speech-input').isDisabled(), true);
    assert.match(await webkit.locator('#speech-status').innerText(), /HTTPS 또는 localhost/);
    console.log('PASS unsupported browser text fallback and webkitSpeechRecognition');
  } finally { if (browser) await browser.close(); await new Promise(resolve => server.close(resolve)); }
})().catch(error => { console.error(error); process.exitCode = 1; });
