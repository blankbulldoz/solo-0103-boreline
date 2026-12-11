import {request} from "./network.js";
import {Slot} from "./slot.js";
import {RoutePanel} from "./route.js";
import {input} from "./operations.js";
import {show, showRecent} from "./present.js";
import {saveArtifact} from "./artifact.js";

const byId = id => document.getElementById(id);
const state = byId("state"), result = byId("result"), tools = byId("artifact-buttons"), recent = byId("recent");
let current, product, left, right, route;

function status(message, error = false) {
  state.value = message;
  state.toggleAttribute("data-error", error);
}

function changed(message) {
  const pending = current;
  current?.abort();
  current = undefined;
  if (pending && message) status(message);
  else if (pending) status("输入已变更");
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
    const response = await request(action, action === "route" ? route.payload() : input(action, left, right), controller.signal);
    if (current !== controller) return;
    // A refused route publishes no product and no station sheet, so nothing
    // from it can be loaded into a slot as this run's result.
    if (action === "route" && !response.stations) response.stations = [];
    show(result, response, {
      install: (entry, side) => {
        if (!entry.wire) return;
        (side === "left" ? left : right).insert(entry.wire, `第 ${entry.station} 站 ${entry.artifact.receipt.slice(0, 12)}`);
      },
      save: entry => entry.wire && saveArtifact(entry.wire, entry.artifact.receipt),
    });
    status("已完成");
    if (response.wire) { product = response; tools.hidden = false; }
    if (action === "shelve") { byId("receipt").value = response.stored.receipt; await refresh(); }
  } catch (error) {
    if (current !== controller) return;
    status(error.station === undefined ? "已拒绝" : `第 ${error.station} 站已拒绝`, true);
    result.textContent = error.message;
  } finally {
    if (current === controller) current = undefined;
  }
}

try {
  const catalog = await request("examples");
  left = new Slot(byId("left"), catalog.examples, changed);
  right = new Slot(byId("right"), catalog.examples, changed);
  route = new RoutePanel(byId("route-panel"), catalog.examples, changed, {left, right});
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
} catch (error) {
  status("工位载入失败", true);
  result.textContent = error.message;
}
