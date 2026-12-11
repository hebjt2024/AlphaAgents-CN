/* AlphaAgents-CN · 多标的对比
 * 独立模块：复用现有 /api/market/kline、/api/strategies、/api/valuation/percentile。
 * 只做展示与客户端计算，不改变后端口径。
 */

const COMPARE_MAX = 4;
let compareChart = null;
let compareRunning = false;

function compareFetch(path, timeoutMs = 8000) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  return apiFetch(path, { signal: controller.signal }).finally(() => clearTimeout(timer));
}
function normalizeCompareTicker(value) {
  const match = String(value || '').match(/(\d{6})/);
  return match ? match[1] : '';
}
function parseCompareTickers() {
  const raw = (($('compareTickers') && $('compareTickers').value) || '')
    .split(/[\s,，;；]+/)
    .map(normalizeCompareTicker)
    .filter(Boolean);
  return [...new Set(raw)].slice(0, COMPARE_MAX);
}
function defaultCompareTickers() {
  const list = [];
  const current = normalizeCompareTicker(($('company') && $('company').value) || '');
  if (current) list.push(current);
  document.querySelectorAll('#watchList .watch-chip').forEach(chip => {
    const ticker = normalizeCompareTicker(chip.dataset.ticker || '');
    if (ticker && !list.includes(ticker) && list.length < COMPARE_MAX) list.push(ticker);
  });
  return list;
}
function loadCompareView() {
  const date = $('compareDate');
  if (date && !date.value) date.value = localDateStr();
  const input = $('compareTickers');
  if (input && !input.value.trim()) {
    const defaults = defaultCompareTickers();
    if (defaults.length) input.value = defaults.join(',');
  }
  if (compareChart) setTimeout(() => compareChart.resize(), 60);
}
function addCurrentToCompare() {
  const ticker = normalizeCompareTicker(($('company') && $('company').value) || '');
  if (!ticker) { showToast('请先填写股票代码', 'err'); return; }
  const input = $('compareTickers');
  const list = parseCompareTickers();
  if (!list.includes(ticker)) {
    if (list.length >= COMPARE_MAX) { showToast(`最多对比 ${COMPARE_MAX} 只`, 'err'); return; }
    list.push(ticker);
    if (input) input.value = list.join(',');
  }
  switchView('compare');
  setTimeout(() => input && input.focus(), 50);
}
function comparePct(value) {
  const number = Number(value);
  if (!Number.isFinite(number)) return '--';
  return `${(number * 100).toFixed(2)}%`;
}
function compareTone(value) {
  const number = Number(value);
  if (!Number.isFinite(number) || number === 0) return '';
  return number > 0 ? 'up' : 'down';
}
function compareVolatility(closes) {
  const returns = [];
  for (let i = 1; i < closes.length; i += 1) {
    if (closes[i - 1] > 0) returns.push(closes[i] / closes[i - 1] - 1);
  }
  if (returns.length < 2) return null;
  const mean = returns.reduce((sum, value) => sum + value, 0) / returns.length;
  const variance = returns.reduce((sum, value) => sum + (value - mean) ** 2, 0) / (returns.length - 1);
  return Math.sqrt(variance) * Math.sqrt(252);
}
function compareWithCloses(closes, days) {
  if (closes.length <= days) return null;
  const past = closes[closes.length - 1 - days];
  return past > 0 ? closes[closes.length - 1] / past - 1 : null;
}
function computeCompareMetrics(items) {
  const rows = (items || []).filter(item => Number.isFinite(Number(item.close)));
  const closes = rows.map(item => Number(item.close));
  if (closes.length < 5) throw new Error('K 线样本不足');
  const last = closes[closes.length - 1];
  const first = closes[0];
  let peak = first;
  let maxDrawdown = 0;
  closes.forEach(close => {
    if (close > peak) peak = close;
    const drawdown = close / peak - 1;
    if (drawdown < maxDrawdown) maxDrawdown = drawdown;
  });
  return {
    last,
    totalReturn: first > 0 ? last / first - 1 : null,
    ret20: compareWithCloses(closes, 20),
    ret60: compareWithCloses(closes, 60),
    volatility: compareVolatility(closes),
    maxDrawdown,
    bars: closes.length,
    series: rows.map(item => ({ date: item.date, value: first > 0 ? Number(item.close) / first * 100 : null })),
  };
}
async function fetchCompareTicker(ticker, endDate, range) {
  const end = endDate ? `&end_date=${encodeURIComponent(endDate)}` : '';
  const [kline, strategy, valuation, search] = await Promise.allSettled([
    compareFetch(`/api/market/kline?ticker=${encodeURIComponent(ticker)}&range=${encodeURIComponent(range)}${end}`),
    compareFetch(`/api/strategies?ticker=${encodeURIComponent(ticker)}${end}`),
    compareFetch(`/api/valuation/percentile?ticker=${encodeURIComponent(ticker)}${endDate ? `&curr_date=${encodeURIComponent(endDate)}` : ''}`, 9000),
    compareFetch(`/api/market/stock-search?q=${encodeURIComponent(ticker)}&limit=1`),
  ]);
  const warnings = [];
  let name = ticker;
  if (search.status === 'fulfilled') {
    const item = (search.value.items || [])[0];
    if (item && item.name) name = item.name;
  }
  if (kline.status !== 'fulfilled' || !kline.value.success || !(kline.value.items || []).length) {
    throw new Error('K 线不可用');
  }
  const metrics = computeCompareMetrics(kline.value.items);
  const summary = strategy.status === 'fulfilled' && strategy.value.success
    ? (strategy.value.summary || {})
    : {};
  const signals = strategy.status === 'fulfilled' && strategy.value.success
    ? (strategy.value.signals || [])
    : [];
  if (strategy.status !== 'fulfilled' || !strategy.value.success) warnings.push('策略扫描不可用');
  const valuationData = valuation.status === 'fulfilled' && valuation.value.success
    ? (valuation.value.valuation || {})
    : null;
  if (!valuationData) warnings.push('估值分位不可用');
  const pe = (valuationData && valuationData.pe_ttm) || {};
  const pb = (valuationData && valuationData.pb) || {};
  return {
    ticker,
    name,
    ok: true,
    ...metrics,
    consensus: summary.consensus || '--',
    strength: summary.strength,
    triggered: summary.triggered || 0,
    total: summary.total || 0,
    topSignals: signals.filter(item => item.triggered).slice(0, 4).map(item => item.name).filter(Boolean),
    valuationText: pe.percentile != null
      ? `PE ${pe.percentile}% · PB ${pb.percentile != null ? `${pb.percentile}%` : '--'}`
      : '--',
    warnings,
  };
}
function renderCompareStats(results) {
  const box = $('compareStats');
  if (!box) return;
  const ok = results.filter(item => item.ok);
  if (!ok.length) { box.style.display = 'none'; return; }
  const best = ok.slice().sort((a, b) => (b.totalReturn || 0) - (a.totalReturn || 0))[0];
  const worst = ok.slice().sort((a, b) => (a.totalReturn || 0) - (b.totalReturn || 0))[0];
  const vols = ok.map(item => item.volatility).filter(value => Number.isFinite(value));
  const avgVol = vols.length ? vols.reduce((sum, value) => sum + value, 0) / vols.length : null;
  box.style.display = '';
  box.innerHTML = `
    <div class="stat"><div class="k">对比标的</div><div class="v">${ok.length}</div><div class="s">最多 ${COMPARE_MAX} 只</div></div>
    <div class="stat"><div class="k">最佳区间收益</div><div class="v ${compareTone(best.totalReturn)}">${comparePct(best.totalReturn)}</div><div class="s">${escapeHtml(best.ticker)} ${escapeHtml(best.name)}</div></div>
    <div class="stat"><div class="k">最差区间收益</div><div class="v ${compareTone(worst.totalReturn)}">${comparePct(worst.totalReturn)}</div><div class="s">${escapeHtml(worst.ticker)} ${escapeHtml(worst.name)}</div></div>
    <div class="stat"><div class="k">平均年化波动</div><div class="v">${avgVol == null ? '--' : `${(avgVol * 100).toFixed(1)}%`}</div><div class="s">日收益标准差年化</div></div>`;
}
function renderCompareTable(results) {
  const body = $('compareRows');
  if (!body) return;
  body.innerHTML = results.map(item => {
    if (!item.ok) {
      return `<tr><td><b>${escapeHtml(item.ticker)}</b></td><td colspan="8" class="muted">加载失败：${escapeHtml(item.error || '未知错误')}</td></tr>`;
    }
    return `<tr>
      <td><b>${escapeHtml(item.ticker)}</b><div class="muted" style="font-size:10px;">${escapeHtml(item.name)}</div></td>
      <td>${item.last.toFixed(2)}</td>
      <td class="${compareTone(item.totalReturn)}">${comparePct(item.totalReturn)}</td>
      <td class="${compareTone(item.ret20)}">${comparePct(item.ret20)}</td>
      <td class="${compareTone(item.ret60)}">${comparePct(item.ret60)}</td>
      <td>${item.volatility == null ? '--' : `${(item.volatility * 100).toFixed(1)}%`}</td>
      <td class="down">${comparePct(item.maxDrawdown)}</td>
      <td>${escapeHtml(item.valuationText)}</td>
      <td>${escapeHtml(item.consensus)}<div class="muted" style="font-size:10px;">${item.triggered}/${item.total || '--'} 项触发 · 强度 ${item.strength == null ? '--' : escapeHtml(String(item.strength))}</div></td>
    </tr>`;
  }).join('') || '<tr><td colspan="9" class="muted">暂无数据</td></tr>';
}
function renderCompareSignals(results) {
  const box = $('compareSignals');
  if (!box) return;
  const ok = results.filter(item => item.ok);
  box.innerHTML = ok.map(item => `
    <div class="compare-signal">
      <h4><span>${escapeHtml(item.ticker)} ${escapeHtml(item.name)}</span><span class="compare-tag">${escapeHtml(item.consensus)}</span></h4>
      <div class="compare-muted">触发 ${item.triggered} 项 / 共 ${item.total || '--'} 项 · 强度 ${item.strength == null ? '--' : escapeHtml(String(item.strength))}</div>
      <div class="compare-tags">${item.topSignals.length
        ? item.topSignals.map(name => `<span class="compare-tag">${escapeHtml(name)}</span>`).join('')
        : '<span class="compare-muted">暂无触发信号</span>'}</div>
    </div>`).join('') || '<span class="muted">暂无可展示的策略信号</span>';
}
function renderCompareChart(results) {
  const box = $('compareChart');
  if (!box) return;
  const ok = results.filter(item => item.ok && item.series.length);
  if (typeof echarts === 'undefined') {
    box.innerHTML = '<div class="empty"><div>图表组件未加载</div></div>';
    return;
  }
  if (!ok.length) {
    if (compareChart) { compareChart.dispose(); compareChart = null; }
    box.innerHTML = '<div class="empty"><div>暂无可对比数据</div></div>';
    return;
  }
  if (!compareChart) {
    box.innerHTML = '';
    compareChart = echarts.init(box, null, { renderer: 'canvas' });
  }
  const light = document.body.classList.contains('light');
  const colors = ['#4f8cff', '#f59e0b', '#22c55e', '#a78bfa'];
  compareChart.setOption({
    animation: false,
    backgroundColor: 'transparent',
    color: colors,
    grid: { left: 56, right: 22, top: 34, bottom: 42 },
    tooltip: {
      trigger: 'axis',
      backgroundColor: light ? '#ffffff' : 'rgba(13,20,34,.95)',
      borderColor: light ? 'rgba(15,23,42,.15)' : 'rgba(148,163,184,.25)',
      textStyle: { color: light ? '#0f172a' : '#e6edf7', fontSize: 11 },
    },
    legend: { top: 0, textStyle: { color: light ? '#475569' : '#a9b6cb', fontSize: 11 } },
    xAxis: {
      type: 'time',
      axisLabel: { color: light ? '#64748b' : '#718096', fontSize: 10 },
      axisLine: { lineStyle: { color: light ? 'rgba(15,23,42,.18)' : 'rgba(148,163,184,.2)' } },
    },
    yAxis: {
      type: 'value',
      scale: true,
      name: '归一净值',
      nameTextStyle: { color: light ? '#64748b' : '#718096', fontSize: 10 },
      axisLabel: { color: light ? '#64748b' : '#718096', fontSize: 10 },
      splitLine: { lineStyle: { color: light ? 'rgba(15,23,42,.08)' : 'rgba(148,163,184,.08)' } },
    },
    series: ok.map(item => ({
      name: `${item.ticker} ${item.name}`,
      type: 'line',
      showSymbol: false,
      data: item.series.map(point => [point.date, point.value]),
      lineStyle: { width: 2 },
      emphasis: { focus: 'series' },
    })),
  }, true);
  compareChart.resize();
}
async function runComparison() {
  if (compareRunning) return;
  const tickers = parseCompareTickers();
  if (tickers.length < 2) { showToast('至少填写 2 只股票代码', 'err'); return; }
  const input = $('compareTickers');
  if (input) input.value = tickers.join(',');
  const date = ($('compareDate') && $('compareDate').value) || '';
  const range = ($('compareRange') && $('compareRange').value) || '1y';
  const button = $('compareRunBtn');
  compareRunning = true;
  if (button) { button.disabled = true; button.textContent = '对比中…'; }
  const body = $('compareRows');
  if (body) body.innerHTML = '<tr class="table-skeleton"><td colspan="9"><div class="skeleton" style="margin:6px 0;"></div><div class="skeleton" style="margin:6px 0;"></div><div class="skeleton" style="margin:6px 0;"></div></td></tr>';
  const stats = $('compareStats');
  if (stats) stats.style.display = 'none';
  const warningsBox = $('compareWarnings');
  if (warningsBox) { warningsBox.style.display = 'none'; warningsBox.innerHTML = ''; }
  const signals = $('compareSignals');
  if (signals) signals.innerHTML = '<span class="muted">加载中…</span>';
  try {
    // 逐只拉取：既避免同一客户端并发触发估值接口，也降低数据源限流概率。
    const results = [];
    for (const ticker of tickers) {
      try {
        results.push(await fetchCompareTicker(ticker, date, range));
      } catch (error) {
        results.push({ ticker, ok: false, error: String(error && error.message ? error.message : error) });
      }
      if (results.some(item => item.ok)) {
        renderCompareStats(results);
        renderCompareTable(results);
        renderCompareChart(results);
        renderCompareSignals(results);
      }
    }
    renderCompareStats(results);
    renderCompareTable(results);
    renderCompareChart(results);
    renderCompareSignals(results);
    const errors = results.filter(item => !item.ok);
    const warnings = results.flatMap(item => (item.warnings || []).map(text => `${item.ticker}: ${text}`));
    if (errors.length || warnings.length) {
      if (warningsBox) {
        warningsBox.style.display = '';
        warningsBox.innerHTML = [
          ...errors.map(item => `<div class="compare-warning">${escapeHtml(item.ticker)} 加载失败：${escapeHtml(item.error || '未知错误')}</div>`),
          ...warnings.map(text => `<div class="compare-warning">${escapeHtml(text)}</div>`),
        ].join('');
      }
    }
    if (!results.some(item => item.ok)) showToast('对比失败：所有标的均无可用数据', 'err');
  } finally {
    compareRunning = false;
    if (button) { button.disabled = false; button.textContent = '开始对比'; }
  }
}

window.addEventListener('resize', () => {
  if (compareChart) compareChart.resize();
});
