const { shouldDisableBlur } = require('../utils/ui');
const { getVisibleTabs } = require('../utils/access');

Component({
  data: {
    selected: 0,
    noBlur: false,
    visible: false,
    items: []
  },

  lifetimes: {
    attached() {
      const items = getVisibleTabs();
      this.setData({
        noBlur: shouldDisableBlur(),
        items,
        visible: items.length > 1
      });
    }
  },

  methods: {
    sync(currentPagePath) {
      const items = getVisibleTabs();
      const visible = items.length > 1;
      const idx = currentPagePath
        ? items.findIndex((item) => item.pagePath === currentPagePath)
        : this.data.selected;
      this.setData({
        items,
        visible,
        selected: idx >= 0 ? idx : 0
      });
    },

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
