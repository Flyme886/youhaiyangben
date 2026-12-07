// A usable editing surface even when classification/search services are unavailable.
function fallbackDraft() {
  return {template_id:'GENERAL', template_name:'通用情况说明骨架（类型待确认）', status:'scaffold', title:'【填写标题】', signature:'', date:'', source_ids:[],
    message:'事件类型尚待确认。先按已知事实填写，未知内容保持待补充；此骨架不代表完成分类。',
    paragraphs:[['事项与来源','涉及谁、发生了什么、何时何地、信息来源'],['核实情况','已知事实与尚待核实的说法分别说明'],['核心关切','需要回应的具体问题'],['处置与后续','确已采取的措施、已确定的安排；没有则不编造']].map((p,i)=>({id:'GENERAL:'+i,name:p[0],necessity:i===3?'条件适用':'必需',condition:'仅填写有依据的信息',required_facts:[p[1]],text:'【待补充：'+p[1]+'】'}))};
}
module.exports={fallbackDraft};
