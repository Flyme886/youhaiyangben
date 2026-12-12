const { request, download } = require('../utils/request');

function downloadSubscriptionCode() {
  return download({ url: '/daily-reports/pushplus-invite', showError: false });
}

function getColleges() {
  return request({ url: '/daily-reports/colleges', showError: false });
}

function saveColleges(colleges) {
  return request({ url: '/daily-reports/colleges', method: 'PUT', data: { colleges }, showError: false });
}

function getLatestSections() {
  return request({ url: '/daily-reports/latest-sections', showError: false });
}

function getShuiyuanRisks() {
  return request({ url: '/daily-reports/shuiyuan-risks', showError: false });
}

function getShuiyuanDetail(topicId) {
  return request({ url: '/daily-reports/shuiyuan-risks/' + encodeURIComponent(topicId), showError: false });
}

/**
 * 日报素材：GET /api/wx/daily-reports/materials?date=YYYY-MM-DD
 * 返回: { date, items: [{id, channel(sjtu|university|science_edu), label, title, text, url, source, ...}], hasData }
 */
function getMaterials(date) {
  return request({
    url: '/daily-reports/materials',
    data: { date },
    timeout: 65000,
    showError: false
  });
}

/**
 * 生成日报：POST /api/wx/daily-reports/generate { date }
 * 服务端按日期自动取素材并调模型成稿（最长约 60s），返回含 reportId。
 */
function generateDaily(date) {
  return request({
    url: '/daily-reports/generate',
    method: 'POST',
    data: { date },
    timeout: 150000,
    showError: false
  });
}

/** 下载日报 Word：GET /api/wx/daily-reports/{reportId}/download → docx */
function downloadReport(reportId) {
  return download({
    url: '/daily-reports/' + reportId + '/download',
    showError: false
  });
}

function startCollection() {
  return request({ url: '/daily-reports/collect', method: 'POST', timeout: 65000, showError: false });
}
function collectionStatus(id) {
  return request({ url: '/daily-reports/collect/' + encodeURIComponent(id || 'latest'), timeout: 65000, showError: false });
}

module.exports = { startCollection, collectionStatus, downloadSubscriptionCode, getColleges, saveColleges, getLatestSections, getShuiyuanRisks, getShuiyuanDetail, getMaterials, generateDaily, downloadReport };
