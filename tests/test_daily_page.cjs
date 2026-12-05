const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

function page(services) {
  let definition;
  const timers = new Map();
  let next = 1;
  vm.runInNewContext(fs.readFileSync('miniprogram/pages/daily/daily.js', 'utf8'), {
    require: name => name.includes('services') ? services : { shouldDisableBlur: () => false },
    Page: value => { definition = value; },
    setTimeout: callback => { timers.set(next, callback); return next++; },
    clearTimeout: id => timers.delete(id),
    getApp: () => ({ navMetrics: () => ({}) }),
    wx: {}
  });
  definition.setData = values => Object.assign(definition.data, values);
  definition._visible = true;
  definition.timers = timers;
  return definition;
}

test('stale initial status cannot overwrite a new collection', async () => {
  let resolveStatus;
  const p = page({
    collectionStatus: () => new Promise(resolve => { resolveStatus = resolve; }),
    startCollection: async () => ({ jobId: 'new', status: 'running', message: '采集中' })
  });
  const old = p.checkCollection();
  await p.onCollect();
  resolveStatus({ jobId: 'old', status: 'completed', message: '完成' });
  await old;
  assert.equal(p._collectId, 'new');
  assert.equal(p.data.collecting, true);
});

test('completion refreshes materials once and navigation stops polling', async () => {
  const p = page({});
  let reads = 0;
  p.loadMaterials = () => { reads++; };
  p.updateCollection({ status: 'running' });
  assert.equal(p.timers.size, 1);
  p.onHide();
  assert.equal(p.timers.size, 0);
  p.updateCollection({ status: 'completed' });
  p.updateCollection({ status: 'completed' });
  assert.equal(reads, 1);
  assert.equal(p.data.collecting, false);
});

test('missing deployed route gives a readable error and releases button', async () => {
  const p = page({ startCollection: async () => { throw { code: 404, message: 'Not Found' }; } });
  await p.onCollect();
  assert.equal(p.data.collecting, false);
  assert.equal(p.data.collectionMessage, '');
  assert.match(p.data.collectionError, /网站采集暂未开放/);
});

test('repeated taps start only one request', async () => {
  let resolve;
  let starts = 0;
  const p = page({ startCollection: () => { starts++; return new Promise(r => { resolve = r; }); } });
  const first = p.onCollect();
  await p.onCollect();
  assert.equal(starts, 1);
  resolve({ jobId: 'one', status: 'running' });
  await first;
});

test('busy collector preserves error instead of showing old completion', async () => {
  let statusCalls = 0;
  const p = page({
    startCollection: async () => { throw { code: 409, message: '已有采集任务正在运行' }; },
    collectionStatus: async () => { statusCalls++; return { status: 'completed' }; }
  });
  await p.onCollect();
  assert.equal(statusCalls, 0);
  assert.equal(p.data.collectionMessage, '');
  assert.match(p.data.collectionError, /正在运行/);
});

test('returning to an idle page looks up latest instead of an expired job', async () => {
  let requested;
  const p = page({ collectionStatus: async id => { requested = id; return { jobId: 'latest-job', status: 'completed' }; } });
  p._collectId = 'old-job';
  p.onShow();
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(requested, '');
  assert.equal(p._collectId, 'latest-job');
});
