const { getShuiyuanDetail } = require('../../services/daily');
const { renderRiskPreview } = require('../../utils/risk-preview');

Page({
  data: {
    material: null,
    riskPreview: '',
    loadingDetail: false,
    postBody: '',
    replies: [],
    detailError: '',
  },

  onLoad() {
    const channel = this.getOpenerEventChannel();
    channel.once('material', (material) => {
      this.setData({ material }, () => {
        if (material.reason) {
          this.createRiskPreview(material);
          if (material.id) this.loadShuiyuanDetail(material.id);
        }
      });
    });
  },

  async loadShuiyuanDetail(topicId) {
    this.setData({ loadingDetail: true, detailError: '' });
    try {
      await getApp().whenLoginReady();
      const detail = await getShuiyuanDetail(topicId);
      this.setData({
        postBody: detail.body || '',
        replies: Array.isArray(detail.replies) ? detail.replies : [],
      });
    } catch (err) {
      this.setData({ detailError: '原帖正文暂未同步，可先查看下方线索预览或复制链接。' });
    } finally {
      this.setData({ loadingDetail: false });
    }
  },

  createRiskPreview(material) {
    wx.createSelectorQuery().in(this).select('#risk-preview').fields({ node: true }).exec((results) => {
      const canvas = results && results[0] && results[0].node;
      if (!canvas) return;
      try {
        const { width, height } = renderRiskPreview(canvas, material);
        wx.canvasToTempFilePath({
          canvas, width, height, destWidth: width, destHeight: height, fileType: 'png',
          success: ({ tempFilePath }) => this.setData({ riskPreview: tempFilePath })
        });
      } catch (err) {
        console.warn('线索预览图生成失败', err);
      }
    });
  },

  openRiskPreview() {
    if (this.data.riskPreview) wx.previewImage({ urls: [this.data.riskPreview], showmenu: false });
  },

  copyShuiyuanUrl() {
    const url = this.data.material && this.data.material.url;
    if (/^https:\/\/shuiyuan\.sjtu\.edu\.cn\/t\/\d+$/.test(url || '')) {
      wx.setClipboardData({ data: url });
    }
  }
});
