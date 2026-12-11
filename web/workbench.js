import {request} from "./network.js";
import {Slot} from "./slot.js";
import {input} from "./operations.js";
import {show, showRecent} from "./present.js";
import {saveArtifact} from "./artifact.js";
import {mount as mountHandover} from "./handover.js";

const byId = id => document.getElementById(id);
const state = byId("state"), result = byId("result"), tools = byId("artifact-buttons"), recent = byId("recent");
let current, product, left, right;

function status(message, error = false) {
  state.value = message;
  state.toggleAttribute("data-error", error);
}

function changed() {
  const pending = current;
  current?.abort();
  current = undefined;
  if (pending) status("输入已变更");
}

async function refresh() {
  try {
    const response = await request("cabinet");
    showRecent(recent, response.recent, receipt => { byId("receipt").value = receipt; byId("receipt").focus(); });
  } catch (error) { recent.textContent = error.message; }
}

async function run(action) {
  changed();
  tools.hidden = true;
  product = undefined;
  result.textContent = "";
  const controller = new AbortController();
  current = controller;
  status("处理中");
  try {
    const response = await request(action, input(action, left, right), controller.signal);
    if (current !== controller) return;
    show(result, response);
    status("已完成");
    if (response.wire || response.handover_wire) { product = response; tools.hidden = false; }
    byId("download-handover").hidden = !response.handover_wire;
    byId("download").hidden = !response.wire;
    for (const id of ["use-left", "use-right"]) byId(id).hidden = !response.wire;
    if (action === "shelve") { byId("receipt").value = response.stored.receipt; await refresh(); }
  } catch (error) {
    if (current !== controller) return;
    status("已拒绝", true);
    result.textContent = error.message;
  } finally {
    if (current === controller) current = undefined;
  }
}

try {
  const catalog = await request("examples");
  left = new Slot(byId("left"), catalog.examples, changed);
  right = new Slot(byId("right"), catalog.examples, changed);
  await Promise.all([left.load("alpha"), right.load("beta"), refresh()]);
  document.querySelectorAll("button[data-action],form[data-action]").forEach(control => {
    control.addEventListener(control.tagName === "FORM" ? "submit" : "click", event => {
      event.preventDefault(); run(control.dataset.action);
    });
  });
  byId("refresh").addEventListener("click", refresh);
  for (const [key, slot] of [["left", left], ["right", right]]) {
    byId(`use-${key}`).addEventListener("click", () => slot.insert(product.wire, `成品 ${product.artifact.receipt.slice(0, 12)}`));
  }
  byId("download").addEventListener("click", () => saveArtifact(product.wire, product.artifact.receipt));
  byId("download-handover").addEventListener("click", () => product.handover_wire &&
    saveArtifact(product.handover_wire, `handover-${product.handover.receipt.slice(0, 12)}`));
  mountHandover();
  byId("download").hidden = true;
  byId("download-handover").hidden = true;
} catch (error) {
  status("工位载入失败", true);
  result.textContent = error.message;
}
