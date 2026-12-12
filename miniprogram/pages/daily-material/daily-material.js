const { getShuiyuanDetail } = require('../../services/daily');
const {
  getChannelMeta,
  cleanArticleTitle,
  formatArticleDate,
  splitArticleParagraphs,
  estimateReadMinutes,
  loadArticleReadMap,
  saveArticleReadMap
} = require('../../utils/article-format');

const READ_STORAGE_KEY = 'shuiyuan_read_ids_v1';
const POST_FOLD_THRESHOLD = 220;
const RISK_LABELS = { urgent: '紧急风险', high: '高风险', medium: '中风险', low: '一般关注' };
const FLOOR_COLORS = ['#e11d48', '#ea580c', '#4f46e5', '#059669', '#7c3aed', '#0284c7'];

function pickDecoEmoji(title, riskLevel) {
  const t = String(title || '');
  if (/医保|医院|生病|就医|发烧/.test(t)) return '🏥';
  if (/租房|宿舍|住宿|寝室|宿管/.test(t)) return '🏠';
  if (/诈骗|反诈|警|约谈|骗子|安全/.test(t)) return '🛡️';
  if (/地震|震感|台风|暴雨|停电|停水/.test(t)) return '🌙';
  if (/读研|专硕|博士|导师|论文|毕设|保研|考研|学院/.test(t)) return '🎓';
  if (/食堂|烘焙|外卖|餐饮|阿姨|奶茶/.test(t)) return '🍽️';
  if (/工作|家教|实习|秋招|春招|就业/.test(t)) return '💼';
  if (riskLevel === 'urgent' || riskLevel === 'high') return '🔥';
  return '💬';
}

function getCardTheme(riskLevel) {
  if (riskLevel === 'urgent' || riskLevel === 'high') return 'high';
  if (riskLevel === 'medium') return 'medium';
  return 'low';
}

function loadReadMap() {
  try {
    const raw = wx.getStorageSync(READ_STORAGE_KEY);
    return raw && typeof raw === 'object' ? raw : {};
  } catch (e) {
    return {};
  }
}

function saveReadMap(map) {
  try {
    const keys = Object.keys(map).filter((k) => map[k]);
    const trimmed = {};
    keys.slice(-200).forEach((k) => { trimmed[k] = true; });
    wx.setStorageSync(READ_STORAGE_KEY, trimmed);
  } catch (e) {
    // ignore storage errors
  }
}

function decorateReplies(rawReplies, order) {
  const list = Array.isArray(rawReplies) ? rawReplies : [];
  const ordered = order === 'desc' ? [...list].reverse() : list;
  return ordered.map((r, idx) => ({
    ...r,
    color: FLOOR_COLORS[(Number(r.floor || idx) + idx) % FLOOR_COLORS.length]
  }));
}

function buildCluster(rawReplies) {
  const list = Array.isArray(rawReplies) ? rawReplies : [];
  return list.slice(0, 4).map((r, idx) => ({
    floor: r.floor,
    color: FLOOR_COLORS[(Number(r.floor || idx) + idx) % FLOOR_COLORS.length]
  }));
}

Page({
  data: {
    material: null,
    isShuiyuan: false,
    shuiyuanCards: [],
    currentIndex: 0,
    activeTheme: 'low',
    activeIsRead: false,
    articleList: [],
    articleIndex: 0,
    articleCard: null
  },

  onLoad() {
    this._rawList = [];
    this._articleList = [];
    this._detailCache = {};
    this._detailPending = {};
    this._readMap = loadReadMap();
    this._articleReadMap = loadArticleReadMap();
    this._expandedMap = {};
    this._replyOrderMap = {};

    const channel = this.getOpenerEventChannel();
    if (!channel || typeof channel.once !== 'function') return;
    channel.once('material', (payload) => {
      if (!payload) return;
      const isShuiyuan = Boolean(
        payload._shuiyuanList ||
        payload.reason ||
        payload.riskLevel ||
        /^https:\/\/shuiyuan\.sjtu\.edu\.cn\/t\/\d+$/.test(payload.url || '')
      );

      if (!isShuiyuan) {
        const list = Array.isArray(payload._articleList) && payload._articleList.length
          ? payload._articleList
          : [payload];
        const fallbackKey = payload._channelKey || payload.channel || '';
        const fallbackLabel = payload._channelLabel || payload.label || '';
        this._articleList = list.map((entry) => ({
          ...entry,
          id: String(entry.id || ''),
          channel: entry.channel || fallbackKey,
          label: entry.label || fallbackLabel
        }));
        const startIdx = Math.max(0, Math.min(this._articleList.length - 1, Number(payload._currentIndex) || 0));
        this.applyArticleIndex(startIdx, true);
        return;
      }

      if (payload._detailCache && typeof payload._detailCache === 'object') {
        this._detailCache = { ...payload._detailCache };
      }

      const sourceList = Array.isArray(payload._shuiyuanList) && payload._shuiyuanList.length
        ? payload._shuiyuanList
        : [payload];

      this._rawList = sourceList.map((item) => ({
        ...item,
        id: String(item.id || ''),
        cardTheme: item.cardTheme || getCardTheme(item.riskLevel),
        decoEmoji: item.decoEmoji || pickDecoEmoji(item.title, item.riskLevel),
        riskLabel: item.riskLabel || RISK_LABELS[item.riskLevel] || '',
        progressTime: item.progressTime || (item.progressAt || '').slice(5, 16).replace('T', ' ')
      }));

      const startIdx = Math.max(0, Math.min(this._rawList.length - 1, Number(payload._currentIndex) || 0));

      this.setData({
        material: this._rawList[startIdx],
        isShuiyuan: true,
        currentIndex: startIdx
      }, () => {
        this.rebuildCards();
        this.updateNavTitle(startIdx);
        this.prefetchAround(startIdx);
        this.markViewed(startIdx);
      });
    });
  },

  applyArticleIndex(idx, markRead) {
    const list = this._articleList || [];
    if (!list.length) return;
    const safeIdx = Math.max(0, Math.min(list.length - 1, Number(idx) || 0));
    const entry = list[safeIdx];
    const id = String(entry.id || '');
    if (markRead && id && !this._articleReadMap[id]) {
      this._articleReadMap[id] = true;
      saveArticleReadMap(this._articleReadMap);
    }

    const meta = getChannelMeta(entry.channel, entry.label);
    const rawText = String(entry.text || '').trim();
    const paragraphs = splitArticleParagraphs(rawText);
    const collegeNames = Array.isArray(entry.collegeNames) ? entry.collegeNames : [];
    const card = {
      id,
      channelKey: meta.key,
      channelLabel: meta.label,
      channelTheme: meta.theme,
      displayTitle: cleanArticleTitle(entry.title),
      source: entry.source || '',
      displayDate: formatArticleDate(entry.publishedAt || entry.fetchedAt),
      rawText,
      paragraphs,
      charCount: rawText.replace(/\s+/g, '').length,
      readMinutes: estimateReadMinutes(rawText),
      url: entry.url || '',
      collegeTag: collegeNames.length ? collegeNames[0] : '',
      isRead: Boolean(id && this._articleReadMap[id])
    };

    this.setData({
      material: entry,
      isShuiyuan: false,
      articleList: list,
      articleIndex: safeIdx,
      articleCard: card
    });

    const navTitle = list.length > 1 ? `${meta.label} (${safeIdx + 1}/${list.length})` : meta.label;
    wx.setNavigationBarTitle({ title: navTitle });
    if (wx.pageScrollTo) {
      wx.pageScrollTo({ scrollTop: 0, duration: 180 });
    }
  },

  onPrevArticle() {
    if (this.data.articleIndex > 0) {
      this.applyArticleIndex(this.data.articleIndex - 1, true);
    }
  },

  onNextArticle() {
    if (this.data.articleIndex < this._articleList.length - 1) {
      this.applyArticleIndex(this.data.articleIndex + 1, true);
    }
  },

  toggleArticleRead() {
    const card = this.data.articleCard;
    if (!card || !card.id) return;
    const next = !this._articleReadMap[card.id];
    if (next) this._articleReadMap[card.id] = true;
    else delete this._articleReadMap[card.id];
    saveArticleReadMap(this._articleReadMap);
    this.setData({ 'articleCard.isRead': next });
    wx.showToast({
      title: next ? '已标记已阅' : '已取消已阅',
      icon: 'none',
      duration: 1200
    });
  },

  copyArticleText() {
    const card = this.data.articleCard;
    if (!card) return;
    const text = card.paragraphs && card.paragraphs.length
      ? `${card.displayTitle}\n\n${card.paragraphs.join('\n\n')}`
      : card.rawText;
    if (!text) return;
    wx.setClipboardData({
      data: text,
      success: () => wx.showToast({ title: '已复制全文', icon: 'none', duration: 1200 })
    });
  },

  copyArticleUrl() {
    const card = this.data.articleCard;
    const url = card && card.url;
    if (!url) {
      wx.showToast({ title: '暂无原文链接', icon: 'none' });
      return;
    }
    wx.setClipboardData({
      data: url,
      success: () => wx.showToast({ title: '已复制原文链接', icon: 'none', duration: 1400 })
    });
  },

  updateNavTitle(idx) {
    const total = this._rawList.length;
    const title = total > 1 ? `水源热帖 (${idx + 1}/${total})` : '水源热帖详情';
    wx.setNavigationBarTitle({ title });
  },

  rebuildCards() {
    const { currentIndex } = this.data;
    const cards = this._rawList.map((item) => {
      const detail = this._detailCache[item.id];
      const loadingDetail = Boolean(this._detailPending[item.id]) && !detail;
      const postBody = (detail && detail.body) || '';
      const rawReplies = detail && Array.isArray(detail.replies) ? detail.replies : [];
      const replyOrder = this._replyOrderMap[item.id] || 'asc';

      return {
        ...item,
        isRead: Boolean(this._readMap[item.id]),
        loadingDetail,
        detailError: detail && detail.error ? '原帖正文暂未同步，可先查看下方线索预览或复制链接。' : '',
        postBody,
        postBodyLen: postBody.length,
        canFoldPost: postBody.length > POST_FOLD_THRESHOLD,
        postExpanded: Boolean(this._expandedMap[item.id]),
        repliesCount: rawReplies.length,
        displayReplies: decorateReplies(rawReplies, replyOrder),
        clusterFloors: buildCluster(rawReplies),
        replyOrder
      };
    });

    const active = cards[currentIndex] || cards[0];
    this.setData({
      shuiyuanCards: cards,
      material: active || this.data.material,
      activeTheme: active ? active.cardTheme : 'low',
      activeIsRead: Boolean(active && active.isRead)
    });
  },

  prefetchAround(centerIdx) {
    [centerIdx, centerIdx + 1, centerIdx - 1].forEach((idx) => {
      const item = this._rawList[idx];
      if (!item || !item.id) return;
      if (this._detailCache[item.id] || this._detailPending[item.id]) return;
      this.loadShuiyuanDetail(item.id);
    });
  },

  async loadShuiyuanDetail(topicId) {
    this._detailPending[topicId] = true;
    this.rebuildCards();
    try {
      await getApp().whenLoginReady();
      const detail = await getShuiyuanDetail(topicId);
      this._detailCache[topicId] = {
        body: (detail && detail.body) || '',
        replies: Array.isArray(detail && detail.replies) ? detail.replies : []
      };
    } catch (err) {
      this._detailCache[topicId] = { body: '', replies: [], error: true };
    } finally {
      delete this._detailPending[topicId];
      this.rebuildCards();
    }
  },

  onSwiperChange(e) {
    const idx = e.detail.current;
    const active = this.data.shuiyuanCards[idx];
    this.setData({
      currentIndex: idx,
      material: active || this.data.material,
      activeTheme: active ? active.cardTheme : 'low',
      activeIsRead: Boolean(active && active.isRead)
    }, () => {
      this.updateNavTitle(idx);
      this.prefetchAround(idx);
      this.markViewed(idx);
    });
  },

  /** 看到即已阅（与普通资讯一致），并告诉首页当前停在哪条 */
  markViewed(idx) {
    const item = this._rawList[idx];
    if (!item || !item.id) return;
    this._autoMarked = this._autoMarked || {};
    if (!this._autoMarked[item.id]) {
      this._autoMarked[item.id] = true;
      if (!this._readMap[item.id]) {
        this._readMap[item.id] = true;
        saveReadMap(this._readMap);
        this.rebuildCards();
      }
    }
    const channel = this.getOpenerEventChannel();
    if (channel && typeof channel.emit === 'function') channel.emit('focusChange', item.id);
  },

  onPrevPost() {
    if (this.data.currentIndex > 0) {
      this.setData({ currentIndex: this.data.currentIndex - 1 });
    }
  },

  onNextPost() {
    if (this.data.currentIndex < this.data.shuiyuanCards.length - 1) {
      this.setData({ currentIndex: this.data.currentIndex + 1 });
    }
  },

  togglePostExpand(e) {
    const id = String(e.currentTarget.dataset.id || '');
    if (!id) return;
    this._expandedMap[id] = !this._expandedMap[id];
    this.rebuildCards();
  },

  setReplyOrder(e) {
    const { id, order } = e.currentTarget.dataset;
    if (!id || !order || this._replyOrderMap[id] === order) return;
    this._replyOrderMap[id] = order;
    this.rebuildCards();
  },

  toggleRead() {
    const active = this.data.shuiyuanCards[this.data.currentIndex];
    const id = active && active.id;
    if (!id) return;
    const next = !this._readMap[id];
    if (next) this._readMap[id] = true;
    else delete this._readMap[id];
    saveReadMap(this._readMap);
    this.rebuildCards();
    wx.showToast({
      title: next ? '已标记已阅' : '已取消已阅',
      icon: 'none',
      duration: 1200
    });
  },

  copyPostBody(e) {
    const id = String(e.currentTarget.dataset.id || '');
    const card = this.data.shuiyuanCards.find((c) => c.id === id) || this.data.shuiyuanCards[this.data.currentIndex];
    const text = (card && (card.postBody || card.reason)) || '';
    if (!text) return;
    wx.setClipboardData({
      data: text,
      success: () => wx.showToast({ title: '已复制主贴正文', icon: 'none', duration: 1200 })
    });
  },

  copyShuiyuanUrl() {
    const active = this.data.shuiyuanCards[this.data.currentIndex] || this.data.material;
    const url = active && active.url;
    if (/^https:\/\/shuiyuan\.sjtu\.edu\.cn\/t\/\d+$/.test(url || '')) {
      wx.setClipboardData({
        data: url,
        success: () => wx.showToast({ title: '已复制水源原帖链接', icon: 'none', duration: 1400 })
      });
      return;
    }
    wx.showToast({ title: '暂无可用原帖链接', icon: 'none' });
  }
});
