const dual = new Set(["cascade", "compare"]);
let guide;

export async function card(host) {
  const box = document.createElement("section");
  box.className = "card";
  const title = document.createElement("h3");
  const body = document.createElement("p");
  const table = document.createElement("dl");
  title.textContent = "现场处置卡";
  body.className = "idle";
  body.textContent = "执行任一操作后，这里按回执字段给出处置与所需证据。";
  box.append(title, body, table);
  host.append(box);
  try {
    const response = await fetch("api/handoff");
    guide = await response.json();
    if (!guide.ok) guide = null;
  } catch {
    guide = null;
  }
  if (guide) title.textContent = `现场处置卡 · ${guide.guide.guide} 修订 ${guide.guide.revision}`;

  function dispositionFor(draw) {
    if (!guide) return undefined;
    if (draw.stage === "success") {
      const labels = {
        inspect: ["可签收", "整片核验成功才可签收；不凭尾签单独签收"],
        cascade: ["成品可签收", "成品已复读；签收时随附 parents 中的两张来源回执"],
        reverse: ["成品可签收", "反接成品已复读；再次反接应还原来源接线"],
        recode: ["成品可签收", "换代表达接线不变；签收以 identity 相同为准"],
        shelve: ["已登记", "created 为假表示重试命中同回执，不生成新件"],
        fetch: ["已取回", "交付前复算 SHA-256；字节须与回执一致"],
        compare: ["已取证", "same_bytes 与 same_wiring 分开解释；跨代同义不代表同原件"],
        trace: ["已取证", "定向结果只对所选端点成立"],
        bench: ["已核对", "缺失与额外按轮解释，不跨轮并集"],
        mint: ["已制片", "成品须再装入输入位核验后才能签收"],
      };
      const [label, action] = labels[draw.action] ?? ["已完成", "按回执字段继续下一步"];
      return {label, action};
    }
    if (!draw.code) return guide.dispositions.find(item => item.id === "request");
    const row = guide.codes.find(code => code.code === draw.code);
    if (!row) return undefined;
    let id = row.disposition;
    if (id === "resend" && draw.code === "frame_limit" && draw.offset === 131072) id = "remake";
    if (dual.has(draw.action) && (row.stage === "envelope" || row.stage === "inner")) {
      if (draw.slot === "right") id = "other_right";
      else if (draw.slot === "left") id = "other_left";
    }
    return guide.dispositions.find(item => item.id === id);
  }

  return {
    show(draw) {
      table.replaceChildren();
      if (!guide) { body.textContent = "兼容表不可用；按回执 code 与 offset 人工核对。"; return; }
      const row = guide.codes.find(code => code.code === draw.code);
      const disposition = dispositionFor(draw);
      body.textContent = disposition ? `${disposition.label} · ${disposition.action}` : "无匹配处置，先人工核对。";
      const evidence = draw.stage === "success" ? "成功回执含 receipt 与 identity。"
        : (row?.evidence ?? "本机在发出请求前就阻断；没有回执，也没有字片参与判断。");
      for (const [term, detail] of [
        ["所需证据", draw.offset === undefined ? evidence : `${evidence} 本次 offset=${draw.offset}。`],
        ["响应码", draw.code ?? (draw.stage === "success" ? "ok" : "无（本机未发出请求）")],
        ["失败位", draw.slot ?? "无（单张、组合或未接单）"],
      ]) {
        const dt = document.createElement("dt"), dd = document.createElement("dd");
        dt.textContent = term; dd.textContent = detail;
        table.append(dt, dd);
      }
    },
  };
}

export function failure(error, action) {
  const receipt = error.receipt ?? {};
  return {stage: "refusal", action, code: receipt.code, slot: receipt.slot, offset: receipt.offset};
}

export function success(action) {
  return {stage: "success", action};
}
