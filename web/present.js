const labels = {
  artifact:"字片", stored:"已登记原件", left:"左位", right:"右位", source:"来源", parents:"来源原件摘要",
  version:"代际", bytes:"字节数", receipt:"原件摘要", identity:"接线摘要", width:"针位数量", created:"本次新登记",
  comparison:"对照", same_bytes:"原件一致", same_wiring:"接线一致", rings:"相对错位环", moved:"移位针数",
  trace:"追针", side:"起始端", pin:"起始针", opposite:"对端针", bench:"点亮核对", matches:"符合预期",
  rounds:"分轮结果", round:"轮次", tag:"轮次编号", scope:"可见范围", scope_full:"老记录全可见",
  expected:"预期输出", missing:"少亮（可见范围内缺失）", extra:"多亮（可见范围内额外）",
  not_visible:"范围外预期（未观测）", contradiction:"范围外实测（记录矛盾）",
  label:"记录组名", review:"合并复核", groups:"点亮组", group:"组号", light:"点亮输入",
  verified:"已验输出", fewer_lit:"少亮记录", more_lit:"多亮记录", never_covered:"从未覆盖输出",
  contradictions:"矛盾轮", pins:"逐针依据", status:"当前判定", coverage_rounds:"覆盖轮号",
  seen_rounds:"确实读对轮号", miss_rounds:"少亮轮号", contradiction_rounds:"矛盾轮号", basis:"逐轮依据",
  observation:"该轮观察", all_verified:"预期针全部有实测证据", clean:"各轮无少亮/多亮/矛盾",
  verified_pins:"已验针汇总", blind_pins:"盲区针（从未覆盖）", has_contradiction:"存在自相矛盾记录",
  plan:"补测规划", candidates:"候选探头表", id:"补测编号", covers:"该表覆盖的盲区",
  blind:"待补盲区", remaining_rounds:"当班剩余轮数", feasible:"存在可补齐组合",
  minimum_rounds:"最少轮数", selection:"建议补测编号", missing_pins:"无表覆盖的针",
  within_remaining:"最少轮数不超过剩余", verdict:"当班结论", reason:"规划说明", planned_only:"规划不等于已验",
};

const enumText = {
  verified:"已验（有确实读到的证据）", fewer_lit:"少亮（覆盖过但未读到）",
  never_covered:"从未覆盖", seen:"读到", missing:"应见未见（少亮）",
  out_of_scope:"本轮可见范围外（未观测）", contradiction:"实测超出可见范围（矛盾）",
  in:"输入端", out:"输出端",
};

function scalar(value) {
  if (value === true) return "是";
  if (value === false) return "否";
  if (value === null) return "—";
  if (typeof value === "string" && enumText[value]) return enumText[value];
  if (Array.isArray(value)) return JSON.stringify(value);
  return value;
}

function rows(values) {
  const list = document.createElement("dl");
  for (const [key, value] of Object.entries(values)) {
    if (key === "ok" || key === "wire") continue;
    const term = document.createElement("dt"), detail = document.createElement("dd");
    term.textContent = labels[key] ?? key;
    if (Array.isArray(value) && value.some(x => x !== null && typeof x === "object" && !Array.isArray(x))) {
      const group = document.createElement("details"), summary = document.createElement("summary");
      summary.textContent = `${value.length} 项`;
      group.append(summary, ...value.map(rows));
      detail.append(group);
    } else if (value !== null && !Array.isArray(value) && typeof value === "object") {
      detail.append(rows(value));
    } else {
      detail.textContent = scalar(value);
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
