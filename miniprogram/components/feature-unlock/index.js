const { redeemAccessCode, syncPageTabBar } = require('../../utils/access');
const { ensureLogin } = require('../../utils/auth');

Component({
  properties: {
    /**
     * native: 系统原生导航栏页面（如订阅日报），固定在页面右上角
     * custom: 自定义导航栏页面（如有害样本/声明研判/舆情日报），紧邻右上角微信胶囊左侧
     */
    mode: {
      type: String,
      value: 'native'
    },
    currentPage: {
      type: String,
      value: ''
    }
  },

  data: {
    open: false,
    code: '',
    submitting: false,
    error: '',
    btnStyle: ''
  },

  lifetimes: {
    attached() {
      if (this.properties.mode === 'custom') {
        const app = getApp();
        const nav = app && app.navMetrics ? app.navMetrics() : { top: 24, height: 32, reserve: 100 };
        const size = Math.min(nav.height || 32, 32);
        const top = (nav.top || 24) + Math.round(((nav.height || 32) - size) / 2);
        const right = (nav.reserve || 100) + 6;
        this.setData({
          btnStyle: `top:${top}px;right:${right}px;width:${size}px;height:${size}px;`
        });
      }
    }
  },

  methods: {
    onOpen() {
      this.setData({ open: true, code: '', error: '' });
    },

    onClose() {
      if (this.data.submitting) return;
      this.setData({ open: false, error: '' });
    },

    onMaskTap() {
      this.onClose();
    },

    onStop() {},

    onInput(e) {
      this.setData({ code: e.detail.value || '', error: '' });
    },

    onSubmit() {
      if (this.data.submitting) return;
      const code = String(this.data.code || '').trim();
      if (!code) {
        this.setData({ error: '请输入口令' });
        return;
      }
      this.setData({ submitting: true, error: '' });
      ensureLogin()
        .then(() => redeemAccessCode(code, { showError: false }))
        .then((res) => {
          this.setData({ open: false, code: '', submitting: false, error: '' });
          const pages = getCurrentPages();
          const cur = pages[pages.length - 1];
          const curPath = this.properties.currentPage || (cur ? cur.route : '');
          if (cur) syncPageTabBar(cur, curPath);

          this.triggerEvent('unlocked', {
            newlyUnlocked: (res && res.newly_unlocked) || [],
            access: res && res.access
          });

          wx.showToast({ title: '已开启', icon: 'success', duration: 1500 });

          const target = res && res.target_page;
          if (target && target !== curPath) {
            setTimeout(() => {
              wx.switchTab({ url: '/' + target });
            }, 350);
          }
        })
        .catch((err) => {
          this.setData({
            submitting: false,
            error: (err && err.message) || '口令无效'
          });
        });
    }
  }
});
