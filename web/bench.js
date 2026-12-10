export function rounds(light, seen) {
  const parse = value => value.split("|").map(part => {
    try {
      const pins = JSON.parse(part);
      if (Array.isArray(pins)) return pins;
    } catch {
      // One message covers invalid JSON and the wrong array shape.
    }
    throw new Error("每轮请用 JSON 针号数组，多轮用竖线隔开。");
  });
  const l = parse(light), s = parse(seen);
  if (l.length !== s.length) throw new Error("点亮和实测的轮数不同。");
  return l.map((pins, i) => ({light: pins, seen: s[i]}));
}
