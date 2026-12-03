export const byId = id => document.getElementById(id);

export function node(tag, text, className) {
  const el = document.createElement(tag);
  if (text !== undefined) el.textContent = text;
  if (className) el.className = className;
  return el;
}

export function table(headings, rows) {
  const wrap = node('div', undefined, 'scroll-table');
  const grid = node('table');
  const header = grid.createTHead().insertRow();
  headings.forEach(heading => {
    const cell = node('th', heading);
    cell.scope = 'col';
    header.append(cell);
  });
  const body = grid.createTBody();
  rows.forEach(row => {
    const dest = body.insertRow();
    row.forEach(value => { dest.insertCell().textContent = value ?? '—'; });
  });
  wrap.append(grid);
  return wrap;
}

export function details(title, content) {
  const element = node('details', undefined, 'pair-detail');
  element.append(node('summary', title), content);
  return element;
}

export function selectOptions(select, rows, placeholder) {
  const previous = select.value;
  select.replaceChildren(new Option(placeholder, ''), ...rows.map(row => new Option(row.label, row.id)));
  if (rows.some(row => row.id === previous)) select.value = previous;
}
