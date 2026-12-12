const { request, upload, download } = require('../utils/request');
const config = require('../config/index');

function listParams(params) {
  const p = params || {};
  const data = {
    page: p.page || 1,
    size: p.size || config.pageSize
  };
  if (p.status) data.status = p.status;
  if (p.keyword) data.keyword = p.keyword;
  return data;
}

function listTasks(params) {
  return request({ url: '/tasks', data: listParams(params) });
}

function listMyTasks(params) {
  return request({ url: '/tasks/mine', data: listParams(params) });
}

function getTask(taskId) {
  return request({ url: '/tasks/' + taskId });
}

function getStats(scope) {
  const data = {};
  if (scope) data.scope = scope;
  return request({ url: '/stats', data });
}

function createTask(options) {
  const formData = {};
  if (options.name) formData.name = options.name;
  if (options.note) formData.note = options.note;
  return upload({
    filePath: options.filePath,
    formData,
    onProgress: options.onProgress
  });
}

function resumeTask(taskId) {
  return request({ url: '/tasks/' + taskId + '/resume', method: 'POST' });
}

function cancelTask(taskId) {
  return request({ url: '/tasks/' + taskId + '/cancel', method: 'POST' });
}

function downloadFile(taskId, filename) {
  return download({
    url: '/tasks/' + taskId + '/download/' + encodeURIComponent(filename)
  });
}

module.exports = {
  listTasks,
  listMyTasks,
  getTask,
  getStats,
  createTask,
  resumeTask,
  cancelTask,
  downloadFile
};
