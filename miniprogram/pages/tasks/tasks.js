const taskApi = require('../../services/task');
const { ensureLogin } = require('../../utils/auth');
const { guardPage, syncPageTabBar } = require('../../utils/access');
const { isLive, describeStep } = require('../../utils/status');
const { formatShort } = require('../../utils/util');
const { shouldDisableBlur } = require('../../utils/ui');
const config = require('../../config/index');

const BASE_FILTERS = [
  { key: 'all', label: '全部', status: '', badgeTone: 'neutral' },
  { key: 'active', label: '处理中', status: 'queued,running', badgeTone: 'active' },
  { key: 'done', label: '已完成', status: 'completed,partial_completed', badgeTone: 'neutral' },
  { key: 'issue', label: '失败', status: 'failed,paused_captcha', badgeTone: 'warn' }
];

const SEARCH_DEBOUNCE = 400;

function buildFilters(stats) {
  const s = stats || {};
  return BASE_FILTERS.map((item) => {
    let badge = 0;
    if (item.key === 'active') badge = Number(s.active || 0);
    else if (item.key === 'issue') badge = Number(s.issue || 0);
    return Object.assign({}, item, { badge });
  });
}

function enrich(task) {
  const status = task.status || '';
  const live = isLive(status);
  const missing = Number(task.issue_count || 0);
  const docxCount = Number(task.docx_count || 0);

  let badgeText = '未知';
  let badgeTone = 'muted';
  let metaHint = '';

  if (live) {
    badgeText = '处理中';
    badgeTone = 'active';
    const step = describeStep(task.current_step);
    if (step) metaHint = '· ' + step;
  } else if (status === 'completed' || status === 'partial_completed') {
    const partial = status === 'partial_completed' || missing > 0;
    badgeText = partial ? '部分完成' : '已完成';
    badgeTone = partial ? 'warn' : 'ok';
    const hints = [];
    if (docxCount > 0) hints.push(docxCount + ' 份 Word');
    if (missing > 0) hints.push('缺 ' + missing + ' 张图，建议复核');
    if (hints.length) metaHint = '· ' + hints.join(' · ');
  } else if (status === 'failed' || status === 'paused_captcha') {
    badgeText = '处理失败';
    badgeTone = 'bad';
  } else if (status === 'cancelled') {
    badgeText = '已取消';
    badgeTone = 'muted';
  }

  return Object.assign({}, task, {
    live,
    nameText: task.name || '未命名任务',
    createdText: formatShort(task.created_at),
    missing,
    badgeText,
    badgeTone,
    metaHint
  });
}

Page({
  data: {
    nav: { top: 24, height: 32, reserve: 100, bottom: 64 },
    noBlur: false,
    filters: buildFilters(),
    activeFilter: 'all',
    scope: 'all',
    keyword: '',
    list: [],
    total: 0,
    stats: {
      active: 0,
      issue: 0,
      done: 0,
      total: 0
    },
    page: 1,
    hasMore: true,
    loading: false,
    loadingMore: false,
    firstLoading: true,
    switching: false,
    error: ''
  },

  onLoad() {
    this.timer = null;
    this.searchTimer = null;
    const app = getApp();
    if (app && app.navMetrics) this.setData({ nav: app.navMetrics() });
    this.setData({ noBlur: shouldDisableBlur() });
  },

  onShow() {
    guardPage(this, 'tasks', 'pages/tasks/tasks').then((allowed) => {
      if (!allowed) return;
      if (!this.booted) this.boot();
      else this.reload();
    });
  },

  onHide() {
    this.stopPoll();
  },

  onUnload() {
    this.stopPoll();
    clearTimeout(this.searchTimer);
  },

  syncTabBar() {
    syncPageTabBar(this, 'pages/tasks/tasks');
  },

  boot() {
    this.setData({ error: '' });
    ensureLogin().then((ok) => {
      if (!ok) {
        this.setData({ firstLoading: false, loading: false, error: '暂时无法连接，请重新加载' });
        return;
      }
      this.booted = true;
      this.loadStats();
      this.loadList(true);
    });
  },

  currentStatus() {
    const current = BASE_FILTERS.filter((item) => item.key === this.data.activeFilter)[0];
    return current ? current.status : '';
  },

  applyStats(stats) {
    this.setData({
      stats,
      filters: buildFilters(stats)
    });
  },

  /**
   * 优先使用后端 /api/wx/stats?scope=all|mine；
   * 若线上后端尚未升级（未返回 scope 或 missing_total），自动降级用轻量接口拿到真实全量统计。
   */
  loadStats() {
    const scope = this.data.scope;
    const seq = (this.statsSeq = (this.statsSeq || 0) + 1);
    const stale = () => seq !== this.statsSeq || scope !== this.data.scope;
    const listFn = scope === 'mine' ? taskApi.listMyTasks : taskApi.listTasks;

    return taskApi
      .getStats(scope)
      .then((res) => {
        if (stale()) return;
        const hasNewSchema = res && res.scope === scope && typeof res.total === 'number';
        if (hasNewSchema) {
          this.applyStats({
            active: Number(res.active || 0),
            issue: Number(res.issue || 0),
            done: Number(res.done || 0),
            total: Number(res.total || 0)
          });
          return;
        }

        // 兼容旧版线上后端：scope=mine 可直接复用 /stats，scope=all 用轻量分页 count。
        return this.loadStatsFallback(scope, listFn, res, stale);
      })
      .catch(() => {
        if (stale()) return;
        return this.loadStatsFallback(scope, listFn, null, stale);
      });
  },

  loadStatsFallback(scope, listFn, mineStatsRes, stale) {
    if (scope === 'mine' && mineStatsRes && typeof mineStatsRes.total === 'number') {
      if (stale()) return;
      this.applyStats({
        active: Number(mineStatsRes.queued || 0) + Number(mineStatsRes.running || 0),
        issue: Number(mineStatsRes.failed || 0) + Number(mineStatsRes.paused_captcha || 0),
        done: Number(mineStatsRes.completed || 0) + Number(mineStatsRes.partial_completed || 0),
        total: Number(mineStatsRes.total || 0)
      });
      return Promise.resolve();
    }

    return Promise.all([
      listFn({ page: 1, size: 1, status: 'queued,running' }).catch(() => ({ total: 0 })),
      listFn({ page: 1, size: 1, status: 'failed,paused_captcha' }).catch(() => ({ total: 0 })),
      listFn({ page: 1, size: 1, status: 'completed,partial_completed' }).catch(() => ({ total: 0 })),
      listFn({ page: 1, size: 1 }).catch(() => ({ total: 0 }))
    ]).then(([activeRes, issueRes, doneRes, allRes]) => {
      if (stale()) return;
      this.applyStats({
        active: Number(activeRes.total || 0),
        issue: Number(issueRes.total || 0),
        done: Number(doneRes.total || 0),
        total: Number(allRes.total || 0)
      });
    });
  },

  loadList(reset, silent) {
    const preempt = reset && !silent;
    if (this.data.loading && !preempt) return Promise.resolve();

    const seq = (this.seq = (this.seq || 0) + 1);
    const stale = () => seq !== this.seq;
    const scope = this.data.scope;
    const params = {
      page: reset ? 1 : this.data.page + 1,
      size: reset && silent
        ? Math.min(100, Math.max(config.pageSize, this.data.list.length))
        : config.pageSize,
      status: this.currentStatus(),
      keyword: this.data.keyword.trim()
    };

    this.setData({
      loading: true,
      loadingMore: !reset
    });
    const request = scope === 'mine' ? taskApi.listMyTasks(params) : taskApi.listTasks(params);

    return request
      .then((res) => {
        if (stale()) return;
        const items = (res.items || []).map(enrich);
        let merged;
        if (reset) {
          merged = items;
          if (silent && this.data.list.length > items.length) {
            const refreshed = {};
            items.forEach((item) => { refreshed[item.id] = true; });
            merged = items.concat(this.data.list.filter((item) => !refreshed[item.id]));
          }
        } else {
          merged = this.data.list.concat(items);
        }
        const total = Number(res.total || merged.length);
        this.setData({
          list: merged,
          page: reset && silent ? Math.max(1, Math.ceil(merged.length / config.pageSize)) : params.page,
          total,
          hasMore: merged.length < total,
          loading: false,
          loadingMore: false,
          firstLoading: false,
          switching: false,
          error: ''
        });
      })
      .catch((err) => {
        if (stale()) return;
        if (silent && this.data.list.length) {
          this.setData({ loading: false, loadingMore: false, switching: false });
          return;
        }
        console.warn('[tasks] 列表加载失败', err && err.message);
        this.setData({
          loading: false,
          loadingMore: false,
          firstLoading: false,
          switching: false,
          error: '任务列表没有加载出来，请重试'
        });
      })
      .then(() => {
        if (!stale()) this.syncPoll();
      });
  },

  reload() {
    if (this.data.firstLoading) return Promise.resolve();
    this.loadStats();
    return this.loadList(true, true);
  },

  resetAndLoad() {
    this.stopPoll();
    // 保留旧列表并轻度淡出，避免切换筛选时整页闪回骨架屏
    const hasList = this.data.list.length > 0;
    this.setData({
      page: 1,
      hasMore: true,
      loadingMore: false,
      error: '',
      switching: hasList,
      firstLoading: !hasList
    });
    return this.loadList(true);
  },

  syncPoll() {
    if (this.data.list.some((item) => item.live) || this.data.stats.active > 0) this.startPoll();
    else this.stopPoll();
  },

  startPoll() {
    if (this.timer) return;
    this.timer = setInterval(() => {
      this.loadStats();
      this.loadList(true, true);
    }, config.pollInterval);
  },

  stopPoll() {
    if (this.timer) {
      clearInterval(this.timer);
      this.timer = null;
    }
  },

  /** “只看我的”开关：开 = 我的任务 */
  onToggleMine() {
    const scope = this.data.scope === 'mine' ? 'all' : 'mine';
    this.setData({ scope });
    this.loadStats();
    this.resetAndLoad();
  },

  onFilterTap(e) {
    const key = e.currentTarget.dataset.key;
    // 再次点击已选中的统计格 = 取消筛选，回到全部
    const next = key === this.data.activeFilter ? 'all' : key;
    this.setData({ activeFilter: next });
    this.resetAndLoad();
  },

  onResetFilter() {
    if (this.data.activeFilter === 'all') return;
    this.setData({ activeFilter: 'all' });
    this.resetAndLoad();
  },

  onKeywordInput(e) {
    this.setData({ keyword: e.detail.value });
    clearTimeout(this.searchTimer);
    this.searchTimer = setTimeout(() => this.resetAndLoad(), SEARCH_DEBOUNCE);
  },

  onKeywordConfirm() {
    clearTimeout(this.searchTimer);
    this.resetAndLoad();
  },

  onKeywordClear() {
    clearTimeout(this.searchTimer);
    if (!this.data.keyword) return;
    this.setData({ keyword: '' });
    this.resetAndLoad();
  },

  onPullDownRefresh() {
    Promise.all([this.loadStats(), this.loadList(true, true)]).then(() => wx.stopPullDownRefresh());
  },

  onReachBottom() {
    if (!this.data.hasMore || this.data.loading) return;
    this.loadList(false);
  },

  onTaskTap(e) {
    wx.navigateTo({ url: '/pages/task-detail/task-detail?id=' + e.currentTarget.dataset.id });
  },

  onGoNew() {
    wx.navigateTo({ url: '/pages/task-new/task-new' });
  },

  onRetry() {
    this.boot();
  },

  onShareAppMessage() {
    return { title: '样本任务台', path: '/pages/tasks/tasks' };
  }
});
