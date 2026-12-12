const taskApi = require('../../services/task');
const { ensureLogin } = require('../../utils/auth');
const { guardPage } = require('../../utils/access');
const {
  PIPELINE_STEPS,
  describeStep,
  getStepIndex,
  canResume,
  canCancel,
  isLive,
  classifyError
} = require('../../utils/status');
const { formatShort, formatSize, formatDuration, safeFileName } = require('../../utils/util');
const { shouldDisableBlur } = require('../../utils/ui');
const config = require('../../config/index');

function buildSteps(step, status) {
  const activeIdx = getStepIndex(step, status);
  return PIPELINE_STEPS.map((item, idx) => {
    let state = 'pending';
    if (idx < activeIdx) state = 'done';
    else if (idx === activeIdx) state = 'current';
    return {
      key: item.key,
      label: item.label,
      state,
      lineActive: idx < activeIdx
    };
  });
}

function summarizeCapture(summary, issueCount, status) {
  const s = summary && typeof summary === 'object' ? summary : {};
  const counts = s.capture_status_counts || s.screenshot_status_counts || null;
  const issues = Number(issueCount || 0);

  if (counts && typeof counts === 'object') {
    let ok = 0;
    let miss = 0;
    Object.keys(counts).forEach((key) => {
      const val = Number(counts[key] || 0);
      if (!val) return;
      const k = String(key).toLowerCase();
      if (/^(ok|success|succeeded|captured|done|pass|passed|valid)$/.test(k) || k.indexOf('成功') !== -1) {
        ok += val;
      } else {
        miss += val;
      }
    });
    const finalMiss = issues > 0 ? issues : miss;
    if (ok > 0 || finalMiss > 0) {
      if (finalMiss > 0) {
        return { text: '成功 ' + ok + ' / 未附图 ' + finalMiss, tone: '' };
      }
      return { text: '成功 ' + ok + ' 条', tone: 'ok' };
    }
  }

  if (issues > 0) {
    return { text: '未附图 ' + issues + ' 条', tone: '' };
  }
  if (status === 'completed' || status === 'partial_completed') {
    return { text: '已交付', tone: 'ok' };
  }
  if (isLive(status)) {
    return { text: '采集中', tone: 'accent' };
  }
  return { text: '—', tone: '' };
}

Page({
  data: {
    noBlur: false,
    taskId: '',
    task: null,
    live: false,
    stepText: '',
    steps: buildSteps('', 'queued'),
    createdText: '',
    durationText: '—',
    docxCountText: '0 份',
    captureText: '—',
    captureTone: '',
    errorText: '',
    errorDetail: '',
    errorKind: '',
    filesFirst: false,
    readonlyHint: '',
    files: [],
    actions: { show: false, cancel: false, resume: false, reupload: false, resumeText: '' },
    loading: true,
    busy: false,
    loadError: ''
  },

  onLoad(options) {
    this.pollTimer = null;
    this.setData({
      noBlur: shouldDisableBlur(),
      taskId: (options && options.id) || ''
    });
    guardPage(this, 'tasks').then((allowed) => {
      if (!allowed) return;
      ensureLogin().then((ok) => {
        if (ok) this.fetchDetail(true);
        else this.setData({ loading: false, loadError: '暂时无法连接，请重新进入' });
      });
    });
  },

  onShow() {
    if (this.data.task && this.data.live) this.startPoll();
  },

  onHide() {
    this.stopPoll();
  },

  onUnload() {
    this.stopPoll();
  },

  onPullDownRefresh() {
    this.fetchDetail(false).then(() => wx.stopPullDownRefresh());
  },

  fetchDetail(showLoading) {
    if (!this.data.taskId) {
      this.setData({ loading: false, loadError: '任务不存在' });
      return Promise.resolve();
    }
    const seq = (this.seq = (this.seq || 0) + 1);
    const stale = () => seq !== this.seq;
    if (showLoading) this.setData({ loading: true, loadError: '' });

    return taskApi
      .getTask(this.data.taskId)
      .then((res) => {
        if (!stale()) this.applyTask(res);
      })
      .catch((err) => {
        if (stale() || (!showLoading && this.data.task)) return;
        console.warn('[detail] 加载失败', err && err.message);
        this.setData({ loading: false, loadError: '任务详情没有加载出来' });
      })
      .then(() => {
        if (!stale()) this.syncPoll();
      });
  },

  applyTask(res) {
    const status = res.status;
    const live = isLive(status);
    const docs = (res.files || []).filter((file) => /\.docx?$/i.test(file.name || ''));
    const files = docs.map((file, index) => {
      const sizeStr = file.size ? formatSize(file.size) : '';
      return {
        name: file.name,
        title: docs.length === 1 ? 'Word 交付文件' : 'Word 第 ' + (index + 1) + ' 册',
        meta: sizeStr ? file.name + ' · ' + sizeStr : file.name
      };
    });

    const canManage = res.can_manage !== false;
    const failed = status === 'failed' || status === 'paused_captcha';
    const classified = failed ? classifyError(res.error_message) : { kind: '', text: '', detail: '' };
    const errorText = classified.text;

    const docxCount = files.length || Number(res.docx_count || 0);
    const capture = summarizeCapture(res.summary, res.issue_count, status);

    let durationText = '—';
    if (res.started_at && res.finished_at) {
      durationText = formatDuration(res.started_at, res.finished_at) || '—';
    } else if (res.started_at && live) {
      durationText = '已用 ' + (formatDuration(res.started_at) || '0 秒');
    } else if (live) {
      durationText = '排队中';
    }

    const couldOperate = canCancel(status) || canResume(status);
    const inputError = classified.kind === 'input';
    const readonlyHint = !canManage && couldOperate
      ? '由团队成员创建，仅创建者可操作重跑或取消'
      : '';

    this.setData({
      task: res,
      live,
      stepText: live ? describeStep(res.current_step) : '',
      steps: buildSteps(res.current_step, status),
      createdText: formatShort(res.created_at),
      durationText,
      docxCountText: docxCount + ' 份',
      captureText: capture.text,
      captureTone: capture.tone,
      errorText,
      errorDetail: classified.detail,
      errorKind: classified.kind,
      filesFirst: !live && files.length > 0,
      readonlyHint,
      files,
      actions: {
        cancel: canManage && canCancel(status),
        resume: canManage && canResume(status) && !inputError,
        reupload: canManage && inputError,
        resumeText: '重新处理',
        show: canManage && couldOperate
      },
      loading: false,
      loadError: ''
    });
  },

  syncPoll() {
    if (this.data.live) this.startPoll();
    else this.stopPoll();
  },

  startPoll() {
    if (this.pollTimer) return;
    this.pollTimer = setInterval(() => this.fetchDetail(false), config.pollInterval);
  },

  stopPoll() {
    if (this.pollTimer) {
      clearInterval(this.pollTimer);
      this.pollTimer = null;
    }
  },

  onResume() {
    if (this.data.busy) return;
    wx.showModal({
      title: '重新处理',
      content: '任务将重新排队。',
      confirmText: '确定',
      confirmColor: '#3b4fd8',
      success: (result) => {
        if (!result.confirm) return;
        this.setData({ busy: true });
        taskApi
          .resumeTask(this.data.taskId)
          .then((res) => {
            const resumed = !(res && res.resumed === false);
            wx.showToast({ title: resumed ? '已重新排队' : '当前无需处理', icon: 'none' });
            return this.fetchDetail(false);
          })
          .catch(() => {})
          .then(() => this.setData({ busy: false }));
      }
    });
  },

  onReupload() {
    wx.redirectTo({ url: '/pages/task-new/task-new' });
  },

  onRetryLoad() {
    this.fetchDetail(true);
  },

  onCancel() {
    if (this.data.busy) return;
    wx.showModal({
      title: '取消任务',
      content: '确定取消这个任务吗？',
      confirmText: '确定取消',
      cancelText: '继续处理',
      confirmColor: '#b42318',
      success: (result) => {
        if (!result.confirm) return;
        this.setData({ busy: true });
        taskApi
          .cancelTask(this.data.taskId)
          .then(() => {
            wx.showToast({ title: '任务已取消', icon: 'none' });
            return this.fetchDetail(false);
          })
          .catch(() => {})
          .then(() => this.setData({ busy: false }));
      }
    });
  },

  onOpenFile(e) {
    const name = e.currentTarget.dataset.name;
    this.download(name, '正在打开').then((res) => {
      wx.openDocument({
        filePath: res.tempFilePath,
        fileType: 'docx',
        showMenu: true,
        fail: () => wx.showToast({ title: '无法打开文件', icon: 'none' })
      });
    });
  },

  onShareFile(e) {
    const name = e.currentTarget.dataset.name;
    if (!wx.shareFileMessage) {
      wx.showToast({ title: '当前微信版本不支持转发', icon: 'none' });
      return;
    }
    this.download(name, '正在准备').then((res) => {
      wx.shareFileMessage({
        filePath: res.tempFilePath,
        fileName: safeFileName(name),
        fail: (err) => {
          if (String((err && err.errMsg) || '').indexOf('cancel') !== -1) return;
          wx.showToast({ title: '转发未完成，请重试', icon: 'none' });
        }
      });
    });
  },

  download(name, loadingText) {
    // 同一份 Word 先打开再转发，不重复下载
    this._fileCache = this._fileCache || {};
    const cached = this._fileCache[name];
    if (cached) return Promise.resolve(cached);
    wx.showLoading({ title: loadingText, mask: true });
    return taskApi
      .downloadFile(this.data.taskId, name)
      .then((res) => {
        wx.hideLoading();
        this._fileCache[name] = res;
        return res;
      })
      .catch((err) => {
        wx.hideLoading();
        return Promise.reject(err);
      });
  },

  onBack() {
    if (getCurrentPages().length > 1) wx.navigateBack();
    else wx.reLaunch({ url: '/pages/tasks/tasks' });
  }
});
