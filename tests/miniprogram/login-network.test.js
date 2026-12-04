const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const root = path.resolve(__dirname, '../../miniprogram');
function setup(mode) {
  for (const key of Object.keys(require.cache)) if (key.startsWith(root)) delete require.cache[key];
  global.wx = {
    getAccountInfoSync: () => ({miniProgram: {envVersion: 'trial'}}),
    getStorageSync: () => '', setStorageSync() {}, removeStorageSync() {}, showToast() {},
    login: ({success}) => success({code:'test-code'}),
    request: (options) => mode === 'domain'
      ? options.fail({errMsg:'request:fail url not in domain list'})
      : options.success({statusCode:401, data:{detail:'AppSecret 配置不正确'}})
  };
  return require(path.join(root, 'utils/auth'));
}
test('silent startup tolerates domain rejection; explicit login preserves actionable cause', async () => {
  const auth = setup('domain');
  assert.equal(await auth.silentLogin(true), null);
  await assert.rejects(auth.silentLogin(false), e => e.errMsg.includes('url not in domain list') && e.message.includes('服务器域名配置') && !e.message.includes('打开调试'));
});
test('login endpoint 401 preserves backend cause instead of reporting expired session', async () => {
  const auth = setup('401');
  await assert.rejects(auth.silentLogin(false), e => e.code === 401 && e.message === 'AppSecret 配置不正确');
});
test('login page releases loading and shows real failure without navigating', async () => {
  setup('domain');
  let page;
  global.Page = p => {page = p;};
  require(path.join(root, 'pages/login/login'));
  page.data = {...page.data};
  page.setData = update => Object.assign(page.data, update);
  page.onWechatLogin();
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(page.data.loading, false);
  assert.match(page.data.error, /服务器域名配置/);
});
