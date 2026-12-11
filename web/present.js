const labels = {
  artifact:"字片", stored:"已登记原件", left:"左位", right:"右位", source:"来源", parents:"来源原件摘要",
  version:"代际", bytes:"字节数", receipt:"原件摘要", identity:"接线摘要", width:"针位数量", created:"本次新登记",
  comparison:"对照", same_bytes:"原件一致", same_wiring:"接线一致", rings:"相对错位环", moved:"移位针数",
  best_offsets:"最佳刻度（全部并列）", best_offset:"首选刻度", min_rewired:"最少改接针数", aligned_rings:"对齐后残余环",
  alignment:"刻度偏移对齐", range:"候选范围", candidate_count:"候选刻度数", convention:"刻度约定", note:"约定说明",
  candidates:"各刻度评分", offset:"偏移格数", rewired:"改接针数", best_corrections:"需反向旋回格数", tie:"是否多刻度并列",
  best:"各最佳刻度明细", residual:"对齐后残余错位环", search_ms:"搜索耗时(毫秒)",
  trace:"追针", side:"起始端", pin:"起始针", opposite:"对端针", bench:"点亮核对", matches:"符合预期",
  rounds:"分轮结果", round:"轮次", expected:"预期输出", missing:"缺失读数", extra:"额外读数",
};

const HIDDEN_KEYS = new Set(["ok", "wire", "alignment"]);

function formatOffset(value) {
  return value > 0 ? `+${value}` : String(value);
}

function ringText(ring) {
  return `[${ring.join(", ")}]`;
}

function ringList(root, rings) {
  if (!rings.length) {
    const empty = document.createElement("p");
    empty.className = "align-clean";
    empty.textContent = "对齐后无残余错位环，没有需要返工的针。";
    root.append(empty);
    return;
  }
  const list = document.createElement("ul");
  list.className = "ring-list";
  for (const ring of rings) {
    const item = document.createElement("li");
    const code = document.createElement("code");
    code.textContent = ringText(ring);
    item.append(code, document.createTextNode(` · ${ring.length} 针`));
    list.append(item);
  }
  root.append(list);
}

function alignmentPanel(alignment) {
  const panel = document.createElement("section");
  panel.className = "align-verdict";
  const heading = document.createElement("h3");
  heading.textContent = "刻度偏移对齐结论";
  panel.append(heading);

  const meta = document.createElement("p");
  meta.className = "align-meta";
  meta.textContent = `候选范围 [${alignment.range[0]}, ${alignment.range[1]}] · ${alignment.candidate_count} 个刻度 · 搜索 ${alignment.search_ms ?? "?"} ms · 最少改接 ${alignment.min_rewired} 针`;
  panel.append(meta);

  const scaleLine = document.createElement("div");
  scaleLine.className = "align-scales";
  const scaleLabel = document.createElement("span");
  scaleLabel.className = "align-scale-label";
  scaleLabel.textContent = "最佳刻度：";
  scaleLine.append(scaleLabel);
  for (const offset of alignment.best_offsets) {
    const chip = document.createElement("span");
    chip.className = "offset-chip" + (alignment.tie ? " is-tie" : " is-best");
    chip.textContent = formatOffset(offset);
    chip.title = `右片针号相对左刻度共同偏 ${offset} 格（回绕）；旋回需 ${-offset} 格`;
    scaleLine.append(chip);
  }
  panel.append(scaleLine);

  if (alignment.tie) {
    const warning = document.createElement("p");
    warning.className = "align-warning";
    warning.textContent = `范围内有 ${alignment.best_offsets.length} 个刻度并列最少改接（均为 ${alignment.min_rewired} 针），已全部列出；请逐刻度核对残余环，先不要只凭其中一个开具返工单。`;
    panel.append(warning);
  } else {
    const correction = document.createElement("p");
    correction.className = "align-correction";
    correction.textContent = `右片按 ${formatOffset(alignment.best_offset)} 格共同偏移成形，对齐时把两端编号反向旋回 ${formatOffset(alignment.best_corrections[0])} 格。`;
    panel.append(correction);
  }

  const residualHeading = document.createElement("h4");
  residualHeading.textContent = "对齐后仍然存在的错位环";
  panel.append(residualHeading);

  if (alignment.tie && alignment.best.length > 1) {
    for (const detail of alignment.best) {
      const details = document.createElement("details");
      const summary = document.createElement("summary");
      summary.textContent = `刻度 ${formatOffset(detail.offset)} · 改接 ${detail.rewired} 针 · 残余环 ${detail.rings.length} 组`;
      details.append(summary);
      ringList(details, detail.rings);
      panel.append(details);
    }
  } else {
    ringList(panel, alignment.rings);
  }
  return panel;
}

function rows(values) {
  const list = document.createElement("dl");
  for (const [key, value] of Object.entries(values)) {
    if (HIDDEN_KEYS.has(key)) continue;
    const term = document.createElement("dt"), detail = document.createElement("dd");
    term.textContent = labels[key] ?? key;
    if (Array.isArray(value) && value.some(x => x !== null && typeof x === "object" && !Array.isArray(x))) {
      const group = document.createElement("details"), summary = document.createElement("summary");
      summary.textContent = key === "rounds" ? `${value.length} 轮` : `${value.length} 项`;
      group.append(summary, ...value.map(rows));
      detail.append(group);
    } else if (value !== null && !Array.isArray(value) && typeof value === "object") {
      detail.append(rows(value));
    } else {
      detail.textContent = value === true ? "是" : value === false ? "否" :
        value === "in" ? "输入端" : value === "out" ? "输出端" : Array.isArray(value) ? JSON.stringify(value) : value;
    }
    list.append(term, detail);
  }
  return list;
}

export function show(root, result) {
  root.replaceChildren(rows(result));
  const alignment = result?.comparison?.alignment ?? result?.alignment;
  if (alignment && Array.isArray(alignment.best_offsets)) {
    root.append(alignmentPanel(alignment));
  }
}

export function showRecent(root, recent, select) {
  root.replaceChildren();
  if (!recent.length) root.textContent = "字片柜尚未登记原件。";
  for (const row of recent) {
    const line = document.createElement("div"), button = document.createElement("button"), digest = document.createElement("span");
    line.className = "receipt";
    button.textContent = "填入摘要";
    button.addEventListener("click", () => select(row.receipt));
    digest.textContent = `${row.receipt} · ${row.width} 针 · 第 ${row.version} 代`;
    line.append(button, digest);
    root.append(line);
  }
}
