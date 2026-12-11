import {request} from "./network.js";
import {encodeBytes} from "./artifact.js";

const field = id => document.getElementById(id);
const MAX_LEGS = 256;

export class RoutePanel {
  constructor(root, list, changed, slots) {
    this.root = root;
    this.changed = changed;
    this.slots = slots;
    this.legs = [];
    this.list = root.querySelector("#route-legs");
    this.select = root.querySelector("#route-example");
    this.file = root.querySelector("#route-file");
    this.select.append(new Option("请选择", ""));
    for (const [key, label] of Object.entries(list)) this.select.append(new Option(label, key));
    root.querySelector("#route-add-example").addEventListener("click", () => this.addExample());
    this.file.addEventListener("change", () => this.addFile(this.file.files[0]));
    root.querySelector("#route-add-left").addEventListener("click", () => this.addSlot("left", "左位"));
    root.querySelector("#route-add-right").addEventListener("click", () => this.addSlot("right", "右位"));
    root.querySelector("#route-clear").addEventListener("click", () => this.clear());
    this.render();
  }

  add(wire, label) {
    if (this.legs.length >= MAX_LEGS) throw new Error("路线最多 256 段。");
    this.legs.push({wire, label});
    this.render();
  }

  addSlot(key, label) {
    const slot = this.slots[key];
    if (!slot?.wire) throw new Error(`请先装入${label}字片。`);
    this.add(slot.wire, label);
  }

  async addExample() {
    const key = this.select.value;
    if (!key) return;
    try {
      this.add((await request(`example/${encodeURIComponent(key)}`)).wire,
               this.select.options[this.select.selectedIndex].textContent);
    } catch (error) {
      this.changed(error.message);
    }
  }

  async addFile(file) {
    this.file.value = "";
    if (!file) return;
    if (file.size > 131072) { this.changed("文件超过 131072 字节。"); return; }
    try {
      this.add(encodeBytes(new Uint8Array(await file.arrayBuffer())), file.name);
    } catch {
      this.changed("读取文件失败。");
    }
  }

  remove(index) {
    this.legs.splice(index, 1);
    this.render();
  }

  clear() {
    this.legs = [];
    this.render();
  }

  payload() {
    if (!this.legs.length) throw new Error("请先按交付顺序加入路线字片。");
    const text = field("keep").value.trim();
    const keep = text ? text.split(/[\s,，、]+/).filter(Boolean).map(part => {
      const station = Number(part);
      if (!Number.isInteger(station)) throw new Error("点名站号请填整数，用逗号或空格隔开。");
      return station;
    }) : [];
    return {route: this.legs.map(leg => leg.wire), keep,
            version: Number(field("version").value)};
  }

  render() {
    this.list.replaceChildren();
    this.legs.forEach((leg, index) => {
      const item = document.createElement("li"), label = document.createElement("span");
      const remove = document.createElement("button");
      label.textContent = `第 ${index + 1} 段 · ${leg.label}`;
      remove.type = "button";
      remove.textContent = "移出";
      remove.addEventListener("click", () => this.remove(index));
      item.append(label, remove);
      this.list.append(item);
    });
    if (!this.legs.length) {
      const empty = document.createElement("li");
      empty.className = "idle";
      empty.textContent = "路线为空；按交付顺序加入字片。";
      this.list.append(empty);
    }
    this.changed();
  }
}
