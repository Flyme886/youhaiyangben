const { getMaterials, generateDaily, downloadReport } = require('../../services/daily');
const { shouldDisableBlur, switchTab } = require('../../utils/ui');

const CHANNELS = [
  { key: 'sjtu', label: '交大版' },
  { key: 'university', label: '高校群' },
  { key: 'science_edu', label: '科教圈' }
];

const pad = (n) => (n < 10 ? '0' + n : '' + n);

function toDateStr(d) {
  return d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate());
}

function todayStr() {
  return toDateStr(new Date());
}

function shiftDate(dateStr, delta) {
  const parts = String(dateStr).split('-');
  const d = new Date(Number(parts[0]), Number(parts[1]) - 1, Number(parts[2]));
  d.setDate(d.getDate() + delta);
  return toDateStr(d);
}

function cnLabel(dateStr) {
  const parts = String(dateStr).split('-');
  return Number(parts[1]) + '月' + Number(parts[2]) + '日';
}

Page({
  data: {
    nav: { top: 20, height: 32, bottom: 60 },
    noBlur: false,
    date: todayStr(),
    today: todayStr(),
    dateLabel: cnLabel(todayStr()),
    isToday: true,
    loadingMaterials: false,
    materialsError: '',
    groups: [],
    counts: { sjtu: 0, university: 0, science_edu: 0 },
    allEmpty: true,
    hasData: false,
    genLoading: false,
    report: null,
    reportError: '',
    downloading: false
  },

  onLoad() {
    this.setData({
      nav: getApp().navMetrics(),
      noBlur: shouldDisableBlur()
    });
    this.loadMaterials();
  },

  onShow() {
    if (typeof this.getTabBar !== 'function') return;
    const tabBar = this.getTabBar();
    if (tabBar) tabBar.setData({ selected: 2 });
  },

  /* ---------------- 日期切换 ---------------- */

  applyDate(date) {
    const today = todayStr();
    this.setData({
      date,
      today,
      dateLabel: cnLabel(date),
      isToday: date === today,
      report: null,
      reportError: '',
      materialsError: ''
    });
    this.loadMaterials();
  },

  onPrev() {
    this.applyDate(shiftDate(this.data.date, -1));
  },

  onNext() {
    if (this.data.isToday) return;
    const next = shiftDate(this.data.date, 1);
    if (next > todayStr()) return;
    this.applyDate(next);
  },

  onDateChange(e) {
    this.applyDate(e.detail.value);
  },

  /* ---------------- 素材 ---------------- */

  loadMaterials() {
    const date = this.data.date;
    this.setData({ loadingMaterials: true, materialsError: '', groups: [], allEmpty: true, hasData: false });

    getMaterials(date)
      .then((res) => {
        if (date !== this.data.date) return;
        const byChannel = {};
        (res.items || []).forEach((it) => {
          (byChannel[it.channel] = byChannel[it.channel] || []).push(it);
        });
        const groups = CHANNELS.map((c) => ({
          key: c.key,
          label: c.label,
          items: byChannel[c.key] || []
        }));
        const counts = {};
        groups.forEach((g) => { counts[g.key] = g.items.length; });
        const total = groups.reduce((sum, g) => sum + g.items.length, 0);

        this.setData({
          loadingMaterials: false,
          groups,
          counts,
          allEmpty: total === 0,
          hasData: !!res.hasData || total > 0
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

  onGoGrab() {
    switchTab('/pages/tasks/tasks', 0);
  },

  /* ---------------- 生成与下载 ---------------- */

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

  onOpenMaterial(e) {
    const { channel, id } = e.currentTarget.dataset;
    const group = this.data.groups.find((entry) => entry.key === channel);
    const material = group && group.items.find((item) => String(item.id) === String(id));
    if (!material) return;
    wx.navigateTo({
      url: '/pages/daily-material/daily-material',
      success: ({ eventChannel }) => eventChannel.emit('material', material),
      fail: () => wx.showToast({ title: '无法打开这篇文章', icon: 'none' })
    });
  },

  onRetry() {
    this.loadMaterials();
  }
});
