function applyEdit(text, issue) {
  if (!issue.before || text.indexOf(issue.before) < 0 || text.indexOf(issue.before) !== text.lastIndexOf(issue.before)) throw new Error('这条建议已过期，请重新检查');
  const replacement = issue.kind === 'insert_after' ? issue.before + '\n\n' + issue.after : issue.after;
  return text.replace(issue.before, () => replacement);
}
function slots(text) {
  const found = []; const re = /【[^【】\n]{1,120}】/g; let m;
  while ((m = re.exec(text))) found.push({label:m[0].slice(1,-1), start:m.index, end:m.index+m[0].length});
  return found;
}
module.exports = {applyEdit, slots};
// Keep independent suggestions, re-anchor insertions after a replaced passage.
function remainingIssues(issues, applied, text) {
  return issues.filter(x=>x.id!==applied.id).map(x=>{
    if(x.kind==='insert_after' && x.before===applied.before && applied.kind==='replace')return Object.assign({},x,{before:applied.after});
    return x;
  }).filter(x=>!x.before || (text.indexOf(x.before)>=0 && text.indexOf(x.before)===text.lastIndexOf(x.before)));
}
function manualChange(before, after) {
  if(before===after)return null;
  let start=0;while(start<before.length&&start<after.length&&before[start]===after[start])start++;
  let oldEnd=before.length,newEnd=after.length;
  while(oldEnd>start&&newEnd>start&&before[oldEnd-1]===after[newEnd-1]){oldEnd--;newEnd--;}
  // Capture complete changed paragraphs so a fact isn't recorded as individual keystrokes.
  const left=after.lastIndexOf('\n',start-1)+1;
  const right=after.indexOf('\n',newEnd);
  const oldRight=before.indexOf('\n',oldEnd);
  return {before:before.slice(left,oldRight<0?before.length:oldRight),after:after.slice(left,right<0?after.length:right)};
}
module.exports.remainingIssues=remainingIssues;
module.exports.manualChange=manualChange;
