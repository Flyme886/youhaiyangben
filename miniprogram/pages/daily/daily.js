const { getMaterials, generateDaily, downloadReport } = require('../../services/daily');

const CHANNELS = [
  { key: 'sjtu', label: '交大版' },
  { key: 'university', label: '高校群' },
  { key: 'science_edu', label: '科教圈' }
];

function todayStr() {
  const d = new Date();
  const pad = (n) => (n < 10 ? '0' + n : '' + n);
  return d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate());
}

Page({
  data: {
    nav: { top: 20, height: 32, bottom: 60 },
    date: todayStr(),
    today: todayStr(),
    loadingMaterials: false,
    materialsError: '',
    groups: [],
    hasData: false,
    genLoading: false,
    report: null,
    reportError: '',
    downloading: false
  },

  onLoad() {
    this.setData({ nav: getApp().navMetrics() });
    this.loadMaterials();
  },

  onDateChange(e) {
    this.setData({
      date: e.detail.value,
      report: null,
      reportError: '',
      materialsError: ''
    });
    this.loadMaterials();
  },

  loadMaterials() {
    const date = this.data.date;
    this.setData({ loadingMaterials: true, materialsError: '', groups: [], hasData: false });
    getMaterials(date)
      .then((res) => {
        if (date !== this.data.date) return; // 已切换日期，丢弃过期结果
        const byChannel = {};
        (res.items || []).forEach((it) => {
          (byChannel[it.channel] = byChannel[it.channel] || []).push(it);
        });
        const groups = CHANNELS.map((c) => ({
          key: c.key,
          label: c.label,
          items: byChannel[c.key] || []
        }));
        this.setData({
          loadingMaterials: false,
          groups,
          hasData: !!res.hasData
        });
      })
      .catch((err) => {
        if (date !== this.data.date) return;
        this.setData({
          loadingMaterials: false,
          materialsError: (err && err.message) || '素材读取失败，请重试'
        });
      });
  },

  onGenerate() {
    if (this.data.genLoading || !this.data.hasData) return;
    this.setData({ genLoading: true, reportError: '', report: null });
    wx.showLoading({ title: '生成中', mask: true });
    generateDaily(this.data.date)
      .then((res) => {
        wx.hideLoading();
        this.setData({ genLoading: false, report: res });
      })
      .catch((err) => {
        wx.hideLoading();
        this.setData({
          genLoading: false,
          reportError: (err && err.message) || '日报生成未完成，请稍后重试'
        });
      });
  },

  onDownload() {
    if (this.data.downloading || !this.data.report || !this.data.report.reportId) return;
    this.setData({ downloading: true });
    downloadReport(this.data.report.reportId)
      .then((res) => {
        this.setData({ downloading: false });
        wx.openDocument({
          filePath: res.tempFilePath,
          fileType: 'docx',
          showMenu: true,
          fail: () => wx.showToast({ title: '无法打开文档', icon: 'none' })
        });
      })
      .catch((err) => {
        this.setData({ downloading: false });
        wx.showToast({ title: (err && err.message) || '下载失败', icon: 'none' });
      });
  },

  onCopyLink(e) {
    const url = e.currentTarget.dataset.url;
    if (!url) return;
    wx.setClipboardData({ data: url });
  }
});
