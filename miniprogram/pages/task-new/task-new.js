const taskApi = require('../../services/task');
const { ensureLogin } = require('../../utils/auth');
const { formatSize } = require('../../utils/util');
const { guardPage } = require('../../utils/access');
const { shouldDisableBlur } = require('../../utils/ui');

const LOCK_PREFIX = '~$';
const ALLOWED = /\.xlsx$/i;
const MAX_BYTES = 10 * 1024 * 1024;

function verifyTempFile(path) {
  return new Promise((resolve) => {
    let fs = null;
    try {
      fs = wx.getFileSystemManager();
    } catch (e) {
      resolve(true);
      return;
    }
    if (!fs || typeof fs.getFileInfo !== 'function') {
      resolve(true);
      return;
    }
    fs.getFileInfo({
      filePath: path,
      success: (res) => resolve(!!(res && res.size > 0)),
      fail: () => resolve(false)
    });
  });
}

Page({
  data: {
    noBlur: false,
    file: null,
    taskName: '',
    note: '',
    guideOpen: false,
    uploading: false,
    checking: false,
    progress: 0,
    error: ''
  },

  onLoad() {
    this.setData({ noBlur: shouldDisableBlur() });
    guardPage(this, 'tasks').then((allowed) => {
      if (allowed) ensureLogin();
    });
  },

  onUnload() {
    if (this.data.uploading && this.pendingUpload && this.pendingUpload.abort) {
      this.pendingUpload.abort();
    }
  },

  onToggleGuide() {
    this.setData({ guideOpen: !this.data.guideOpen });
  },

  onTaskNameInput(e) {
    this.setData({ taskName: e.detail.value });
  },

  onNoteInput(e) {
    this.setData({ note: e.detail.value });
  },

  onChooseFile() {
    if (this.data.uploading || this.data.checking) return;
    wx.chooseMessageFile({
      count: 1,
      type: 'file',
      extension: ['xlsx'],
      success: (res) => {
        const picked = (res.tempFiles || [])[0];
        if (picked) this.acceptFile(picked);
      },
      fail: (err) => {
        if (String((err && err.errMsg) || '').indexOf('cancel') !== -1) return;
        this.setData({ error: '没能选择文件，请再试一次' });
      }
    });
  },

  acceptFile(picked) {
    const filename = picked.name || '';
    if (!filename) {
      this.setData({ error: '读不到文件名，请重新选择' });
      return;
    }
    if (filename.indexOf(LOCK_PREFIX) === 0) {
      this.setData({ error: '请选择正式的 Excel 文件（不要选 ~$ 开头的临时文件）' });
      return;
    }
    if (!ALLOWED.test(filename)) {
      this.setData({ error: '只支持 .xlsx 文件' });
      return;
    }
    if (picked.size > MAX_BYTES) {
      this.setData({ error: '文件不能超过 10 MB' });
      return;
    }

    const defaultName = filename.replace(ALLOWED, '');
    this.setData({
      file: {
        name: filename,
        defaultName,
        path: picked.path,
        sizeText: formatSize(picked.size)
      },
      taskName: defaultName,
      error: ''
    });
  },

  onSubmit() {
    if (this.data.uploading || this.data.checking) return;
    if (!this.data.file) {
      this.setData({ error: '请先从微信聊天选择 Excel' });
      return;
    }

    this.setData({ checking: true, error: '' });
    ensureLogin()
      .then((ok) => {
        if (!ok) throw new Error('暂时无法连接，请重试');
        return verifyTempFile(this.data.file.path);
      })
      .then((ok) => {
        if (!ok) {
          this.setData({
            checking: false,
            file: null,
            taskName: '',
            error: '文件已失效，请重新选择'
          });
          return;
        }
        this.setData({ checking: false });
        this.startUpload();
      })
      .catch((err) => {
        this.setData({ checking: false, error: err.message || '暂时无法提交，请重试' });
      });
  },

  startUpload() {
    const file = this.data.file;
    const finalName = (this.data.taskName || '').trim() || file.defaultName;
    const finalNote = (this.data.note || '').trim();
    this.setData({ uploading: true, progress: 0, error: '' });

    const pending = taskApi.createTask({
      filePath: file.path,
      name: finalName,
      note: finalNote,
      onProgress: (value) => {
        if (value !== this.data.progress) this.setData({ progress: value });
      }
    });
    this.pendingUpload = pending;

    pending
      .then((res) => {
        this.pendingUpload = null;
        this.setData({ uploading: false, progress: 100 });
        wx.showToast({ title: '任务已创建', icon: 'success', duration: 900 });
        setTimeout(() => {
          wx.redirectTo({ url: '/pages/task-detail/task-detail?id=' + res.task_id });
        }, 500);
      })
      .catch((err) => {
        this.pendingUpload = null;
        this.setData({
          uploading: false,
          progress: 0,
          error: err && err.aborted ? '' : (err && err.code > 0 && err.message ? err.message : '上传没有成功，请检查网络后重试')
        });
      });
  },

  onCancelUpload() {
    if (!this.data.uploading) return;
    if (this.pendingUpload && typeof this.pendingUpload.abort === 'function') {
      this.pendingUpload.abort();
    }
    this.setData({ uploading: false, progress: 0 });
  }
});
