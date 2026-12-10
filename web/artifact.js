export function encodeBytes(bytes) {
  let text = "";
  for (let offset = 0; offset < bytes.length; offset += 8192) {
    text += String.fromCharCode(...bytes.subarray(offset, offset + 8192));
  }
  return btoa(text);
}

export function wireSize(wire) {
  return Math.floor(wire.replace(/=+$/, "").length * 3 / 4);
}

export function saveArtifact(wire, receipt) {
  const bytes = Uint8Array.from(atob(wire), ch => ch.charCodeAt(0));
  const url = URL.createObjectURL(new Blob([bytes], {type: "application/octet-stream"}));
  const link = document.createElement("a");
  link.href = url;
  link.download = `boreline-${receipt.slice(0, 12)}.bof`;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
