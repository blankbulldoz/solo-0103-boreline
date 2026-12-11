const labels = {
  artifact:"字片", stored:"已登记原件", left:"左位", right:"右位", source:"来源", parents:"来源原件摘要",
  version:"代际", bytes:"字节数", receipt:"原件摘要", identity:"接线摘要", width:"针位数量", created:"本次新登记",
  comparison:"对照", same_bytes:"原件一致", same_wiring:"接线一致", rings:"相对错位环", moved:"移位针数",
  trace:"追针", side:"起始端", pin:"起始针", opposite:"对端针", bench:"点亮核对", matches:"符合预期",
  rounds:"分轮结果", round:"轮次", expected:"预期输出", missing:"缺失读数", extra:"额外读数",
  handover:"交接文件", handover_wire:"交接文件字节", base:"换标前原片", stages:"交接时点",
  stage:"时点", input_changed:"输入端改号", output_changed:"输出端改号",
  input_labels:"输入端标签摘要", output_labels:"输出端标签摘要", entity:"实体端点", input:"输入端实体",
  output:"输出端实体", artifact_identity:"该时点接线摘要", other_version:"另一代", same_identity:"两代接线一致",
  elapsed_ms:"复读毫秒", within_one_second:"限时一秒内",
};

function rows(values) {
  const list = document.createElement("dl");
  for (const [key, value] of Object.entries(values)) {
    if (key === "ok" || key === "wire") continue;
    const term = document.createElement("dt"), detail = document.createElement("dd");
    term.textContent = labels[key] ?? key;
    if (Array.isArray(value) && value.some(x => x !== null && typeof x === "object" && !Array.isArray(x))) {
      const group = document.createElement("details"), summary = document.createElement("summary");
      const stages = value.every(x => x && typeof x === "object" && "stage" in x);
      summary.textContent = stages ? `${value.length} 个交接时点` : `${value.length} 轮`;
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
