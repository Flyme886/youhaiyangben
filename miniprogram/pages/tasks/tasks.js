const taskApi = require('../../services/task');
const { ensureLogin } = require('../../utils/auth');
const { isLive } = require('../../utils/status');
const { formatShort } = require('../../utils/util');
const { shouldDisableBlur } = require('../../utils/ui');
const config = require('../../config/index');

const FILTERS = [
  { key: 'all', label: '全部', status: '' },
  { key: 'active', label: '处理中', status: 'queued,running' },
  { key: 'issue', label: '需处理', status: 'partial_completed,failed,paused_captcha' },
  { key: 'done', label: '已完成', status: 'completed' }
];

const SEARCH_DEBOUNCE = 400;

function enrich(task) {
  return Object.assign({}, task, {
    live: isLive(task.status),
    nameText: task.name || '未命名任务',
    createdText: formatShort(task.created_at),
    missing: Number(task.issue_count || 0)
  });
}

Page({
  data: {
    nav: { top: 24, height: 32, reserve: 100, bottom: 64 },
    noBlur: false,
    filters: FILTERS,
    activeFilter: 'all',
    scope: 'all',
    keyword: '',
    list: [],
    total: 0,
    missingTotal: 0,
    page: 1,
    hasMore: true,
    loading: false,
    firstLoading: true,
    error: ''
  },

  onLoad() {
    this.timer = null;
    this.searchTimer = null;
    const app = getApp();
    if (app && app.navMetrics) this.setData({ nav: app.navMetrics() });
    this.setData({ noBlur: shouldDisableBlur() });
    this.boot();
  },

  onShow() {
    this.syncTabBar();
    if (this.booted) this.reload();
  },

  onHide() {
    this.stopPoll();
  },

  onUnload() {
    this.stopPoll();
    clearTimeout(this.searchTimer);
  },

  syncTabBar() {
    if (typeof this.getTabBar !== 'function') return;
    const tabBar = this.getTabBar();
    if (tabBar) tabBar.setData({ selected: 0 });
  },

  boot() {
    this.setData({ error: '' });
    ensureLogin().then((ok) => {
      if (!ok) {
        this.setData({ firstLoading: false, loading: false, error: '暂时无法连接，请重新加载' });
        return;
      }
      this.booted = true;
      this.loadList(true);
    });
  },

  currentStatus() {
    const current = FILTERS.filter((item) => item.key === this.data.activeFilter)[0];
    return current ? current.status : '';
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

    this.setData({ loading: true });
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
          missingTotal: merged.reduce((sum, item) => sum + (Number(item.issue_count) || 0), 0),
          hasMore: merged.length < total,
          loading: false,
          firstLoading: false,
          error: ''
        });
      })
      .catch((err) => {
        if (stale()) return;
        if (silent && this.data.list.length) {
          this.setData({ loading: false });
          return;
        }
        console.warn('[tasks] 列表加载失败', err && err.message);
        this.setData({
          loading: false,
          firstLoading: false,
          error: '任务列表没有加载出来，请重试'
        });
      })
      .then(() => {
        if (!stale()) this.syncPoll();
      });
  },

  reload() {
    if (this.data.firstLoading) return Promise.resolve();
    return this.loadList(true, true);
  },

  resetAndLoad() {
    this.stopPoll();
    this.setData({ list: [], page: 1, hasMore: true, firstLoading: true, error: '', missingTotal: 0 });
    return this.loadList(true);
  },

  syncPoll() {
    if (this.data.list.some((item) => item.live)) this.startPoll();
    else this.stopPoll();
  },

  startPoll() {
    if (this.timer) return;
    this.timer = setInterval(() => this.loadList(true, true), config.pollInterval);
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
    this.resetAndLoad();
  },

  onFilterTap(e) {
    const key = e.currentTarget.dataset.key;
    if (key === this.data.activeFilter) return;
    this.setData({ activeFilter: key });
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
    this.loadList(true, true).then(() => wx.stopPullDownRefresh());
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
