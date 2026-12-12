const { downloadSubscriptionCode, getColleges, saveColleges } = require('../../services/daily');

Page({
  data: {
    loading: false,
    qrPath: '',
    error: '',
    options: [],
    groups: [],
    selected: {},
    bound: false,
    saving: false,
    saved: false,
    selectedCount: 0,
    pinOpen: false,
  },

  onLoad() {
    this.loadColleges();
  },

  async loadColleges() {
    try {
      await getApp().whenLoginReady();
      const { options = [], groups = [], colleges = [], bound } = await getColleges();
      const normalizedGroups = groups.length
        ? groups
        : (options.length ? [{ name: '全部学院', options }] : []);
      const selected = {};
      colleges.forEach((code) => { selected[code] = true; });
      this.setData({
        options,
        groups: normalizedGroups,
        selected,
        bound: Boolean(bound),
        selectedCount: Object.keys(selected).length,
        // 已订阅用户是来改学院的，置顶教程默认折叠
        pinOpen: !bound,
      });
    } catch (err) {
      this.setData({ error: '学院列表加载失败，可直接扫码订阅全校版。' });
      this.loadCode();
    }
  },

  toggleCollege(e) {
    const { code } = e.currentTarget.dataset;
    const next = !this.data.selected[code];
    this.setData({
      ['selected.' + code]: next,
      selectedCount: this.data.selectedCount + (next ? 1 : -1),
      saved: false,
    });
  },

  clearColleges() {
    this.setData({ selected: {}, selectedCount: 0, saved: false });
  },

  togglePin() {
    this.setData({ pinOpen: !this.data.pinOpen });
  },

  async confirmColleges() {
    const allOptions = this.data.groups.length
      ? this.data.groups.reduce((acc, group) => acc.concat(group.options || []), [])
      : this.data.options;
    const colleges = allOptions.map((o) => o.code).filter((code) => this.data.selected[code]);
    this.setData({ saving: true });
    try {
      await saveColleges(colleges);
      this.setData({ saved: true });
      if (!this.data.bound) await this.loadCode();
      else wx.showToast({ title: '已保存，下期生效', icon: 'none' });
    } catch (err) {
      wx.showToast({ title: '保存失败，请重试', icon: 'none' });
    } finally {
      this.setData({ saving: false });
    }
  },

  async loadCode() {
    this.setData({ loading: true, error: '' });
    try {
      await getApp().whenLoginReady();
      const { tempFilePath } = await downloadSubscriptionCode();
      this.setData({ qrPath: tempFilePath }, () => {
        // 二维码出现后自动滚到可视区，用户不用自己往下找
        wx.pageScrollTo({ selector: '#qr-step', duration: 320 });
      });
    } catch (err) {
      this.setData({
        error: err.code === 404 ? '订阅二维码暂不可用，请联系管理员。' : '二维码加载失败，请重试。',
      });
    } finally {
      this.setData({ loading: false });
    }
  },

  previewCode() {
    const { qrPath } = this.data;
    wx.previewImage({ urls: [qrPath], showmenu: true });
  },

  returnToDaily() {
    wx.switchTab({ url: '/pages/daily-subscription/daily-subscription' });
  },
});
