function draftText(draft) {
  if (!draft) return '';
  return [draft.title].concat((draft.paragraphs || []).filter(p => !p.omitted).map(p => p.text))
    .concat([draft.signature, draft.date]).filter(v => v && v.trim()).join('\n\n');
}
function draftIssues(draft, stale) {
  if (!draft) return ['请先生成模板'];
  const issues = [];
  if (stale) issues.push('材料已变更，请重新核对模板');
  if (!draft.title.trim() || /【填写/.test(draft.title)) issues.push('请填写标题');
  (draft.paragraphs || []).forEach(p => {
    if (p.omitted && p.necessity !== '必需') return;
    if (!p.text.trim() || /【待补充|【填写/.test(p.text)) issues.push('请补充：'+p.name);
  });
  if (!draft.signature.trim()) issues.push('请填写发布单位');
  if (!draft.date.trim()) issues.push('请填写发布日期');
  return issues;
}
module.exports = { draftText, draftIssues };
