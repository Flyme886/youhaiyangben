const { getLatestSections, getShuiyuanRisks } = require('../../services/daily');
const RISK_LABELS = { urgent: '紧急风险', high: '高风险', medium: '中风险', low: '一般关注' };

Page({
  data: {
    sections: [], risks: [], folded: {},
    loadingFeed: false, dailyError: '', riskError: '', riskUpdated: ''
  },

  onShow() {
    const tabBar = typeof this.getTabBar === 'function' && this.getTabBar();
    if (tabBar) tabBar.setData({ selected: 3 });
    this.loadFeed();
    this._feedTimer = setInterval(() => this.loadFeed(), 60000);
  },

  onHide() {
    clearInterval(this._feedTimer);
  },

  onUnload() {
    this.onHide();
  },

  onPullDownRefresh() {
    this.loadFeed().finally(() => wx.stopPullDownRefresh());
  },

  async loadFeed() {
    if (this.data.loadingFeed) return;
    this.setData({ loadingFeed: true });
    try {
      await getApp().whenLoginReady();
      await Promise.all([
        getLatestSections().then(({ sections }) => {
          this.setData({ sections, dailyError: '' });
        }).catch(() => this.setData({ dailyError: '日报栏目加载失败，下拉可重试。' })),
        getShuiyuanRisks().then(({ items, updatedAt }) => {
          const risks = items.map((item) => ({
            ...item,
            riskLabel: RISK_LABELS[item.riskLevel] || '',
            progressTime: (item.progressAt || '').slice(5, 16).replace('T', ' '),
          }));
          this.setData({ risks, riskUpdated: updatedAt.slice(5, 16).replace('T', ' '), riskError: '' });
        }).catch(() => this.setData({ riskError: '水源暂未刷新，下拉可重试。' }))
      ]);
    } finally {
      this.setData({ loadingFeed: false });
    }
  },

  toggleSection(e) {
    const key = e.currentTarget.dataset.key;
    this.setData({ ['folded.' + key]: !this.data.folded[key] });
  },

  openMaterial(e) {
    const { key, index } = e.currentTarget.dataset;
    const section = this.data.sections.find((item) => item.key === key);
    const material = (key === 'shuiyuan' ? this.data.risks : (section && section.items) || [])[index];
    if (material) wx.navigateTo({
      url: '/pages/daily-material/daily-material',
      success: ({ eventChannel }) => eventChannel.emit('material', material)
    });
  },

  onSubscribe() {
    wx.navigateTo({ url: '/pages/daily-subscription-guide/daily-subscription-guide' });
  }
});
