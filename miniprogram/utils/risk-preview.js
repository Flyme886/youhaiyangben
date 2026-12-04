function wrapLines(ctx, value, width, font) {
  ctx.font = font;
  const lines = [];
  let line = '';
  for (const character of value) {
    if (line && ctx.measureText(line + character).width > width) {
      lines.push(line);
      line = character;
    } else {
      line += character;
    }
  }
  if (line) lines.push(line);
  return lines;
}

function renderRiskPreview(canvas, material) {
  const width = 640;
  const inset = 36;
  const textWidth = width - inset * 2;
  const ctx = canvas.getContext('2d');
  const font = '"PingFang SC", "Noto Sans CJK SC", sans-serif';
  const blocks = [
    { text: '舆见线索预览', font: '600 24px ' + font, size: 36, gap: 18, color: '#3042b8' },
    { text: material.title, font: '700 36px ' + font, size: 52, gap: 12, color: '#202334' },
    { text: material.reason, font: '400 28px ' + font, size: 42, gap: 24, color: '#353a51' },
    {
      text: ['水源社区', material.publishedAt, '待核实'].filter(Boolean).join(' · '),
      font: '400 24px ' + font, size: 34, gap: 0, color: '#535970'
    }
  ].map((block) => ({
    ...block,
    lines: wrapLines(ctx, String(block.text || '').replace(/\s+/g, ' ').trim(), textWidth, block.font)
  }));
  const height = inset * 2 + blocks.reduce((sum, block) => sum + block.lines.length * block.size + block.gap, 0);
  canvas.width = width;
  canvas.height = height;

  ctx.fillStyle = '#ffffff';
  ctx.fillRect(0, 0, width, height);
  ctx.fillStyle = '#3042b8';
  ctx.fillRect(0, 0, width, 6);
  ctx.textBaseline = 'top';
  let y = inset;
  blocks.forEach((block) => {
    ctx.fillStyle = block.color;
    ctx.font = block.font;
    block.lines.forEach((line) => {
      ctx.fillText(line, inset, y);
      y += block.size;
    });
    y += block.gap;
  });
  return { width, height };
}

module.exports = { renderRiskPreview };
