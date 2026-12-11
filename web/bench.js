function parseParts(value, {strict}) {
  return value.split("|").map(part => {
    const text = part.trim();
    if (text === "") {
      if (strict) throw new Error("每轮请用 JSON 针号数组，多轮用竖线隔开。");
      return null; // 可见范围留空的轮次按全可见（老记录）处理
    }
    try {
      const pins = JSON.parse(text);
      if (Array.isArray(pins)) return pins;
    } catch {
      // One message covers invalid JSON and the wrong array shape.
    }
    throw new Error("每轮请用 JSON 针号数组，多轮用竖线隔开。");
  });
}

export function rounds(light, seen, scope) {
  const l = parseParts(light, {strict: true});
  const s = parseParts(seen, {strict: true});
  if (l.length !== s.length) throw new Error("点亮和实测的轮数不同。");
  const sc = scope === undefined || scope.trim() === "" ? null
    : parseParts(scope, {strict: false});
  if (sc && sc.length !== l.length) throw new Error("可见范围的轮数须与点亮轮数相同；某轮留空表示该轮全可见。");
  return l.map((pins, i) => {
    const row = {light: pins, seen: s[i]};
    if (sc && sc[i]) row.scope = sc[i];
    return row;
  });
}

export function candidates(text) {
  let value;
  try {
    value = JSON.parse(text);
  } catch {
    throw new Error("候选探头表请填写 JSON 数组，例如 [{\"id\":\"T1\",\"scope\":[57,58]}]。");
  }
  if (!Array.isArray(value) || value.length < 1 || value.length > 32) {
    throw new Error("候选探头表须为 1 至 32 项的数组。");
  }
  for (const [i, item] of value.entries()) {
    if (!item || typeof item !== "object" || typeof item.id !== "string" ||
        !Array.isArray(item.scope)) {
      throw new Error(`第 ${i + 1} 张探头表须含字符串 id 与 scope 针号数组。`);
    }
  }
  return value;
}
