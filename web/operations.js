import {rounds} from "./bench.js";

const field = id => document.getElementById(id);
const withRight = new Set(["compare", "cascade"]);
const versioned = new Set(["mint", "cascade", "reverse", "recode", "reconnect"]);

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
  if (action === "bench") data.rounds = rounds(field("light").value, field("seen").value);
  if (action === "reconnect") {
    try { data.admit = JSON.parse(field("admit").value); }
    catch { throw new Error("准用口表请填写为 JSON 对象，键为针号字符串、值为输出口数组。"); }
  }
  return data;
}
