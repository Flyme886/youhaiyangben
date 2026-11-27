const { detectStatement } = require('../../services/statement');

const VERDICT_MAP = {
  '合格': { cls: 'ok', label: '合格' },
  '需修改': { cls: 'warn', label: '需修改' },
  '需重写': { cls: 'bad', label: '需重写' }
};

const SEV_LABEL = { high: '高', medium: '中', low: '低' };

Page({
  data: {
    nav: { top: 20, height: 32, bottom: 60 },
    form: { text: '', title: '', context: '', questions: '', history: '' },
    extraOpen: false,
    loading: false,
    result: null,
    error: ''
  },

  onLoad() {
    this.setData({ nav: getApp().navMetrics() });
  },

  onInput(e) {
    const field = e.currentTarget.dataset.field;
    this.setData({ ['form.' + field]: e.detail.value });
  },

  onToggleExtra() {
    this.setData({ extraOpen: !this.data.extraOpen });
  },

  onDetect() {
    const { form, loading } = this.data;
    if (loading) return;
    if (!form.text.trim()) {
      this.setData({ error: '请先粘贴声明全文' });
      return;
    }
    this.setData({ loading: true, error: '', result: null });
    detectStatement(form)
      .then((res) => {
        const verdict = VERDICT_MAP[res.verdict && res.verdict.overall] || { cls: 'warn', label: '未知' };
        const ruleFindings = (res.rule || []).map((f) => this._norm(f));
        const judgeFindings = ((res.judge && res.judge.findings) || [])
          .filter((f) => f.hit)
          .map((f) => this._norm(f));
        this.setData({
          result: { verdict, ruleFindings, judgeFindings },
          loading: false
        });
      })
      .catch((err) => {
        this.setData({
          loading: false,
          error: (err && err.message) || '研判未完成，请稍后重试'
        });
      });
  },

  /** 统一 finding 展示字段 */
  _norm(f) {
    return {
      id: f.id,
      name: f.name,
      severity: SEV_LABEL[f.severity] || f.severity,
      sevCls: f.severity === 'high' ? 'bad' : (f.severity === 'medium' ? 'warn' : 'muted'),
      veto: !!f.veto,
      evidence: f.evidence,
      fix: f.fix
    };
  }
});
