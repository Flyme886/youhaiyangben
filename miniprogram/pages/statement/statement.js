const { request } = require('../../utils/request');
const { ensureLogin } = require('../../utils/auth');
Page({
  data: { text: '', context: '', questions: '', history: '', expanded: false, loading: false, error: '', result: null, issues: [] },
  onInput(e) { this.setData({ [e.currentTarget.dataset.field]: e.detail.value, result: null, error: '' }); },
  toggleContext() { this.setData({ expanded: !this.data.expanded }); },
  async submit() {
    if (this.data.loading) return;
    if (!this.data.text.trim()) { wx.showToast({ title: '请填写声明全文', icon: 'none' }); return; }
    this.setData({ loading: true, error: '', result: null });
    try {
      if (!await ensureLogin()) return;
      const { text, context, questions, history } = this.data;
      const result = await request({ url: '/statements/detect', method: 'POST', timeout: 55000, showError: false, data: { text, context, questions, history } });
      const issues = result.rule.concat(result.judge.findings.filter(f => f.hit));
      this.setData({ result, issues });
    } catch (e) {
      this.setData({ error: e.code === 404 ? '声明研判服务尚未部署，请稍后再试' : (e.message || '研判失败，请重试') });
    } finally { this.setData({ loading: false }); }
  }
});
