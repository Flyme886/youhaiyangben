const assert = require('node:assert/strict');
const { references } = require('../../miniprogram/utils/statement-cases');
const cases = [
 {id:'bad',反响:'差',问题标签:['事实要素缺失'],亮点标签:[],声明标题:'',全文:'历史原文',原文URL:'https://example.org/a',反响证据:[{来源:'报道',要点:'依据',URL:'https://example.org/b'}]},
 {id:'good',反响:'好',问题标签:[],亮点标签:['事实清晰']},
 {id:'conflict',反响:'好',问题标签:['事实要素缺失'],亮点标签:['事实清晰']}
];
const result=references(cases,'B1');
assert.deepEqual(result.map(g=>g.items.map(c=>c.id)),[['bad'],['good'],[]]);
assert.equal(result[0].items[0].fullText,'历史原文');
assert.equal(result[0].items[0].evidence[0].url,'https://example.org/b');
assert(references(cases,'F1').every(g=>g.items.length===0));
assert(references([], 'B1').every(g=>g.items.length===0));
console.log('Statement case matching tests passed');
const {catalog}=require('../../miniprogram/utils/statement-cases');
const research={id:'report',资料类型:'report',资料状态:'报告摘录',反响:'好',问题标签:['事实要素缺失'],亮点标签:['事实清晰']};
const classified=references([research],'B1');
assert.equal(classified[0].items.length,0);
assert.equal(classified[1].items.length,0);
assert.equal(classified[2].items[0].id,'report');
assert.equal(catalog([research])[3].items.length,1);
