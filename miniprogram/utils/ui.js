/**
 * 低端安卓机 backdrop-filter 掉帧/不生效的判断。
 * 用 benchmarkLevel（安卓微信提供）做保守估计，拿不到就默认开启模糊。
 */
function shouldDisableBlur() {
  try {
    const info = wx.getSystemInfoSync();
    if (info.platform === 'android' && typeof info.benchmarkLevel === 'number') {
      return info.benchmarkLevel > 0 && info.benchmarkLevel < 20;
    }
  } catch (e) {
    /* 取不到就默认支持 */
  }
  return false;
}

/** 打开 tab 页并同步自定义底栏选中态 */
function switchTab(url, index) {
  wx.switchTab({
    url,
    success() {
      const pages = getCurrentPages();
      const page = pages[pages.length - 1];
      if (page && typeof page.getTabBar === 'function') {
        const tabBar = page.getTabBar();
        if (tabBar) tabBar.setData({ selected: index });
      }
    }
  });
}

module.exports = { shouldDisableBlur, switchTab };
