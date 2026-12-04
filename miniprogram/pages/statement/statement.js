const { request } = require('../../utils/request');
const { references, catalog } = require('../../utils/statement-cases');
const { ensureLogin } = require('../../utils/auth');
Page({
  data: { text: '', context: '', questions: '', history: '', expanded: false, loading: false, error: '', result: null, issues: [] },
  onInput(e) { this.setData({ [e.currentTarget.dataset.field]: e.detail.value, result: null, error: '' }); },
  async openCases(e) {
    const all=e.currentTarget.dataset.all;
    const issue=this.data.issues[e.currentTarget.dataset.index];
    if(!all && !issue)return;
    const requestId=(this._caseRequestId||0)+1;this._caseRequestId=requestId;
    this.setData({caseOpen:true,caseTitle:all?'全部声明分析资料':issue.name,caseLoading:true,caseError:'',caseGroups:[]});
    try {
      if(!this._cases){const r=await request({url:'/statements/cases',showError:false});this._cases=r.cases;}
      if(this._caseRequestId===requestId)this.setData({caseGroups:all?catalog(this._cases):references(this._cases,issue.id)});
    } catch(e){if(this._caseRequestId===requestId)this.setData({caseError:e.message||'案例加载失败，请关闭后重试'});}
    finally{if(this._caseRequestId===requestId)this.setData({caseLoading:false});}
  },
  closeCases(){this._caseRequestId=(this._caseRequestId||0)+1;this.setData({caseOpen:false});},
  stopTap(){},
  openCaseLink(e){
    const url=e.currentTarget.dataset.url;
    if(!/^https?:\/\/[^\s/]+(?:[/?#]|$)/i.test(url||'')){wx.showToast({title:'暂无有效来源链接',icon:'none'});return;}
    wx.showModal({title:'在浏览器查看来源',content:'微信小程序无法直接唤起系统浏览器。可复制地址后，切换浏览器粘贴打开。',confirmText:'复制地址',success:r=>{if(r.confirm)wx.setClipboardData({data:url});}});
  },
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
