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
  if (action === "compare" && field("offset-enabled")?.checked) {
    const low = field("offset-min").valueAsNumber;
    const high = field("offset-max").valueAsNumber;
    if (!Number.isInteger(low) || !Number.isInteger(high) || low > high) {
      throw new Error("偏移候选范围请填写两个整数格数，且最小格不大于最大格。");
    }
    data.offset_range = [low, high];
  }
  if (action === "bench") data.rounds = rounds(field("light").value, field("seen").value);
  return data;
}
