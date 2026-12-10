// 匹配已有案例库标签，不由模型编造历史声明。
const negative = {
 A1:['格式不规范','回应迟缓'],A2:['格式不规范','落款','日期'],A2b:['标题不当'],A3:['格式不规范'],A4:['回应迟缓'],
 B1:['事实要素缺失'],B2:['只有结论'],B2s:['只有结论'],B3:['依据'],B4:['模糊表述'],B5:['矛盾'],
 C1:['避重就轻','答非所问'],C2:['偷换概念'],C3:['处理过轻','不对称'],C4:['推责','甩锅'],C5:['护短','过度维护'],
 D1:['官腔套话'],D2:['冷漠','共情'],D3:['威胁','恐吓','傲慢'],D4:['自我宣传'],
 E1:['泄露隐私'],E2:['程序'],E3:['没有后续','时间表'],E4:['监督渠道','救济']
};
const positive = {
 A1:['及时回应','格式规范'],A2:['格式规范'],A2b:['格式规范'],A3:['格式规范'],A4:['及时回应'],
 B1:['事实清晰'],B2:['事实清晰','依据制度条款'],B2s:['事实清晰'],B3:['依据制度条款'],B4:['事实清晰'],B5:['承认问题','事实清晰'],
 C1:['正面回应核心关切'],C2:['正面回应核心关切'],C3:['公布处理结果','依据制度条款'],C4:['承认问题','给出整改措施'],C5:['承认问题','公布处理结果'],
 D1:['事实清晰'],D2:['表达歉意','共情'],D3:['表达歉意','共情'],D4:['正面回应核心关切'],
 E1:['尊重当事人隐私'],E2:['依据制度条款'],E3:['给出后续时间表'],E4:['公开监督渠道']
};
function matches(tags, keys) { return (tags || []).filter(t => (keys || []).some(k => t.includes(k))); }
 const normalize=c=>({status:c.资料状态||'全文',sourceFile:c.资料类型==='report'?c.出处文件:'',contentLabel:({full:'声明原文',excerpt:'声明摘录（非全文）',no_statement:'无声明记录（非声明原文）',report:'报告摘录（非声明原文）'})[c.资料类型]||'声明原文',id:c.id,subject:c.主体,event:c.事件,rating:c.反响,matchReason:c.matchReason,summary:c.事件简述,title:c.标题,fullText:c.全文,url:c.原文URL,evidence:(c.反响证据||[]).map(e=>({source:e.来源,point:e.要点,url:e.URL}))});
function references(cases, id) {
 const bad=[],good=[],research=[];
 (cases || []).forEach(c => {
  const problems=matches(c.问题标签,negative[id]);
  const strengths=matches(c.亮点标签,positive[id]);
  if(['report','no_statement'].includes(c.资料类型)){if(problems.length)research.push(Object.assign({},c,{matchReason:problems.join('；')}));return;}
  if(problems.length && ['差','混合'].includes(c.反响))bad.push(Object.assign({},c,{matchReason:problems.join('；')}));
  if(!problems.length && strengths.length && c.反响==='好')good.push(Object.assign({},c,{matchReason:strengths.join('；')}));
 });

 return [{title:'同类问题案例',items:bad.map(normalize)},{title:'正面写法参照',items:good.map(normalize)},{title:'相关研究资料（非声明原文）',items:research.map(normalize)}];
}
function catalog(cases){return [['full','声明全文'],['excerpt','声明摘录（非全文）'],['no_statement','无声明研究记录'],['report','风险报告摘录（非声明原文）']].map(([type,title])=>({title,items:cases.filter(c=>(c.资料类型||'full')===type).map(normalize)}));}
module.exports={references,catalog};
