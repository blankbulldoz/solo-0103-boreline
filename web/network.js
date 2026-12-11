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
    const failure = new Error(result.offset === undefined ? result.message : `${result.message} 字节位置 ${result.offset}。`);
    failure.status = response.status;
    failure.receipt = result;
    throw failure;
  }
  return result;
}
