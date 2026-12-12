const { request } = require('./request');

const STORAGE_KEY = 'wx_access_v1';

const ALL_TABS = [
  { key: 'tasks', pagePath: 'pages/tasks/tasks', text: '有害样本', icon: 'tab-sample' },
  { key: 'statement', pagePath: 'pages/statement/statement', text: '声明研判', icon: 'tab-judge' },
  { key: 'daily', pagePath: 'pages/daily/daily', text: '舆情日报', icon: 'tab-daily' },
  { key: 'daily_subscription', pagePath: 'pages/daily-subscription/daily-subscription', text: '订阅日报', icon: 'tab-subscription' }
];

const DEFAULT_ACCESS = {
  is_admin: false,
  features: ['daily_subscription'],
  default_page: 'pages/daily-subscription/daily-subscription'
};

let memoryAccess = null;
let loadedFromServer = false;

function normalizeAccess(raw) {
  if (!raw || typeof raw !== 'object') return Object.assign({}, DEFAULT_ACCESS);
  const isAdmin = !!raw.is_admin;
  const rawFeatures = Array.isArray(raw.features) ? raw.features : [];
  const validKeys = ALL_TABS.map((t) => t.key);
  const features = isAdmin
    ? validKeys.slice()
    : validKeys.filter((k) => rawFeatures.indexOf(k) !== -1);
  if (!features.length) features.push('daily_subscription');

  let defaultPage = raw.default_page;
  const allowedPages = ALL_TABS.filter((t) => features.indexOf(t.key) !== -1).map((t) => t.pagePath);
  if (!defaultPage || allowedPages.indexOf(defaultPage) === -1) {
    defaultPage = allowedPages[0] || DEFAULT_ACCESS.default_page;
  }

  return {
    is_admin: isAdmin,
    features,
    default_page: defaultPage
  };
}

function getAccess() {
  if (memoryAccess) return memoryAccess;
  try {
    const cached = wx.getStorageSync(STORAGE_KEY);
    if (cached && typeof cached === 'object') {
      memoryAccess = normalizeAccess(cached);
      return memoryAccess;
    }
  } catch (e) {
    /* 忽略读取异常 */
  }
  return Object.assign({}, DEFAULT_ACCESS);
}

function saveAccess(raw, markServerLoaded) {
  const normalized = normalizeAccess(raw);
  memoryAccess = normalized;
  if (markServerLoaded) loadedFromServer = true;
  try {
    wx.setStorageSync(STORAGE_KEY, normalized);
  } catch (e) {
    /* 忽略缓存写入异常 */
  }
  return normalized;
}

function clearAccess() {
  memoryAccess = null;
  loadedFromServer = false;
  try {
    wx.removeStorageSync(STORAGE_KEY);
  } catch (e) {
    /* 忽略 */
  }
}

function isServerLoaded() {
  return loadedFromServer;
}

function hasFeature(featureKey) {
  const access = getAccess();
  if (access.is_admin) return true;
  if (Array.isArray(featureKey)) {
    return featureKey.some((k) => access.features.indexOf(k) !== -1);
  }
  return access.features.indexOf(featureKey) !== -1;
}

function getVisibleTabs() {
  const access = getAccess();
  if (access.is_admin) return ALL_TABS.slice();
  return ALL_TABS.filter((tab) => access.features.indexOf(tab.key) !== -1);
}

function fetchAccess() {
  return request({
    url: '/me',
    method: 'GET',
    timeout: 3500,
    showError: false,
    silent401: true
  })
    .then((res) => saveAccess(res, true))
    .catch(() => getAccess());
}

function redeemAccessCode(code, opts) {
  const showError = opts && opts.showError !== undefined ? opts.showError : false;
  return request({
    url: '/access/redeem',
    method: 'POST',
    data: { code: String(code || '').trim() },
    showError
  }).then((res) => {
    const access = saveAccess(res && res.access ? res.access : res, true);
    return Object.assign({}, res, { access });
  });
}

function syncPageTabBar(page, currentPagePath) {
  if (!page || typeof page.getTabBar !== 'function') return;
  const tabBar = page.getTabBar();
  if (!tabBar) return;
  if (typeof tabBar.sync === 'function') {
    tabBar.sync(currentPagePath);
    return;
  }
  const items = getVisibleTabs();
  const visible = items.length > 1;
  const idx = items.findIndex((item) => item.pagePath === currentPagePath);
  tabBar.setData({
    items,
    visible,
    selected: idx >= 0 ? idx : 0
  });
}

/**
 * 页面级权限守卫：
 * 1. 立即同步自定义底栏（单功能自动隐藏）。
 * 2. 若当前用户不具备所需功能，自动切回其默认首页，防止分享/直链越权。
 */
function guardPage(page, requiredFeature, currentPagePath) {
  if (currentPagePath) syncPageTabBar(page, currentPagePath);

  const checkAndRedirect = () => {
    if (currentPagePath) syncPageTabBar(page, currentPagePath);
    if (!requiredFeature || hasFeature(requiredFeature)) return true;
    const target = getAccess().default_page || DEFAULT_ACCESS.default_page;
    if (target && target !== currentPagePath) {
      wx.switchTab({ url: '/' + target });
    }
    return false;
  };

  if (loadedFromServer) {
    return Promise.resolve(checkAndRedirect());
  }

  const app = getApp();
  const ready = app && app.whenAccessReady ? app.whenAccessReady() : fetchAccess();
  return ready.then(() => checkAndRedirect()).catch(() => checkAndRedirect());
}

module.exports = {
  ALL_TABS,
  DEFAULT_ACCESS,
  getAccess,
  saveAccess,
  clearAccess,
  isServerLoaded,
  hasFeature,
  getVisibleTabs,
  fetchAccess,
  redeemAccessCode,
  syncPageTabBar,
  guardPage
};
