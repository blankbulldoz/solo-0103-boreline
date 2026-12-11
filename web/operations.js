import {rounds, candidates} from "./bench.js";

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
  if (action === "bench") {
    data.rounds = rounds(field("light").value, field("seen").value, field("scope").value);
    data.label = "网页点亮核对";
  }
  if (action === "bench-plan") {
    data.rounds = rounds(field("plan-light").value, field("plan-seen").value, field("plan-scope").value);
    data.candidates = candidates(field("plan-candidates").value);
    data.remaining = field("plan-remaining").valueAsNumber;
    data.label = "网页补测规划";
  }
  return data;
}
