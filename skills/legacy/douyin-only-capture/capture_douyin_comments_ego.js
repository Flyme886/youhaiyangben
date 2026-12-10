// 抖音评论定位截图（ego lite 版）——由 capture_douyin_comments_ego.sh 拼上 `const CFG = {...};` 后交给 `ego-browser nodejs` 执行。
// 不能单独运行：ego 的 nodejs 运行时读不到命令行参数和环境变量，参数只能写进脚本。
//
// 每次调用最多处理 CFG.chunk 条，处理完写 screenshots_manifest.json 后退出；外层 sh 循环调用直到跑完。
// 最后一行输出：
//   [ego-capture] CONTINUE   还有没处理的
//   [ego-capture] DONE       全部处理过
//   [ego-capture] STOP <原因> 掉登录 / 验证码，需要人工处理后重跑（已完成的会跳过）
const fs = await import("node:fs/promises");
const path = await import("node:path");

const FINAL = new Set(["ok", "video_deleted", "not_douyin_video", "no_text"]);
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
// 每次调用开一个新标签页：抖音页面跑久了会卡死（evaluate 超时），新页最稳
let page = await task.newPage();
let used = 0;
async function freshPage() {
  await page.close().catch(() => {});
  page = await task.newPage();
  used = 0;
}

async function save() {
  await fs.writeFile(outPath, JSON.stringify({ meta: { engine: "ego_douyin_comment" }, items: [...results.values()] }, null, 1));
}

async function captureOne(item) {
  const m = String(item.link || "").match(/\/video\/(\d+)/);
  if (!m) return { status: "not_douyin_video", reason: "链接里没有抖音视频 ID" };
  const target = norm(item.title).slice(0, 24);
  if (target.length < 4) return { status: "no_text", reason: "评论正文太短，无法定位" };

  try {
    await page.goto(`https://www.douyin.com/video/${m[1]}`, { waitUntil: "domcontentloaded", timeout: 40000 });
  } catch (e) {
    // 只有「已提交」的导航超时可以继续；「had not committed」说明还停在上一个视频，必须报错
    if (!/navigation committed at/.test(String(e.message))) throw e;
  }
  if (!(await page.url()).includes(m[1])) throw new Error("页面没有跳到目标视频");
  await page.waitForFunction(
    () => document.querySelector('[data-e2e="comment-item"]') || /视频不存在|作品已删除|内容已失效|验证码|拖动滑块|安全验证/.test(document.body.innerText),
    undefined, { timeout: 20000 },
  ).catch(() => {});
  await page.waitForTimeout(jitter(1200, 2200));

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

  // 评论区折叠时点开。图文作品（/note/）和信息流布局的评论在右侧栏，JS 的 click() 点不开，要用真实鼠标点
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
    // 用内嵌阴影画框：侧栏容器 overflow:hidden，外扩的 outline 左右两边会被裁掉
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
    // 顶部固定的搜索栏会盖住评论区，裁掉
    const sb = document.querySelector('[data-e2e="searchbar-input"], input[type="search"]');
    const top = sb ? Math.ceil(sb.getBoundingClientRect().bottom + 8) : 0;
    const y = top > 0 && top < 120 ? top : 0;
    return { x, y, width: Math.min(Math.ceil(c.width + 24), window.innerWidth - x), height: window.innerHeight - y };
  });
  const file = `${String(item.item_id).padStart(5, "0")}.png`;
  await page.screenshot({ path: path.join(shotDir, file), clip });
  return { status: "ok", reason: "", scanned, screenshot_path: path.join("screenshots", file), quality: "usable" };
}

let stop = "";
let captchaStreak = 0;
for (const item of pending.slice(0, CFG.chunk)) {
  if (used >= 8) await freshPage();
  used++;
  let res;
  for (let attempt = 0; attempt < 2; attempt++) {
    try { res = await captureOne(item); }
    catch (e) { res = { status: "error", reason: String(e.message || e).split("\n")[0].slice(0, 200) }; }
    if (res.status !== "error") break;
    await freshPage(); // 出错多半是页面卡住，换新页再试
    await sleep(jitter(3000, 5000));
  }
  results.set(item.item_id, { item_id: item.item_id, link: item.link, title: item.title, screenshot_path: "", run_id: CFG.runId, ...res });
  console.log(`[${item.item_id}] ${res.status} ${res.reason || ""}`);
  await save();
  if (res.status === "login_wall") { stop = "登录失效：在 ego lite 里重新登录抖音后重跑"; break; }
  captchaStreak = res.status === "captcha" ? captchaStreak + 1 : 0;
  if (captchaStreak >= 2) { stop = "连续触发验证：在 ego lite 里手动过一次验证后重跑"; break; }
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
