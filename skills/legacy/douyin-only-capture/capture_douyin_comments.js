#!/usr/bin/env node
/*
 * 抖音评论定位截图：打开视频页 → 展开评论区 → 翻页找到目标评论 → 红框标出 → 截评论栏。
 *
 * 输入：excel_to_word.py --dry-run 生成的 links_manifest.json（每条的 title 就是评论正文）
 * 输出：<out>/screenshots/*.png + <out>/screenshots_manifest.json
 *       后者可直接喂给 excel_to_word.py --screenshots-manifest
 *
 * 未登录只能看到前 20 条评论（页面提示「登录后查看更多评论」），所以正式跑需要登录 Cookie：
 *   --cookie-file cookie.txt     浏览器开发者工具里复制的 Cookie 请求头（a=b; c=d ...）
 *   --storage-state state.json   export_cookies.py 导出的 Playwright storage_state
 *
 * 用法：
 *   node capture_douyin_comments.js <links_manifest.json> <输出目录> [--cookie-file f] [--storage-state f]
 *        [--limit N] [--start N] [--max-scrolls 40] [--headed]
 */
const fs = require('fs');
const path = require('path');
const { chromium } = require('playwright-extra');
chromium.use(require('puppeteer-extra-plugin-stealth')());

function parseArgs(argv) {
  const a = { _: [], maxScrolls: 40, limit: 0, start: 1, headed: false };
  for (let i = 0; i < argv.length; i++) {
    const k = argv[i];
    if (k === '--cookie-file') a.cookieFile = argv[++i];
    else if (k === '--storage-state') a.storageState = argv[++i];
    else if (k === '--limit') a.limit = Number(argv[++i]);
    else if (k === '--start') a.start = Number(argv[++i]);
    else if (k === '--max-scrolls') a.maxScrolls = Number(argv[++i]);
    else if (k === '--headed') a.headed = true;
    else a._.push(k);
  }
  if (a._.length < 2) { console.error('用法见文件头注释'); process.exit(2); }
  return a;
}

// 与页面侧 norm() 保持一致：去掉 @回复前缀、[表情]、空白和标点
function norm(s) {
  return String(s || '')
    .replace(/^@[^:：]{1,30}[:：]\s*/, '')
    .replace(/\[[^\[\]]{1,8}\]/g, '')
    .replace(/[\s\p{P}\p{S}]+/gu, '');
}

function cookiesFromHeader(text) {
  return text.replace(/^cookie:\s*/i, '').split(';').map(s => s.trim()).filter(Boolean).map(kv => {
    const i = kv.indexOf('=');
    return { name: kv.slice(0, i).trim(), value: kv.slice(i + 1).trim(), domain: '.douyin.com', path: '/' };
  }).filter(c => c.name);
}

const sleep = ms => new Promise(r => setTimeout(r, ms));
const jitter = (lo, hi) => lo + Math.floor(Math.random() * (hi - lo));

async function captureOne(page, item, opt) {
  const m = String(item.link || '').match(/\/video\/(\d+)/);
  if (!m) return { status: 'not_douyin_video', reason: '链接里没有抖音视频 ID' };
  const target = norm(item.title).slice(0, 24);
  if (target.length < 4) return { status: 'no_text', reason: '评论正文太短，无法定位' };

  await page.goto(`https://www.douyin.com/video/${m[1]}`, { waitUntil: 'domcontentloaded', timeout: 45000 });
  await page.waitForTimeout(jitter(4500, 6500));
  const body = await page.locator('body').innerText().catch(() => '');
  if (/视频不存在|作品已删除|内容已失效/.test(body)) return { status: 'video_deleted', reason: '视频已不存在' };
  if (/验证码|拖动滑块|安全验证|访问过于频繁/.test(body) && !(await page.$('[data-e2e="comment-item"]'))) {
    return { status: 'captcha', reason: '触发验证' };
  }

  // 评论区默认折叠（元素在 DOM 里但尺寸为 0），点评论按钮展开
  const visible = () => page.evaluate(() => {
    const e = document.querySelector('[data-e2e="comment-item"]');
    return !!e && e.getBoundingClientRect().height > 0;
  });
  if (!(await visible())) {
    await page.click('[data-e2e="feed-comment-icon"]', { timeout: 5000 }).catch(() => {});
    await page.waitForTimeout(2500);
  }
  if (!(await visible())) return { status: 'no_comment_panel', reason: '评论区没有展开' };

  let lastCount = -1, still = 0, found = null, loginWall = false, scanned = 0;
  for (let round = 0; round <= opt.maxScrolls; round++) {
    const r = await page.evaluate((target) => {
      const norm = s => String(s || '').replace(/\[[^\[\]]{1,8}\]/g, '').replace(/[\s\p{P}\p{S}]+/gu, '');
      const items = [...document.querySelectorAll('[data-e2e="comment-item"]')];
      let idx = -1;
      for (let i = 0; i < items.length; i++) {
        // 只比对评论正文那一块，避免命中「作者回复」里引用的原文
        const t = norm(items[i].innerText);
        if (t.includes(target)) { idx = i; break; }
      }
      if (idx >= 0) items.forEach((e, i) => { if (i === idx) e.setAttribute('data-hit', '1'); });
      const txt = document.body.innerText;
      return { n: items.length, idx, loginWall: /登录后可?查看更多评论/.test(txt), end: /暂时没有更多评论|没有更多评论/.test(txt) };
    }, target);
    scanned = r.n;
    if (r.idx >= 0) { found = r; break; }
    if (r.loginWall) { loginWall = true; break; }
    if (r.end) break;
    still = r.n === lastCount ? still + 1 : 0;
    if (still >= 3) break;
    lastCount = r.n;
    await page.evaluate(() => {
      const items = document.querySelectorAll('[data-e2e="comment-item"]');
      items.length && items[items.length - 1].scrollIntoView({ block: 'end' });
    });
    await page.waitForTimeout(jitter(1500, 2600));
  }
  if (!found) {
    return loginWall
      ? { status: 'login_wall', reason: `未登录只能看前 ${scanned} 条，没找到`, scanned }
      : { status: 'not_found', reason: `翻了 ${scanned} 条评论没找到（可能是楼中楼回复或已删）`, scanned };
  }

  // 红框 + 截图。红框直接画在评论元素自身（outline），滚动、重排都不会错位
  await page.evaluate(() => {
    const el = document.querySelector('[data-e2e="comment-item"][data-hit="1"]');
    el.style.setProperty('outline', '3px solid #e60012', 'important');
    el.style.setProperty('outline-offset', '4px', 'important');
    el.style.setProperty('border-radius', '4px', 'important');
    el.scrollIntoView({ block: 'center', behavior: 'instant' });
  });
  await page.waitForTimeout(900);
  const clip = await page.evaluate(() => {
    const el = document.querySelector('[data-e2e="comment-item"][data-hit="1"]');
    // 往上找评论栏容器：宽度不超过 700 的最外层祖先（侧栏布局）；通栏布局就截评论列表那一列
    let col = el;
    for (let p = el.parentElement; p && p !== document.body; p = p.parentElement) {
      const w = p.getBoundingClientRect().width;
      if (w > 0 && w <= 700) col = p; else if (w > 700) break;
    }
    const c = col.getBoundingClientRect();
    const x = Math.max(0, c.left - 12);
    return { x, y: 0, width: Math.min(c.width + 24, window.innerWidth - x), height: window.innerHeight };
  });
  await page.waitForTimeout(600);
  const file = `${String(item.item_id).padStart(5, '0')}.png`;
  await page.screenshot({ path: path.join(opt.shotDir, file), clip });
  return { status: 'ok', reason: '', scanned, screenshot_path: path.join('screenshots', file), quality: 'usable' };
}

(async () => {
  const opt = parseArgs(process.argv.slice(2));
  const [manifestPath, outDir] = opt._;
  opt.shotDir = path.join(outDir, 'screenshots');
  fs.mkdirSync(opt.shotDir, { recursive: true });
  const outPath = path.join(outDir, 'screenshots_manifest.json');
  const prev = fs.existsSync(outPath) ? JSON.parse(fs.readFileSync(outPath, 'utf8')).items || [] : [];
  const done = new Map(prev.filter(x => x.status === 'ok').map(x => [x.item_id, x]));

  let items = JSON.parse(fs.readFileSync(manifestPath, 'utf8')).items.filter(x => x.item_id >= opt.start);
  if (opt.limit) items = items.slice(0, opt.limit);

  const browser = await chromium.launch({ headless: !opt.headed });
  const ctxOpt = {
    viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2, locale: 'zh-CN', timezoneId: 'Asia/Shanghai',
    userAgent: 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36',
  };
  if (opt.storageState) ctxOpt.storageState = opt.storageState;
  const ctx = await browser.newContext(ctxOpt);
  if (opt.cookieFile) await ctx.addCookies(cookiesFromHeader(fs.readFileSync(opt.cookieFile, 'utf8')));

  const results = new Map(prev.map(x => [x.item_id, x]));
  let page = null, used = 0;
  for (const item of items) {
    if (done.has(item.item_id)) continue;
    // 渲染进程跑十来条会明显变慢，定期换标签页
    if (!page || used >= 10) { if (page) await page.close().catch(() => {}); page = await ctx.newPage(); used = 0; }
    used++;
    let res;
    for (let attempt = 0; attempt < 2; attempt++) {
      try { res = await captureOne(page, item, opt); }
      catch (e) { res = { status: 'error', reason: String(e.message || e).split('\n')[0].slice(0, 200) }; }
      if (res.status !== 'error') break;
      await sleep(jitter(3000, 5000));
    }
    results.set(item.item_id, { item_id: item.item_id, link: item.link, title: item.title, screenshot_path: '', ...res });
    console.log(`[${item.item_id}] ${res.status} ${res.reason || ''}`);
    fs.writeFileSync(outPath, JSON.stringify({ meta: { engine: 'douyin_comment' }, items: [...results.values()] }, null, 1));
    if (res.status === 'captcha') await sleep(jitter(60000, 90000));
    else await sleep(jitter(1500, 3500));
  }
  await browser.close();
  const all = [...results.values()];
  const c = all.reduce((m, x) => (m[x.status] = (m[x.status] || 0) + 1, m), {});
  console.log('汇总', JSON.stringify(c));
})().catch(e => { console.error(e); process.exit(1); });
