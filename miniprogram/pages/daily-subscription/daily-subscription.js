const { getLatestSections, getShuiyuanRisks, getShuiyuanDetail, getColleges } = require('../../services/daily');
const { guardPage } = require('../../utils/access');
const {
  cleanArticleTitle,
  formatShortDate,
  extractSummary,
  loadArticleReadMap,
  saveArticleReadMap
} = require('../../utils/article-format');

const RISK_LABELS = { urgent: '紧急风险', high: '高风险', medium: '中风险', low: '一般关注' };
const READ_STORAGE_KEY = 'shuiyuan_read_ids_v1';
const FEED_MIN_INTERVAL = 30000;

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
    // ignore storage quota errors
  }
}

Page({
  data: {
    sections: [],
    activeSectionKey: 'sjtu',
    activeSectionDate: '',
    activeSectionItems: [],
    totalArticleCount: 0,
    articleReadCount: 0,
    risks: [],
    displayedRisks: [],
    folded: {},
    loadingFeed: false,
    dailyError: '',
    riskError: '',
    riskUpdated: '',

    sub: { loaded: false, bound: false, text: '' },
    riskFilter: 'all',
    filterCounts: { all: 0, high: 0, medium: 0, low: 0, unread: 0 },
    swiperCurrent: 0,
    activeTheme: 'low',
    readCount: 0,
    progressPercent: 0
  },

  onLoad() {
    this._detailCache = {};
    this._detailPending = {};
    this._readMap = loadReadMap();
    this._articleReadMap = loadArticleReadMap();
    this._rawSections = [];
    this._focusId = '';
    this._lastFeedAt = 0;
    this._unreadIds = {};
  },

  onShow() {
    guardPage(this, 'daily_subscription', 'pages/daily-subscription/daily-subscription').then((allowed) => {
      if (!allowed) return;
      this._readMap = loadReadMap();
      this._articleReadMap = loadArticleReadMap();
      if (this.data.risks.length) this.rebuildCarousel(true);
      if (this._rawSections.length) this.rebuildSections();
      // 从全屏读帖返回时不必立刻重拉，30 秒内复用现有数据
      if (!this._lastFeedAt || Date.now() - this._lastFeedAt > FEED_MIN_INTERVAL) this.loadFeed();
      this.loadSubscription();
      clearInterval(this._feedTimer);
      this._feedTimer = setInterval(() => this.loadFeed(), 60000);
    });
  },

  onHide() {
    clearInterval(this._feedTimer);
  },

  onUnload() {
    this.onHide();
  },

  onPullDownRefresh() {
    this._detailCache = {};
    this.loadSubscription();
    this.loadFeed().finally(() => wx.stopPullDownRefresh());
  },

  async loadSubscription() {
    try {
      await getApp().whenLoginReady();
      const { options = [], groups = [], colleges = [], bound } = await getColleges();
      const all = options.length
        ? options
        : groups.reduce((acc, g) => acc.concat(g.options || []), []);
      const names = colleges
        .map((code) => (all.find((o) => o.code === code) || {}).name)
        .filter(Boolean);
      let text = '推送全校版';
      if (names.length) {
        text = '关注 ' + names.slice(0, 2).join('、') + (names.length > 2 ? ' 等 ' + names.length + ' 个学院' : '');
      }
      this.setData({ sub: { loaded: true, bound: Boolean(bound), text } });
    } catch (err) {
      // 拿不到订阅状态时，保持展示默认的订阅引导卡
      this.setData({ 'sub.loaded': true, 'sub.bound': false });
    }
  },

  async loadFeed() {
    if (this.data.loadingFeed) return;
    this._lastFeedAt = Date.now();
    this.setData({ loadingFeed: true });
    try {
      await getApp().whenLoginReady();
      await Promise.all([
        getLatestSections().then(({ sections }) => {
          this._rawSections = Array.isArray(sections) ? sections : [];
          this.setData({ dailyError: '' }, () => {
            this.rebuildSections();
          });
        }).catch(() => this.setData({ dailyError: '日报栏目加载失败，下拉可重试。' })),
        getShuiyuanRisks().then(({ items, updatedAt }) => {
          const risks = (items || []).map((item) => ({
            ...item,
            id: String(item.id || ''),
            riskLabel: RISK_LABELS[item.riskLevel] || '一般关注',
            cardTheme: getCardTheme(item.riskLevel),
            decoEmoji: pickDecoEmoji(item.title, item.riskLevel),
            progressTime: (item.progressAt || '').slice(5, 16).replace('T', ' ')
          }));
          this.setData({
            risks,
            riskUpdated: (updatedAt || '').slice(5, 16).replace('T', ' '),
            riskError: ''
          }, () => {
            this.rebuildCarousel(true);
          });
        }).catch(() => this.setData({ riskError: '水源暂未刷新，下拉可重试。' }))
      ]);
    } finally {
      this.setData({ loadingFeed: false });
    }
  },

  rebuildCarousel(preserveActiveId) {
    const { risks, riskFilter, displayedRisks, swiperCurrent } = this.data;
    // 优先回到「全屏读帖」里最后看的那条；其次保持当前卡片
    const focusId = this._focusId;
    this._focusId = '';
    const prevActive = focusId || (preserveActiveId && displayedRisks[swiperCurrent] ? displayedRisks[swiperCurrent].id : '');

    const counts = { all: risks.length, high: 0, medium: 0, low: 0, unread: 0 };
    let readCount = 0;
    risks.forEach((item) => {
      counts[item.cardTheme] = (counts[item.cardTheme] || 0) + 1;
      if (this._readMap[item.id]) readCount += 1;
      else counts.unread += 1;
    });

    let filtered = risks;
    if (riskFilter === 'unread') {
      // 「未阅」使用进入筛选时的快照，避免标记已阅后卡片瞬间消失
      filtered = risks.filter((item) => this._unreadIds[item.id]);
    } else if (riskFilter !== 'all') {
      filtered = risks.filter((item) => item.cardTheme === riskFilter);
    }

    const enriched = filtered.map((item) => {
      const detail = this._detailCache[item.id];
      const pending = Boolean(this._detailPending[item.id]);
      const rawReplies = detail && Array.isArray(detail.replies) ? detail.replies : [];
      const replyPreview = rawReplies.slice(0, 2).map((r) => ({
        floor: r.floor,
        time: r.time,
        text: String(r.text || '').replace(/\s+/g, ' ').trim()
      }));

      return {
        ...item,
        isRead: Boolean(this._readMap[item.id]),
        detailLoading: pending && !detail,
        detailLoaded: Boolean(detail),
        postBody: (detail && detail.body) || item.reason || '',
        usingFallback: !(detail && detail.body) && Boolean(item.reason),
        replyPreview,
        replyCount: rawReplies.length,
        moreReplies: Math.max(0, rawReplies.length - replyPreview.length),
        collegeFlag: item.matchedCollege && Array.isArray(item.collegeNames) && item.collegeNames.length
          ? item.collegeNames[0]
          : ''
      };
    });

    let nextIdx = swiperCurrent;
    if (prevActive) {
      const found = enriched.findIndex((item) => item.id === prevActive);
      nextIdx = found >= 0 ? found : Math.min(swiperCurrent, Math.max(0, enriched.length - 1));
    } else {
      nextIdx = Math.min(swiperCurrent, Math.max(0, enriched.length - 1));
    }

    const activeItem = enriched[nextIdx];
    const progressPercent = enriched.length ? Math.round(((nextIdx + 1) / enriched.length) * 100) : 0;

    this.setData({
      filterCounts: counts,
      displayedRisks: enriched,
      swiperCurrent: nextIdx,
      activeTheme: activeItem ? activeItem.cardTheme : 'low',
      readCount,
      progressPercent
    }, () => {
      this.prefetchAround(nextIdx);
    });
  },

  prefetchAround(centerIdx) {
    const list = this.data.displayedRisks || [];
    if (!list.length) return;
    [centerIdx, centerIdx + 1, centerIdx - 1].forEach((idx) => {
      const item = list[idx];
      if (!item || !item.id) return;
      if (this._detailCache[item.id] || this._detailPending[item.id]) return;
      this.fetchDetail(item.id);
    });
  },

  async fetchDetail(topicId) {
    this._detailPending[topicId] = true;
    this.patchCardDetailState(topicId);
    try {
      const detail = await getShuiyuanDetail(topicId);
      this._detailCache[topicId] = {
        body: (detail && detail.body) || '',
        replies: Array.isArray(detail && detail.replies) ? detail.replies : []
      };
    } catch (err) {
      this._detailCache[topicId] = { body: '', replies: [], error: true };
    } finally {
      delete this._detailPending[topicId];
      this.rebuildCarousel(true);
    }
  },

  patchCardDetailState(topicId) {
    const idx = this.data.displayedRisks.findIndex((item) => item.id === topicId);
    if (idx < 0) return;
    this.setData({
      [`displayedRisks[${idx}].detailLoading`]: Boolean(this._detailPending[topicId])
    });
  },

  onFilterChange(e) {
    const filter = e.currentTarget.dataset.filter || 'all';
    if (filter === this.data.riskFilter) return;
    if (filter === 'unread') {
      this._unreadIds = {};
      this.data.risks.forEach((item) => {
        if (!this._readMap[item.id]) this._unreadIds[item.id] = true;
      });
    }
    this.setData({ riskFilter: filter, swiperCurrent: 0 }, () => {
      this.rebuildCarousel(false);
    });
  },

  onSwiperChange(e) {
    const current = e.detail.current;
    const list = this.data.displayedRisks || [];
    const activeItem = list[current];
    const progressPercent = list.length ? Math.round(((current + 1) / list.length) * 100) : 0;
    this.setData({
      swiperCurrent: current,
      activeTheme: activeItem ? activeItem.cardTheme : 'low',
      progressPercent
    }, () => {
      this.prefetchAround(current);
    });
  },

  onPrevCard() {
    if (this.data.swiperCurrent > 0) {
      this.setData({ swiperCurrent: this.data.swiperCurrent - 1 });
    }
  },

  onNextCard() {
    if (this.data.swiperCurrent < this.data.displayedRisks.length - 1) {
      this.setData({ swiperCurrent: this.data.swiperCurrent + 1 });
    }
  },

  onTapCard(e) {
    const idx = Number(e.currentTarget.dataset.index);
    if (Number.isNaN(idx)) return;
    if (idx !== this.data.swiperCurrent) {
      this.setData({ swiperCurrent: idx });
      return;
    }
    const item = this.data.displayedRisks[idx];
    if (item) this.openMaterial({ currentTarget: { dataset: { key: 'shuiyuan', id: item.id } } });
  },

  toggleRead(e) {
    const id = String(e.currentTarget.dataset.id || '');
    if (!id) return;
    const next = !this._readMap[id];
    if (next) this._readMap[id] = true;
    else delete this._readMap[id];
    saveReadMap(this._readMap);
    this.rebuildCarousel(true);
    wx.showToast({
      title: next ? '已标记已阅' : '已取消已阅',
      icon: 'none',
      duration: 1200
    });
  },

  copyShuiyuanUrl(e) {
    const url = e.currentTarget.dataset.url || '';
    if (!/^https:\/\/shuiyuan\.sjtu\.edu\.cn\/t\/\d+$/.test(url)) {
      wx.showToast({ title: '暂无可用原帖链接', icon: 'none' });
      return;
    }
    wx.setClipboardData({
      data: url,
      success: () => {
        wx.showToast({ title: '已复制水源原帖链接', icon: 'none', duration: 1400 });
      }
    });
  },

  rebuildSections() {
    const rawList = Array.isArray(this._rawSections) ? this._rawSections : [];
    let totalArticleCount = 0;
    let articleReadCount = 0;

    const sections = rawList.map((sec) => {
      const items = (sec.items || []).map((entry) => {
        const idStr = String(entry.id || '');
        const isRead = Boolean(this._articleReadMap[idStr]);
        totalArticleCount += 1;
        if (isRead) articleReadCount += 1;
        const collegeNames = Array.isArray(entry.collegeNames) ? entry.collegeNames : [];
        return {
          ...entry,
          id: idStr,
          channel: entry.channel || sec.key,
          label: entry.label || sec.label,
          displayTitle: cleanArticleTitle(entry.title),
          summary: extractSummary(entry.text, 72),
          displayDate: formatShortDate(entry.publishedAt || entry.fetchedAt || sec.date),
          collegeTag: collegeNames.length ? collegeNames[0] : '',
          isRead
        };
      });
      return {
        ...sec,
        items
      };
    });

    let activeKey = this.data.activeSectionKey;
    const hasActive = sections.some((s) => s.key === activeKey);
    if (!hasActive) {
      const firstWithItems = sections.find((s) => s.items.length > 0);
      activeKey = (firstWithItems || sections[0] || {}).key || 'sjtu';
    } else if (!this._userPickedSectionTab) {
      const cur = sections.find((s) => s.key === activeKey);
      if (cur && !cur.items.length) {
        const firstWithItems = sections.find((s) => s.items.length > 0);
        if (firstWithItems) activeKey = firstWithItems.key;
      }
    }

    const activeSection = sections.find((s) => s.key === activeKey) || sections[0] || null;
    this.setData({
      sections,
      activeSectionKey: activeSection ? activeSection.key : activeKey,
      activeSectionDate: (activeSection && activeSection.date) || '',
      activeSectionItems: (activeSection && activeSection.items) || [],
      totalArticleCount,
      articleReadCount
    });
  },

  onSelectSectionTab(e) {
    const key = e.currentTarget.dataset.key;
    if (!key || key === this.data.activeSectionKey) return;
    this._userPickedSectionTab = true;
    const target = this.data.sections.find((s) => s.key === key);
    this.setData({
      activeSectionKey: key,
      activeSectionDate: (target && target.date) || '',
      activeSectionItems: (target && target.items) || []
    });
  },

  toggleSection(e) {
    const key = e.currentTarget.dataset.key;
    this.setData({ ['folded.' + key]: !this.data.folded[key] });
  },

  openMaterial(e) {
    const { key, index, id } = e.currentTarget.dataset;
    let material = null;
    if (key === 'shuiyuan') {
      const list = this.data.displayedRisks.length ? this.data.displayedRisks : this.data.risks;
      const targetIdx = id
        ? list.findIndex((item) => item.id === String(id))
        : Number(index);
      const safeIdx = targetIdx >= 0 ? targetIdx : 0;
      material = list[safeIdx];
      if (material) {
        wx.navigateTo({
          url: '/pages/daily-material/daily-material',
          events: {
            // 全屏读帖里翻到哪条，返回后首页卡片同步定位到那条
            focusChange: (topicId) => { this._focusId = String(topicId || ''); }
          },
          success: ({ eventChannel }) => {
            eventChannel.emit('material', {
              ...material,
              _shuiyuanList: list,
              _currentIndex: safeIdx,
              _detailCache: this._detailCache || {}
            });
          }
        });
      }
      return;
    }
    const section = this.data.sections.find((item) => item.key === key);
    const items = (section && section.items) || [];
    const safeIdx = Math.max(0, Math.min(items.length - 1, Number(index) || 0));
    material = items[safeIdx];
    if (material) {
      if (material.id && !this._articleReadMap[material.id]) {
        this._articleReadMap[material.id] = true;
        saveArticleReadMap(this._articleReadMap);
        this.rebuildSections();
      }
      wx.navigateTo({
        url: '/pages/daily-material/daily-material',
        success: ({ eventChannel }) => eventChannel.emit('material', {
          ...material,
          _articleList: items,
          _currentIndex: safeIdx,
          _channelKey: section.key,
          _channelLabel: section.label
        })
      });
    }
  },

  onSubscribe() {
    wx.navigateTo({ url: '/pages/daily-subscription-guide/daily-subscription-guide' });
  }
});
