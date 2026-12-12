const { request, setToken, setOpenid, getToken } = require('./request');
const { saveAccess } = require('./access');

/** 把 wx.login 包成 Promise，失败返回 null 而不是抛错 */
function wxLoginCode() {
  return new Promise((resolve) => {
    wx.login({
      success(res) {
        resolve(res && res.code ? res.code : null);
      },
      fail(err) {
        console.warn('[auth] wx.login 失败', err);
        resolve(null);
      }
    });
  });
}

/**
 * 微信静默登录：wx.login 拿 code → 后端 code2session → 换自定义 token。
 * 小程序不展示登录页，只保留这个后台身份用于「我的任务」和创建者操作。
 */
function silentLogin(silent) {
  if (getToken()) {
    return Promise.resolve({ token: getToken(), openid: '' });
  }
  return wxLoginCode().then((code) => {
    if (!code) return null;
    return request({
      url: '/login',
      method: 'POST',
      data: { code },
      showError: false,
      silent401: true
    })
      .then((res) => {
        setToken(res.token);
        setOpenid(res.openid);
        if (res && res.access) saveAccess(res.access, true);
        return res;
      })
      .catch((err) => {
        if (silent) return null;
        throw err;
      });
  });
}

function ensureLogin() {
  if (getToken()) return Promise.resolve(true);
  const app = getApp();
  const ready = app && app.whenLoginReady ? app.whenLoginReady() : silentLogin(true);
  return ready.then((session) => {
    if (session && (session.token || getToken())) return true;
    return silentLogin(true).then((retry) => !!(retry && (retry.token || getToken())));
  });
}

module.exports = {
  silentLogin,
  ensureLogin,
  isLoggedIn: () => !!getToken()
};
