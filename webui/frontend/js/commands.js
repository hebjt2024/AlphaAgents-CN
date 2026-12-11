/* AlphaAgents-CN · 命令面板（Ctrl/Cmd+K）
 * 从 index.html 拆出的独立模块：股票搜索、页面切换、快捷操作。
 */
/* ================= 命令面板 ================= */
const COMMAND_VIEWS = [
  ['workbench', '工作台', '标的、分析与快捷工具', '页面 view'],
  ['portfolio', '组合', '持仓、绩效、风险与模拟盘', '页面 view'],
  ['screener', '选股', '全市场多因子选股', '页面 view'],
  ['compare', '对比', '多标的收益、波动与策略共识', '页面 view'],
  ['evaluation', '评估', '历史推荐的命中率与前瞻收益', '页面 view'],
  ['alerts', '告警', '盘中规则、事件与确认', '页面 view'],
  ['reports', '报告中心', '历史分析报告与每日简报', '页面 view'],
  ['settings', '设置', '模型、数据源、定时任务与访问密钥', '页面 view'],
];
const COMMAND_ACTIONS = [
  { label: '开始分析', desc: '运行当前标的的深度分析', keywords: 'start analyze 分析', run: () => startAnalysis() },
  { label: '停止当前分析', desc: '协作式停止正在运行的任务', keywords: 'stop 停止', run: () => stopAnalysis() },
  { label: '打开分析设置', desc: '分析师、流水线、模型与策略', keywords: 'settings 设置 配置', run: () => { switchView('workbench'); openConfigPanel(); } },
  { label: '策略扫描（当前标的）', desc: '运行当前策略组合', keywords: 'strategy 策略 扫描', run: () => loadStrategies() },
  { label: '策略回测（当前选择）', desc: '信号有效性与跟随净值', keywords: 'backtest 回测', run: () => loadStrategyBacktest() },
  { label: '回测 MA5/20', desc: '快速均线回测', keywords: 'ma backtest 回测', run: () => runBacktestQuick() },
  { label: '多标的对比', desc: '比较 2-4 只股票的收益与风险', keywords: 'compare 对比', run: () => switchView('compare') },
  { label: '市场复盘', desc: '指数、情绪、行业与资金流', keywords: 'review 复盘 市场', run: () => loadMarketReview() },
  { label: '每日盘后简报', desc: '复盘 + 预警 + 明日关注', keywords: 'briefing 简报', run: () => loadDailyBriefing() },
  { label: '切换主题', desc: '浅色 / 深色', keywords: 'theme dark light 主题', run: () => toggleTheme() },
];
let cmdItems = [];
let cmdIndex = 0;
let cmdStockResults = [];
let cmdSearchTimer = null;
let cmdSearchSeq = 0;
let cmdSearching = false;

function recentTickers() {
  try {
    const list = JSON.parse(localStorage.getItem('alphaagents.recentTickers') || '[]');
    return Array.isArray(list)
      ? list.filter(t => /^\d{6}$/.test(String(t))).slice(0, 6)
      : [];
  } catch (e) { return []; }
}
function rememberTicker(ticker) {
  const code = String(ticker || '').trim();
  if (!/^\d{6}$/.test(code)) return;
  try {
    const list = recentTickers().filter(t => t !== code);
    list.unshift(code);
    localStorage.setItem('alphaagents.recentTickers', JSON.stringify(list.slice(0, 6)));
  } catch (e) { /* 隐私模式下忽略 */ }
}
function openCommandPalette() {
  const modal = $('cmdModal');
  if (!modal) return;
  modal.classList.add('show');
  const input = $('cmdInput');
  if (input) input.value = '';
  cmdIndex = 0;
  cmdStockResults = [];
  cmdSearching = false;
  cmdSearchSeq++;
  if (cmdSearchTimer) { clearTimeout(cmdSearchTimer); cmdSearchTimer = null; }
  renderCommandPalette();
  setTimeout(() => input && input.focus(), 30);
}
function closeCommandPalette() {
  const modal = $('cmdModal');
  if (modal) modal.classList.remove('show');
  if (cmdSearchTimer) { clearTimeout(cmdSearchTimer); cmdSearchTimer = null; }
  cmdSearchSeq++;
  cmdSearching = false;
}
function onCommandInput() {
  cmdIndex = 0;
  const query = ($('cmdInput') && $('cmdInput').value || '').trim();
  if (cmdSearchTimer) clearTimeout(cmdSearchTimer);
  if (!query) {
    cmdStockResults = [];
    cmdSearching = false;
    renderCommandPalette();
    return;
  }
  cmdStockResults = [];
  cmdSearching = true;
  renderCommandPalette();
  cmdSearchTimer = setTimeout(() => searchCommandStocks(query), 180);
}
async function searchCommandStocks(query) {
  const seq = ++cmdSearchSeq;
  try {
    const data = await apiFetch('/api/market/stock-search?q=' + encodeURIComponent(query) + '&limit=8');
    if (seq !== cmdSearchSeq) return;
    cmdStockResults = (data.items || []).map(item => ({
      ticker: String(item.ticker || ''),
      name: String(item.name || ''),
      market: String(item.market || ''),
    })).filter(item => item.ticker);
  } catch (e) {
    if (seq !== cmdSearchSeq) return;
    cmdStockResults = [];
  }
  cmdSearching = false;
  renderCommandPalette();
}
function commandItemMatches(item, query) {
  if (!query) return true;
  const hay = `${item.label || ''} ${item.desc || ''} ${item.keywords || ''}`.toLowerCase();
  return hay.includes(query);
}
function buildCommandItems() {
  const query = (($('cmdInput') && $('cmdInput').value) || '').trim().toLowerCase();
  const items = [];
  const seen = new Set();
  const pushStock = (ticker, name, market, group) => {
    const key = 'stock:' + ticker;
    if (seen.has(key)) return;
    seen.add(key);
    items.push({
      group,
      label: `${ticker}${name ? ' ' + name : ''}`,
      desc: market || 'A 股',
      hint: group === '最近' ? '最近' : '填入',
      run: () => selectCommandTicker(ticker),
    });
  };
  if (!query) recentTickers().forEach(t => pushStock(t, '', '', '最近'));
  cmdStockResults.forEach(item => pushStock(item.ticker, item.name, item.market, '股票'));
  // 6 位代码在接口返回前先给出可直接填入的项；接口返回后会补上名称
  if (/^\d{6}$/.test(query)) pushStock(query, '', '', '股票');
  COMMAND_VIEWS.filter(item => commandItemMatches({ label: item[1], desc: item[2], keywords: item[3] }, query))
    .forEach(item => items.push({
      group: '页面', label: item[1], desc: item[2], hint: '切换',
      run: () => { closeCommandPalette(); switchView(item[0]); },
    }));
  COMMAND_ACTIONS.filter(item => commandItemMatches(item, query))
    .forEach(item => items.push({
      group: '操作', label: item.label, desc: item.desc, hint: '执行',
      run: () => { closeCommandPalette(); item.run(); },
    }));
  return items;
}
function renderCommandPalette() {
  cmdItems = buildCommandItems();
  if (cmdIndex >= cmdItems.length) cmdIndex = Math.max(0, cmdItems.length - 1);
  const box = $('cmdResults');
  if (!box) return;
  if (!cmdItems.length) {
    box.innerHTML = cmdSearching
      ? '<div class="cmd-empty">正在搜索股票…</div>'
      : '<div class="cmd-empty">没有匹配的命令</div>';
    return;
  }
  const stockLoading = cmdSearching && !cmdStockResults.length
    ? '<div class="cmd-empty" style="padding:6px 12px;text-align:left;">正在搜索股票…</div>'
    : '';
  let html = '';
  let group = '';
  cmdItems.forEach((item, index) => {
    if (item.group !== group) {
      group = item.group;
      html += `<div class="cmd-group">${escapeHtml(group)}</div>`;
    }
    const active = index === cmdIndex;
    html += `<button class="cmd-item ${active ? 'active' : ''}" id="cmd-item-${index}" role="option" onclick="runCommandItem(${index})"><span><span class="cmd-label">${escapeHtml(item.label)}</span>${item.desc ? `<span class="cmd-desc">${escapeHtml(item.desc)}</span>` : ''}</span><span class="cmd-right">${escapeHtml(item.hint || '')}</span></button>`;
  });
  box.innerHTML = stockLoading + html;
  box.querySelectorAll('.cmd-item').forEach((el, index) => {
    el.setAttribute('aria-selected', String(index === cmdIndex));
  });
  const activeEl = box.querySelector('.cmd-item.active');
  if (activeEl) activeEl.scrollIntoView({ block: 'nearest' });
  const input = $('cmdInput');
  if (input && activeEl) input.setAttribute('aria-activedescendant', activeEl.id);
}
function handleCommandKey(event) {
  if (event.key === 'Escape') { event.preventDefault(); closeCommandPalette(); return; }
  if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
    event.preventDefault();
    if (!cmdItems.length) return;
    const delta = event.key === 'ArrowDown' ? 1 : -1;
    cmdIndex = (cmdIndex + delta + cmdItems.length) % cmdItems.length;
    renderCommandPalette();
    return;
  }
  if (event.key === 'Enter') {
    event.preventDefault();
    if (cmdItems[cmdIndex]) runCommandItem(cmdIndex);
  }
}
function runCommandItem(index) {
  const item = cmdItems[index];
  if (!item) return;
  closeCommandPalette();
  try { item.run(); } catch (e) { showToast('命令执行失败: ' + e, 'err'); }
}
function selectCommandTicker(ticker) {
  closeCommandPalette();
  switchView('workbench');
  $('company').value = ticker;
  updateHeroIdentity();
  updateHeroChips();
  updateWorkbenchEmptyState();
  saveWorkbenchState();
  rememberTicker(ticker);
  loadKline();
  showToast('已填入 ' + ticker);
}
