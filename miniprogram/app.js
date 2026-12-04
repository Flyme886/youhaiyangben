const { silentLogin } = require('./utils/auth');
const config = require('./config/index');

App({
  globalData: {
    env: config.env,
    baseUrl: config.baseUrl
  },

  onLaunch() {
    // 正式版 / 体验版一律关闭 vConsole 等调试面板（开发版仍可在开发者工具里调试）
    if (config.env === 'prod' && wx.setEnableDebug) {
      try {
        wx.setEnableDebug({ enableDebug: false });
      } catch (e) {
        /* 忽略：部分基础库不支持 */
      }
    }

    const problems = config.validate();
    if (problems.length) {
      console.error('[app] 配置自检未通过：\n' + problems.map((item, index) => (index + 1) + '. ' + item).join('\n'));
      if (config.env === 'prod') {
        wx.showModal({
          title: '服务暂不可用',
          content: '服务配置未完成，请联系管理员。',
          showCancel: false,
          confirmText: '知道了'
        });
      }
    }

    this._loginPromise = null;
    this.refreshLogin();
  },

  /** 后台重建静默登录；不跳转任何登录页 */
  refreshLogin() {
    if (this._loginPromise) return this._loginPromise;
    this._loginPromise = silentLogin(true)
      .then((session) => {
        if (session && session.openid) this.globalData.openid = session.openid;
        return session;
      })
      .catch(() => null)
      .finally(() => {
        this._loginPromise = null;
      });
    return this._loginPromise;
  },

  whenLoginReady() {
    return this._loginPromise || this.refreshLogin();
  },

  navMetrics() {
    if (this._nav) return this._nav;
    let statusBar = 20;
    let windowWidth = 375;
    try {
      const info = wx.getWindowInfo ? wx.getWindowInfo() : wx.getSystemInfoSync();
      statusBar = info.statusBarHeight || statusBar;
      windowWidth = info.windowWidth || windowWidth;
    } catch (e) {
      /* 取不到就用兜底值 */
    }
    let capsule = null;
    try {
      capsule = wx.getMenuButtonBoundingClientRect();
    } catch (e) {
      capsule = null;
    }
    const top = capsule && capsule.top ? capsule.top : statusBar + 4;
    const height = capsule && capsule.height ? capsule.height : 32;
    const right = capsule && capsule.left ? windowWidth - capsule.left : 96;
    this._nav = {
      top,
      height,
      reserve: right + 8,
      bottom: top + height + 8
    };
    return this._nav;
  }
});
