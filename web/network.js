export async function request(route, data, signal) {
  const options = data === undefined ? {signal} : {
    method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(data), signal,
  };
  const response = await fetch(`api/${route}`, options);
  let result;
  try {
    result = await response.json();
  } catch (error) {
    if (error.name === "AbortError") throw error;
    throw new Error("工位没有返回可读回执。");
  }
  if (!response.ok || !result.ok) {
    const where = result.station === undefined ? "" : `第 ${result.station} 站 · `;
    const offset = result.offset === undefined ? "" : ` 字节位置 ${result.offset}。`;
    const error = new Error(`${where}${result.message}${offset}`);
    error.refusal = result;
    error.station = result.station;
    throw error;
  }
  return result;
}
