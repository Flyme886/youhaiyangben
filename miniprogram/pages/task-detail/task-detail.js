const taskApi = require('../../services/task');
const { ensureLogin } = require('../../utils/auth');
const {
  describeStep,
  canResume,
  canCancel,
  isLive,
  friendlyError
} = require('../../utils/status');
const { formatShort, safeFileName } = require('../../utils/util');
const config = require('../../config/index');

Page({
  data: {
    taskId: '',
    task: null,
    live: false,
    stepText: '',
    createdText: '',
    errorText: '',
    files: [],
    actions: { show: false, cancel: false, resume: false, resumeText: '' },
    loading: true,
    busy: false,
    loadError: ''
  },

  onLoad(options) {
    this.pollTimer = null;
    this.setData({ taskId: (options && options.id) || '' });
    ensureLogin().then((ok) => {
      if (ok) this.fetchDetail(true);
      else this.setData({ loading: false, loadError: '暂时无法连接，请重新进入' });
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
    const live = isLive(res.status);
    const docs = (res.files || []).filter((file) => /\.docx?$/i.test(file.name || ''));
    const files = docs.map((file, index) => ({
      name: file.name,
      title: docs.length === 1 ? 'Word 交付文件' : 'Word 第 ' + (index + 1) + ' 册'
    }));
    const canManage = res.can_manage !== false;
    const status = res.status;
    const errorText = status === 'failed' || status === 'paused_captcha'
      ? friendlyError(res.error_message)
      : '';

    this.setData({
      task: res,
      live,
      stepText: live ? describeStep(res.current_step) : '',
      createdText: formatShort(res.created_at),
      errorText,
      files,
      actions: {
        cancel: canManage && canCancel(status),
        resume: canManage && canResume(status),
        resumeText: status === 'partial_completed' ? '补齐图片' : '重新处理',
        show: canManage && (canCancel(status) || canResume(status))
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
    const partial = this.data.task && this.data.task.status === 'partial_completed';
    wx.showModal({
      title: partial ? '补齐图片' : '重新处理',
      content: partial ? '将为缺图条目重新截图。' : '任务将重新排队。',
      confirmText: '确定',
      confirmColor: '#1f6a54',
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

  onCancel() {
    if (this.data.busy) return;
    wx.showModal({
      title: '取消任务',
      content: '确定取消这个任务吗？',
      confirmText: '确定取消',
      cancelText: '继续处理',
      confirmColor: '#b4433a',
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
    wx.showLoading({ title: loadingText, mask: true });
    return taskApi
      .downloadFile(this.data.taskId, name)
      .then((res) => {
        wx.hideLoading();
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
