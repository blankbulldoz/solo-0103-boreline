import {rounds} from "./bench.js";

const field = id => document.getElementById(id);
const withRight = new Set(["compare", "cascade"]);
const versioned = new Set(["mint", "cascade", "route", "reverse", "recode"]);

export function routeData(left, right, legWires) {
  const wires = [...legWires];
  if (left.wire) wires.push(left.wire);
  if (right.wire) wires.push(right.wire);
  if (!wires.length) throw new Error("请先按顺序加入路线字片。");
  const text = field("keep").value.trim();
  const keep = text ? text.split(/[\s,，、]+/).filter(Boolean).map(part => {
    const station = Number(part);
    if (!Number.isInteger(station)) throw new Error("点名站号请填整数，用逗号或空格隔开。");
    return station;
  }) : [];
  return {route: wires, keep, version: Number(field("version").value)};
}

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
  return data;
}
