const { downloadSubscriptionCode, getLatestSections, getShuiyuanRisks } = require('../../services/daily');
const RISK_LABELS = { urgent: '紧急风险', high: '高风险', medium: '中风险' };

Page({
  data: {
    loading: false, qrPath: '', error: '',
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

  async onSubscribe() {
    if (!this.data.qrPath) await this.loadCode();
    this.previewCode();
  },

  async loadCode() {
    if (this.data.loading) return;
    this.setData({ loading: true, qrPath: '', error: '' });
    try {
      await getApp().whenLoginReady();
      const { tempFilePath } = await downloadSubscriptionCode();
      this.setData({ qrPath: tempFilePath });
    } catch (err) {
      this.setData({ error: err.code === 404 ? '订阅二维码暂不可用，请联系管理员。' : '二维码加载失败，请重试。' });
    } finally {
      this.setData({ loading: false });
    }
  },

  previewCode() {
    const { qrPath } = this.data;
    if (qrPath) wx.previewImage({ urls: [qrPath], showmenu: true });
  }
});
