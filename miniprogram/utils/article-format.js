const ARTICLE_READ_KEY = 'daily_article_read_ids_v1';

const CHANNEL_META = {
  sjtu: {
    key: 'sjtu',
    label: '交大版',
    shortLabel: '交大版',
    tagText: '交大版',
    theme: 'sjtu'
  },
  science_edu: {
    key: 'science_edu',
    label: '科教圈',
    shortLabel: '科教圈',
    tagText: '科教圈',
    theme: 'science_edu'
  },
  university: {
    key: 'university',
    label: '高校群',
    shortLabel: '高校群',
    tagText: '高校群',
    theme: 'university'
  }
};

const SUFFIX_SITE_RE = /(?:--[^—]+--人民网|\s*[_|｜\-－—]\s*(?:[^_|｜\-－—]{2,16}\s*[_|｜\-－—]\s*)?(?:[^_|｜\-－—]{0,18}(?:新闻学术网|新闻网|校园网|门户网|官网|新华网|人民网|光明网|央广网|科学网|中国新闻网|科技日报|第一财经|澎湃新闻|客户端|融媒体|综合新闻|焦点新闻|要闻|快讯|频道|栏目)))$/;

const PREFIX_SITE_RE = /^(?:[^\-—–|｜:：]{2,18}(?:新闻学术网|新闻网|校园网|官网|日报|晚报|客户端|融媒体))\s*[-—–|｜:：]\s*/;

const NEW_PARA_LEAD_RE = /^(?:在[^，。]{1,12}(?:版块|环节|阶段|论坛|会议|活动|方面|期间)|据悉|据介绍|据了解|此外|与此同时|同时|下一步|未来|最后|值得一提的是|会议指出|会议强调|活动现场|此次|本次|近年来|面向未来)/;

const INLINE_LEAD_BREAK_RE = /\s+(?=(?:在[^，。\s]{1,12}(?:版块|环节|阶段|论坛|会议|活动|方面|期间)|据悉|据介绍|据了解|此外|与此同时|下一步|值得一提的是|会议指出|会议强调|活动现场))/g;

function getChannelMeta(channelKey, fallbackLabel) {
  if (channelKey && CHANNEL_META[channelKey]) {
    return CHANNEL_META[channelKey];
  }
  return {
    key: channelKey || 'daily',
    label: fallbackLabel || '每日资讯',
    shortLabel: fallbackLabel || '资讯',
    tagText: fallbackLabel || '每日资讯',
    theme: 'sjtu'
  };
}

function cleanArticleTitle(rawTitle) {
  const normalized = String(rawTitle || '').replace(/\s+/g, ' ').trim();
  if (!normalized) return '';
  let cleaned = normalized.replace(PREFIX_SITE_RE, '').trim();
  // 某些标题有双层后缀，最多剥离两轮
  for (let i = 0; i < 2; i += 1) {
    const next = cleaned.replace(SUFFIX_SITE_RE, '').trim();
    if (next === cleaned) break;
    cleaned = next;
  }
  return cleaned.length >= 6 ? cleaned : normalized;
}

function formatArticleDate(rawDate) {
  const str = String(rawDate || '').trim();
  if (!str) return '';
  const m = str.match(/^(\d{4}-\d{2}-\d{2})(?:[T\s](\d{2}:\d{2}))?/);
  if (!m) return str.slice(0, 16);
  const datePart = m[1];
  const timePart = m[2];
  if (!timePart || timePart === '00:00') return datePart;
  return `${datePart} ${timePart}`;
}

function formatShortDate(rawDate) {
  const full = formatArticleDate(rawDate);
  if (!full) return '';
  return full.length >= 10 ? full.slice(5, 10) : full;
}

function extractSummary(rawText, maxLen) {
  const limit = Number(maxLen) || 74;
  const flat = String(rawText || '')
    .replace(/\r\n?/g, '\n')
    .replace(/\s+/g, ' ')
    .trim();
  if (!flat) return '';
  if (flat.length <= limit) return flat;
  const slice = flat.slice(0, limit);
  const lastPunct = Math.max(
    slice.lastIndexOf('。'),
    slice.lastIndexOf('；'),
    slice.lastIndexOf('，'),
    slice.lastIndexOf('！'),
    slice.lastIndexOf('？')
  );
  if (lastPunct >= Math.floor(limit * 0.55)) {
    const trimmed = slice.slice(0, lastPunct + 1).replace(/[，、；：]+$/, '');
    return `${trimmed}…`;
  }
  return `${slice.replace(/[，、；：]+$/, '')}…`;
}

function splitLongBlock(block) {
  const text = String(block || '').replace(/[ \t]{2,}/g, ' ').trim();
  if (!text) return [];
  if (text.length <= 150) return [text];

  // 按中文句末标点（连同紧跟右引号/括号）切句
  const sentences = text.match(/[^。！？!?]+[。！？!?]*[”’」』）)]*/g);
  if (!sentences || sentences.length <= 1) {
    // 无明显句末标点时，按空格分段（常见于图注拼接）
    const parts = text.split(/\s+/).filter(Boolean);
    if (parts.length <= 1) return [text];
    const grouped = [];
    let buf = '';
    parts.forEach((part) => {
      if (buf && buf.length + part.length > 120) {
        grouped.push(buf.trim());
        buf = part;
      } else {
        buf = buf ? `${buf} ${part}` : part;
      }
    });
    if (buf) grouped.push(buf.trim());
    return grouped;
  }

  const paragraphs = [];
  let current = '';
  let sentenceCount = 0;

  sentences.forEach((rawSentence) => {
    const sentence = rawSentence.trim();
    if (!sentence) return;

    const shouldBreakForLead =
      current.length >= 45 && NEW_PARA_LEAD_RE.test(sentence);
    const shouldBreakForLongNext =
      current.length >= 45 && sentence.length >= 110;
    const shouldBreakForLength =
      current.length >= 135 ||
      (sentenceCount >= 2 && current.length + sentence.length > 185);

    if (current && (shouldBreakForLead || shouldBreakForLongNext || shouldBreakForLength)) {
      paragraphs.push(current.trim());
      current = sentence;
      sentenceCount = 1;
    } else {
      current = current ? `${current}${sentence}` : sentence;
      sentenceCount += 1;
    }
  });

  if (current) paragraphs.push(current.trim());
  return paragraphs;
}

function splitArticleParagraphs(rawText) {
  const normalized = String(rawText || '')
    .replace(/\r\n?/g, '\n')
    .replace(INLINE_LEAD_BREAK_RE, '\n')
    .trim();
  if (!normalized) return [];

  const rawLines = normalized
    .split(/\n+/)
    .map((line) => line.replace(/[ \t]{2,}/g, ' ').trim())
    .filter(Boolean);

  if (!rawLines.length) return [];

  const result = [];
  rawLines.forEach((line) => {
    if (line.length > 160) {
      result.push(...splitLongBlock(line));
    } else {
      result.push(line);
    }
  });
  return result;
}

function estimateReadMinutes(rawText) {
  const len = String(rawText || '').replace(/\s+/g, '').length;
  if (!len) return 0;
  return Math.max(1, Math.round(len / 420));
}

function loadArticleReadMap() {
  try {
    const raw = wx.getStorageSync(ARTICLE_READ_KEY);
    return raw && typeof raw === 'object' ? raw : {};
  } catch (e) {
    return {};
  }
}

function saveArticleReadMap(map) {
  try {
    const keys = Object.keys(map).filter((k) => map[k]);
    const trimmed = {};
    keys.slice(-300).forEach((k) => { trimmed[k] = true; });
    wx.setStorageSync(ARTICLE_READ_KEY, trimmed);
  } catch (e) {
    // ignore storage errors
  }
}

module.exports = {
  getChannelMeta,
  cleanArticleTitle,
  formatArticleDate,
  formatShortDate,
  extractSummary,
  splitArticleParagraphs,
  estimateReadMinutes,
  loadArticleReadMap,
  saveArticleReadMap
};
