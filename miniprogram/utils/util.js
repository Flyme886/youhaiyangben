function parseIso(str) {
  if (!str) return null;
  const match = String(str).match(/^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2}):?(\d{2})?/);
  if (!match) return null;
  return new Date(
    Number(match[1]),
    Number(match[2]) - 1,
    Number(match[3]),
    Number(match[4]),
    Number(match[5]),
    Number(match[6] || 0)
  );
}

function pad(value) {
  return value < 10 ? '0' + value : String(value);
}

function formatShort(str) {
  const date = parseIso(str);
  if (!date) return '';
  return pad(date.getMonth() + 1) + '-' + pad(date.getDate()) + ' ' + pad(date.getHours()) + ':' + pad(date.getMinutes());
}

function formatSize(bytes) {
  const value = Number(bytes);
  if (!value || value < 0) return '0 B';
  const units = ['B', 'KB', 'MB', 'GB'];
  let index = 0;
  let size = value;
  while (size >= 1024 && index < units.length - 1) {
    size /= 1024;
    index += 1;
  }
  return (index === 0 ? size : size.toFixed(1)) + ' ' + units[index];
}

function formatDuration(startStr, endStr) {
  const start = parseIso(startStr);
  if (!start) return '';
  const end = endStr ? parseIso(endStr) : new Date();
  if (!end) return '';
  const diffSec = Math.max(0, Math.round((end.getTime() - start.getTime()) / 1000));
  if (diffSec < 60) return diffSec + ' 秒';
  const mins = Math.floor(diffSec / 60);
  const secs = diffSec % 60;
  if (mins < 60) return secs > 0 ? mins + ' 分 ' + secs + ' 秒' : mins + ' 分钟';
  const hours = Math.floor(mins / 60);
  const remMins = mins % 60;
  return remMins > 0 ? hours + ' 小时 ' + remMins + ' 分' : hours + ' 小时';
}

function safeFileName(name) {
  return String(name || 'file').replace(/[\\/:*?"<>|]/g, '_');
}

module.exports = {
  formatShort,
  formatSize,
  formatDuration,
  safeFileName
};
