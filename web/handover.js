import {request} from "./network.js";
import {encodeBytes, saveArtifact} from "./artifact.js";
import {show} from "./present.js";

const byId = id => document.getElementById(id);

let loaded = null;
let busy = false;

function status(message, error = false) {
  const box = byId("handover-state");
  box.value = message;
  box.toggleAttribute("data-error", error);
}

function stageValue() {
  return Number(byId("handover-stage").value || 0);
}

function pinValue() {
  return byId("handover-pin").valueAsNumber;
}

function brief(summary) {
  return {"交接文件": summary.receipt, "字节数": summary.bytes, "针位数量": summary.width,
          "换标前原片": summary.base, "交接时点": summary.stages};
}

function describe(summary) {
  byId("handover-stage").replaceChildren();
  for (const row of summary.stages) {
    const text = row.stage === 0 ? "换标前"
      : `第 ${row.stage} 次交接 · ${row.input_changed ? `输入 ${row.input_changed}` : ""}` +
        `${row.input_changed && row.output_changed ? " / " : ""}` +
        `${row.output_changed ? `输出 ${row.output_changed}` : ""}`;
    byId("handover-stage").append(new Option(text, String(row.stage)));
  }
  byId("handover-pin").max = String(summary.width - 1);
}

async function inspect() {
  if (!loaded) throw new Error("请先载入交接文件。");
  const result = await request("handinspect", {handover: loaded.wire});
  loaded.summary = result.handover;
  describe(result.handover);
  return result;
}

async function trace() {
  if (!loaded) throw new Error("请先载入交接文件。");
  return request("handtrace", {
    handover: loaded.wire, stage: stageValue(), side: byId("handover-side").value,
    pin: pinValue(),
  });
}

async function exportPiece() {
  if (!loaded) throw new Error("请先载入交接文件。");
  const version = Number(byId("version").value);
  const started = performance.now();
  const chosen = await request("handartifact", {handover: loaded.wire, stage: stageValue(), version});
  const other = await request("handartifact", {
    handover: loaded.wire, stage: stageValue(), version: version === 1 ? 2 : 1,
  });
  const forward = await request("handtrace", {
    handover: loaded.wire, stage: stageValue(), side: byId("handover-side").value,
    pin: pinValue(),
  });
  const check = await request("trace", {left: chosen.wire, side: byId("handover-side").value,
                                        pin: pinValue()});
  const elapsed = Math.round(performance.now() - started);
  if (other.artifact.identity !== chosen.artifact.identity ||
      check.trace.opposite !== forward.trace.opposite) {
    throw new Error("两代复读与追针结果不一致，已停止导出。");
  }
  saveArtifact(chosen.wire, `${stageValue()}-v${version}-${chosen.artifact.receipt}`);
  return {
    artifact: chosen.artifact,
    other_version: other.artifact.version,
    same_identity: true,
    trace: forward.trace,
    opposite: check.trace.opposite,
    elapsed_ms: elapsed,
    within_one_second: elapsed <= 1000,
  };
}

async function run(action) {
  if (busy) return;
  busy = true;
  status("处理中");
  try {
    if (action === "inspect") {
      const result = await inspect();
      show(byId("handover-result"), brief(result.handover));
      status("已核验");
    } else if (action === "trace") {
      const result = await trace();
      show(byId("handover-result"), result.trace);
      status("已追针");
    } else if (action === "export") {
      const result = await exportPiece();
      show(byId("handover-result"), result);
      status(result.elapsed_ms <= 1000 ? "已导出并复读" : "已导出，但复读超时", result.elapsed_ms > 1000);
    } else if (action === "download") {
      if (!loaded) throw new Error("请先载入交接文件。");
      saveArtifact(loaded.wire, `handover-${loaded.summary.receipt.slice(0, 12)}`);
      status("已下载交接文件");
    }
  } catch (error) {
    status("已拒绝", true);
    byId("handover-result").textContent = error.message;
  } finally {
    busy = false;
  }
}

async function readFile(file) {
  byId("handover-file").value = "";
  if (!file) return;
  status("正在读取交接文件");
  if (file.size > 40 * 1024) {
    status("交接文件超过 40 KiB。", true);
    return;
  }
  try {
    loaded = {wire: encodeBytes(new Uint8Array(await file.arrayBuffer()))};
    byId("handover-result").textContent = "";
    await run("inspect");
  } catch (error) {
    loaded = null;
    status("读取失败", true);
    byId("handover-result").textContent = error.message;
  }
}

export function mount() {
  byId("handover-file").addEventListener("change", event => readFile(event.target.files[0]));
  for (const button of document.querySelectorAll("button[data-handover]")) {
    button.addEventListener("click", () => run(button.dataset.handover));
  }
  byId("handover-stage").addEventListener("change", () => {
    if (loaded) run("trace");
  });
  status("等待交接文件");
}
