const assert=require('node:assert/strict');
const calls=[];let resolveReview;
require.cache[require.resolve('../miniprogram/utils/request')]={exports:{request:opts=>{calls.push(opts);return new Promise(r=>resolveReview=r);}}};
let spec;global.Component=x=>spec=x;global.wx={};
require('../miniprogram/components/statement-editor/index');
function page(){const p={data:JSON.parse(JSON.stringify(spec.data)),setData(x){Object.assign(this.data,x);}};Object.assign(p,spec.methods);p.persist=()=>{};p._editBase='原文';p.data.text='原文';p.data.material='材料';p.data.started=true;return p;}
(async()=>{
 const p=page(),pending=p.run(true);
 assert.equal(calls.length,1);assert.equal(calls[0].url,'/statements/workspace');
 assert.equal(p.data.active,null);
 resolveReview({available:true,category:'C6',category_name:'学生安全类',document:'原文',issues:[{id:'merged',title:'统一问题',before:'原文',kind:'question'}]});await pending;
 assert.equal(p.data.active.id,'merged');assert.equal(p.data.busy,false);assert.equal(p.body().category,'C6');assert.equal(p.data.category_name,'学生安全类');p.clearWorkspace();assert.equal(p.data.category,'unknown');assert.equal(p.data.category_name,'');
 const q=page(),old=q.run(true);q.changed('新原文');q.scheduleReview=()=>{};
 resolveReview({available:true,document:'原文',issues:[{id:'stale'}]});await old;clearTimeout(q._reviewTimer);
 assert.equal(q.data.text,'新原文');assert.equal(q.data.active,null);
 console.log('single review request / unified result / stale response guard passed');
})().catch(e=>{console.error(e);process.exitCode=1;});
