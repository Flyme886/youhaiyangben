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

module.exports = { detectStatement };
