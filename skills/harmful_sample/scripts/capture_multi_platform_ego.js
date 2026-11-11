// 多平台评论定位截图（ego lite 版）——由外层脚本拼上 `const CFG = {...};` 后交给 `ego-browser nodejs` 执行。
// 不能单独运行：ego 的 nodejs 运行时读不到命令行参数和环境变量，参数只能写进脚本。
//
// 覆盖平台：
//   - 抖音        www.douyin.com/video/<id>     精确定位评论区目标评论
//   - 百度百家号  mbd.baidu.com                  评论列表静态渲染
//   - 百度贴吧    tieba.baidu.com                楼层内容（.comment-content / .pb-content-item）
//   - 腾讯新闻    new.qq.com                     文章 + 评论区（需滚动）
//   - B站         bilibili.com/video/            视频页 + 评论区（需滚动）
//   - 微头条      weitoutiao.zjurl.cn            wap 分享页（需登录头条，否则 login_wall）
//   - 微博        weibo.com                      正文/评论（需登录微博，否则 login_wall）
//   - 快手        kuaishou.com                   短视频（需登录，否则 login_wall）
//   - 网易        c.m.163.com / 163.com          文章（失效则 deleted）
//
// 每次调用最多处理 CFG.chunk 条，处理完写 screenshots_manifest.json 后退出；外层 sh 循环调用直到跑完。
// 最后一行输出：
//   [ego-capture] CONTINUE   还有没处理的
//   [ego-capture] DONE       全部处理过
//   [ego-capture] STOP <原因> 掉登录 / 验证码，需要人工处理后重跑（已完成的会跳过）
const fs = await import("node:fs/promises");
const path = await import("node:path");

// 终态集合：这些状态不再重试
const FINAL = new Set([
  "ok", "video_deleted", "not_douyin_video", "no_text",
  "not_found", "no_comment_panel", "deleted", "login_required", "unsupported",
]);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const jitter = (lo, hi) => lo + Math.floor(Math.random() * (hi - lo));
const norm = (s) => String(s || "")
  .replace(/^@[^:：]{1,30}[:：]\s*/, "")
  .replace(/\[[^\[\]]{1,8}\]/g, "")
  .replace(/[\s\p{P}\p{S}]+/gu, "");

const shotDir = path.join(CFG.outDir, "screenshots");
await fs.mkdir(shotDir, { recursive: true });
const outPath = path.join(CFG.outDir, "screenshots_manifest.json");
let prev = [];
try { prev = JSON.parse(await fs.readFile(outPath, "utf8")).items || []; } catch {}
const results = new Map(prev.map((x) => [x.item_id, x]));

let items = JSON.parse(await fs.readFile(CFG.manifest, "utf8")).items.filter((x) => x.item_id >= CFG.start);
if (CFG.limit) items = items.slice(0, CFG.limit);
const pending = items.filter((x) => {
  const r = results.get(x.item_id);
  if (!r) return true;
  if (FINAL.has(r.status)) return false;
  return r.run_id !== CFG.runId; // 非终态：本轮没试过才重试
});

// 登录时把控制权交给了用户；用户登录完再跑本脚本，就把同一个空间收回来
let task;
try { task = await taskSpace(CFG.spaceName); }
catch (e) {
  const sp = (await listTaskSpaces()).find((x) => x.name === CFG.spaceName);
  if (!sp) throw e;
  task = await takeOverTaskSpace(sp.id);
}
let page = await task.newPage();
let used = 0;
async function freshPage() {
  await page.close().catch(() => {});
  page = await task.newPage();
  used = 0;
}

// watchdog：给易卡死的操作加超时，卡住抛 WATCHDOG: 前缀错误而非整体挂起
function withTimeout(promise, ms, label) {
  let timer;
  const timeout = new Promise((_, rej) => {
    timer = setTimeout(() => rej(new Error("WATCHDOG:" + label)), ms);
  });
  return Promise.race([promise, timeout]).finally(() => clearTimeout(timer));
}

// 通用遮罩清理：隐藏覆盖大半屏且含登录/扫码/打开APP字样的 fixed 层
async function hideMask() {
  return page.evaluate(() => {
    let n = 0;
    const vw = innerWidth, vh = innerHeight;
    for (const el of document.querySelectorAll("div, section, aside")) {
      const cs = getComputedStyle(el);
      if (cs.position !== "fixed" || cs.display === "none") continue;
      const r = el.getBoundingClientRect();
      if (r.width < vw * 0.7 || r.height < vh * 0.6) continue;
      const t = (el.innerText || "").slice(0, 200);
      if (!/登录|扫码|打开APP|打开应用|下载客户端/.test(t)) continue;
      if (/微博正文|热门|评论/.test(t) && t.length > 120) continue;
      el.style.setProperty("display", "none", "important");
      n++;
    }
    return n;
  }).catch(() => 0);
}

async function save() {
  await fs.writeFile(outPath, JSON.stringify({ meta: { engine: "ego_multi_platform" }, items: [...results.values()] }, null, 1));
}

// 识别平台
function platformOf(link) {
  const u = String(link || "");
  if (/www\.douyin\.com\/video\//.test(u)) return "douyin";
  if (/mbd\.baidu\.com/.test(u)) return "baijiahao";
  if (/tieba\.baidu\.com/.test(u)) return "tieba";
  if (/new\.qq\.com|\.qq\.com\/rain/.test(u)) return "qq";
  if (/bilibili\.com\/video/.test(u)) return "bilibili";
  if (/weitoutiao\.zjurl\.cn/.test(u)) return "weitoutiao";
  if (/weibo\.com/.test(u)) return "weibo";
  if (/kuaishou\.com/.test(u)) return "kuaishou";
  if (/163\.com/.test(u)) return "wangyi";
  return "unknown";
}

// 通用：打开链接并等待渲染，返回 body 文本
async function openLink(url, timeoutMs = 35000) {
  try {
    await withTimeout(page.goto(url, { waitUntil: "domcontentloaded", timeout: timeoutMs }), timeoutMs + 5000, "goto");
  } catch (e) {
    if (!/navigation committed at/.test(String(e.message)) && !/WATCHDOG:/.test(String(e.message))) throw e;
  }
  await page.waitForTimeout(jitter(2500, 4000));
}

// 通用：在页面里按文本定位目标元素，滚动查找，返回命中的元素（DOM 内）
// selectors: 候选元素选择器数组（按优先级），命中后红框并截图
async function findAndScreenshot(target, opts) {
  // opts: { selectors, container, deletedRe, loginRe, maxScrolls, scrollStep }
  const sel = opts.selectors || [];
  const deletedRe = opts.deletedRe || /内容不存在|已被删除|内容已失效|页面不存在|404/;
  const loginRe = opts.loginRe || null;
  const maxScrolls = opts.maxScrolls ?? 10;
  const expandReplies = opts.expandReplies || false;

  let hit = false, loginWall = false, deleted = false, scanned = 0;
  for (let round = 0; round <= maxScrolls; round++) {
    const r = await page.evaluate(({ target, sel, deletedRe, loginRe }) => {
      const normF = (s) => String(s || "").replace(/\[[^\[\]]{1,8}\]/g, "").replace(/[\s\p{P}\p{S}]+/gu, "");
      const t = document.body.innerText;
      // 找候选元素
      let els = [];
      for (const s of sel) {
        els = [...document.querySelectorAll(s)];
        if (els.length) break;
      }
      if (!els.length) {
        // 兜底：找所有短文本元素
        els = [...document.querySelectorAll("div, li, p")].filter(e => {
          const x = e.innerText || "";
          return x.length > 10 && x.length < 400 && e.children.length <= 6;
        });
      }
      let el = null;
      // 选包含 target 且最"小"的元素（最精确）
      const matches = els.filter(e => normF(e.innerText).includes(normF(target)));
      if (matches.length) {
        el = matches.sort((a, b) => (a.innerText.length - b.innerText.length))[0];
      }
      if (el) el.setAttribute("data-hit", "1");
      return {
        n: els.length,
        hit: !!el,
        deleted: new RegExp(deletedRe).test(t),
        loginWall: loginRe ? new RegExp(loginRe).test(t) : false,
        end: /没有更多|已经到底|加载完成/.test(t),
      };
    }, { target, sel, deletedRe: deletedRe.source, loginRe: loginRe ? loginRe.source : "" });
    scanned = r.n;
    if (r.hit) { hit = true; break; }
    if (r.deleted) { deleted = true; break; }
    if (r.loginWall) { loginWall = true; break; }
    if (r.end) break;
    // 展开楼中楼回复（"查看全部 X 条回复"）——针对微头条/腾讯等
    if (expandReplies) {
      await page.evaluate(() => {
        for (const e of document.querySelectorAll("*")) {
          const t = (e.innerText || "").trim();
          if (/^(查看全部|展开)\s*\d*\s*条回复$/.test(t) && e.children.length <= 1 && e.getBoundingClientRect().height > 0) {
            e.click();
          }
        }
      }).catch(() => {});
      await page.waitForTimeout(800);
    }
    // 滚动
    await page.evaluate(() => {
      const h = document.scrollingElement || document.documentElement;
      h.scrollBy(0, window.innerHeight * 0.8);
    });
    await page.waitForTimeout(jitter(700, 1200));
  }

  if (deleted) return { status: "deleted", reason: "内容不存在或已删除", scanned };
  if (loginWall) return { status: "login_required", reason: "需登录平台账号才能查看", scanned };
  if (!hit) return { status: "not_found", reason: `翻了 ${scanned} 个元素没找到（可能已删或需登录）`, scanned };

  // 红框 + 全视口截图（ego 的 clip 截图在 body 滚动页有 bug，改用全视口 + 后端裁剪）
  await page.evaluate(() => {
    const el = document.querySelector('[data-hit="1"]');
    el.style.setProperty("box-shadow", "inset 0 0 0 3px #e60012", "important");
    el.style.setProperty("border-radius", "6px", "important");
    el.scrollIntoView({ block: "start", behavior: "instant" });
  });
  await page.waitForTimeout(800);
  // 记录目标 rect（供后端 PIL 裁剪）——注意 ego clip 不可靠，这里返回的是视口坐标
  const crop = await page.evaluate(() => {
    const el = document.querySelector('[data-hit="1"]');
    const c = el.getBoundingClientRect();
    const pad = 16;
    return {
      x: Math.max(0, Math.floor(c.left - pad)),
      y: Math.max(0, Math.floor(c.top - pad)),
      width: Math.min(Math.ceil(c.width + pad * 2), window.innerWidth - Math.max(0, Math.floor(c.left - pad))),
      height: Math.min(Math.ceil(c.height + pad * 2), window.innerHeight - Math.max(0, Math.floor(c.top - pad))),
      viewportWidth: window.innerWidth,
      viewportHeight: window.innerHeight,
    };
  });
  const file = `${String(opts.itemId).padStart(5, "0")}.png`;
  await page.screenshot({ path: path.join(shotDir, file) });
  return { status: "ok", reason: "", scanned, screenshot_path: path.join("screenshots", file), quality: "usable", crop };
}

// ============ 各平台捕获 ============

async function captureDouyin(item) {
  const m = String(item.link || "").match(/\/video\/(\d+)/);
  if (!m) return { status: "not_douyin_video", reason: "链接里没有抖音视频 ID" };
  const target = norm(item.title).slice(0, 24);
  if (target.length < 4) return { status: "no_text", reason: "评论正文太短，无法定位" };

  try {
    await withTimeout(page.goto(`https://www.douyin.com/video/${m[1]}`, { waitUntil: "domcontentloaded", timeout: 40000 }), 45000, "goto-douyin");
  } catch (e) {
    if (!/navigation committed at/.test(String(e.message)) && !/WATCHDOG:/.test(String(e.message))) throw e;
  }
  if (!(await page.url()).includes(m[1])) throw new Error("页面没有跳到目标视频");
  await page.waitForFunction(
    () => document.querySelector('[data-e2e="comment-item"]') || /视频不存在|作品已删除|内容已失效|验证码|拖动滑块|安全验证/.test(document.body.innerText),
    undefined, { timeout: 20000 },
  ).catch(() => {});
  await page.waitForTimeout(jitter(1200, 2200));
  await hideMask();

  const st = await page.evaluate(() => {
    const t = document.body.innerText;
    return {
      deleted: /视频不存在|作品已删除|内容已失效/.test(t),
      captcha: /验证码|拖动滑块|安全验证|访问过于频繁/.test(t),
      hasItem: !!document.querySelector('[data-e2e="comment-item"]'),
    };
  });
  if (st.deleted) return { status: "video_deleted", reason: "视频已不存在" };
  if (st.captcha && !st.hasItem) return { status: "captcha", reason: "触发验证" };

  const vis = () => page.evaluate(() => {
    const e = [...document.querySelectorAll('[data-e2e="comment-item"]')].find((x) => x.getBoundingClientRect().height > 0);
    return !!e;
  });
  let opened = await vis();
  for (let k = 0; k < 2 && !opened; k++) {
    const box = await page.evaluate(() => {
      const b = [...document.querySelectorAll('[data-e2e="feed-comment-icon"]')]
        .map((e) => e.getBoundingClientRect()).find((r) => r.height > 0 && r.top >= 0 && r.top < innerHeight);
      return b ? { x: b.left + b.width / 2, y: b.top + b.height / 3 } : null;
    });
    if (!box) break;
    await page.mouse.click(box.x, box.y, { label: "open comment panel" });
    await page.waitForTimeout(2500);
    opened = await vis();
  }
  if (!opened) return { status: "no_comment_panel", reason: "评论区没有展开" };

  let last = -1, still = 0, scanned = 0, hit = false, loginWall = false;
  for (let round = 0; round <= CFG.maxScrolls; round++) {
    const r = await page.evaluate((target) => {
      const norm = (s) => String(s || "").replace(/\[[^\[\]]{1,8}\]/g, "").replace(/[\s\p{P}\p{S}]+/gu, "");
      const items = [...document.querySelectorAll('[data-e2e="comment-item"]')].filter((e) => e.getBoundingClientRect().height > 0);
      const el = items.find((e) => norm(e.innerText).includes(target));
      if (el) el.setAttribute("data-hit", "1");
      const t = document.body.innerText;
      return { n: items.length, hit: !!el, loginWall: /登录后可?查看更多评论/.test(t), end: /暂时没有更多评论|没有更多评论/.test(t) };
    }, target);
    scanned = r.n;
    if (r.hit) { hit = true; break; }
    if (r.loginWall) { loginWall = true; break; }
    if (r.end) break;
    still = r.n === last ? still + 1 : 0;
    if (still >= 3) break;
    last = r.n;
    await page.evaluate(() => {
      const items = [...document.querySelectorAll('[data-e2e="comment-item"]')].filter((e) => e.getBoundingClientRect().height > 0);
      items.length && items[items.length - 1].scrollIntoView({ block: "end" });
    });
    await page.waitForTimeout(jitter(1400, 2400));
  }
  if (!hit) {
    return loginWall
      ? { status: "login_wall", reason: `未登录只能看前 ${scanned} 条`, scanned }
      : { status: "not_found", reason: `翻了 ${scanned} 条评论没找到（可能是楼中楼回复或已删）`, scanned };
  }

  await page.evaluate(() => {
    const el = document.querySelector('[data-e2e="comment-item"][data-hit="1"]');
    el.style.setProperty("box-shadow", "inset 0 0 0 3px #e60012", "important");
    el.style.setProperty("border-radius", "6px", "important");
    el.scrollIntoView({ block: "center", behavior: "instant" });
  });
  await page.waitForTimeout(900);
  const clip = await page.evaluate(() => {
    const el = document.querySelector('[data-e2e="comment-item"][data-hit="1"]');
    let col = el;
    for (let p = el.parentElement; p && p !== document.body; p = p.parentElement) {
      const w = p.getBoundingClientRect().width;
      if (w > 0 && w <= 700) col = p; else if (w > 700) break;
    }
    const c = col.getBoundingClientRect();
    const x = Math.max(0, Math.floor(c.left - 12));
    const sb = document.querySelector('[data-e2e="searchbar-input"], input[type="search"]');
    const top = sb ? Math.ceil(sb.getBoundingClientRect().bottom + 8) : 0;
    const y = top > 0 && top < 120 ? top : 0;
    return { x, y, width: Math.min(Math.ceil(c.width + 24), window.innerWidth - x), height: window.innerHeight - y };
  });
  const file = `${String(item.item_id).padStart(5, "0")}.png`;
  await page.screenshot({ path: path.join(shotDir, file), clip });
  return { status: "ok", reason: "", scanned, screenshot_path: path.join("screenshots", file), quality: "usable" };
}

async function captureBaijiahao(item) {
  const target = norm(item.title).slice(0, 24);
  if (target.length < 4) return { status: "no_text", reason: "评论正文太短，无法定位" };
  await openLink(item.link);
  return findAndScreenshot(target, {
    itemId: item.item_id,
    selectors: [".xcp-item", "[class*=comment-item]", ".comment-list li"],
    deletedRe: /内容不存在|页面不存在|404/,
    maxScrolls: 15,
  });
}

async function captureTieba(item) {
  const target = norm(item.title).slice(0, 24);
  if (target.length < 4) return { status: "no_text", reason: "评论正文太短，无法定位" };
  await openLink(item.link);
  return findAndScreenshot(target, {
    itemId: item.item_id,
    selectors: [".pb-content-item", ".comment-content", ".d_post_content"],
    deletedRe: /帖子不存在|已被删除|404/,
    maxScrolls: 15,
  });
}

async function captureQQ(item) {
  const target = norm(item.title).slice(0, 24);
  if (target.length < 4) return { status: "no_text", reason: "评论正文太短，无法定位" };
  await openLink(item.link);
  // 腾讯新闻评论区懒加载：滚动到文章底部触发评论加载
  for (let i = 0; i < 12; i++) {
    await page.evaluate(() => {
      const h = document.scrollingElement || document.documentElement;
      h.scrollBy(0, window.innerHeight * 0.9);
    });
    await page.waitForTimeout(500);
  }
  await page.waitForTimeout(1200);
  // 点击"查看全部评论"展开全部评论流
  await page.evaluate(() => {
    const b = document.querySelector(".qqcom-comment-loadmore");
    if (b) b.click();
  }).catch(() => {});
  await page.waitForTimeout(2500);

  // 分页加载：循环点击"加载更多"，每轮检查目标评论是否命中（目标评论常在靠后位置）
  let hit = false, scanned = 0;
  for (let round = 0; round < 40; round++) {
    const r = await page.evaluate((tgt) => {
      const normF = (s) => String(s || "").replace(/\[[^\[\]]{1,8}\]/g, "").replace(/[\s\p{P}\p{S}]+/gu, "");
      const els = [...document.querySelectorAll(".qqcom-comment-item, .qnc-comment")];
      const el = els.find((e) => normF(e.innerText).includes(tgt));
      if (el) el.setAttribute("data-hit", "1");
      const t = document.body.innerText;
      return {
        n: els.length,
        hit: !!el,
        deleted: /该评论已删除|评论已删除|内容已删除/.test(t),
      };
    }, target);
    scanned = r.n;
    if (r.hit) { hit = true; break; }
    if (r.deleted) return { status: "deleted", reason: "评论已删除", scanned };
    // 点击"加载更多"
    const clicked = await page.evaluate(() => {
      let n = 0;
      for (const e of document.querySelectorAll(".qqcom-comment-loadmore")) {
        if (e.getBoundingClientRect().height > 0) { e.click(); n++; }
      }
      return n;
    });
    if (!clicked) break;
    await page.waitForTimeout(1400);
  }
  if (!hit) return { status: "not_found", reason: `加载 ${scanned} 条评论后仍未找到目标`, scanned };

  // 红框 + 全视口截图
  await page.evaluate(() => {
    const el = document.querySelector('[data-hit="1"]');
    el.style.setProperty("box-shadow", "inset 0 0 0 3px #e60012", "important");
    el.style.setProperty("border-radius", "6px", "important");
    el.scrollIntoView({ block: "center", behavior: "instant" });
  });
  await page.waitForTimeout(900);
  const crop = await page.evaluate(() => {
    const el = document.querySelector('[data-hit="1"]');
    const c = el.getBoundingClientRect();
    const pad = 16;
    return {
      x: Math.max(0, Math.floor(c.left - pad)),
      y: Math.max(0, Math.floor(c.top - pad)),
      width: Math.min(Math.ceil(c.width + pad * 2), window.innerWidth - Math.max(0, Math.floor(c.left - pad))),
      height: Math.min(Math.ceil(c.height + pad * 2), window.innerHeight - Math.max(0, Math.floor(c.top - pad))),
      viewportWidth: window.innerWidth,
      viewportHeight: window.innerHeight,
    };
  });
  const file = `${String(item.item_id).padStart(5, "0")}.png`;
  await page.screenshot({ path: path.join(shotDir, file) });
  return { status: "ok", reason: "", scanned, screenshot_path: path.join("screenshots", file), quality: "usable", crop };
}

async function captureBilibili(item) {
  const target = norm(item.title).slice(0, 24);
  if (target.length < 4) return { status: "no_text", reason: "评论正文太短，无法定位" };
  await openLink(item.link);
  // B站评论区在视频下方，滚动触发加载
  for (let i = 0; i < 8; i++) {
    await page.evaluate(() => {
      const h = document.scrollingElement || document.documentElement;
      h.scrollBy(0, window.innerHeight * 0.9);
    });
    await page.waitForTimeout(600);
  }
  await page.waitForTimeout(1500);
  return findAndScreenshot(target, {
    itemId: item.item_id,
    selectors: [".reply-item", "[class*=reply-item]", ".reply-content", "[class*=reply-wrap]", "[class*=comment-item]"],
    deletedRe: /稿件不存在|视频不存在|404/,
    maxScrolls: 25,
  });
}

// 需登录平台：先探测登录态，未登录返回 login_required（可人工登录后重跑）
async function captureLoginRequired(item, platformName, selectors, deletedRe) {
  const target = norm(item.title).slice(0, 24);
  if (target.length < 4) return { status: "no_text", reason: "评论正文太短，无法定位" };
  await openLink(item.link);
  return findAndScreenshot(target, {
    itemId: item.item_id,
    selectors,
    deletedRe: deletedRe || /内容不存在|已被删除|404/,
    loginRe: /登录|立即登录|登录后|打开APP|去APP|下载APP|马上登录|登录查看更多/,
    maxScrolls: 12,
  });
}

// 微头条：分享链接 weitoutiao.zjurl.cn/ugc/share/wap/comment/<cid> 会重定向到
//   toutiao.com/video/<vid>?comment_id=<cid>  （视频形式，需点评论按钮展开）
//   或 toutiao.com/w/<wid>?comment_id=<cid>    （图文形式，评论直接渲染）
// 靠 comment_id 头条会自动定位目标评论，但为稳妥仍用文本定位。
async function captureWeitoutiao(item) {
  const target = norm(item.title).slice(0, 24);
  if (target.length < 4) return { status: "no_text", reason: "评论正文太短，无法定位" };
  await openLink(item.link);
  const url = await page.url();
  // 还停在分享页 → 分享链接失效（"当前内容无法展示"）
  if (/weitoutiao\.zjurl\.cn/.test(url) || /\/share\/wap\//.test(url)) {
    const st = await page.evaluate(() => /当前内容无法展示|内容不存在|已被删除|无法展示/.test(document.body.innerText));
    if (st) return { status: "deleted", reason: "微头条分享链接已失效（当前内容无法展示）" };
    return { status: "not_found", reason: "分享链接未跳转到头条落地页" };
  }
  const isVideo = /toutiao\.com\/video\//.test(url);
  const isW = /toutiao\.com\/(w|article)\//.test(url);
  if (!isVideo && !isW) return { status: "not_found", reason: `未知落地页: ${url}` };

  // 视频页：点击评论按钮展开评论区
  if (isVideo) {
    await page.evaluate(() => {
      const b = document.querySelector("button.video-action-button.comment");
      if (b) b.click();
    }).catch(() => {});
    await page.waitForTimeout(3500);
  } else {
    await page.waitForTimeout(1500);
  }

  return findAndScreenshot(target, {
    itemId: item.item_id,
    selectors: [".comment-item", "[class*=comment-item]", "[class*=comment-content]"],
    deletedRe: /当前内容无法展示|内容不存在|已被删除|页面不存在/,
    loginRe: /登录后可?查看更多评论|立即登录|登录查看更多/,
    maxScrolls: 30,
    expandReplies: true,
  });
}
async function captureWeibo(item) {
  const target = norm(item.title).slice(0, 24);
  if (target.length < 4) return { status: "no_text", reason: "评论正文太短，无法定位" };
  await openLink(item.link);
  const st = await page.evaluate(() => ({
    deleted: /微博不存在|暂无查看权限|该微博已被删除|抱歉，此微博/.test(document.body.innerText),
    loginWall: /请登录|登录微博|立即登录|扫码登录/.test(document.body.innerText.slice(0, 800)),
  }));
  if (st.deleted) return { status: "deleted", reason: "微博不存在或已被删除" };
  if (st.loginWall) return { status: "login_required", reason: "需登录微博账号才能查看" };

  // 微博评论是弹窗：用鼠标点击评论图标展开评论面板
  const pos = await page.evaluate(() => {
    const icons = [...document.querySelectorAll(".woo-font--comment")];
    for (const e of icons) {
      const r = e.getBoundingClientRect();
      if (r.height > 0 && r.top > 0 && r.top < innerHeight) return { x: r.left + r.width / 2, y: r.top + r.height / 2 };
    }
    return null;
  });
  if (pos) {
    await page.mouse.click(pos.x, pos.y);
    await page.waitForTimeout(3500);
  }

  return findAndScreenshot(target, {
    itemId: item.item_id,
    selectors: [".woo-panel-main [class*=item]", "[class*=comment-item]", ".comment-item"],
    deletedRe: /微博不存在|暂无查看权限/,
    maxScrolls: 20,
    expandReplies: true,
  });
}
async function captureKuaishou(item) {
  return captureLoginRequired(item, "kuaishou", ["[class*=comment-item]", ".comment-item", "[class*=comment]"], /作品不存在|视频不存在/);
}
async function captureWangyi(item) {
  const target = norm(item.title).slice(0, 24);
  if (target.length < 4) return { status: "no_text", reason: "评论正文太短，无法定位" };
  await openLink(item.link);
  return findAndScreenshot(target, {
    itemId: item.item_id,
    selectors: ["[class*=comment-item]", ".comment-item", "[class*=comment]"],
    deletedRe: /内容不存在|已被删除|404/,
    maxScrolls: 10,
  });
}

async function captureOne(item) {
  const platform = platformOf(item.link);
  switch (platform) {
    case "douyin": return captureDouyin(item);
    case "baijiahao": return captureBaijiahao(item);
    case "tieba": return captureTieba(item);
    case "qq": return captureQQ(item);
    case "bilibili": return captureBilibili(item);
    case "weitoutiao": return captureWeitoutiao(item);
    case "weibo": return captureWeibo(item);
    case "kuaishou": return captureKuaishou(item);
    case "wangyi": return captureWangyi(item);
    default: return { status: "unsupported", reason: `未知平台: ${item.link}` };
  }
}

let stop = "";
let captchaStreak = 0;
let consecutiveBad = 0;
for (const item of pending.slice(0, CFG.chunk)) {
  if (used >= 8) await freshPage();
  used++;
  let res;
  for (let attempt = 0; attempt < 2; attempt++) {
    try { res = await captureOne(item); }
    catch (e) { res = { status: "error", reason: String(e.message || e).split("\n")[0].slice(0, 200) }; }
    if (res.status !== "error") break;
    await freshPage();
    await sleep(jitter(3000, 5000));
  }
  results.set(item.item_id, { item_id: item.item_id, link: item.link, title: item.title, platform: platformOf(item.link), screenshot_path: "", run_id: CFG.runId, ...res });
  console.log(`[${item.item_id}] ${res.status} ${res.reason || ""}`);
  await save();
  if (res.status === "login_wall") { stop = "登录失效：在 ego lite 里重新登录对应平台后重跑"; break; }
  captchaStreak = res.status === "captcha" ? captchaStreak + 1 : 0;
  if (captchaStreak >= 2) { stop = "连续触发验证：在 ego lite 里手动过一次验证后重跑"; break; }
  // 连续失败熔断：ok/deleted 是有效结果，其余（not_found/error/blocked）连续 15 条说明页面整体异常，停止
  consecutiveBad = (res.status === "ok" || res.status === "deleted" || res.status === "video_deleted") ? 0 : consecutiveBad + 1;
  if (consecutiveBad >= 15) { stop = "连续 15 条无有效结果，疑似整体限流/环境异常，请检查后重跑"; break; }
  await sleep(jitter(CFG.delayMin, CFG.delayMax));
}

const remaining = items.filter((x) => {
  const r = results.get(x.item_id);
  return !r || (!FINAL.has(r.status) && r.run_id !== CFG.runId);
}).length;
const c = [...results.values()].reduce((m, x) => ((m[x.status] = (m[x.status] || 0) + 1), m), {});
console.log("汇总", JSON.stringify(c), "剩余", remaining);
await page.close().catch(() => {});
if (stop) { await task.handOff(); console.log(`[ego-capture] STOP ${stop}`); }
else console.log(remaining ? "[ego-capture] CONTINUE" : "[ego-capture] DONE");
