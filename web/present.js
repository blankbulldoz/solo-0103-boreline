const labels = {
  artifact:"字片", stored:"已登记原件", left:"左位", right:"右位", source:"来源", parents:"来源原件摘要",
  version:"代际", bytes:"字节数", receipt:"原件摘要", identity:"接线摘要", width:"针位数量", created:"本次新登记",
  comparison:"对照", same_bytes:"原件一致", same_wiring:"接线一致", rings:"相对错位环", moved:"移位针数",
  trace:"追针", side:"起始端", pin:"起始针", opposite:"对端针", bench:"点亮核对", matches:"符合预期",
  rounds:"分轮结果", round:"轮次", expected:"预期输出", missing:"缺失读数", extra:"额外读数",
  status:"反求结论", fixture_shift:"夹具后挪针数", check:"逐轮复核", expected_seen:"预期夹具实测",
  contradictions:"可复查矛盾", kind:"矛盾类型", signature:"轮次签名",
  inputs:"同类输入针", outputs:"同类输出针", input_count:"输入针数", output_count:"输出针数",
  message:"说明", balanced:"两端数量相等", lit:"点亮针数", seen:"实测针数",
  ambiguous_classes:"仍可互换的针类", ambiguous_class_count:"互换类数量", swap_pairs:"两两互换对数",
  solution_count:"等价接线数", suggestion:"继续区分的补测建议",
  local_wirings:"类内接法数", size:"类内针数", bit:"补测位", light:"点亮输入", results:"各组反求结果",
};

const statusText = {unique:"接线唯一（已交付字片）", ambiguous:"证据不足（仍可互换）", conflict:"记录打架（不发成品）"};
const ARRAY_PREVIEW = 24;

function arrayText(value) {
  if (value.length <= ARRAY_PREVIEW) return JSON.stringify(value);
  return `${JSON.stringify(value.slice(0, ARRAY_PREVIEW))} … 共 ${value.length} 项`;
}

function rows(values) {
  const list = document.createElement("dl");
  for (const [key, value] of Object.entries(values)) {
    if (key === "ok" || key === "wire") continue;
    const term = document.createElement("dt"), detail = document.createElement("dd");
    term.textContent = labels[key] ?? key;
    if (Array.isArray(value) && value.some(x => x !== null && typeof x === "object" && !Array.isArray(x))) {
      const group = document.createElement("details"), summary = document.createElement("summary");
      summary.textContent = `${value.length} 轮`;
      group.append(summary, ...value.map(rows));
      detail.append(group);
    } else if (value !== null && !Array.isArray(value) && typeof value === "object") {
      detail.append(rows(value));
    } else {
      detail.textContent = value === true ? "是" : value === false ? "否" :
        value === "in" ? "输入端" : value === "out" ? "输出端" :
        key === "status" ? (statusText[value] ?? value) :
        Array.isArray(value) ? arrayText(value) : value;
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
