// Browser smoke test of the built site: node site/e2e.mjs <site dir> [base url]
// Serves the directory itself unless a base URL is given (used against the live Pages URL).
import { createServer } from 'node:http';
import { readFile } from 'node:fs/promises';
import { extname, join, normalize } from 'node:path';
import { chromium } from 'playwright';

const dir = process.argv[2] || '_site';
let base = process.argv[3];
const types = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.json': 'application/json', '.woff2': 'font/woff2' };
let server;
if (!base) {
  server = createServer(async (req, res) => {
    let p = normalize(decodeURIComponent(new URL(req.url, 'http://x').pathname)).replace(/^(\.\.[/\\])+/, '');
    if (p.endsWith('/')) p += 'index.html';
    try {
      const body = await readFile(join(dir, p));
      res.writeHead(200, { 'content-type': types[extname(p)] || 'application/octet-stream' }).end(body);
    } catch { res.writeHead(404).end('not found'); }
  });
  await new Promise((r) => server.listen(10151, '127.0.0.1', r));
  base = 'http://127.0.0.1:10151/';
}

const fail = [];
const check = (ok, msg) => { if (!ok) fail.push(msg); };
const browser = await chromium.launch();
for (const vp of [{ width: 1440, height: 900 }, { width: 390, height: 844 }]) {
  const page = await browser.newPage({ viewport: vp });
  const errors = [];
  page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()); });
  page.on('pageerror', (e) => errors.push(String(e)));
  await page.goto(base);
  const links = await page.$$eval('a[href*="scenario/"]', (as) => [...new Set(as.map((a) => a.href))]);
  check(links.length > 0, `${vp.width}: index links no scenarios`);
  for (const url of links) {
    await page.goto(url);
    await page.waitForSelector('#chart svg', { timeout: 10000 }).catch(() => check(false, `${url}: chart did not render`));
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    check(overflow <= 0, `${url} @${vp.width}: horizontal scroll ${overflow}px`);
    // Keyboard: the skip link is the first tab stop; arrow keys move between tabs.
    await page.keyboard.press('Tab');
    check(await page.evaluate(() => document.activeElement?.classList.contains('skip')), `${url}: first Tab is not the skip link`);
    await page.focus('[role="tab"][aria-selected="true"]');
    await page.keyboard.press('ArrowRight');
    check(await page.evaluate(() => document.activeElement?.id === 'tab-logs'), `${url}: ArrowRight did not move to the Logs tab`);
    await page.keyboard.press('ArrowLeft');
    // Diagnose: open a check, answer correctly.
    await page.click('[data-check="fpm-status"]');
    check(await page.isVisible('#out-fpm-status'), `${url}: check output not shown`);
    const key = JSON.parse(await page.textContent('#answer-key'));
    await page.check(`input[name="cause"][value="${key.answer}"]`);
    await page.click('#answer button[type="submit"]');
    check(await page.isVisible('#result .result-right'), `${url}: right answer not confirmed`);
  }
  check(errors.length === 0, `${vp.width}: console errors: ${errors.join(' | ')}`);
  await page.close();
}
await browser.close();
server?.close();
if (fail.length) { console.error(fail.join('\n')); process.exit(1); }
console.log(`e2e ok: ${base}`);
