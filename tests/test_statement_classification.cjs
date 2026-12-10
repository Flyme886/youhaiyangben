const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
let page, resolve;
vm.runInNewContext(fs.readFileSync('miniprogram/pages/statement/statement.js','utf8'), {
 Page:p=>page=p, setTimeout, clearTimeout,
 require:name=>name.endsWith('/statement-fallback') ? require('../miniprogram/utils/statement-fallback') : name.endsWith('/statement-draft') ? require('../miniprogram/utils/statement-draft') : name.endsWith('/request') ? {request:o=>o.url.endsWith('/template-candidates') ? Promise.resolve({status:'needs_info',candidates:[]}) : new Promise(r=>resolve=r)} : {}
});
page.setData=function(p){Object.assign(this.data,p);};
(async()=>{
 page.data.rawInput='旧事件材料';
 const pending=page.onClassify();
 page.onRawInput({detail:{value:'新的事件'}});
 resolve({available:true,primary:{name:'旧类别'}});
 await pending;
 assert.equal(page.data.classification,null,'旧分类不能覆盖新输入');
 assert.equal(page.data.classificationBusy,false);
 page.data.form.context='新的事件';
 const current=page.onClassify();
 resolve({available:true,status:'needs_info',primary:null,questions:['请补充主体']});
 await current;
 assert.equal(page.data.classification.status,'needs_info');
 page.onClearEvent();
 assert.equal(page.data.classification,null,'事件关联变更使分类失效');
 page.onUnload();
 console.log('classification UI: stale response, needs_info, event invalidation passed');
})().catch(e=>{console.error(e);process.exitCode=1;});
