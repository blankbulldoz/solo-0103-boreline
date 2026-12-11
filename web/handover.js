import { encodeBytes, saveArtifact } from "./artifact.js";

const byId = id => document.getElementById(id);

function bytesToBase64(bytes) {
  return encodeBytes(bytes);
}

function saveDocument(wire, filename) {
  const bytes = Uint8Array.from(atob(wire), ch => ch.charCodeAt(0));
  const url = URL.createObjectURL(new Blob([bytes], {type: "application/octet-stream"}));
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function shortDigest(value, length = 12) {
  return value ? value.slice(0, length) : "—";
}

async function postHandover(action, data) {
  const response = await fetch(`api/${action}`, {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify(data),
  });
  let result;
  try {
    result = await response.json();
  } catch {
    throw new Error("工位没有返回可读的交接回执。");
  }
  return {status: response.status, result};
}

function setStatus(message, error = false) {
  const status = byId("handover-status");
  status.textContent = message;
  status.classList.toggle("handover-error", error);
}

function renderRefusal(root, result) {
  root.replaceChildren();
  const box = document.createElement("div");
  box.className = "handover-refusal";
  const title = document.createElement("strong");
  title.textContent = `整件拒收 · ${result.code || "refused"}`;
  const message = document.createElement("p");
  message.textContent = result.message || "交接件未通过核验。";
  box.append(title, message);
  const location = [];
  if (result.offset !== undefined && result.offset !== null) {
    location.push(`字节位置 ${result.offset}`);
  }
  const details = result.details || {};
  if (details.station) location.push(`第 ${details.station} 站`);
  if (Array.isArray(details.stations) && details.stations.length) {
    location.push(`涉及站 ${details.stations.join("、")}`);
  }
  if (details.block !== undefined) location.push(`原件块 ${details.block}`);
  if (location.length) {
    const line = document.createElement("p");
    line.className = "handover-location";
    line.textContent = `问题所在：${location.join(" · ")}`;
    box.append(line);
  }
  root.append(box);
}

function metaLine(h) {
  return `核验通过：${h.stations} 站 · ${h.blocks} 个原件块（重复原件共享字节、站站各有位置）· 整件 ${h.bytes} 字节` +
    (h.route ? ` · 路线 ${h.route}` : "") + ` · 文件 SHA-256 ${h.sha256}`;
}

function buildTable(rows, {withWire} = {}) {
  const table = document.createElement("table");
  table.className = "handover-table";
  const columns = ["站序", "站名", "代号/代际", "针数", "BOF 字节", "原件摘要", "接线摘要", "块"];
  if (withWire) columns.push("取回");
  const thead = document.createElement("thead");
  const headRow = document.createElement("tr");
  for (const column of columns) {
    const th = document.createElement("th");
    th.scope = "col";
    th.textContent = column;
    headRow.append(th);
  }
  thead.append(headRow);
  const tbody = document.createElement("tbody");
  for (const row of rows) {
    const tr = document.createElement("tr");
    const code = row.code ?? row.artifact?.version;
    const receipt = row.receipt ?? row.artifact?.receipt;
    const identity = row.identity ?? row.artifact?.identity;
    const width = row.width ?? row.artifact?.width;
    const bytes = row.bytes ?? row.artifact?.bytes;
    const values = [
      String(row.order),
      row.name,
      `${code} · ${code === 1 ? "直列" : "环列"}`,
      String(width),
      String(bytes),
      shortDigest(receipt, 16),
      shortDigest(identity, 16),
      String(row.block ?? row.block_index ?? "—"),
    ];
    for (const value of values) {
      const td = document.createElement("td");
      td.textContent = value;
      tr.append(td);
    }
    if (withWire) {
      const td = document.createElement("td");
      const button = document.createElement("button");
      button.type = "button";
      button.className = "handover-fetch-one";
      button.textContent = "取回 BOF";
      button.addEventListener("click", () => saveArtifact(row.wire, receipt));
      td.append(button);
      tr.append(td);
    }
    tbody.append(tr);
  }
  table.append(thead, tbody);
  return table;
}

export function initHandover() {
  const standardBtn = byId("handover-standard");
  const fileInput = byId("handover-file");
  const openBtn = byId("handover-open");
  const downloadBtn = byId("handover-download");
  const report = byId("handover-report");
  const shelveBox = byId("handover-shelve");
  let pending = null;
  let lastDocument = null;

  downloadBtn.addEventListener("click", () => {
    if (lastDocument) saveDocument(lastDocument.wire, lastDocument.name);
  });

  standardBtn.addEventListener("click", async () => {
    report.replaceChildren();
    setStatus("正在生成标准 32 站交接件…");
    standardBtn.disabled = true;
    try {
      const {result} = await postHandover("handover", {route: "standard"});
      if (!result.ok) {
        renderRefusal(report, result);
        setStatus("标准路线生成被拒收", true);
        return;
      }
      const name = `boreline-route-32-${result.handover.sha256.slice(0, 8)}.brh`;
      lastDocument = {wire: result.file, name};
      downloadBtn.hidden = false;
      report.append(Object.assign(document.createElement("p"), {className: "handover-ok", textContent: metaLine(result.handover)}));
      report.append(buildTable(result.handover.station_rows));
      saveDocument(result.file, name);
      setStatus(`已生成并下载 ${name}（${result.handover.bytes} 字节，上限 40960）。把这一件文件交给另一台工位即可。`);
    } catch (error) {
      setStatus(error.message, true);
      report.textContent = error.message;
    } finally {
      standardBtn.disabled = false;
    }
  });

  fileInput.addEventListener("change", () => {
    const file = fileInput.files[0];
    fileInput.value = "";
    pending = null;
    openBtn.disabled = true;
    report.replaceChildren();
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      const bytes = new Uint8Array(reader.result);
      pending = {wire: bytesToBase64(bytes), name: file.name, size: file.size};
      openBtn.disabled = false;
      setStatus(`已载入收件文件 ${file.name}（${file.size} 字节），可核验并逐站取回。`);
    };
    reader.onerror = () => setStatus("读取交接件失败。", true);
    reader.readAsArrayBuffer(file);
  });

  openBtn.addEventListener("click", async () => {
    if (!pending) return;
    report.replaceChildren();
    setStatus("正在逐层核验交接件并逐站取回…");
    openBtn.disabled = true;
    try {
      const {result} = await postHandover("receive", {
        file: pending.wire,
        shelve: shelveBox.checked,
      });
      if (!result.ok) {
        renderRefusal(report, result);
        setStatus("收件文件被整件拒收", true);
        return;
      }
      const h = result.handover;
      const summary = document.createElement("p");
      summary.className = "handover-ok";
      summary.textContent = metaLine(h) + "；32 站 BOF 已按站备妥，可逐行取回。";
      report.append(summary);
      report.append(buildTable(result.stations, {withWire: true}));
      if (result.registered && result.registered.length) {
        const registered = document.createElement("p");
        registered.className = "handover-ok";
        registered.textContent = `已把 ${result.registered.length} 个原件块登记到本柜：` +
          result.registered.map(row => row.receipt.slice(0, 12)).join("、") + "；可凭回执继续取回。";
        report.append(registered);
      }
      setStatus("交接件核验通过，逐站字节与原件一模一样。");
    } catch (error) {
      setStatus(error.message, true);
      report.textContent = error.message;
    } finally {
      openBtn.disabled = false;
    }
  });
}
