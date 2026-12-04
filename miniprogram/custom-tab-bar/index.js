const { shouldDisableBlur } = require('../utils/ui');

Component({
  data: {
    selected: 0,
    noBlur: false,
    items: [
      { pagePath: 'pages/tasks/tasks', text: '样本抓取', icon: 'tab-sample' },
      { pagePath: 'pages/statement/statement', text: '声明研判', icon: 'tab-judge' },
      { pagePath: 'pages/daily/daily', text: '舆情日报', icon: 'tab-daily' },
      { pagePath: 'pages/daily-subscription/daily-subscription', text: '订阅日报', icon: 'tab-subscription' }
    ]
  },

  lifetimes: {
    attached() {
      this.setData({ noBlur: shouldDisableBlur() });
    }
  },

  methods: {
    onTap(e) {
      const index = Number(e.currentTarget.dataset.index);
      const item = this.data.items[index];
      if (!item || index === this.data.selected) return;
      wx.switchTab({
        url: '/' + item.pagePath,
        success: () => this.setData({ selected: index })
      });
    }
  }
});
