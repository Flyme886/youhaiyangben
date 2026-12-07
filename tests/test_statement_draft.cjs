const assert=require('node:assert/strict');
const {draftText,draftIssues}=require('../miniprogram/utils/statement-draft');
const d={title:'情况说明',signature:'某学校',date:'2026年12月7日',paragraphs:[
 {name:'事项',necessity:'必需',text:'已知事项'},
 {name:'后续',necessity:'条件适用',text:'【待补充：后续安排】'}]};
assert.equal(draftIssues(d,false).length,1);
d.paragraphs[1].omitted=true;
assert.equal(draftIssues(d,false).length,0);
assert.ok(!draftText(d).includes('待补充'));
assert.equal(draftIssues(d,true).length,1);
d.paragraphs[1].omitted=false;
assert.ok(draftText(d).includes('待补充'),'恢复段落保留编辑内容');
d.paragraphs[0].text='';
assert.ok(draftIssues(d,false).includes('请补充：事项'));
console.log('draft: missing fields, conditional omission, restoration, stale checks passed');
