const { DEFAULT_ACCESS, getAccess } = require('../../utils/access');

Page({
  onLoad() {
    this._routed = false;
    this.routeToHome();
  },

  onUnload() {
    if (this._fallbackTimer) clearTimeout(this._fallbackTimer);
  },

  go(target) {
    if (this._routed) return;
    this._routed = true;
    if (this._fallbackTimer) clearTimeout(this._fallbackTimer);
    const dest = target || DEFAULT_ACCESS.default_page;
    wx.switchTab({
      url: '/' + dest,
      fail() {
        wx.reLaunch({ url: '/' + DEFAULT_ACCESS.default_page });
      }
    });
  },

  routeToHome() {
    // 弱网或后端暂未就绪时最多等待 2.5s，立即落本地缓存/默认页，不卡白屏
    this._fallbackTimer = setTimeout(() => {
      this.go(getAccess().default_page);
    }, 2500);

    const app = getApp();
    const ready = app && app.whenAccessReady ? app.whenAccessReady() : Promise.resolve(getAccess());
    ready
      .then((access) => {
        const redeemTarget = app && app.popRedeemTarget ? app.popRedeemTarget() : '';
        this.go(redeemTarget || (access && access.default_page) || DEFAULT_ACCESS.default_page);
      })
      .catch(() => {
        this.go(getAccess().default_page);
      });
  }
});
