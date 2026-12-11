const labels = {
  artifact:"字片", stored:"已登记原件", left:"左位", right:"右位", source:"来源", parents:"来源原件摘要",
  version:"代际", bytes:"字节数", receipt:"原件摘要", identity:"接线摘要", width:"针位数量", created:"本次新登记",
  comparison:"对照", same_bytes:"原件一致", same_wiring:"接线一致", rings:"相对错位环", moved:"移位针数",
  trace:"追针", side:"起始端", pin:"起始针", opposite:"对端针", bench:"点亮核对", matches:"符合预期",
  rounds:"分轮结果", round:"轮次", expected:"预期输出", missing:"缺失读数", extra:"额外读数",
  stations:"点名站字片", station:"站号", code:"拒绝代码", message:"拒绝说明", offset:"字节位置",
};

function rows(values) {
  const list = document.createElement("dl");
  for (const [key, value] of Object.entries(values)) {
    if (key === "ok" || key === "wire") continue;
    const term = document.createElement("dt"), detail = document.createElement("dd");
    term.textContent = labels[key] ?? key;
    if (Array.isArray(value) && value.some(x => x !== null && typeof x === "object" && !Array.isArray(x))) {
      const group = document.createElement("details"), summary = document.createElement("summary");
      summary.textContent = key === "stations" ? `${value.length} 站` : `${value.length} 轮`;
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

export function show(root, result, hooks = {}) {
  root.replaceChildren(rows(result));
  // Route results carry one separately readable sheet per named station, so a
  // station's sheet can leave the page without disturbing the final product.
  if (Array.isArray(result.stations)) {
    const shelf = document.createElement("div");
    shelf.className = "station-sheets";
    for (const entry of result.stations) {
      const line = document.createElement("div"), label = document.createElement("span");
      const useLeft = document.createElement("button"), useRight = document.createElement("button");
      const save = document.createElement("button");
      line.className = "receipt";
      label.textContent = `第 ${entry.station} 站` +
        (entry.artifact ? ` · ${entry.artifact.receipt.slice(0, 12)}` : "");
      useLeft.textContent = "装入左位";
      useRight.textContent = "装入右位";
      save.textContent = "下载";
      useLeft.addEventListener("click", () => hooks.install?.(entry, "left"));
      useRight.addEventListener("click", () => hooks.install?.(entry, "right"));
      save.addEventListener("click", () => hooks.save?.(entry));
      line.append(label, useLeft, useRight, save);
      shelf.append(line);
    }
    root.append(shelf);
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
