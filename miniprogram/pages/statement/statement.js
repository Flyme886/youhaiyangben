const { detectStatement, getCases } = require('../../services/statement');
const { shouldDisableBlur } = require('../../utils/ui');

/* ---------------- 案例参考（与服务器网页版 statement.html 的逻辑一致） ---------------- */

/** 问题编号 → 案例库「问题标签」里的关键词（任一关键词被标签包含即算匹配） */
const CASE_TAG_MAP = {
  B1: ['事实要素缺失'], B2: ['只有结论'], B3: ['依据', '格式不规范'], B4: ['模糊表述'],
  D1: ['官腔套话'], D3: ['威胁', '恐吓', '傲慢'], E1: ['泄露隐私'], E3: ['没有后续', '时间表'],
  A3: ['格式不规范'], A4: ['回应迟缓'], C1: ['避重就轻', '答非所问'],
  C3: ['处理过轻', '不对称'], E2: ['程序', '只有结论', '事实要素缺失'], B5: ['矛盾'],
  C5: ['护短', '过度维护'], D2: ['冷漠', '共情'], A1: ['格式不规范', '回应迟缓'],
  A2: ['格式不规范', '落款', '日期'], C2: ['偷换概念'], C4: ['推责', '甩锅'], D4: ['傲慢', '格式不规范']
};

const REACTION_CLS = { 好: 'good', 差: 'bad', 混合: 'mixed' };
const KIND_LABEL = { full: '声明全文', excerpt: '声明摘录', no_statement: '无声明记录', report: '风险研判报告摘录' };

function findRefCases(cases, issueId) {
  const keys = CASE_TAG_MAP[issueId] || [];
  if (!keys.length) return [];
  return (cases || []).filter((c) =>
    (c['问题标签'] || []).some((tag) => keys.some((k) => String(tag).indexOf(k) !== -1))
  );
}

function normCase(c) {
  const reaction = c['反响'] || '未评价';
  return {
    id: c.id,
    reaction,
    rvCls: REACTION_CLS[reaction] || 'none',
    kindLabel: KIND_LABEL[c['资料类型']] || '',
    party: c['主体'] || '',
    event: c['事件'] || '',
    brief: c['事件简述'] || '',
    full: c['全文'] || '',
    url: c['原文URL'] || '',
    evidence: (c['反响证据'] || []).map((e) => ({
      source: e && e['来源'] ? e['来源'] : '',
      point: e && e['要点'] ? e['要点'] : '',
      url: e && e['URL'] ? e['URL'] : ''
    }))
  };
}

const VERDICT_CLS = {
  '合格': 'ok',
  '需修改': 'warn',
  '需重写': 'bad'
};

const SEV_TEXT = { high: '高', medium: '中', low: '低' };
const SEV_CLS = { high: 'bad', medium: 'warn', low: 'muted' };
const SEV_ORDER = { high: 0, medium: 1, low: 2 };

const ELEMENTS = ['时间', '地点', '人物', '经过', '结果'];

/** 从「缺：时间、人物/身份、经过」这类证据文本里，取出五个要素中被点名的那些 */
function missingElements(evidence) {
  const text = String(evidence || '');
  const m = text.match(/缺[：:]\s*([^（(\n]+)/);
  if (!m) return null;
  const list = m[1];
  const hit = {};
  let any = false;
  ELEMENTS.forEach((el) => {
    if (list.indexOf(el) !== -1) {
      hit[el] = true;
      any = true;
    }
  });
  if (!any) return null;
  return ELEMENTS.map((el) => ({ label: el, missing: !!hit[el] }));
}

function normFinding(f) {
  const elements = missingElements(f.evidence);
  let kind = 'text';
  if (elements && /要素/.test(f.name || '')) kind = 'elements';
  else if (/落款/.test(f.name || '') || /落款/.test(f.evidence || '')) kind = 'sign';

  return {
    id: f.id,
    name: f.name || '',
    evidence: f.evidence || '',
    fix: f.fix || '',
    sevText: SEV_TEXT[f.severity] || '中',
    sevCls: SEV_CLS[f.severity] || 'warn',
    order: SEV_ORDER[f.severity] === undefined ? 1 : SEV_ORDER[f.severity],
    kind,
    elements: kind === 'elements' ? elements : []
  };
}

Page({
  data: {
    nav: { top: 20, height: 32, bottom: 60 },
    noBlur: false,
    form: { text: '', title: '', context: '', questions: '', history: '' },
    extraOpen: false,
    loading: false,
    result: null,
    error: '',
    refsOpen: false,
    refs: []
  },

  onLoad() {
    this.setData({
      nav: getApp().navMetrics(),
      noBlur: shouldDisableBlur()
    });
    this._cases = [];
    this._casesPromise = null;
    this.loadCases();
  },

  /* ---------------- 案例库 ---------------- */

  /** 只拉一次；失败时清掉 promise，下次点「查看案例」会再试 */
  loadCases() {
    if (this._casesPromise) return this._casesPromise;
    const app = getApp();
    const ready = app && app.whenLoginReady ? app.whenLoginReady() : Promise.resolve(null);
    this._casesPromise = ready
      .then(() => getCases())
      .then((res) => {
        this._cases = (res && res.cases) || [];
        if (this.data.result) this.setData({ 'result.findings': this.withRefs(this._findings || []) });
        return this._cases;
      })
      .catch((err) => {
        this._casesPromise = null;
        throw err;
      });
    return this._casesPromise;
  },

  /** 给每条问题标上可对照的案例数 */
  withRefs(findings) {
    return findings.map((f) => Object.assign({}, f, {
      refCount: findRefCases(this._cases, f.id).length
    }));
  },

  onOpenRefs(e) {
    const id = e.currentTarget.dataset.id;
    const finding = (this._findings || []).find((f) => f.id === id);
    if (!finding || !CASE_TAG_MAP[id]) return;

    const open = () => {
      const refs = findRefCases(this._cases, id).map(normCase);
      if (!refs.length) {
        wx.showToast({ title: '这类问题还没有收录案例', icon: 'none' });
        return;
      }
      this.setData({ refsOpen: true, refs });
    };

    if (this._casesPromise && this._cases.length) {
      open();
      return;
    }
    wx.showLoading({ title: '加载案例', mask: true });
    this.loadCases()
      .then(() => {
        wx.hideLoading();
        open();
      })
      .catch(() => {
        wx.hideLoading();
        wx.showToast({ title: '案例库加载失败，请稍后重试', icon: 'none' });
      });
  },

  onCloseRefs() {
    this.setData({ refsOpen: false });
  },

  onCopyUrl(e) {
    const url = e.currentTarget.dataset.url;
    if (!url) {
      wx.showToast({ title: '这条没有原文链接', icon: 'none' });
      return;
    }
    wx.setClipboardData({ data: url });
  },

  noop() {},

  onShow() {
    if (typeof this.getTabBar !== 'function') return;
    const tabBar = this.getTabBar();
    if (tabBar) tabBar.setData({ selected: 1 });
  },

  onInput(e) {
    this.setData({ ['form.' + e.currentTarget.dataset.field]: e.detail.value });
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
        const overall = (res.verdict && res.verdict.overall) || '';
        const ruleFindings = (res.rule || []).map(normFinding);
        const judgeFindings = ((res.judge && res.judge.findings) || [])
          .filter((f) => f.hit)
          .map(normFinding);

        const findings = ruleFindings.concat(judgeFindings)
          .sort((a, b) => a.order - b.order);
        this._findings = findings;

        this.setData({
          loading: false,
          result: {
            verdictLabel: overall || '已研判',
            verdictCls: VERDICT_CLS[overall] || 'ok',
            problemCount: findings.length,
            hasProblems: findings.length > 0,
            ruleCount: ruleFindings.length,
            findings: this.withRefs(findings)
          }
        });
      })
      .catch((err) => {
        this.setData({
          loading: false,
          error: (err && err.message) || '研判未完成，请稍后重试'
        });
      });
  },

  /* ---------------- 转发截图：结果画进 canvas，再调起系统图片分享 ---------------- */

  onShareShot() {
    if (!this.data.result) return;
    wx.showLoading({ title: '生成中', mask: true });
    wx.createSelectorQuery()
      .in(this)
      .select('#shot')
      .fields({ node: true, size: true })
      .exec((res) => {
        const node = res && res[0] && res[0].node;
        if (!node) {
          wx.hideLoading();
          wx.showToast({ title: '当前环境不支持转发', icon: 'none' });
          return;
        }
        try {
          this._paintThenShare(node);
        } catch (e) {
          wx.hideLoading();
          wx.showToast({ title: '生成失败，请重试', icon: 'none' });
        }
      });
  },

  _paintThenShare(canvas) {
    const W = 750;
    const PAD = 48;
    const result = this.data.result;
    const dpr = Math.min(2, (wx.getSystemInfoSync().pixelRatio || 2));
    const ctx = canvas.getContext('2d');

    canvas.width = W * dpr;
    canvas.height = 1800 * dpr;
    ctx.scale(dpr, dpr);
    ctx.textBaseline = 'top';

    const wrap = (text, maxWidth, font) => {
      ctx.font = font;
      const lines = [];
      let line = '';
      String(text || '').split('\n').forEach((para) => {
        for (let i = 0; i < para.length; i += 1) {
          const ch = para[i];
          if (ctx.measureText(line + ch).width > maxWidth && line) {
            lines.push(line);
            line = ch;
          } else {
            line += ch;
          }
        }
        if (line) {
          lines.push(line);
          line = '';
        }
      });
      if (line) lines.push(line);
      return lines;
    };

    const verdictColor = { ok: '#151A26', warn: '#9A5208', bad: '#B42318' }[result.verdictCls] || '#151A26';

    ctx.fillStyle = '#F4F5F9';
    ctx.fillRect(0, 0, W, 24);
    ctx.fillStyle = '#FFFFFF';
    ctx.fillRect(0, 24, W, 1800 - 24);

    let y = 64;
    ctx.fillStyle = '#151A26';
    ctx.font = '600 30px "PingFang SC", sans-serif';
    ctx.fillText('声明研判', PAD, y);
    y += 56;

    ctx.font = '700 52px "PingFang SC", sans-serif';
    ctx.fillStyle = verdictColor;
    ctx.fillText(result.verdictLabel, PAD, y);
    const verdictWidth = ctx.measureText(result.verdictLabel).width;
    ctx.font = '400 26px "PingFang SC", sans-serif';
    ctx.fillStyle = '#5A6070';
    ctx.fillText(result.problemCount + ' 项问题', PAD + verdictWidth + 20, y + 16);
    y += 64;

    const divider = () => {
      ctx.fillStyle = 'rgba(21,26,38,0.08)';
      ctx.fillRect(PAD, y, W - PAD * 2, 1);
      y += 28;
    };

    result.findings.forEach((f) => {
      divider();
      const badgeColor = { 高: '#B42318', 中: '#9A5208', 低: '#6B7080' }[f.sevText] || '#6B7080';
      const badgeBg = {
        高: 'rgba(180,35,24,0.10)',
        中: 'rgba(217,130,43,0.14)',
        低: 'rgba(21,26,38,0.05)'
      }[f.sevText] || 'rgba(21,26,38,0.05)';

      ctx.fillStyle = badgeBg;
      this._roundRect(ctx, PAD, y, 48, 48, 16);
      ctx.fill();
      ctx.fillStyle = badgeColor;
      ctx.font = '700 24px "PingFang SC", sans-serif';
      ctx.fillText(f.sevText, PAD + 16, y + 12);

      const textLeft = PAD + 68;
      const textWidth = W - textLeft - PAD;

      ctx.fillStyle = '#151A26';
      ctx.font = '600 30px "PingFang SC", sans-serif';
      wrap(f.name, textWidth, '600 30px "PingFang SC", sans-serif').forEach((line) => {
        ctx.fillText(line, textLeft, y);
        y += 44;
      });

      ctx.fillStyle = '#5A6070';
      ctx.font = '400 26px "PingFang SC", sans-serif';
      wrap(f.evidence, textWidth, '400 26px "PingFang SC", sans-serif').forEach((line) => {
        ctx.fillText(line, textLeft, y);
        y += 38;
      });
      y += 12;

      const adviceWidth = textWidth;
      const fixLines = wrap(f.fix, adviceWidth - 48, '400 26px "PingFang SC", sans-serif');
      const boxHeight = 52 + fixLines.length * 38 + 20;
      ctx.fillStyle = '#F7F8FB';
      this._roundRect(ctx, textLeft, y, adviceWidth, boxHeight, 24);
      ctx.fill();

      ctx.fillStyle = '#3B4FD8';
      ctx.font = '600 24px "PingFang SC", sans-serif';
      ctx.fillText('修改建议', textLeft + 24, y + 16);

      let ay = y + 52;
      ctx.fillStyle = '#151A26';
      ctx.font = '400 26px "PingFang SC", sans-serif';
      fixLines.forEach((line) => {
        ctx.fillText(line, textLeft + 24, ay);
        ay += 38;
      });
      y += boxHeight + 24;
    });

    y += 16;
    ctx.fillStyle = '#9096A6';
    ctx.font = '400 22px "PingFang SC", sans-serif';
    ctx.fillText('舆见 · 声明研判', PAD, y);
    y += 56;

    const height = Math.min(1800, y);
    wx.canvasToTempFilePath({
      canvas,
      x: 0,
      y: 0,
      width: W,
      height,
      destWidth: W * dpr,
      destHeight: height * dpr,
      success: (res) => {
        wx.hideLoading();
        this._shareImage(res.tempFilePath);
      },
      fail: () => {
        wx.hideLoading();
        wx.showToast({ title: '生成失败，请重试', icon: 'none' });
      }
    });
  },

  _roundRect(ctx, x, y, w, h, r) {
    ctx.beginPath();
    ctx.moveTo(x + r, y);
    ctx.arcTo(x + w, y, x + w, y + h, r);
    ctx.arcTo(x + w, y + h, x, y + h, r);
    ctx.arcTo(x, y + h, x, y, r);
    ctx.arcTo(x, y, x + w, y, r);
    ctx.closePath();
  },

  _shareImage(path) {
    if (wx.showShareImageMenu) {
      wx.showShareImageMenu({
        path,
        fail: () => wx.previewImage({ urls: [path] })
      });
      return;
    }
    wx.previewImage({ urls: [path] });
  }
});
