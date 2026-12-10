import {request} from "./network.js";
import {encodeBytes, wireSize} from "./artifact.js";

export class Slot {
  constructor(root, list, changed) {
    this.root = root;
    this.changed = changed;
    this.select = root.querySelector("select");
    this.file = root.querySelector("input");
    this.label = root.querySelector(".loaded");
    this.epoch = 0;
    this.values = list;
    this.select.append(new Option("请选择", ""));
    for (const [key, label] of Object.entries(list)) this.select.append(new Option(label, key));
    this.select.addEventListener("change", () => this.load(this.select.value));
    this.file.addEventListener("change", () => this.readFile(this.file.files[0]));
  }

  begin(label) {
    this.wire = undefined;
    this.label.textContent = label;
    this.changed();
    return ++this.epoch;
  }

  finish(epoch, wire, label) {
    if (epoch !== this.epoch) return;
    this.wire = wire;
    this.label.textContent = wire ? `${label} · ${wireSize(wire)} 字节` : label;
    this.changed();
  }

  async load(key) {
    this.select.value = key;
    const epoch = this.begin(key ? "正在载入字片" : "等待字片");
    if (!key) return;
    try {
      this.finish(epoch, (await request(`example/${encodeURIComponent(key)}`)).wire, this.values[key]);
    } catch (error) {
      this.finish(epoch, undefined, error.message);
    }
  }

  async readFile(file) {
    this.file.value = "";
    if (!file) return;
    this.select.value = "";
    const epoch = this.begin("正在读取文件");
    if (file.size > 131072) {
      this.finish(epoch, undefined, "文件超过 131072 字节。");
      return;
    }
    try {
      this.finish(epoch, encodeBytes(new Uint8Array(await file.arrayBuffer())), file.name);
    } catch {
      this.finish(epoch, undefined, "读取文件失败。");
    }
  }

  insert(wire, label) {
    this.select.value = "";
    this.finish(++this.epoch, wire, label);
  }
}
