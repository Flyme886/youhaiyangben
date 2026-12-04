const STATUS_MAP = {
  queued: { label: '处理中', tone: 'active' },
  running: { label: '处理中', tone: 'active' },
  completed: { label: '已完成', tone: 'ok' },
  partial_completed: { label: '需补图', tone: 'warn' },
  failed: { label: '处理失败', tone: 'bad' },
  cancelled: { label: '已取消', tone: 'muted' },
  paused_captcha: { label: '处理失败', tone: 'bad' }
};

function describeStatus(status) {
  return STATUS_MAP[status] || { label: status || '未知', tone: 'muted' };
}

function isLive(status) {
  return status === 'queued' || status === 'running';
}

function canResume(status) {
  return status === 'paused_captcha' || status === 'partial_completed' || status === 'failed' || status === 'cancelled';
}

function canCancel(status) {
  return status === 'queued' || status === 'running';
}

const STEP_TEXT = {
  等待人工处理: '等待重新处理',
  等待执行: '排队等待',
  重新排队: '排队等待',
  小程序端重新排队: '排队等待',
  服务重启后重新排队: '排队等待',
  'Bot 触发重新排队': '排队等待',
  '预检 Excel': '核对表格',
  截图采集: '打开链接并截图',
  截图质检: '检查截图',
  '生成 Word': '生成 Word'
};

function describeStep(step) {
  if (!step) return '排队等待';
  return STEP_TEXT[step] || step;
}

function friendlyError(raw) {
  const text = String(raw || '');
  if (/任务超时/.test(text)) return '处理超时，请重新处理。';
  if (/验证码|登录态/.test(text)) return '平台访问受限，请重新处理。';
  if (/生成 Word 失败|No Word files were generated/.test(text)) return '没有生成 Word，请重新处理。';
  if (/预检|表头|Excel/.test(text)) return '表格未能通过检查，请确认后重新处理。';
  if (/截图|manifest|质检/.test(text)) return '截图处理未完成，请重新处理。';
  return '处理未完成，请重新处理。';
}

module.exports = {
  describeStatus,
  isLive,
  canResume,
  canCancel,
  describeStep,
  friendlyError
};
