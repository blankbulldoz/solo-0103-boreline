import {rounds} from "./bench.js";

const field = id => document.getElementById(id);
const withRight = new Set(["compare", "cascade"]);
const versioned = new Set(["mint", "cascade", "reverse", "recode"]);

export function input(action, left, right) {
  const data = {};
  if (versioned.has(action)) data.version = Number(field("version").value);
  if (action === "mint") {
    try { data.pins = JSON.parse(field("pins").value); }
    catch { throw new Error("针号请填写为 JSON 数组。"); }
    return data;
  }
  if (action === "handout") {
    if (!left.wire) throw new Error("请先装入左位字片。");
    data.left = left.wire;
    try { data.stages = JSON.parse(field("handover-spec").value); }
    catch { throw new Error("交接时点请填写为 JSON 数组。"); }
    if (!Array.isArray(data.stages)) throw new Error("交接时点请填写为 JSON 数组。");
    return data;
  }
  if (action === "fetch") return {receipt: field("receipt").value.trim()};
  if (!left.wire) throw new Error("请先装入左位字片。");
  data.left = left.wire;
  if (withRight.has(action)) {
    if (!right.wire) throw new Error("请先装入右位字片。");
    data.right = right.wire;
  }
  if (action === "trace") {
    data.pin = field("pin").valueAsNumber;
    data.side = field("side").value;
  }
  if (action === "bench") data.rounds = rounds(field("light").value, field("seen").value);
  return data;
}
