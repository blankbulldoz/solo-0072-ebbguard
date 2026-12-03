const base = '/api/ebb/';

export async function api(path, value) {
  const response = await fetch(base + path, value === undefined ? {} : {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(value),
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || '演练请求未完成');
  return result;
}

export function parseInput(element) {
  try { return JSON.parse(element.value); }
  catch { throw new Error('请核对“' + element.labels[0].textContent.trim() + '”中的 JSON 格式。'); }
}

export async function readPacket(input) {
  const file = input.files[0];
  if (!file) throw new Error('请选择交接包文件。');
  if (file.size > 16 * 1024 * 1024) throw new Error('交接包文件不能大于 16 MiB。');
  try { return JSON.parse(await file.text()); }
  catch { throw new Error('无法读取交接包 JSON。'); }
}

export async function downloadPacket(id) {
  const packet = await api('packets/' + id);
  const url = URL.createObjectURL(new Blob([JSON.stringify(packet)], {type: 'application/json'}));
  const link = document.createElement('a');
  link.href = url;
  link.download = 'ebb-' + id.slice(0, 12) + '.json';
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
