const { downloadSubscriptionCode, getColleges, saveColleges } = require('../../services/daily');

Page({
  data: {
    loading: false,
    qrPath: '',
    error: '',
    options: [],
    selected: {},
    bound: false,
    saving: false,
    saved: false,
  },

  onLoad() {
    this.loadColleges();
  },

  async loadColleges() {
    try {
      await getApp().whenLoginReady();
      const { options, colleges, bound } = await getColleges();
      const selected = {};
      colleges.forEach((code) => { selected[code] = true; });
      this.setData({ options, selected, bound });
    } catch (err) {
      this.setData({ error: '学院列表加载失败，可直接扫码订阅全校版。' });
      this.loadCode();
    }
  },

  toggleCollege(e) {
    const { code } = e.currentTarget.dataset;
    this.setData({ ['selected.' + code]: !this.data.selected[code], saved: false });
  },

  async confirmColleges() {
    const colleges = this.data.options.map((o) => o.code).filter((code) => this.data.selected[code]);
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
      this.setData({ qrPath: tempFilePath });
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
