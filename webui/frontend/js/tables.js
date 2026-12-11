/* AlphaAgents-CN · 表格增强
 * 从 index.html 拆出的独立模块：筛选、排序、分页、粘性表头、行点击详情。
 */
/* ================= 表格增强：筛选 / 排序 / 分页 / 粘性表头 ================= */
const TABLE_PAGE_SIZE = 20;
const tableStates = new WeakMap();
const tableMutating = new WeakSet();

function tableErrorHtml(message, colspan, retryCall) {
  const action = retryCall ? `<button class="icon-btn" onclick="${retryCall}">重试</button>` : '';
  return `<tr><td colspan="${colspan}"><div class="table-error"><span>${escapeHtml(message)}</span>${action}</div></td></tr>`;
}
function tableIsPlaceholderRow(row) {
  if (!row || !row.cells || row.cells.length !== 1) return false;
  const cell = row.cells[0];
  return cell.hasAttribute('colspan') && Number(cell.colSpan || 0) > 1;
}
function tableCellValue(cell) {
  const text = String((cell && (cell.innerText || cell.textContent)) || '').trim();
  const cleaned = text.replace(/[,%+\s]/g, '').replace(/[亿万元]/g, '');
  const num = Number(cleaned);
  return { text, num: text && Number.isFinite(num) ? num : null };
}
function compareTableRows(left, right, index, direction) {
  const a = tableCellValue(left.cells[index]);
  const b = tableCellValue(right.cells[index]);
  let result;
  if (a.num !== null && b.num !== null) result = a.num - b.num;
  else if (a.text === '' || a.text === '--') result = 1;
  else if (b.text === '' || b.text === '--') result = -1;
  else result = a.text.localeCompare(b.text, 'zh-Hans-CN', { numeric: true, sensitivity: 'base' });
  return direction === 'desc' ? -result : result;
}
function buildTableToolbar(table, state) {
  const wrap = table.closest('.table-wrap') || table.parentElement;
  if (!wrap || !wrap.parentNode) return null;
  const stale = wrap.previousElementSibling;
  if (stale && stale.classList.contains('table-tools')) stale.remove();
  const toolbar = document.createElement('div');
  toolbar.className = 'table-tools';
  toolbar.innerHTML = '<input class="table-filter" type="search" placeholder="筛选当前表格…" aria-label="筛选当前表格"><span class="table-count"></span><span class="table-pager"><button class="table-page" data-page="-1" title="上一页" aria-label="上一页">‹</button><span class="table-page-info"></span><button class="table-page" data-page="1" title="下一页" aria-label="下一页">›</button></span>';
  wrap.parentNode.insertBefore(toolbar, wrap);
  const filter = toolbar.querySelector('.table-filter');
  filter.addEventListener('input', () => {
    state.query = filter.value || '';
    state.page = 1;
    applyTableState(table, state);
  });
  toolbar.querySelectorAll('.table-page').forEach(btn => {
    btn.addEventListener('click', () => {
      state.page += Number(btn.dataset.page) || 0;
      applyTableState(table, state);
    });
  });
  wrap.classList.add('table-enhanced');
  return toolbar;
}
function updateTableToolbar(table, state, total, pages) {
  const toolbar = state.toolbar;
  if (!toolbar) return;
  const count = toolbar.querySelector('.table-count');
  const info = toolbar.querySelector('.table-page-info');
  const prev = toolbar.querySelector('.table-page[data-page="-1"]');
  const next = toolbar.querySelector('.table-page[data-page="1"]');
  if (count) count.textContent = `${total} 行`;
  if (info) info.textContent = pages > 0 ? `${state.page} / ${pages}` : '0 / 0';
  if (prev) prev.disabled = state.page <= 1;
  if (next) next.disabled = pages <= 1 || state.page >= pages;
}
function updateTableSortIndicators(table, state) {
  if (!table.tHead || !table.tHead.rows.length) return;
  [...table.tHead.rows[0].cells].forEach((th, index) => {
    th.classList.remove('sort-asc', 'sort-desc');
    if (!th.classList.contains('sortable')) return;
    if (index === state.sortIndex) {
      th.classList.add(state.sortDir === 'desc' ? 'sort-desc' : 'sort-asc');
      th.setAttribute('aria-sort', state.sortDir === 'desc' ? 'descending' : 'ascending');
    } else {
      th.setAttribute('aria-sort', 'none');
    }
  });
}
function applyTableState(table, state) {
  if (!table.tBodies.length) return;
  tableMutating.add(table);
  setTimeout(() => tableMutating.delete(table), 60);
  const tbody = table.tBodies[0];
  const oldEmpty = tbody.querySelector('.table-empty-row');
  if (oldEmpty) oldEmpty.remove();
  const rows = [...tbody.rows];
  const placeholders = rows.filter(tableIsPlaceholderRow);
  const dataRows = rows.filter(row => !tableIsPlaceholderRow(row));
  if (!dataRows.length) {
    if (state.toolbar) state.toolbar.style.display = 'none';
    placeholders.forEach(row => { row.hidden = false; });
    updateTableToolbar(table, state, 0, 0);
    updateTableSortIndicators(table, state);
    return;
  }
  if (state.toolbar) state.toolbar.style.display = '';
  placeholders.forEach(row => { row.hidden = true; });
  let visible = dataRows.slice();
  const query = state.query.trim().toLowerCase();
  if (query) visible = visible.filter(row => String(row.textContent || '').toLowerCase().includes(query));
  if (state.sortIndex >= 0) visible.sort((a, b) => compareTableRows(a, b, state.sortIndex, state.sortDir));
  const total = visible.length;
  const pages = total ? Math.ceil(total / TABLE_PAGE_SIZE) : 0;
  state.page = Math.min(Math.max(1, state.page), pages || 1);
  const start = (state.page - 1) * TABLE_PAGE_SIZE;
  const pageRows = visible.slice(start, start + TABLE_PAGE_SIZE);
  const keep = new Set(pageRows);
  dataRows.forEach(row => { row.hidden = !keep.has(row); });
  const fragment = document.createDocumentFragment();
  pageRows.forEach(row => fragment.appendChild(row));
  tbody.appendChild(fragment);
  if (!total) {
    const empty = document.createElement('tr');
    empty.className = 'table-empty-row';
    const cols = table.tHead && table.tHead.rows.length ? table.tHead.rows[0].cells.length : 1;
    empty.innerHTML = `<td colspan="${Math.max(1, cols)}">没有匹配的行</td>`;
    tbody.appendChild(empty);
  }
  updateTableToolbar(table, state, total, pages);
  updateTableSortIndicators(table, state);
}
function enhanceDataTable(table) {
  if (!table.tHead || !table.tBodies.length) return;
  let state = tableStates.get(table);
  if (!state) {
    state = { query: '', sortIndex: -1, sortDir: 'asc', page: 1, toolbar: null };
    tableStates.set(table, state);
    state.toolbar = buildTableToolbar(table, state);
    [...table.tHead.rows[0].cells].forEach((th, index) => {
      th.setAttribute('scope', 'col');
      const label = (th.textContent || '').trim();
      if (['操作', '报告', '查看'].includes(label)) return;
      th.classList.add('sortable');
      th.title = '点击排序';
      th.setAttribute('aria-sort', 'none');
      th.addEventListener('click', () => {
        if (state.sortIndex === index) state.sortDir = state.sortDir === 'asc' ? 'desc' : 'asc';
        else { state.sortIndex = index; state.sortDir = 'asc'; }
        state.page = 1;
        applyTableState(table, state);
      });
    });
  }
  applyTableState(table, state);
}
function initTableEnhancer() {
  const affected = new Set();
  let scheduled = false;
  const schedule = () => {
    if (scheduled) return;
    scheduled = true;
    setTimeout(() => {
      scheduled = false;
      affected.forEach(table => {
        if (table.isConnected && !tableMutating.has(table)) enhanceDataTable(table);
      });
      affected.clear();
    }, 40);
  };
  document.querySelectorAll('table.data').forEach(table => enhanceDataTable(table));
  const observer = new MutationObserver(mutations => {
    mutations.forEach(mutation => {
      if (mutation.type !== 'childList') return;
      const targetTable = mutation.target.nodeType === 1 && mutation.target.closest
        ? mutation.target.closest('table.data')
        : null;
      if (targetTable && !tableMutating.has(targetTable)) affected.add(targetTable);
      mutation.addedNodes.forEach(node => {
        if (node.nodeType !== 1) return;
        if (node.matches && node.matches('table.data')) affected.add(node);
        if (node.querySelectorAll) node.querySelectorAll('table.data').forEach(table => affected.add(table));
      });
    });
    if (affected.size) schedule();
  });
  observer.observe(document.body, { childList: true, subtree: true });
  // 行点击进入详情：只对带“查看/详情/报告”按钮的行生效，点按钮本身不重复触发
  document.addEventListener('click', event => {
    if (event.target.closest('button, a, input, select, textarea, label')) return;
    const row = event.target.closest('table.data tbody tr');
    if (!row) return;
    const button = [...row.querySelectorAll('button')].find(btn => /查看|详情|报告/.test(btn.textContent || ''));
    if (button) button.click();
  });
}
