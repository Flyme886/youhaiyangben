const { fallbackDraft } = require('../../utils/statement-fallback');
const { draftText, draftIssues } = require('../../utils/statement-draft');
const { request } = require('../../utils/request');
const { detectStatement, getCases } = require('../../services/statement');
const { shouldDisableBlur } = require('../../utils/ui');

/* ---------------- 案例参考（与服务器网页版 statement.html 的逻辑一致） ---------------- */

const { references, catalog } = require('../../utils/statement-cases');

function flattenCases(groups) {
  return groups.reduce((all, group) => all.concat(group.items.map((c) => ({
    id: c.id, reaction: c.rating || '未评价',
    rvCls: ({ 好: 'good', 差: 'bad', 混合: 'mixed' })[c.rating] || 'none',
    kindLabel: c.contentLabel, groupLabel: group.title, sourceFile: c.sourceFile,
    party: c.subject, event: c.event, brief: c.summary,
    full: c.fullText, url: c.url, evidence: c.evidence
  }))), []);
}

function findRefCases(cases, issueId) {
  return flattenCases(references(cases, issueId));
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

function eventContext(event) {
  if (!event) return '';
  // Keep the full selected snapshot in page state; send a bounded, labelled excerpt.
  return '关联监测材料（未经独立核实；以下为节选，完整快照保留在事件卡片）：\n' +
    String(event.title || '').slice(0, 200) + '\n' +
    String(event.date_evidence || '').slice(0, 300) + '\n' +
    String(event.summary || '').slice(0, 1500) + '\n来源：' +
    (event.sources || []).slice(0, 3).map(s => String(s.url || '').slice(0, 300)).join('\n');
}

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
    extraOpen: false, materialsOpen: false, previewOpen: false,
    specializedOpen: false, draftPreview: '', draftIssues: [], templateMatches: null, templateError: '', draft: null, draftBusy: false, draftStale: false, classification: null, classificationBusy: false, classificationError: '', rawInput: '', intakeBusy: false, intakeMessage: '', candidates: [], eventMessage: '', selectedEvent: null, unknowns: '', intakeStatus: 'idle', analysisStarted: false, workspaceMessage: '',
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
    this.loadCases().catch(() => {});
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
    if (!finding) return;

    const open = () => {
      const refs = findRefCases(this._cases, id);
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

  onOpenAllRefs() {
    this.loadCases().then((cases) => {
      this.setData({ refsOpen: true, refs: flattenCases(catalog(cases)) });
    }).catch(() => wx.showToast({ title: '案例库加载失败，请稍后重试', icon: 'none' }));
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

  async onGenerateTemplate(e) {
    if (this.data.draftBusy || !this.data.classification) return;
    if (this.data.draft) {
      const choice = await new Promise(resolve => wx.showModal({title:'替换当前草稿？', content:'生成新模板会替换当前编辑内容，请先复制保留。', success:resolve, fail:()=>resolve({confirm:false})}));
      if (!choice.confirm) return;
    }
    if (!this.data.classification) return;
    const version = this._classificationVersion;
    this.setData({draftBusy:true, templateError:''});
    try {
      const draft = await request({url:'/statements/template-draft', method:'POST', data:{text:this._classificationMaterial, classification:this.data.classification, template_id:e.currentTarget.dataset.id}, showError:false});
      if (version === this._classificationVersion) { this.setData({draft, draftStale:false}); this.refreshDraft(); }
    } catch (err) {
      if (version === this._classificationVersion) this.setData({templateError:err.code === 404 ? '暂时无法生成草稿，请稍后重试。' : (err.message || '模板生成失败')});
    } finally {
      if (version === this._classificationVersion) this.setData({draftBusy:false});
    }
  },

  onToggleMaterials() {
    this.setData({materialsOpen: !this.data.materialsOpen});
  },

  onTogglePreview() {
    this.setData({previewOpen: !this.data.previewOpen});
  },

  onToggleSpecialized() {
    this.setData({specializedOpen: !this.data.specializedOpen});
  },

  refreshDraft() {
    this.setData({draftPreview:draftText(this.data.draft), draftIssues:draftIssues(this.data.draft, this.data.draftStale)});
  },

  onDraftInput(e) {
    const field = e.currentTarget.dataset.field;
    if (['title','signature','date'].includes(field)) this.setData({['draft.'+field]:e.detail.value});
    else this.setData({['draft.paragraphs['+e.currentTarget.dataset.index+'].text']:e.detail.value});
    this._reviewVersion = (this._reviewVersion || 0) + 1;
    this.setData({result:null, loading:false});
    this.refreshDraft();
  },

  onToggleDraftParagraph(e) {
    const index = Number(e.currentTarget.dataset.index);
    const paragraph = this.data.draft && this.data.draft.paragraphs[index];
    if (!paragraph || paragraph.necessity === '必需') return;
    this.setData({['draft.paragraphs['+index+'].omitted']:!paragraph.omitted, result:null, loading:false});
    this._reviewVersion = (this._reviewVersion || 0) + 1;
    this.refreshDraft();
  },

  onCopyWorkingDraft() {
    if (this.data.draft) wx.setClipboardData({data:draftText(this.data.draft)});
  },

  onCopyDraft() {
    this.refreshDraft();
    if (this.data.draftIssues.length) {
      wx.showToast({title:'请先完成草稿下方的待补充项',icon:'none'}); return;
    }
    wx.setClipboardData({data:this.data.draftPreview});
  },

  onReviewDraft() {
    this.refreshDraft();
    if (this.data.draftIssues.length) {
      wx.showToast({title:'请先补齐内容并核对模板',icon:'none'}); return;
    }
    if (this.data.draftPreview.length > 20000) {
      this.setData({error:'草稿超过20000字，请精简后检查。'}); return;
    }
    this.setData({'form.text':this.data.draftPreview, 'form.title':this.data.draft.title, loading:false});
    return this.onDetect();
  },

  invalidateClassification() {
    this._classificationVersion = (this._classificationVersion || 0) + 1;
    this.setData({classification: null, classificationBusy: false, classificationError: '', templateMatches: null, templateError: '', draftStale: !!this.data.draft, draftBusy: false});
    if (this.data.draft) this.refreshDraft();
  },

  async onClassify() {
    if (this.data.classificationBusy) return;
    const form = this.data.form;
    const text = [form.text, form.context, form.questions, form.history].filter(Boolean).join('\n') || this.data.rawInput;
    const material = text + '\n' + eventContext(this.data.selectedEvent);
    this.invalidateClassification();
    if (!material.trim()) return;
    if (material.length > 20000) {
      this.setData({classificationError: '分类材料超过20000字，请精简材料；未截断或丢弃来源。'});
      return;
    }
    const version = this._classificationVersion;
    this.setData({classificationBusy: true});
    try {
      const result = await request({url:'/statements/classify', method:'POST', data:{text:material}, timeout:90000, showError:false});
      if (version !== this._classificationVersion) return;
      if (!result.available) this.setData({classificationError:result.message || '分类暂不可用，可重新分类。'});
      else {
        this.setData({classification:result});
        if (this.data.draft && this.data.draft.template_id === 'ORIGINAL') { this.setData({draftStale:false}); this.refreshDraft(); }
        this._classificationMaterial = material;
        try {
          const matches = await request({url:'/statements/template-candidates', method:'POST', data:{text:material, classification:result}, showError:false});
          if (version === this._classificationVersion) {
            this.setData({templateMatches:matches});
            if (!this.data.draft && matches.recommended_template_id) await this.onGenerateTemplate({currentTarget:{dataset:{id:matches.recommended_template_id}}});
          }
        } catch (err) {
          if (version === this._classificationVersion) this.setData({templateError:err.code === 404 ? '暂时无法推荐写法，可先编辑草稿，稍后重试。' : (err.message || '模板匹配失败，请重新分类。')});
        }
      }
    } catch (e) {
      if (version === this._classificationVersion) this.setData({classificationError:e.code === 404 ? '暂时无法识别事件类型，可先编辑草稿，稍后重试。' : (e.message || '分类失败，请重试。')});
    } finally {
      if (version === this._classificationVersion) {
        this.setData({classificationBusy:false});
        if (!this.data.draft) { this.setData({draft:fallbackDraft(), draftStale:false}); this.refreshDraft(); }
      }
    }
  },

  onRawInput(e) {
    this.invalidateClassification();
    clearTimeout(this._problemTimer);
    this._reviewVersion = (this._reviewVersion || 0) + 1;
    this._intakeVersion = (this._intakeVersion || 0) + 1;
    this.setData({ analysisStarted: false, intakeBusy: false, loading: false, error: '', intakeMessage: '', eventMessage: '', unknowns: '', workspaceMessage: '', rawInput: e.detail.value, candidates: [], selectedEvent: null, result: null, extraOpen: false, form: { text: '', title: '', context: '', questions: '', history: '' } });
  },

  async onPrepare() {
    const text = this.data.rawInput.trim();
    if (this.data.intakeBusy || this.data.loading) return;
    if (!text) { this.setData({error: '请先输入声明或事件背景'}); return; }
    this.invalidateClassification();
    this._reviewVersion = (this._reviewVersion || 0) + 1;
    clearTimeout(this._problemTimer);
    this._eventToken = (this._eventToken || 0) + 1;
    const version = this._intakeVersion = (this._intakeVersion || 0) + 1;
    this.setData({ form: {text: '', title: '', context: '', questions: '', history: ''}, unknowns: '', intakeMessage: '', intakeStatus: 'loading', analysisStarted: true, error: '', workspaceMessage: '', intakeBusy: true, selectedEvent: null, candidates: [], result: null, eventMessage: '正在查找相关事件…' });
    const current = () => version === (this._intakeVersion || 0);
    const intakeTask = request({url: '/statements/intake', method: 'POST', data: {text}, timeout: 90000, showError: false})
        .then(r => { if (current()) this.setData({ extraOpen: true, intakeStatus: r.available === false ? 'failed' : 'ready', intakeMessage: r.message, unknowns: r.unknowns, 'form.text': r.statement, 'form.context': r.background, 'form.questions': r.questions }); })
        .catch(e => { if (current()) this.setData({extraOpen: true, intakeStatus: 'failed', intakeMessage: e.code === 404 ? '当前服务器尚未提供材料分析接口，分析未完成。原始输入已保留。' : '材料分析失败：' + (e.message || '请稍后重试'), 'form.context': text}); });
    // Optional retrieval never gates classification or template availability.
    this._eventSearchTask = request({url: '/statements/event-candidates', method: 'POST', data: {text}, timeout: 60000, showError: false})
        .then(r => { if (current()) this.setData({candidates: r.candidates, eventMessage: (r.candidates || []).length ? '找到可能相关的事件，可选择补充背景。' : '未找到相关事件，可继续编辑。'}); })
        .catch(e => { if (current()) this.setData({eventMessage: '暂时无法查找相关事件，可继续编辑。'}); });
    await intakeTask;
    if (!current()) return;
    this.setData({intakeBusy: false});
    if (current() && !this.data.draft && this.data.form.text.trim()) {
      // Keep the user's existing text as the single editing surface, never replace it with empty slots.
      this.setData({draft:{template_id:'ORIGINAL', template_name:'现有声明', title:this.data.form.title || '', signature:'', date:'',
        paragraphs:[{id:'ORIGINAL:1',name:'正文',necessity:'必需',text:this.data.form.text}]}, draftStale:false});
      this.refreshDraft();
    }
    if (current()) { await this.onClassify(); if (current()) await this.onDetect(); }
  },

  async onSelectEvent(e) {
    const version = this._intakeVersion || 0;
    const token = this._eventToken = (this._eventToken || 0) + 1;
    try {
      const candidate = this.data.candidates.find(c => String(c.id) === String(e.currentTarget.dataset.id));
      if (!candidate) return;
      // Freeze precisely the candidate the user saw; later refreshes must not alter its evidence.
      const event = JSON.parse(JSON.stringify(candidate));
      if (version === (this._intakeVersion || 0) && token === this._eventToken) {
        this.setData({selectedEvent: event});
        this.scheduleProblems();
      }
    } catch (err) { this.setData({eventMessage: err.message || '读取事件失败'}); }
  },

  onClearEvent() {
    this._eventToken = (this._eventToken || 0) + 1;
    this.setData({selectedEvent: null});
    this.scheduleProblems();
  },

  onInput(e) {
    this.setData({ ['form.' + e.currentTarget.dataset.field]: e.detail.value });
    this.scheduleProblems();
  },

  onToggleExtra() {
    this.setData({ extraOpen: !this.data.extraOpen });
  },

  scheduleProblems() {
    this.invalidateClassification();
    clearTimeout(this._problemTimer);
    this._reviewVersion = (this._reviewVersion || 0) + 1;
    this.setData({result: null, loading: false, error: ''});
    if (this.data.analysisStarted && !this.data.intakeBusy) {
      this._problemTimer = setTimeout(async () => { await this.onClassify(); await this.onDetect(); }, 900);
    }
  },

  onUnload() {
    this.invalidateClassification();
    clearTimeout(this._problemTimer);
    this._reviewVersion = (this._reviewVersion || 0) + 1;
    this._intakeVersion = (this._intakeVersion || 0) + 1;
  },

  onDetect() {
    const { form, loading } = this.data;
    if (loading) return;
    const version = this._reviewVersion = (this._reviewVersion || 0) + 1;
    if (!form.text.trim()) {
      this.setData({ result: null, workspaceMessage: this.data.intakeStatus === 'failed' ? '自动整理暂不可用，已保留输入并继续提供模板骨架；请按实际情况补充。' : '材料已整理，可在下方选择推荐的大类基础模板，填写后检查草稿。' });
      return;
    }
    const context = [form.context, eventContext(this.data.selectedEvent)].filter(Boolean).join('\n');
    if (context.length > 5000 || form.questions.length > 3000) {
      this.setData({error: '背景及关联材料超过检测接口容量，请精简背景或取消关联后继续；原始材料仍保留。'});
      return;
    }
    this.setData({ loading: true, workspaceMessage: '', error: '', result: null });

    return detectStatement(Object.assign({}, form, {
      context
    }))
      .then((res) => {
        if (version !== this._reviewVersion) return;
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
            verdictLabel: res.judge && res.judge.available === false ? '仅完成规则检查' : (overall || '已分析'),
            verdictCls: VERDICT_CLS[overall] || 'ok',
            problemCount: findings.length,
            hasProblems: findings.length > 0,
            ruleCount: ruleFindings.length,
            findings: this.withRefs(findings)
          }
        });
      })
      .catch((err) => {
        if (version !== this._reviewVersion) return;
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
