"""Product-derived category structures, not verbatim book templates."""
# Each focus is applicable across the category, including unknown subtypes.
FOCUSES = {
 'C1': ('争议内容与语境', ['具体争议内容及完整语境', '已经核实的情况；尚待核实的指控不得定性']),
 'C2': ('政策依据与适用范围', ['政策制定或解释主体', '适用对象、依据与影响', '尚未明确的政策信息']),
 'C3': ('涉及事项与人员权益', ['具体反映事项及核实状态', '相关人员身份的必要范围', '需要保护的隐私及权益']),
 'C4': ('管理规则与执行情况', ['涉及的管理事项及规则', '实际执行情况', '公众质疑的具体环节']),
 'C5': ('具体言行与身份关系', ['所涉言行及语境', '涉事者与本单位的关系', '已核实事实与待核实说法']),
 'C6': ('安全情况与救助处置', ['当前安全情况及信息来源', '经核实且可公开的伤亡或影响情况', '已经实施的救助与防护措施']),
 'C7': ('争议说法与核查依据', ['需要核实或澄清的具体说法', '核查主体、过程和证据；仅否认不等于查明', '仍无法确认的事项']),
 'C8': ('现象范围与风险说明', ['现象的观察范围与资料来源', '已经出现的影响与潜在风险分别说明', '不将个别案例推及整个群体']),
}


def base_template(category, stage=None, purpose=None):
    code = category['code']
    focus, facts = FOCUSES[code]
    tid = 'BASE-' + code
    paragraphs = []
    def add(key, name, required, condition='说明已有信息；未知事项保留待补充，不推测事实', necessity='必需'):
        paragraphs.append(dict(module_id=tid+'-'+key, name=name, purpose=name,
            required_facts=required, necessity=necessity, necessity_reason=condition,
            missing_handling={'strategy':'留空或追问','note':condition}))
    add('opening', '回应事项', ['本次回应的事项或现象', '信息来源及时间范围'])
    add('focus', focus, facts)
    add('questions', '回应核心关切', ['公众或当事人的具体疑问', '可公开的回应内容；暂无结论时说明待核实'])
    if stage in ('F4', 'F5') and code != 'C8':
        add('conclusion', '已核实结论及依据', ['有权主体确认的结论', '认定依据及可公开范围'], '仅在确有结论且可以公开时填写，不将阶段标签本身当作证据', '条件适用')
    else:
        add('verification', '核实情况与未知事项', ['已经掌握的事实', '尚未确认的信息', '已开展的核实工作；没有开展则不得写成已启动'])
    add('actions', '已采取措施', ['实际执行的措施、执行主体及状态'], '有实际措施且允许公开时填写；不从参考案例复制处置事实', '条件适用')
    if code in ('C3','C5','C6','C7'):
        add('rights', '相关人员权益保护', ['确已采取且可公开的保护安排'], '涉及个人权益时按需填写，不披露非必要身份或隐私', '条件适用')
    if purpose == '致歉整改':
        add('apology', '致歉与整改', ['确认存在的问题', '发布主体的致歉决定', '已经确定的整改安排'], '确认问题且发布主体决定致歉后填写，不默认承认未经核实的责任', '条件适用')
    add('next', '后续安排与反馈渠道' if code!='C8' else '预防建议与获取帮助',
        ['已确定的后续安排或建议', '有效的反馈渠道', '仅填写已经确定的时间安排'],
        '有安排或渠道时填写；不自动承诺期限、处分或调查结果', '条件适用')
    return dict(template_id=tid, name=category['name']+'基础模板', kind='base_template', basis='analyst_derived',
        event_categories=[code], doc_purposes=[], fact_stages=[], response_focus=[focus],
        applicable_when=['已确定属于'+category['name']+'，无须命中具体子类'],
        not_applicable_when=['大类尚不明确时先补充事件信息'], source_ids=category['source_ids'],
        gaps=['按分类知识归纳的产品基础结构，并非书中现成范文；事实由用户补充'], paragraphs=paragraphs,
        match_reason='大类基础结构；小类、阶段或用途缺失不阻塞生成',
        usage_note='用于现象说明与风险提示，不自动生成具体事件责任结论' if code=='C8' else
                   '事实未核实时用于核实说明，不将否认写成谣言认定' if code=='C7' else '按已知事实填写，不适用的条件段落可删除')
