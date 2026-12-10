const {request}=require('../../utils/request');
const {applyEdit,slots,remainingIssues,manualChange}=require('../../utils/statement-edit');
const {references,catalog}=require('../../utils/statement-cases');
const EXAMPLE='（虚构体验材料）学校准备说明北校区第三大门临时关闭的情况，同学们关心何时开放、哪些人员可以通行。目前尚未提供日期和通行安排。';
const GUIDE='直接在正文补充和修改，系统会结合最新信息核对。';
const HINT='补充此次事件的已确认进展、影响范围或后续安排。';
function newId(){return 'xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx'.replace(/x/g,()=>Math.floor(Math.random()*16).toString(16));}
function historyLabel(ts){const d=new Date(ts*1000);return (d.getMonth()+1)+'月'+d.getDate()+'日';}
Component({
 data:{leaving:false,refsLoading:false,category:'unknown',category_name:'',memory:[],remembered:[],review:{},decisions:{},text:'',started:false,busy:false,error:'',message:'',issues:[],active:null,issueIndex:0,supplement:'',material:'',manual_edits:[],candidates:[],selected:null,pendingEvent:null,slots:[],nextSlot:null,fillValue:'',focus:false,selectionStart:-1,selectionEnd:-1,canUndo:false,guide:GUIDE,followup_hint:HINT,saveState:'',history:[],historyError:'',demoMode:false,refsOpen:false,refs:[],refsTitle:'',refError:''},
 lifetimes:{
  attached(){this._revisions={};this._savedBodies={};this._saveChain=Promise.resolve();this._editBase='';this._docId=newId();this._alive=true;const old=wx.getStorageSync('statement-c4-workspace');if(old&&old.text&&!/虚构/.test((old.material||'')+old.text))this._legacy=old;this.loadHistory();},
  detached(){this.commitManual();this.persist(true);this._alive=false;clearTimeout(this._reviewTimer);clearTimeout(this._saveTimer);this._requestId=(this._requestId||0)+1;}
 },
 methods:{
  noop(){},
  refreshSlots(){const list=slots(this.data.text);this.setData({slots:list,nextSlot:list[0]||null,fillValue:''});},
  commitManual(){if(!this.data.started){this._editBase=this.data.text;return;}const change=manualChange(this._editBase||'',this.data.text);if(change){const edits=this.data.manual_edits.concat(change);this.setData({manual_edits:edits});}this._editBase=this.data.text;},
  keepIssues(text){return this.data.issues.filter(x=>x.before&&text.indexOf(x.before)>=0&&text.indexOf(x.before)===text.lastIndexOf(x.before));},
  updateMemory(facts){
   const ledger=(this.data.memory||[]).map(x=>Object.assign({},x));
   facts.forEach(f=>{const current=ledger.find(x=>x.status==='current'&&x.label===f.label&&x.value===f.value&&x.quote===f.quote);if(current)return;ledger.forEach(x=>{if(x.label===f.label&&x.status==='current')x.status='superseded';});ledger.push(Object.assign({},f,{status:'current'}));});
   this.setData({memory:ledger.slice(-100),remembered:facts});
  },
  factKey(){return JSON.stringify([this.data.material,this.data.manual_edits,this.data.selected]);},
  showIssues(issues){const context=this.factKey();issues=issues.filter(x=>this.data.decisions[x.id]!==context);this.setData({issues,issueIndex:0,active:issues[0]||null});this._reviewText=this.data.text;},
  changed(text){this._requestId=(this._requestId||0)+1;this._undo=null;const issues=this.keepIssues(text);this.setData({text,issues,active:issues[0]||null,issueIndex:0,canUndo:false,busy:false,message:'',error:''});this._reviewText=text;this.refreshSlots();this.persist();this.scheduleReview();},
  onText(e){this.changed(e.detail.value);},
  onTextBlur(){this.commitManual();this.persist();},
  onSupplement(e){this._requestId=(this._requestId||0)+1;this.setData({supplement:e.detail.value,busy:false,message:'',issues:[],active:null});this.persist();this.scheduleReview();},
  onFillValue(e){this.setData({fillValue:e.detail.value});},
  fill(){const slot=this.data.nextSlot,value=this.data.fillValue.trim();if(!slot||!value)return;this.changed(this.data.text.slice(0,slot.start)+value+this.data.text.slice(slot.end));this.commitManual();},
  demo(){if(this.data.text)return;this.setData({text:EXAMPLE,demoMode:true,message:''});this._editBase=EXAMPLE;wx.showToast({title:'示例仅供体验，不保存历史',icon:'none'});},
  scheduleReview(){clearTimeout(this._reviewTimer);if(this.data.started)this._reviewTimer=setTimeout(()=>this.run(true),2200);},
  async run(background){
   clearTimeout(this._reviewTimer);if(!this.data.text.trim())return;if(this._inFlight){this._pendingReview=true;return;}this.commitManual();
   const started=this.data.started,text=this.data.text;
   const material=started?[this.data.material,this.data.supplement?'用户新增确认材料：\n'+this.data.supplement:''].filter(Boolean).join('\n\n'):text;
   if(material.length>20000||this.data.manual_edits.length>100){this.setData({error:'材料已超出单份声明容量，请精简后继续。'});return;}
   const payload={category_hint:this.data.category,action:started?'check':'prepare',material,document:started?text:'',manual_edits:this.data.manual_edits,event_leads:this.data.selected?JSON.stringify(this.data.selected).slice(0,6000):''};
   const key=JSON.stringify(payload);if(key===this._lastChecked){return;}
   const id=this._requestId=(this._requestId||0)+1;
   this.setData({busy:true,error:'',message:started?'后台核对中，可以继续编辑。':'正在匹配写法并填入已知信息…'});
   if(!started)this.search(material);
   // One review combines rule signals and contextual model judgement on the server.
   this._inFlight=true;
   try{
    const r=await request({url:'/statements/workspace',method:'POST',timeout:150000,showError:false,data:Object.assign({},payload,{previous_issues:this.data.review.issues||[]})});
    if(id!==this._requestId)return;
    if(!r.available)throw new Error(r.message);
    if(!r.document){this.setData({message:r.message||'请补充具体事件和希望回应的问题。'});return;}
    this.setData({category:r.category||'unknown',category_name:r.category_name||'',text:r.document,material,started:true,supplement:'',remembered:r.remembered||[],review:{key,issues:r.issues||[],snapshot:r.snapshot,complete:r.complete},followup_hint:r.followup_hint||HINT,message:r.complete===false?(r.message||'部分内容尚未核对完成。'):(r.issues.length?'':'本轮核对完成，未发现新的修改建议。')});
    this.updateMemory(r.remembered||[]);this._editBase=r.document;this.showIssues(r.issues||[]);this.refreshSlots();
    // Same material + same document is cached; adopting suggestions doesn't trigger another request.
    const reviewKey=JSON.stringify(Object.assign({},payload,{category_hint:r.category||'unknown',action:'check',material,document:r.document}));this._lastChecked=r.complete===false?'':reviewKey;this.setData({review:Object.assign({},this.data.review,{key:reviewKey,document:r.document,context:this.factKey()})});this.persist();
   }catch(e){if(id===this._requestId)this.setData({error:e.code===404?'编辑服务尚未就绪，请稍后重试。':e.message||'本次未完成，文字已保留。',message:''});}
   finally{this._inFlight=false;if(id===this._requestId)this.setData({busy:false});if(this._pendingReview&&this._alive){this._pendingReview=false;this._reviewTimer=setTimeout(()=>this.run(true),400);}}
  },
  async search(text){const id=this._searchId=(this._searchId||0)+1;try{const r=await request({url:'/statements/event-candidates',method:'POST',data:{text},timeout:60000,showError:false});if(id===this._searchId)this.setData({candidates:r.candidates||[]});}catch(e){}},
  showEvent(){this.setData({pendingEvent:this.data.candidates[0]||null});},
  useEvent(){this._requestId=(this._requestId||0)+1;this.setData({selected:this.data.pendingEvent,pendingEvent:null,candidates:[],busy:false,message:'已关联线索，系统将提示需核实的信息。'});this.persist();this.scheduleReview();},
  skipEvent(){this.setData({candidates:this.data.candidates.slice(1),pendingEvent:null});},
  dismissEvent(){this.setData({pendingEvent:null});},
  clearEvent(){this._requestId=(this._requestId||0)+1;this.setData({selected:null,busy:false});this.persist();this.scheduleReview();},
  locate(){const a=this.data.active;if(!a||!a.before)return;const start=this.data.text.indexOf(a.before);this.setData({focus:false});this.setData({focus:true,selectionStart:start,selectionEnd:start+a.before.length});},
  apply(){
   const a=this.data.active;if(!a||a.kind==='question')return;
   if(this._reviewText!==this.data.text){this.setData({error:'这处文字已变化，正在核对新内容。'});this.scheduleReview();return;}
   try{clearTimeout(this._reviewTimer);this._requestId=(this._requestId||0)+1;
    const before=this.data.text,after=applyEdit(before,a);this._undo={before,after,issues:this.data.issues,review:this.data.review,decisions:this.data.decisions};
    const rest=remainingIssues(this.data.issues,a,after);
    this.setData({text:after,canUndo:true,busy:false,message:rest.length?'':'本轮建议已处理，可继续编辑。'});this._editBase=after;this.setData({decisions:Object.assign({},this.data.decisions,{[a.id]:this.factKey()}),review:Object.assign({},this.data.review,{document:after,issues:rest,key:'',complete:false})});this.showIssues(rest);this.refreshSlots();this.persist();
   }catch(e){this.setData({error:e.message});}
  },
  next(){const a=this.data.active;if(a){this.setData({decisions:Object.assign({},this.data.decisions,{[a.id]:this.factKey()})});this.showIssues(this.data.issues.filter(x=>x.id!==a.id));this.persist();}},
  undo(){if(this._undo&&this.data.text===this._undo.after){const u=this._undo;this._requestId=(this._requestId||0)+1;this.setData({text:u.before,review:u.review,decisions:u.decisions,canUndo:false,busy:false,message:''});this._editBase=u.before;this.showIssues(u.issues);this._undo=null;this.refreshSlots();this.persist();}},
  copy(){const copy=()=>wx.setClipboardData({data:this.data.text,fail:()=>this.setData({error:'复制未完成，请重试或长按正文复制。'})});if(this.data.slots.length)wx.showModal({title:'正文还有待填项',content:'可先复制工作稿；发布前请补齐正文中的【待填项】。',confirmText:'复制草稿',success:r=>{if(r.confirm)copy();},fail:()=>this.setData({error:'复制提示未能打开，请重试。'})});else copy();},
  body(){return {category:this.data.category,category_name:this.data.category_name,memory:this.data.memory,remembered:this.data.remembered,review:this.data.review,decisions:this.data.decisions,text:this.data.text,material:this.data.material,supplement:this.data.supplement,manual_edits:this.data.manual_edits,started:this.data.started,selected:this.data.selected,followup_hint:this.data.followup_hint};},
  persist(immediate){clearTimeout(this._saveTimer);if(this.data.demoMode||!this.data.text.trim())return;const save=()=>{this.commitManual();this.enqueueSave(this._docId,this.body());};if(immediate)save();else this._saveTimer=setTimeout(save,650);},
  enqueueSave(id,body){
   if(this._saveBlocked&&this._saveBlocked[id])return;
   this._saveChain=(this._saveChain||Promise.resolve()).then(async()=>{
    const encoded=JSON.stringify(body);if(this._savedBodies[id]===encoded)return true;
    if(this._alive&&this._docId===id)this.setData({saveState:'正在保存…'});
    try{const r=await request({url:'/statements/history',method:'PUT',showError:false,data:{id,revision:this._revisions[id]||0,body}});this._revisions[id]=r.revision;this._savedBodies[id]=encoded;if(this._alive&&this._docId===id)this.setData({saveState:'已保存 · 最后编辑后保留30天'});return true;}
    catch(e){if(e.code===409||e.code===404){this._saveBlocked=this._saveBlocked||{};this._saveBlocked[id]=true;}if(this._alive&&this._docId===id)this.setData({saveState:e.message||'保存失败，当前文字仍在本页',error:'历史保存未完成，请保留当前正文后重试。'});return false;}
   });return this._saveChain;
  },
  async loadHistory(){try{const r=await request({url:'/statements/history',showError:false});if(this._alive)this.setData({history:(this._legacy?[{id:'legacy',title:'恢复此前保存在本机的声明',updated_at:Date.now()/1000}].concat(r.items||[]):r.items||[]).map(x=>Object.assign({},x,{dateLabel:historyLabel(x.updated_at)})),historyError:''});}catch(e){if(this._alive)this.setData({historyError:'历史记录暂时无法加载',history:[]});}},
  async leaveCurrent(){clearTimeout(this._saveTimer);this.commitManual();if(this.data.demoMode||!this.data.text.trim())return true;return this.enqueueSave(this._docId,this.body());},
  clearWorkspace(){this._refsRequest=(this._refsRequest||0)+1;this._pendingReview=false;clearTimeout(this._reviewTimer);clearTimeout(this._saveTimer);this._requestId=(this._requestId||0)+1;this._searchId=(this._searchId||0)+1;this._undo=null;this._editBase='';this._lastChecked='';this._docId=newId();this.setData({focus:false,selectionStart:-1,selectionEnd:-1,fillValue:'',issueIndex:0,refsOpen:false,refsLoading:false,refs:[],refsTitle:'',refError:'',category:'unknown',category_name:'',memory:[],remembered:[],review:{},decisions:{},text:'',material:'',supplement:'',manual_edits:[],started:false,busy:false,issues:[],active:null,slots:[],nextSlot:null,candidates:[],selected:null,pendingEvent:null,canUndo:false,message:'',error:'',demoMode:false,saveState:'',followup_hint:HINT});},
  async reset(){
   if(this.data.leaving)return;
   const id=this._docId;this.commitManual();const snapshot=JSON.stringify(this.body());
   this.setData({leaving:true});
   try{if(!await this.leaveCurrent())return;
    if(id!==this._docId)return;
    if(snapshot!==JSON.stringify(this.body())){this.setData({message:'刚才的编辑已保留，请再次点击新建声明。'});this.persist();return;}
    this.clearWorkspace();this.loadHistory();wx.pageScrollTo({scrollTop:0,duration:200});
   }finally{this.setData({leaving:false});}
  },
  async openHistory(e){
   if(this.data.leaving)return;
   const targetId=e.currentTarget.dataset.id,id=this._docId;this.commitManual();const snapshot=JSON.stringify(this.body());
   const unchanged=()=>{if(id!==this._docId||this._alive===false)return false;this.commitManual();if(snapshot===JSON.stringify(this.body()))return true;this.setData({message:'刚才的编辑已保留，请再次选择历史声明。'});this.persist();return false;};
   this.setData({leaving:true});
   try{if(!await this.leaveCurrent()||!unchanged())return;if(targetId==='legacy'&&this._legacy){const old=this._legacy;this.clearWorkspace();this.setData({text:old.text,material:old.material||old.text,started:!!old.started});this._editBase=old.text;this.refreshSlots();if(await this.enqueueSave(this._docId,this.body())){this._legacy=null;wx.removeStorageSync('statement-c4-workspace');}return;}try{const r=await request({url:'/statements/history/'+targetId,showError:false});if(!unchanged())return;this.clearWorkspace();this._docId=r.id;this._revisions[r.id]=r.revision;this.setData({category:r.category||'unknown',category_name:r.category_name||'',memory:r.memory||[],remembered:r.remembered||[],review:r.review||{},decisions:r.decisions||{},text:r.text,material:r.material,supplement:r.supplement||'',manual_edits:r.manual_edits||[],started:r.started,selected:r.selected,followup_hint:r.followup_hint||HINT,saveState:'已恢复历史声明'});this._editBase=r.text;const saved=this.data.review;const restoredKey=JSON.stringify({category_hint:r.category||'unknown',action:'check',material:r.material,document:r.text,manual_edits:r.manual_edits||[],event_leads:r.selected?JSON.stringify(r.selected).slice(0,6000):''});if(saved.key===restoredKey||(saved.document===r.text&&saved.context===this.factKey())){this.showIssues(saved.issues||[]);if(saved.complete&&saved.key===restoredKey)this._lastChecked=restoredKey;}this._savedBodies[r.id]=JSON.stringify(this.body());this.refreshSlots();}catch(err){this.setData({historyError:err.message||'无法打开此声明'});this.loadHistory();}}finally{this.setData({leaving:false});}
  },
  async openRefs(e){const requestId=this._refsRequest=(this._refsRequest||0)+1;const rid=e.currentTarget.dataset.rule;this.setData({refsOpen:true,refsLoading:true,refs:[],refError:'',refsTitle:rid?'这一问题的案例参考':'声明案例库'});try{if(!this._cases){const r=await request({url:'/statements/cases',showError:false});this._cases=r.cases||[];}if(requestId!==this._refsRequest)return;const groups=rid?references(this._cases,rid):catalog(this._cases);this.setData({refs:groups.filter(g=>g.items.length),refsTitle:rid?'这一问题的案例参考':'声明案例库'});}catch(e){if(requestId===this._refsRequest)this.setData({refError:'案例暂时无法加载，请稍后重试。'});}finally{if(requestId===this._refsRequest)this.setData({refsLoading:false});}},
  closeRefs(){this._refsRequest=(this._refsRequest||0)+1;this.setData({refsOpen:false,refsLoading:false});},
  copyUrl(e){if(e.currentTarget.dataset.url)wx.setClipboardData({data:e.currentTarget.dataset.url});}
 }
});
