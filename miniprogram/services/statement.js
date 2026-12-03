const { request } = require('../utils/request');

/**
 * 声明研判：POST /api/wx/statements/detect
 * payload: { text*, title, context, questions, history }
 * 返回: { verdict: {overall, rule_verdict, veto_count, judge_hit_count}, rule: [...], judge: {findings: [...]} }
 * 研判含模型调用，服务端处理可达数十秒，客户端超时放宽到 90s。
 */
function detectStatement(payload) {
  return request({
    url: '/statements/detect',
    method: 'POST',
    data: payload,
    timeout: 90000,
    showError: false
  });
}

/**
 * 案例库：GET /api/wx/statements/cases
 * 返回: { count, cases: [{ id, 资料类型(full|excerpt|no_statement|report), 资料状态, 主体, 事件, 标题, 全文,
 *                         反响(好|差|混合|未评价), 事件简述, 问题标签[], 亮点标签[], 原文URL, 反响证据[{来源,URL,要点}] }] }
 * 约 220KB，页面内只拉一次并缓存在内存。
 */
function getCases() {
  return request({
    url: '/statements/cases',
    showError: false
  });
}

module.exports = { detectStatement, getCases };
