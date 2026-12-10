const assert=require('node:assert/strict');
let pending=[];require.cache[require.resolve('../miniprogram/utils/request')]={exports:{request:o=>new Promise((resolve,reject)=>pending.push({o,resolve,reject}))}};
let spec;global.Component=s=>spec=s;let scrolls=0;global.wx={pageScrollTo(){scrolls++;}};
require('../miniprogram/components/statement-editor/index');
function page(){const p={data:JSON.parse(JSON.stringify(spec.data)),setData(d){Object.assign(this.data,d);}};Object.assign(p,spec.methods);p._docId='doc';p._editBase='原稿';p.data.text='原稿';p.data.started=true;p.persist=()=>{};p.loadHistory=()=>{};return p;}
(async()=>{
 const p=page();let saved;p.leaveCurrent=()=>new Promise(r=>saved=r);
 const leaving=p.reset();assert(p.data.leaving);p.data.text='保存期间新增内容';saved(true);await leaving;
 assert.equal(p.data.text,'保存期间新增内容');assert.equal(p.data.leaving,false);assert.equal(scrolls,0);
 p.leaveCurrent=async()=>false;await p.reset();assert.equal(p.data.text,'保存期间新增内容');
 p.leaveCurrent=async()=>true;await p.reset();assert.equal(p.data.text,'');assert.equal(scrolls,1);
 let modal,clipboard;wx.showModal=o=>modal=o;wx.setClipboardData=o=>clipboard=o.data;const c=page();c.data.slots=[{label:'发布日期'}];c.copy();assert(modal.confirmText.length<=4);modal.success({confirm:false});assert.equal(clipboard,undefined);modal.success({confirm:true});assert.equal(clipboard,'原稿');
 const q=page();const a=q.openRefs({currentTarget:{dataset:{rule:'A1'}}});assert(q.data.refsLoading);q.closeRefs();
 const b=q.openRefs({currentTarget:{dataset:{}}});pending[0].resolve({cases:[]});await a;assert(q.data.refsLoading);assert.equal(q.data.refsTitle,'声明案例库');
 pending[1].resolve({cases:[]});await b;assert.equal(q.data.refsLoading,false);assert(q.data.refsOpen);
 pending=[];
 const h=page();h._revisions={};h._savedBodies={};h.leaveCurrent=async()=>true;
 const opening=h.openHistory({currentTarget:{dataset:{id:'old'}}});await Promise.resolve();
 assert(h.data.leaving);assert.equal(pending.length,1);
 await h.openHistory({currentTarget:{dataset:{id:'other'}}});assert.equal(pending.length,1);
 h.data.text='读取期间继续输入';pending[0].resolve({id:'old',text:'历史正文'});await opening;
 assert.equal(h.data.text,'读取期间继续输入');assert.equal(h.data.leaving,false);
 const retry=h.openHistory({currentTarget:{dataset:{id:'old'}}});await Promise.resolve();
 h.data.focus=true;h.data.refsOpen=true;h.data.fillValue='旧填充';
 pending[1].resolve({id:'old',revision:1,text:'历史正文',material:'历史材料',started:true});await retry;
 assert.equal(h.data.text,'历史正文');assert.equal(h.data.focus,false);assert.equal(h.data.refsOpen,false);assert.equal(h.data.fillValue,'');
 assert.equal(h.data.leaving,false);
 console.log('new draft preserves edits during save / failed save blocks reset / stale case response ignored');
})().catch(e=>{console.error(e);process.exitCode=1});
