/* AlphaAgents-CN · WebUI 主逻辑
 * 从 index.html 的内联 <script> 拆出；commands/tables/compare 先加载，
 * 本文件最后加载并执行 init()。
 */
/* ================= 基础工具 ================= */
const $ = id => document.getElementById(id);
const state = {
  ws: null,
  reconnectTimer: null,
  heartbeatTimer: null,
  connected: false,
  running: false,
  activeJob: '',
  restoredJobId: '',
  jobStatus: '',
  jobPollTimer: null,
  jobPollInFlight: false,
  autoScroll: true,
  logFilter: 'all',
  msgCount: 0,
  startTime: 0,
  elapsedTimer: null,
  pipelinePreset: 'standard',
  nodeStatus: {},
  currentNode: '',
  reports: [],
  briefings: [],
  lastResult: null,
  modalReport: null,
  plainText: false,
  presets: {},
  defaults: null,
  klineRange: 'all',
  klineChartInstance: null,
  lastKlineItems: null,
  theme: 'dark',
  strategyMeta: [],
  defaultStrategyKeys: [],
  parallelAnalysts: true,
  activeStrategies: [],
  strategyScanning: false,
  strategyScanned: false,
  strategyBacktestChart: null,
  lastAlerts: null,
  lastMarketReview: null,
  lastDailyBriefing: null,
  sectorHistoryChart: null,
  activeTab: 'progress',
  activeView: 'workbench',
  unreadLogs: 0,
  lastDecision: '',
  portfolioChart: null,
  paperReport: null,
  evaluation: null,
  northboundChart: null,
  realtimeChart: null,
  alertRules: [],
  screenerRun: null,
  socialChart: null,
  macroChart: null,
  user: null,
  multiUser: false,
};

const ANALYST_LABELS = {
  market: '市场分析师', social: '舆情分析师', news: '新闻分析师', fundamentals: '基本面分析师',
};
const NODE_INFO = {
  'Strategy Scanner':      { phase: 'strategy', label: '策略扫描' },
  'Parallel Analysts':     { phase: 'analysts', label: '分析团队（并行）' },
  'Market Analyst':        { phase: 'analysts', label: '市场分析师' },
  'Social Analyst':        { phase: 'analysts', label: '舆情分析师' },
  'News Analyst':          { phase: 'analysts', label: '新闻分析师' },
  'Fundamentals Analyst':  { phase: 'analysts', label: '基本面分析师' },
  'Bull Researcher':       { phase: 'debate', label: '多头研究员' },
  'Bear Researcher':       { phase: 'debate', label: '空头研究员' },
  'Research Manager':      { phase: 'debate', label: '研究经理' },
  'Trader':                { phase: 'trader', label: '交易员' },
  'Aggressive Analyst':    { phase: 'risk', label: '激进风控' },
  'Conservative Analyst':  { phase: 'risk', label: '保守风控' },
  'Neutral Analyst':       { phase: 'risk', label: '中性风控' },
  'Portfolio Manager':     { phase: 'portfolio', label: '组合经理' },
};
const PHASES = [
  { key: 'strategy', name: '策略信号', desc: '按本次选择运行策略组合', toggle: null },
  { key: 'analysts', name: '分析团队', desc: '行情 / 舆情 / 新闻 / 基本面', toggle: null },
  { key: 'debate', name: '多空辩论', desc: 'Bull / Bear / 研究经理', toggle: 'phaseDebate' },
  { key: 'trader', name: '交易执行', desc: '交易员制定执行方案', toggle: 'phaseTrader' },
  { key: 'risk', name: '风险辩论', desc: '激进 / 中性 / 保守', toggle: 'phaseRisk' },
  { key: 'portfolio', name: '最终裁决', desc: '组合经理输出决策', toggle: null },
];

const PROVIDER_DEFAULT_MODELS = {
  anthropic:  { deep: 'MiniMax-M3', quick: 'MiniMax-M3.1-Flash' },
  openai:     { deep: 'gpt-4.1', quick: 'gpt-4o-mini' },
  google:     { deep: 'gemini-2.5-pro', quick: 'gemini-2.5-flash' },
  xai:        { deep: 'grok-4-0709', quick: 'grok-4-1-fast-non-reasoning' },
  openrouter: { deep: 'z-ai/glm-4.5-air:free', quick: 'z-ai/glm-4.5-air:free' },
  ollama:     { deep: 'qwen3:latest', quick: 'qwen3:latest' },
};

const STRATEGY_FALLBACK_META = [
  { key: 'bull_trend', name: '多头趋势', category: '趋势', description: '均线多头排列 + 低乖离' },
  { key: 'ma_golden_cross', name: '均线金叉', category: '趋势', description: 'MA5/MA10、MA10/MA20 金叉' },
  { key: 'macd_cross', name: 'MACD 金叉', category: '趋势', description: 'MACD 上穿信号线' },
  { key: 'volume_breakout', name: '放量突破', category: '量价', description: '突破近 20 日高点 + 放量' },
  { key: 'shrink_pullback', name: '缩量回踩', category: '量价', description: '回踩均线 + 缩量' },
  { key: 'bottom_volume', name: '底部放量', category: '反转', description: '低位放量阳线' },
  { key: 'rsi_reversal', name: 'RSI 超跌反转', category: '反转', description: 'RSI 低位拐头' },
  { key: 'boll_rebound', name: '布林下轨反弹', category: '反转', description: '触及下轨后收回' },
  { key: 'dragon_head', name: '龙头策略', category: '强势', description: '强势龙头趋势延续' },
  { key: 'one_yang_three_yin', name: '一阳夹三阴', category: '形态', description: '三阴后阳线反包' },
  { key: 'box_oscillation', name: '箱体震荡', category: '形态', description: '区间高抛低吸' },
  { key: 'platform_breakout', name: '平台突破', category: '形态', description: '窄幅平台放量突破' },
  { key: 'chan_theory', name: '缠论（简化）', category: '理论', description: '分型/笔/中枢' },
  { key: 'wave_theory', name: '波浪理论（简化）', category: '理论', description: '5 浪结构' },
  { key: 'emotion_cycle', name: '情绪周期', category: '情绪', description: '冰点/修复/升温/高潮/退潮' },
];
const DEFAULT_STRATEGY_KEYS_JS = ['bull_trend', 'ma_golden_cross', 'volume_breakout', 'shrink_pullback', 'bottom_volume', 'box_oscillation'];

// 核心工具（HTML 转义 / Markdown 渲染 / API 客户端 / 轻提示 / 格式化）
// 已抽到 /static/js/core.js，此处直接复用，避免两套实现漂移。
const { escapeHtml, renderMarkdown, showToast, apiFetch } = window.Core;
const { looksLikeMarkdown, localDateStr, fmtPct, fmtAmount } = window.Core;
function decisionClass(decision) {
  const d = String(decision || '').toUpperCase();
  if (d === 'BUY' || d === 'OVERWEIGHT') return 'buy';
  if (d === 'SELL' || d === 'UNDERWEIGHT') return 'sell';
  return 'hold';
}
function decisionLabel(decision) {
  const d = String(decision || 'HOLD').toUpperCase();
  return ({
    BUY: '📈 买入 BUY', OVERWEIGHT: '📈 超配 OVERWEIGHT',
    SELL: '📉 卖出 SELL', UNDERWEIGHT: '📉 低配 UNDERWEIGHT',
  })[d] || '⚖️ 持有 HOLD';
}

/* ================= 登录 / 风险确认 ================= */
async function initAuth() {
  try {
    const config = await apiFetch('/api/auth/config');
    state.multiUser = !!config.multi_user;
    if (!state.multiUser) return;
    const token = window.Core.getApiKey();
    if (!token) { clearActiveJob(); showLogin(); return; }
    try {
      const me = await apiFetch('/api/auth/me');
      if (me.success && me.user) {
        state.user = me.user;
        renderUserChip();
        if (!me.user.risk_ack_at) showRiskAck();
        else $('authModal').classList.remove('show');
      } else {
        clearActiveJob();
        showLogin();
      }
    } catch (e) {
      clearActiveJob();
      window.Core.setApiKey('');
      showLogin();
    }
  } catch (e) {
    /* 单用户模式或接口不可用时不影响使用 */
  }
}
function showLogin() {
  $('authLoginPane').style.display = 'block';
  $('authRiskPane').style.display = 'none';
  $('authError').style.display = 'none';
  $('authModal').classList.add('show');
}
function showRiskAck() {
  $('authLoginPane').style.display = 'none';
  $('authRiskPane').style.display = 'block';
  $('authModal').classList.add('show');
}
function renderUserChip() {
  if (!state.user) return;
  const chip = $('userChip');
  chip.style.display = 'inline';
  chip.textContent = `${state.user.display_name || state.user.username} · ${state.user.role}`;
  $('logoutBtn').style.display = 'inline-block';
}
async function loginUser() {
  const username = ($('authUsername').value || '').trim();
  const password = $('authPassword').value || '';
  if (!username || !password) { showAuthError('请输入用户名和密码'); return; }
  try {
    const data = await apiFetch('/api/auth/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username, password }),
    });
    if (!data.success || !data.token) throw new Error(data.message || '登录失败');
    clearActiveJob();
    window.Core.setApiKey(data.token);
    location.reload();
  } catch (e) {
    showAuthError('登录失败: ' + e);
  }
}
function showAuthError(message) {
  $('authError').textContent = message;
  $('authError').style.display = 'block';
}
async function ackRisk() {
  try {
    const data = await apiFetch('/api/auth/risk-ack', { method: 'POST' });
    if (!data.success) throw new Error(data.message || '确认失败');
    location.reload();
  } catch (e) {
    showAuthError('确认失败: ' + e);
  }
}
async function logoutUser() {
  try { await apiFetch('/api/auth/logout', { method: 'POST' }); } catch (e) { /* ignore */ }
  clearActiveJob();
  window.Core.setApiKey('');
  location.reload();
}

/* ================= 视图切换 ================= */
function switchView(view) {
  state.activeView = view;
  document.body.classList.remove('mobile-config-open');
  document.querySelectorAll('.view').forEach(v => v.classList.remove('active'));
  $('view-' + view).classList.add('active');
  document.querySelectorAll('.nav button').forEach(b => b.classList.toggle('active', b.dataset.view === view));
  const mobileActive = ['workbench', 'portfolio', 'screener', 'alerts'].includes(view) ? view : 'more';
  document.querySelectorAll('.mobile-nav button').forEach(b => b.classList.toggle('active', b.dataset.mobileView === mobileActive));
  saveWorkbenchState();
  if (view === 'reports') loadReports();
  if (view === 'settings') loadSettings();
  if (view === 'portfolio') loadPortfolio();
  if (view === 'screener') loadLatestScreener();
  if (view === 'compare') loadCompareView();
  if (view === 'evaluation') loadEvaluation();
  if (view === 'alerts') loadAlerts();
  if (view === 'workbench' && state.klineChartInstance) {
    setTimeout(() => state.klineChartInstance.resize(), 60);
  }
  if (view === 'portfolio' && state.portfolioChart) {
    setTimeout(() => state.portfolioChart.resize(), 60);
  }
}

/* ================= WebSocket ================= */
function connectWS() {
  const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
  // 鉴权开启时（后端配置了 WEBUI_API_KEY），浏览器无法为 WebSocket 设置
  // 自定义请求头，因此通过查询参数传递。
  const apiKey = window.Core.getApiKey();
  const query = apiKey ? '?api_key=' + encodeURIComponent(apiKey) : '';
  state.ws = new WebSocket(`${proto}//${location.host}/ws${query}`);
  state.ws.onopen = () => {
    state.connected = true;
    setConn('on', '已连接');
    startHeartbeat();
    refreshStartBtn();
    resumeActiveJob();
  };
  state.ws.onclose = () => {
    state.connected = false;
    setConn('', '连接断开');
    stopHeartbeat();
    refreshStartBtn();
    if (!state.reconnectTimer) state.reconnectTimer = setTimeout(connectWS, 2500);
  };
  state.ws.onerror = () => setConn('', '连接错误');
  state.ws.onmessage = ev => {
    try { handleMessage(JSON.parse(ev.data)); } catch (e) { console.error(e); }
  };
}
function setConn(cls, text) {
  $('connDot').className = 'dot ' + cls;
  $('connText').textContent = text;
}
function startHeartbeat() {
  stopHeartbeat();
  state.heartbeatTimer = setInterval(() => {
    if (state.ws && state.ws.readyState === WebSocket.OPEN) state.ws.send('ping');
  }, 30000);
}
function stopHeartbeat() {
  if (state.heartbeatTimer) { clearInterval(state.heartbeatTimer); state.heartbeatTimer = null; }
}
function refreshStartBtn() {
  const hasCompany = !!String(($('company') && $('company').value) || '').trim();
  const disabled = state.running || !state.connected || !hasCompany;
  ['startBtn', 'heroStartBtn'].forEach(id => {
    const btn = $(id);
    if (btn) {
      btn.disabled = disabled;
      btn.textContent = state.running ? '分析中…' : (hasCompany ? '开始分析' : '先选标的');
    }
  });
}

/* ================= 消息处理 ================= */
function handleMessage(msg) {
  if (!msg || typeof msg !== 'object') return;
  const jobId = msg.job_id || (msg.data && msg.data.job_id) || '';
  if (state.activeJob && jobId !== state.activeJob) return;
  if (msg.type === 'status') {
    if (!state.activeJob) {
      resumeActiveJob();
      if (!state.activeJob || (jobId && jobId !== state.activeJob)) return;
    }
  } else if (!state.activeJob || !jobId || jobId !== state.activeJob) {
    return;
  }
  switch (msg.type) {
    case 'status':
      if (msg.data && msg.data.running) {
        state.running = true;
        state.startTime = Date.now();
        startElapsed();
        setRunningUI(true);
        setConn('run', '分析中…');
        $('pipelineStatus').textContent = '分析中…';
      }
      break;
    case 'analysis_start':
      if (state.activeJob) ensureJobPolling();
      state.running = true;
      state.startTime = Date.now();
      state.nodeStatus = {};
      state.currentNode = '';
      state.lastResult = null;
      state.lastDecision = '';
      state.activeStrategies = (msg.data && msg.data.strategies) || selectedStrategies();
      state.strategyScanning = false;
      state.strategyScanned = false;
      renderStrategyStrip();
      clearLogs();
      clearResultTab();
      switchTab('progress');
      setRunningUI(true);
      startElapsed();
      updateHeroIdentity();
      updateHeroChips();
      updatePipeline();
      if (msg.data && msg.data.pipeline) {
        renderPipelineFromConfig(msg.data.pipeline);
      }
      addEntry('system', '系统', '分析任务已启动');
      showToast('分析已启动，正在获取数据并运行智能体…');
      setConn('run', '分析中…');
      break;
    case 'node_change':
      markNode(msg.data.node);
      addNodeEntry(msg.data.display || msg.data.node);
      updatePipelineProgress();
      break;
    case 'message':
      addMessageEntry(msg.data);
      break;
    case 'progress':
      addEntry('system', '系统', msg.data.message || '');
      break;
    case 'report_ready':
      addReportEntry(msg.data);
      break;
    case 'analysis_complete':
      finishAnalysis(msg.data || {}, 'completed');
      clearActiveJob(jobId);
      break;
    case 'alert_events': {
      const evs = msg.events || [];
      if (evs.length) {
        showToast(`盘中告警触发 ${evs.length} 条：${evs[0].message || ''}`, 'err');
      }
      break;
    }
    case 'news_synced':
      if (msg.inserted) {
        showToast(`7×24 消息中心新增 ${msg.inserted} 条快讯/公告`, 'ok');
      }
      break;
    case 'error':
      failAnalysis((msg.data && msg.data.message) || '未知错误', msg.data && msg.data.traceback, jobId);
      break;
  }
}
function setRunningUI(running) {
  if (running) setStopPending(false);
  ['stopBtn', 'heroStopBtn'].forEach(id => {
    const btn = $(id);
    if (btn) btn.style.display = running ? 'inline-flex' : 'none';
  });
  $('elapsedBox').classList.toggle('running', running);
  document.querySelectorAll('.input, .select').forEach(el => {
    if (el.id !== 'reportSearch') el.disabled = running;
  });
  document.querySelectorAll('.switch input, .check input, .preset').forEach(el => el.disabled = running);
  if (!running) $('phaseRisk').disabled = !$('phaseTrader').checked;
  refreshStartBtn();
}

/* ================= 图编排 ================= */
function selectedAnalysts() {
  return [...document.querySelectorAll('#analystChecks input:checked')].map(i => i.value);
}
function isPhaseEnabled(phaseKey) {
  if (phaseKey === 'analysts') return selectedAnalysts().length > 0;
  if (phaseKey === 'portfolio') return true;
  const map = { debate: 'phaseDebate', trader: 'phaseTrader', risk: 'phaseRisk' };
  const el = $(map[phaseKey]);
  return el ? el.checked : true;
}
function phaseNodes(phaseKey) {
  if (phaseKey === 'analysts') {
    if (state.parallelAnalysts && selectedAnalysts().length > 1) return ['Parallel Analysts'];
    const map = { market: 'Market Analyst', social: 'Social Analyst', news: 'News Analyst', fundamentals: 'Fundamentals Analyst' };
    return selectedAnalysts().map(k => map[k]).filter(Boolean);
  }
  return Object.entries(NODE_INFO).filter(([, v]) => v.phase === phaseKey).map(([k]) => k);
}
function phaseStatus(phaseKey) {
  if (!isPhaseEnabled(phaseKey)) return 'skipped';
  const nodes = phaseNodes(phaseKey);
  if (!nodes.length) return 'skipped';
  if (nodes.some(n => state.nodeStatus[n] === 'running')) return 'running';
  if (nodes.every(n => state.nodeStatus[n] === 'done')) return 'done';
  return 'pending';
}
function renderPipeline() {
  const grid = $('phaseGrid');
  grid.innerHTML = PHASES.map(phase => {
    const status = phaseStatus(phase.key);
    const nodes = phaseNodes(phase.key);
    const chips = nodes.map(n => {
      const st = state.nodeStatus[n] || (status === 'skipped' ? 'skipped' : 'pending');
      return `<div class="node-chip ${st}">${escapeHtml(NODE_INFO[n] ? NODE_INFO[n].label : n)}</div>`;
    }).join('') || '<div class="node-chip skipped">未选择分析师</div>';
    const label = { pending: '待命', running: '运行中', done: '完成', skipped: '已跳过' }[status];
    return `<div class="phase ${status}">
      <div class="phase-head">
        <div><div class="phase-name">${phase.name}</div><div class="phase-desc">${phase.desc}</div></div>
        <span class="phase-status">${label}</span>
      </div>
      <div class="node-chips">${chips}</div>
    </div>`;
  }).join('');
}
function updatePipeline() {
  renderPipeline();
  const enabled = PHASES.filter(p => isPhaseEnabled(p.key)).length;
  $('pipelineStatus').textContent = state.running ? '运行中' : (enabled ? '待命' : '未配置');
  $('pipelineHint').textContent = pipelineHintText();
  updatePipelineProgress();
}
function pipelineProgress() {
  const enabled = PHASES.filter(p => isPhaseEnabled(p.key));
  const done = PHASES.filter(p => phaseStatus(p.key) === 'done').length;
  return { done, total: enabled.length || 1 };
}
function updatePipelineProgress(forceComplete = false) {
  const { done, total } = pipelineProgress();
  const shownDone = forceComplete ? total : done;
  $('progressBadge').textContent = `${shownDone}/${total}`;
  if (!state.running) updateProgress(forceComplete ? 100 : 0);
  else updateProgress(forceComplete ? 100 : Math.min(99, (done / total) * 100));
  updateHeroChips();
}

/* ================= 标签页 / 配置面板 / Hero ================= */
function switchTab(tab) {
  state.activeTab = tab;
  document.querySelectorAll('.tab-btn').forEach(b => {
    const active = b.dataset.tab === tab;
    b.classList.toggle('active', active);
    b.setAttribute('aria-selected', String(active));
    b.tabIndex = active ? 0 : -1;
  });
  document.querySelectorAll('.tab-panel').forEach(p => {
    const active = p.id === 'tab-' + tab;
    p.classList.toggle('active', active);
    p.hidden = !active;
  });
  if (tab === 'logs') {
    state.unreadLogs = 0;
    const badge = $('logBadge');
    if (badge) { badge.style.display = 'none'; badge.textContent = '0'; }
    const body = $('logBody');
    if (body) body.scrollTop = body.scrollHeight;
  }
}
function handleTabKeydown(event) {
  if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
  const tabs = [...document.querySelectorAll('.tab-btn')];
  const current = tabs.indexOf(document.activeElement);
  if (current < 0) return;
  event.preventDefault();
  let next = current;
  if (event.key === 'ArrowLeft') next = (current - 1 + tabs.length) % tabs.length;
  if (event.key === 'ArrowRight') next = (current + 1) % tabs.length;
  if (event.key === 'Home') next = 0;
  if (event.key === 'End') next = tabs.length - 1;
  switchTab(tabs[next].dataset.tab);
  tabs[next].focus();
}
function toggleConfigPanel() {
  const grid = $('workbenchGrid'), panel = $('configPanel');
  if (window.matchMedia('(max-width: 860px)').matches) {
    const open = document.body.classList.toggle('mobile-config-open');
    panel.classList.remove('collapsed');
    grid.classList.remove('config-collapsed');
    if (open) panel.scrollTop = 0;
    return;
  }
  const collapsed = panel.classList.toggle('collapsed');
  grid.classList.toggle('config-collapsed', collapsed);
  $('configToggle').textContent = collapsed ? '⚙ 展开设置' : '⚙ 分析设置';
  setTimeout(() => state.klineChartInstance && state.klineChartInstance.resize(), 240);
}
function openConfigPanel() {
  const grid = $('workbenchGrid'), panel = $('configPanel');
  if (window.matchMedia('(max-width: 860px)').matches) {
    document.body.classList.add('mobile-config-open');
    panel.classList.remove('collapsed');
    grid.classList.remove('config-collapsed');
    panel.scrollTop = 0;
    return;
  }
  panel.classList.remove('collapsed');
  grid.classList.remove('config-collapsed');
  $('configToggle').textContent = '⚙ 分析设置';
  setTimeout(() => state.klineChartInstance && state.klineChartInstance.resize(), 240);
}
function saveWorkbenchState() {
  try {
    const company = $('company'), date = $('date'), horizon = $('horizon');
    localStorage.setItem('alphaagents.lastCompany', company ? company.value.trim() : '');
    localStorage.setItem('alphaagents.lastDate', date ? date.value : '');
    localStorage.setItem('alphaagents.lastHorizon', horizon ? horizon.value : 'medium');
    localStorage.setItem('alphaagents.lastView', state.activeView || 'workbench');
    localStorage.setItem('alphaagents.lastSavedOn', localDateStr());
  } catch (e) { /* 隐私模式下不可用，忽略 */ }
}
function restoreWorkbenchState() {
  try {
    const company = localStorage.getItem('alphaagents.lastCompany') || '';
    const date = localStorage.getItem('alphaagents.lastDate') || '';
    const horizon = localStorage.getItem('alphaagents.lastHorizon') || '';
    const savedOn = localStorage.getItem('alphaagents.lastSavedOn') || '';
    if (company) $('company').value = company;
    // 只恢复“今天”的日期，避免隔天打开时默认停在旧日期
    if (date && savedOn === localDateStr()) $('date').value = date;
    if (horizon) $('horizon').value = horizon;
  } catch (e) { /* 隐私模式下不可用，忽略 */ }
}
function savedView() {
  try {
    const view = localStorage.getItem('alphaagents.lastView') || 'workbench';
    return document.getElementById('view-' + view) ? view : 'workbench';
  } catch (e) { return 'workbench'; }
}
function updateWorkbenchEmptyState() {
  const hasTicker = !!String($('company').value || '').trim();
  const kline = $('klineCard');
  const empty = $('workbenchEmpty');
  const hero = document.querySelector('.hero-card');
  if (kline) kline.classList.toggle('is-empty', !hasTicker);
  if (empty) empty.style.display = hasTicker ? 'none' : '';
  if (hero) hero.classList.toggle('is-empty', !hasTicker);
  if (!state.running) refreshStartBtn();
}
function openMoreSheet() {
  const items = [
    ['compare', '对比', '多标的收益、波动与策略共识'],
    ['evaluation', '评估', '历史推荐的前瞻收益与命中率'],
    ['reports', '报告中心', '分析报告与每日简报归档'],
    ['settings', '设置', '模型、数据源、定时任务与访问密钥'],
  ];
  $('modalTitle').textContent = '更多';
  $('modalBody').innerHTML = `<div class="more-sheet">
    ${items.map(([key, label, desc]) => `<button class="more-item" onclick="switchView('${key}');closeModal()"><span><b>${label}</b><span class="muted">${desc}</span></span><span>›</span></button>`).join('')}
    <button class="more-item" onclick="closeModal();openCommandPalette()"><span><b>命令面板</b><span class="muted">搜索股票、页面与操作</span></span><span>⌘K</span></button>
    <button class="more-item" onclick="toggleTheme();openMoreSheet()"><span><b>切换主题</b><span class="muted">当前：${state.theme === 'light' ? '浅色' : '深色'}</span></span><span>›</span></button>
    <button class="more-item" onclick="closeModal();switchView('workbench');openConfigPanel()"><span><b>分析设置</b><span class="muted">分析师、流水线、模型与策略</span></span><span>›</span></button>
    ${state.multiUser ? `<button class="more-item" onclick="closeModal();logoutUser()"><span><b>退出登录</b><span class="muted">${escapeHtml((state.user && state.user.username) || '')}</span></span><span>›</span></button>` : ''}
  </div>`;
  $('modal').classList.add('show');
}

/* 命令面板与表格增强已拆分到 /static/js/commands.js、/static/js/tables.js */
function heroIdentityParts(input) {
  const text = (input || '').trim();
  const isCode = /^(sh|sz|bj)?\d{6}$/i.test(text);
  return {
    code: isCode ? text : (text ? 'A 股' : '—'),
    name: isCode ? 'A 股标的' : (text || '等待选择标的'),
  };
}
function applyTheme(theme) {
  state.theme = theme === 'light' ? 'light' : 'dark';
  document.body.classList.toggle('light', state.theme === 'light');
  const btn = $('themeBtn');
  if (btn) btn.textContent = state.theme === 'light' ? '☀️ 浅色' : '🌙 深色';
  try { localStorage.setItem('alphaagents.theme', state.theme); } catch (e) {}
  if (state.lastKlineItems) renderEchartsKline(state.lastKlineItems);
}
function toggleTheme() {
  applyTheme(state.theme === 'light' ? 'dark' : 'light');
}
function updateHeroIdentity() {
  const parts = heroIdentityParts($('company').value);
  $('heroCode').textContent = parts.code;
  $('heroName').textContent = parts.name;
  $('heroDate').textContent = $('date').value || '—';
}
function updateHeroChips() {
  const labels = { lite: '精简', 'standard-fast': '标准-快速', standard: '标准', deep: '深度', custom: '自定义' };
  const chips = [
    `编排：${labels[state.pipelinePreset] || '自定义'}`,
    `分析师：${selectedAnalysts().length} 位`,
    `策略：${selectedStrategies().length} 项`,
    $('phaseDebate').checked ? `多空 ${$('maxDebateRounds').value} 轮` : '跳过多空辩论',
    $('phaseTrader').checked ? '含交易员' : '跳过交易员',
    $('phaseRisk').checked ? `风控 ${$('maxRiskRounds').value} 轮` : '跳过风控',
  ];
  const prog = pipelineProgress();
  chips.push(`阶段：${prog.done}/${prog.total}`);
  if (state.running) chips.push('状态：运行中');
  if (state.lastDecision) chips.unshift(`决策：${state.lastDecision}`);
  $('heroChips').innerHTML = chips.map(c => `<span class="hero-chip">${escapeHtml(c)}</span>`).join('');
}
function updateHeroStats(items) {
  if (!items || !items.length) return;
  const last = items[items.length - 1];
  const prev = items[items.length - 2] || last;
  const change = prev.close ? (last.close / prev.close - 1) * 100 : 0;
  const parts = heroIdentityParts($('company').value);
  $('heroCode').textContent = parts.code;
  $('heroName').textContent = parts.name;
  $('heroDate').textContent = last.date;
  $('heroPrice').textContent = last.close.toFixed(2);
  const el = $('heroChange');
  el.className = 'hero-change ' + (change > 0 ? 'up' : change < 0 ? 'down' : 'flat');
  el.textContent = (change > 0 ? '+' : '') + change.toFixed(2) + '%';
  $('heroMeta').textContent = `高 ${last.high.toFixed(2)} · 低 ${last.low.toFixed(2)} · 量 ${fmtAmount(last.volume)}`;
}
function pipelineHintText() {
  const names = selectedAnalysts().map(k => ANALYST_LABELS[k]).join('、') || '无';
  const extras = [];
  if ($('phaseDebate').checked) extras.push('多空辩论');
  if ($('phaseTrader').checked) extras.push('交易员');
  if ($('phaseRisk').checked) extras.push('风险辩论');
  return `分析师：${names}${extras.length ? ' → ' + extras.join(' → ') : ''} → 最终裁决`;
}
function markNode(node) {
  if (state.currentNode === 'Strategy Scanner' && node !== 'Strategy Scanner') {
    state.strategyScanning = false;
    state.strategyScanned = true;
  }
  if (node === 'Strategy Scanner') {
    state.strategyScanning = true;
    state.strategyScanned = false;
  }
  if (state.currentNode && state.nodeStatus[state.currentNode] === 'running') {
    state.nodeStatus[state.currentNode] = 'done';
  }
  state.currentNode = node;
  if (NODE_INFO[node]) state.nodeStatus[node] = 'running';
  renderPipeline();
  renderStrategyStrip();
}
function finishPipeline() {
  PHASES.forEach(p => {
    if (isPhaseEnabled(p.key)) phaseNodes(p.key).forEach(n => {
      state.nodeStatus[n] = 'done';
    });
  });
  state.strategyScanning = false;
  state.strategyScanned = true;
  renderPipeline();
  renderStrategyStrip();
  updatePipelineProgress(true);
}
function onPipelineChange() {
  if ($('phaseTrader').checked) {
    $('phaseRisk').disabled = false;
  } else {
    $('phaseRisk').checked = false;
    $('phaseRisk').disabled = true;
  }
  document.querySelectorAll('.check').forEach(l => l.classList.toggle('checked', l.querySelector('input').checked));
  state.pipelinePreset = 'custom';
  updatePresetButtons();
  updatePipeline();
}
function applyPreset(name) {
  state.pipelinePreset = name;
  if (name === 'custom') { updatePresetButtons(); updatePipeline(); return; }
  const preset = state.presets[name] || {
    lite: { analysts: ['market','fundamentals'], enable_debate: false, enable_trader: false, enable_risk: false, max_debate_rounds: 1, max_risk_discuss_rounds: 1 },
    'standard-fast': { analysts: ['market','social','news','fundamentals'], enable_debate: true, enable_trader: true, enable_risk: true, max_debate_rounds: 1, max_risk_discuss_rounds: 1 },
    standard: { analysts: ['market','social','news','fundamentals'], enable_debate: true, enable_trader: true, enable_risk: true, max_debate_rounds: 1, max_risk_discuss_rounds: 1 },
    deep: { analysts: ['market','social','news','fundamentals'], enable_debate: true, enable_trader: true, enable_risk: true, max_debate_rounds: 2, max_risk_discuss_rounds: 2 },
  }[name];
  document.querySelectorAll('#analystChecks input').forEach(i => i.checked = preset.analysts.includes(i.value));
  $('phaseDebate').checked = !!preset.enable_debate;
  $('phaseTrader').checked = !!preset.enable_trader;
  $('phaseRisk').checked = !!preset.enable_risk;
  $('phaseRisk').disabled = !preset.enable_trader;
  $('maxDebateRounds').value = preset.max_debate_rounds;
  $('maxRiskRounds').value = preset.max_risk_discuss_rounds;
  // 分析编排预设同时决定推荐策略组合：
  // lite/standard = 核心 6 项；deep = 核心 + 补充视角。
  const presetStrategies = preset.strategy_keys
    || state.defaultStrategyKeys
    || DEFAULT_STRATEGY_KEYS_JS;
  renderStrategyChecks(presetStrategies);
  updateStrategyCount();
  document.querySelectorAll('[data-strategy-preset]').forEach(b => b.classList.remove('active'));
  document.querySelectorAll('.check').forEach(l => l.classList.toggle('checked', l.querySelector('input').checked));
  updatePresetButtons();
  updatePipeline();
}
function updatePresetButtons() {
  document.querySelectorAll('.preset').forEach(b => b.classList.toggle('active', b.dataset.preset === state.pipelinePreset));
}
function renderPipelineFromConfig(cfg) {
  const analysts = cfg.analysts || [];
  document.querySelectorAll('#analystChecks input').forEach(i => i.checked = analysts.includes(i.value));
  $('phaseDebate').checked = !!cfg.enable_debate;
  $('phaseTrader').checked = !!cfg.enable_trader;
  $('phaseRisk').checked = !!cfg.enable_risk;
  $('phaseRisk').disabled = state.running || !cfg.enable_trader;
  if (cfg.max_debate_rounds !== undefined) $('maxDebateRounds').value = cfg.max_debate_rounds;
  if (cfg.max_risk_discuss_rounds !== undefined) $('maxRiskRounds').value = cfg.max_risk_discuss_rounds;
  document.querySelectorAll('.check').forEach(l => l.classList.toggle('checked', l.querySelector('input').checked));
  updatePipeline();
}

/* ================= 表单/启动 ================= */
function onProviderChange() {
  const provider = $('llmProvider').value;
  const models = (state.defaults && state.defaults.provider_models)
    ? state.defaults.provider_models[provider]
    : PROVIDER_DEFAULT_MODELS[provider];
  if (models) {
    $('deepThinkLLM').value = models.deep;
    $('quickThinkLLM').value = models.quick;
  }
  // 切换提供商时同步 Base URL：anthropic 优先用 .env 默认地址，其它用官方默认
  let baseUrl = '';
  if (provider === 'anthropic' && state.defaults && state.defaults.backend_url) {
    baseUrl = state.defaults.backend_url;
  } else if (state.defaults && state.defaults.provider_base_urls) {
    baseUrl = state.defaults.provider_base_urls[provider] || '';
  }
  $('backendUrl').value = baseUrl;
}
async function loadDefaults() {
  try {
    const data = await apiFetch('/api/config/defaults');
    if (data.success) {
      state.defaults = data;
      state.parallelAnalysts = data.parallel_analysts !== false;
    }
  } catch (e) { /* 使用前端内置回退 */ }
}
function applyEnvDefaults(silent = false) {
  const d = state.defaults;
  if (!d) { if (!silent) showToast('默认配置尚未加载，请稍后重试', 'err'); return; }
  $('llmProvider').value = d.llm_provider || 'anthropic';
  $('deepThinkLLM').value = d.deep_think_llm || '';
  $('quickThinkLLM').value = d.quick_think_llm || '';
  $('backendUrl').value = d.backend_url || '';
  $('maxDebateRounds').value = d.max_debate_rounds || 1;
  $('maxRiskRounds').value = d.max_risk_discuss_rounds || 1;
  if (!silent) showToast('已应用 .env / 默认配置');
}
async function testLLMConnection() {
  const btn = $('testLLMBtn');
  const oldText = btn.textContent;
  btn.disabled = true;
  btn.textContent = '测试中…';
  try {
    const data = await apiFetch('/api/test-llm', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        llm_provider: $('llmProvider').value,
        model: $('quickThinkLLM').value,
        backend_url: $('backendUrl').value.trim() || null,
      }),
    });
    showToast(data.message || (data.success ? '连接成功' : '连接失败'), data.success ? 'ok' : 'err');
  } catch (e) {
    showToast('连接测试失败: ' + e, 'err');
  } finally {
    btn.disabled = false;
    btn.textContent = oldText;
  }
}

async function loadStrategyMeta() {
  try {
    const data = await apiFetch('/api/strategies/meta');
    state.strategyMeta = data.strategies || STRATEGY_FALLBACK_META;
    state.defaultStrategyKeys = data.default || DEFAULT_STRATEGY_KEYS_JS;
  } catch (e) {
    state.strategyMeta = STRATEGY_FALLBACK_META;
    state.defaultStrategyKeys = DEFAULT_STRATEGY_KEYS_JS;
  }
  applyStrategyPreset();
}
function renderStrategyChecks(selected) {
  const set = new Set(selected || []);
  $('strategyChecks').innerHTML = state.strategyMeta.map(s => `
    <label class="check ${set.has(s.key) ? 'checked' : ''}" title="${escapeHtml(s.description || '')}">
      <input type="checkbox" value="${escapeHtml(s.key)}" ${set.has(s.key) ? 'checked' : ''} onchange="onStrategyChange()">
      ${escapeHtml(s.name)}
    </label>`).join('');
}
function selectedStrategies() {
  return [...document.querySelectorAll('#strategyChecks input:checked')].map(i => i.value);
}
function updateStrategyCount() {
  const count = selectedStrategies().length;
  const el = $('strategyCount');
  if (el) el.textContent = count ? `${count} 项` : '未选择';
  document.querySelectorAll('.check').forEach(l => {
    const input = l.querySelector('input');
    if (input) l.classList.toggle('checked', input.checked);
  });
  renderStrategyStrip();
}
function renderStrategyStrip() {
  const body = $('strategyStripBody');
  const status = $('strategyStripStatus');
  if (!body || !status) return;
  const keys = state.activeStrategies.length
    ? state.activeStrategies
    : selectedStrategies();
  if (!keys.length) {
    body.innerHTML = '<span class="muted">未选择策略</span>';
    status.textContent = '未配置';
    return;
  }
  const nameMap = {};
  state.strategyMeta.forEach(item => { nameMap[item.key] = item.name; });
  const cls = state.strategyScanned ? 'done' : state.strategyScanning ? 'running' : '';
  body.innerHTML = keys
    .map(key => `<span class="strategy-tag ${cls}">${escapeHtml(nameMap[key] || key)}</span>`)
    .join('');
  status.textContent = state.strategyScanned
    ? `已扫描 ${keys.length} 项`
    : state.strategyScanning
      ? '扫描中…'
      : '待扫描';
}
function onStrategyChange() {
  if (!state.running) state.activeStrategies = [];
  document.querySelectorAll('[data-strategy-preset]').forEach(b => b.classList.remove('active'));
  updateStrategyCount();
  updateHeroChips();
}
function applyStrategyPreset() {
  if (!state.running) state.activeStrategies = [];
  renderStrategyChecks(state.defaultStrategyKeys.length ? state.defaultStrategyKeys : DEFAULT_STRATEGY_KEYS_JS);
  document.querySelectorAll('[data-strategy-preset]').forEach(b => b.classList.add('active'));
  updateStrategyCount();
  updateHeroChips();
}
function selectAllStrategies(checked) {
  if (!state.running) state.activeStrategies = [];
  document.querySelectorAll('[data-strategy-preset]').forEach(b => b.classList.remove('active'));
  renderStrategyChecks(checked ? state.strategyMeta.map(s => s.key) : []);
  updateStrategyCount();
  updateHeroChips();
}

let previewRequestId = 0;
async function loadFastPreview(company, date, strategies) {
  const box = $('fastPreview');
  if (!box) return;
  const requestId = ++previewRequestId;
  box.style.display = 'block';
  box.innerHTML = '<div class="fp-title">⚡ 快速预览生成中…</div><div class="muted" style="margin-top:4px;">规则扫描，不调用 LLM；深度分析同时进行</div>';
  try {
    const params = new URLSearchParams({ ticker: company });
    if (date) params.set('end_date', date);
    if (strategies && strategies.length) params.set('strategies', strategies.join(','));
    const data = await apiFetch('/api/preview?' + params.toString());
    if (requestId !== previewRequestId) return;
    if (!data.success) {
      box.innerHTML = `<div class="fp-title">⚡ 快速预览</div><div class="muted" style="margin-top:4px;">${escapeHtml(data.message || '预览暂不可用')}，深度分析继续。</div>`;
      return;
    }
    renderFastPreview(data);
  } catch (e) {
    if (requestId === previewRequestId) {
      box.innerHTML = '<div class="fp-title">⚡ 快速预览</div><div class="muted" style="margin-top:4px;">预览暂不可用，深度分析继续。</div>';
    }
  }
}
function renderFastPreview(data) {
  const box = $('fastPreview');
  const summary = data.summary || {};
  const price = data.price || {};
  const signals = (data.top_signals || []).map(s => `${s.name}（${s.score} 分）`).join('、');
  const change = Number(price.change_pct || 0);
  box.style.display = 'block';
  box.innerHTML = `
    <div class="fp-head">
      <div class="fp-title">⚡ 快速预览 · ${escapeHtml(data.as_of || '')}</div>
      <span class="muted">深度分析进行中…</span>
    </div>
    <div class="fp-chips">
      <span class="fp-chip">规则初判 <b>${escapeHtml(data.preliminary_decision || 'HOLD')}</b></span>
      <span class="fp-chip">共识 ${escapeHtml(summary.consensus || '中性')} · 强度 ${summary.strength || 0}%</span>
      <span class="fp-chip">参考价 ${Number(price.close || 0).toFixed(2)} <span class="${change >= 0 ? 'up' : 'down'}">${change >= 0 ? '+' : ''}${change.toFixed(2)}%</span></span>
      <span class="fp-chip">触发 ${summary.triggered || 0} 个信号</span>
    </div>
    ${signals ? `<div class="muted" style="font-size:11px;">主要信号：${escapeHtml(signals)}</div>` : ''}
    <div class="muted" style="font-size:10px;margin-top:6px;">${escapeHtml(data.disclaimer || '规则化预览，不构成投资建议。')}</div>`;
}
function hideFastPreview() {
  previewRequestId++;
  const box = $('fastPreview');
  if (box) { box.style.display = 'none'; box.innerHTML = ''; }
}

async function startAnalysis() {
  if (state.running) return;
  if (!state.connected) { showToast('WebSocket 未连接，请稍候再试', 'err'); return; }
  const company = $('company').value.trim();
  const date = $('date').value;
  if (!company || !date) { showToast('请填写股票名称和分析日期', 'err'); return; }
  rememberTicker(company);
  const analysts = selectedAnalysts();
  if (!analysts.length) { showToast('至少选择一个分析师', 'err'); return; }
  const strategies = selectedStrategies();
  if (!strategies.length) { showToast('至少选择一个策略', 'err'); return; }

  clearActiveJob();
  state.running = true;
  state.startTime = Date.now();
  state.nodeStatus = {};
  state.currentNode = '';
  state.lastDecision = '';
  state.activeStrategies = strategies;
  state.strategyScanning = false;
  state.strategyScanned = false;
  renderStrategyStrip();
  setRunningUI(true);
  startElapsed();
  clearLogs();
  clearResultTab();
  switchTab('progress');
  saveWorkbenchState();
  loadFastPreview(company, date, strategies);
  updateHeroIdentity();
  updateHeroChips();
  $('pipelineStatus').textContent = '分析中…';
  updatePipeline();
  loadKline();
  // 结果优先：启动后直接定位到研判进度，而不是让用户滚过 K 线去找
  const workspace = document.querySelector('.workspace-card');
  if (workspace) setTimeout(() => workspace.scrollIntoView({ behavior: 'smooth', block: 'start' }), 60);

  const payload = {
    company, date,
    horizon: $('horizon').value,
    llm_provider: $('llmProvider').value,
    deep_think_llm: $('deepThinkLLM').value,
    quick_think_llm: $('quickThinkLLM').value,
    backend_url: $('backendUrl').value.trim() || null,
    pipeline_preset: state.pipelinePreset,
    analysts,
    enable_debate: $('phaseDebate').checked,
    enable_trader: $('phaseTrader').checked,
    enable_risk: $('phaseRisk').checked,
    max_debate_rounds: parseInt($('maxDebateRounds').value) || 1,
    max_risk_discuss_rounds: parseInt($('maxRiskRounds').value) || 1,
    strategies,
  };
  const failStart = message => {
    state.running = false;
    state.jobStatus = '';
    setRunningUI(false);
    stopElapsed();
    clearActiveJob();
    showToast(message, 'err');
    addEntry('error', '错误', message);
    $('pipelineStatus').textContent = '启动失败';
  };
  try {
    const result = await apiFetch('/api/analyze', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload),
    });
    if (!result.success || !result.job_id) {
      if (result.suggested_date) $('date').value = result.suggested_date;
      failStart(result.message || '启动分析失败：后端未返回任务 ID');
      return;
    }
    setActiveJob(result.job_id);
    state.restoredJobId = String(result.job_id);
    ensureJobPolling();
    $('pipelineStatus').textContent = Number(result.queue_position) > 0 ? '排队中…' : '分析中…';
    showToast(result.message || '分析任务已启动');
  } catch (e) {
    failStart('请求失败: ' + e.message);
  }
}
function readActiveJob() {
  try { return localStorage.getItem('alphaagents.activeJob') || ''; } catch (e) { return ''; }
}
function writeActiveJob(jobId) {
  const nextJobId = String(jobId || '');
  if (state.activeJob !== nextJobId) state.restoredJobId = '';
  state.activeJob = nextJobId;
  state.jobStatus = state.activeJob ? 'queued' : '';
  try {
    if (state.activeJob) localStorage.setItem('alphaagents.activeJob', state.activeJob);
    else localStorage.removeItem('alphaagents.activeJob');
  } catch (e) {}
}
function stopJobPolling() {
  if (state.jobPollTimer) { clearInterval(state.jobPollTimer); state.jobPollTimer = null; }
}
function setActiveJob(jobId) {
  stopJobPolling();
  writeActiveJob(jobId);
}
function clearActiveJob(jobId) {
  if (jobId && state.activeJob && state.activeJob !== jobId) return;
  setActiveJob('');
}
function ensureJobPolling() {
  const jobId = state.activeJob || readActiveJob();
  if (!jobId) return;
  if (state.activeJob !== jobId) writeActiveJob(jobId);
  if (state.jobPollTimer) return;
  const poll = async () => {
    if (state.jobPollInFlight || state.activeJob !== jobId) return;
    state.jobPollInFlight = true;
    try { await pollAnalysisJob(jobId); } finally { state.jobPollInFlight = false; }
  };
  state.jobPollTimer = setInterval(poll, 2000);
  poll();
}
function resumeActiveJob() {
  const jobId = state.activeJob || readActiveJob();
  if (!jobId) return;
  if (state.activeJob !== jobId) writeActiveJob(jobId);
  ensureJobPolling();
}
function restoreRunningJob(job, restoring) {
  state.running = true;
  const started = Date.parse(job.started_at || job.created_at || '');
  if (Number.isFinite(started)) state.startTime = started;
  else if (!state.startTime) state.startTime = Date.now();
  if (!state.elapsedTimer) startElapsed();
  setRunningUI(true);
  $('pipelineStatus').textContent = job.status === 'queued' ? '排队中…' : '运行中…';
  if (state.connected) setConn('run', '分析中…');
  if (!restoring) return;
  if (job.company) $('company').value = job.company;
  if (job.trade_date) $('date').value = job.trade_date;
  updateWorkbenchEmptyState();
  const meta = asRecord(job.meta);
  const payload = asRecord(meta.payload);
  const request = asRecord(payload.request);
  const pipeline = asRecord(meta.pipeline);
  const cfg = Object.keys(pipeline).length ? pipeline : {};
  ['analysts', 'enable_debate', 'enable_trader', 'enable_risk', 'max_debate_rounds', 'max_risk_discuss_rounds'].forEach(key => {
    if (request[key] !== undefined) cfg[key] = request[key];
  });
  if (['analysts', 'enable_debate', 'enable_trader', 'enable_risk', 'max_debate_rounds', 'max_risk_discuss_rounds'].some(key => Object.prototype.hasOwnProperty.call(cfg, key))) {
    renderPipelineFromConfig(cfg);
  }
  const preset = meta.pipeline_preset || request.pipeline_preset;
  if (preset) {
    state.pipelinePreset = preset;
    updatePresetButtons();
  }
  const strategyKeys = [pipeline.strategy_keys, meta.strategies, request.strategies].find(Array.isArray);
  if (strategyKeys) {
    state.activeStrategies = strategyKeys.slice();
    renderStrategyChecks(strategyKeys);
    updateStrategyCount();
  }
  setRunningUI(true);
  updateHeroIdentity();
  updateHeroChips();
  updatePipeline();
  loadKline();
  switchTab('progress');
  state.restoredJobId = job.job_id || state.activeJob;
  addEntry('system', '系统', `已恢复分析任务（${job.status === 'queued' ? '排队中' : '运行中'}）`);
  showToast('已恢复上次的分析任务');
}
async function pollAnalysisJob(jobId) {
  try {
    const response = await apiFetch('/api/jobs/' + encodeURIComponent(jobId));
    if (state.activeJob !== jobId) return;
    if (!response.success || !response.job) throw new Error(response.message || '任务状态查询失败');
    const job = response.job;
    const status = String(job.status || '').toLowerCase();
    state.jobStatus = status;
    if (status === 'queued' || status === 'running') {
      restoreRunningJob(job, state.restoredJobId !== jobId);
      return;
    }
    if (status === 'failed') {
      failAnalysis(job.error || '任务失败', '', jobId);
      return;
    }
    if (status === 'completed' || status === 'cancelled') {
      const resultResponse = await apiFetch('/api/jobs/' + encodeURIComponent(jobId) + '/result');
      if (state.activeJob !== jobId) return;
      if (resultResponse.success && resultResponse.result) {
        finishAnalysis(resultResponse.result, status);
        clearActiveJob(jobId);
      } else if (status === 'cancelled') {
        finishAnalysis({ cancelled: true, company: job.company, date: job.trade_date, decision_text: '分析已取消。' }, status);
        clearActiveJob(jobId);
      } else {
        failAnalysis(resultResponse.message || '任务已完成但结果不可用', '', jobId);
      }
      return;
    }
    $('pipelineStatus').textContent = '任务状态：' + (status || '未知');
  } catch (e) {
    if (state.activeJob !== jobId) return;
    if (e.status === 404) {
      failAnalysis('分析任务不存在或已过期', '', jobId);
      return;
    }
    if (!state.running) {
      state.running = true;
      setRunningUI(true);
      startElapsed();
    }
    $('pipelineStatus').textContent = '任务恢复连接中断，正在重试…';
    if (state.connected) setConn('run', '分析中…');
  }
}
function finishAnalysis(data, status) {
  const result = data || {};
  const cancelled = result.cancelled || status === 'cancelled';
  state.running = false;
  state.jobStatus = cancelled ? 'cancelled' : (status || 'completed');
  setRunningUI(false);
  stopElapsed();
  finishPipeline();
  hideFastPreview();
  state.lastDecision = directionalDecisionBlocked(reportView(result)) ? 'HOLD' : (result.decision || '');
  updateHeroChips();
  renderResult(result);
  addEntry('done', '完成', cancelled ? '分析已取消' : '分析完成');
  $('pipelineStatus').textContent = cancelled ? '已取消' : '已完成';
  setConn(state.connected ? 'on' : '', state.connected ? '已连接' : '连接断开');
  if (result.report_id) loadReports();
}
function failAnalysis(message, traceback, jobId) {
  state.running = false;
  state.jobStatus = 'failed';
  setRunningUI(false);
  stopElapsed();
  clearActiveJob(jobId);
  addEntry('error', '错误', message || '未知错误');
  if (traceback) console.error(traceback);
  $('pipelineStatus').textContent = '失败';
  switchTab('logs');
  setConn(state.connected ? 'on' : '', state.connected ? '已连接' : '连接断开');
  showToast(message || '分析失败', 'err');
}
function setStopPending(pending) {
  ['stopBtn', 'heroStopBtn'].forEach(id => {
    const btn = $(id);
    if (!btn) return;
    btn.disabled = pending;
    btn.textContent = pending ? '停止中…' : '停止';
  });
}
async function stopAnalysis() {
  const jobId = state.activeJob || readActiveJob();
  setStopPending(true);
  try {
    let result;
    if (jobId) {
      try {
        result = await apiFetch('/api/jobs/' + encodeURIComponent(jobId) + '/cancel', { method: 'POST' });
      } catch (e) {
        if (e.status !== 404 && e.status !== 405) throw e;
        result = await apiFetch('/api/stop', { method: 'POST' });
      }
    } else {
      result = await apiFetch('/api/stop', { method: 'POST' });
    }
    if (!result.success) throw new Error(result.message || '停止请求失败');
    showToast(result.message || '已发送停止信号', 'ok');
  } catch (e) {
    setStopPending(false);
    showToast('停止失败: ' + e.message, 'err');
  }
}

/* ================= 计时/进度 ================= */
function startElapsed() {
  stopElapsed();
  if (!state.startTime || state.startTime > Date.now()) state.startTime = Date.now();
  const tick = () => {
    const sec = Math.max(0, Math.floor((Date.now() - state.startTime) / 1000));
    const mm = String(Math.floor(sec / 60)).padStart(2, '0');
    const ss = String(sec % 60).padStart(2, '0');
    $('elapsedText').textContent = `已运行 ${mm}:${ss}`;
  };
  tick();
  state.elapsedTimer = setInterval(tick, 1000);
}
function stopElapsed() {
  if (state.elapsedTimer) { clearInterval(state.elapsedTimer); state.elapsedTimer = null; }
}
function updateProgress(pct) { $('progressBar').style.width = Math.max(0, Math.min(100, pct)) + '%'; }

/* ================= 日志 ================= */
const MAX_LOG_ENTRIES = 500;
function trimLogEntries(body) {
  const entries = body.querySelectorAll('.entry');
  if (entries.length <= MAX_LOG_ENTRIES) return;
  const removeCount = entries.length - MAX_LOG_ENTRIES;
  for (let i = 0; i < removeCount; i += 1) entries[i].remove();
  if (!body.querySelector('.log-trimmed')) {
    const note = document.createElement('div');
    note.className = 'log-trimmed hint';
    note.textContent = `仅保留最近 ${MAX_LOG_ENTRIES} 条日志`;
    body.prepend(note);
  }
}
function addEntry(kind, who, text, extra = '') {
  if (!text) return;
  const body = $('logBody');
  const empty = body.querySelector('.empty');
  if (empty) empty.remove();
  const el = document.createElement('div');
  el.className = 'entry ' + kind;
  el.dataset.filter = kind === 'tool' ? 'tool' : (['error', 'system', 'done', 'node'].includes(kind) ? 'system' : 'report');
  el.innerHTML = `<div class="meta"><span class="who">${escapeHtml(who)}</span><span>${new Date().toLocaleTimeString('zh-CN', { hour12: false })}</span>${extra}</div>
    <div class="body ${looksLikeMarkdown(text) ? 'markdown' : ''}">${looksLikeMarkdown(text) ? renderMarkdown(text) : escapeHtml(text)}</div>`;
  applyLogFilter(el);
  body.appendChild(el);
  trimLogEntries(body);
  bumpLogBadge();
  if (state.autoScroll) body.scrollTop = body.scrollHeight;
}
function addNodeEntry(text) {
  addEntry('node', '阶段', text || '');
}
function addMessageEntry(data) {
  const body = $('logBody');
  const empty = body.querySelector('.empty');
  if (empty) empty.remove();
  const kind = data.role === 'tool' ? 'tool' : (data.role === 'ai' ? 'ai' : 'system');
  const el = document.createElement('div');
  el.className = 'entry ' + kind;
  el.dataset.filter = kind === 'tool' ? 'tool' : 'report';
  const badges = (data.tool_calls || []).map(tc => `<span class="tool-badge">🔧 ${escapeHtml(tc)}</span>`).join('');
  const sim = data.is_simulated ? '<span class="sim-warn">⚠ 模拟数据</span>' : '';
  const text = data.text || '';
  const md = looksLikeMarkdown(text);
  el.innerHTML = `<div class="meta"><span class="who">${escapeHtml(data.display || data.node || '智能体')}</span><span>${new Date().toLocaleTimeString('zh-CN', { hour12: false })}</span>${sim}${data.tool_name ? `<span class="muted">${escapeHtml(data.tool_name)}</span>` : ''}</div>
    ${badges ? `<div class="tool-badges">${badges}</div>` : ''}
    <div class="body ${md ? 'markdown' : ''} ${text.length > 520 ? 'collapsible' : ''}">${md ? renderMarkdown(text) : escapeHtml(text)}</div>`;
  if (text.length > 520) {
    const btn = document.createElement('button');
    btn.className = 'more'; btn.textContent = '展开 ▼';
    btn.onclick = () => {
      const c = el.querySelector('.collapsible');
      c.classList.toggle('open');
      btn.textContent = c.classList.contains('open') ? '收起 ▲' : '展开 ▼';
    };
    el.appendChild(btn);
  }
  applyLogFilter(el);
  body.appendChild(el);
  trimLogEntries(body);
  bumpLogBadge();
  if (state.autoScroll) body.scrollTop = body.scrollHeight;
}
function addReportEntry(data) {
  const el = document.createElement('div');
  el.className = 'entry ai';
  el.dataset.filter = 'report';
  el.innerHTML = `<div class="meta"><span class="who">✓ ${escapeHtml(data.title || '报告')}</span><span>${new Date().toLocaleTimeString('zh-CN', { hour12: false })}</span></div>
    <div class="body markdown collapsible">${renderMarkdown(data.content || '')}</div>`;
  const btn = document.createElement('button');
  btn.className = 'more'; btn.textContent = '展开报告 ▼';
  btn.onclick = () => {
    const c = el.querySelector('.collapsible');
    c.classList.toggle('open');
    btn.textContent = c.classList.contains('open') ? '收起 ▲' : '展开报告 ▼';
  };
  el.appendChild(btn);
  applyLogFilter(el);
  const body = $('logBody');
  const empty = body.querySelector('.empty'); if (empty) empty.remove();
  body.appendChild(el);
  bumpLogBadge();
  if (state.autoScroll) body.scrollTop = body.scrollHeight;
}
function bumpLogBadge() {
  state.msgCount++;
  if (state.activeTab !== 'logs') {
    state.unreadLogs++;
    const badge = $('logBadge');
    if (badge) {
      badge.style.display = 'inline-block';
      badge.textContent = state.unreadLogs > 99 ? '99+' : state.unreadLogs;
    }
  }
}
function applyLogFilter(el) {
  el.style.display = (state.logFilter === 'all' || el.dataset.filter === state.logFilter) ? '' : 'none';
}
function setLogFilter(filter) {
  state.logFilter = filter;
  document.querySelectorAll('.filter-chip').forEach(b => b.classList.toggle('active', b.dataset.filter === filter));
  document.querySelectorAll('#logBody .entry').forEach(applyLogFilter);
}
function toggleAutoScroll() {
  state.autoScroll = !state.autoScroll;
  $('scrollBtn').textContent = state.autoScroll ? '跟随中' : '已暂停';
}
function clearLogs() {
  $('logBody').innerHTML = '<div class="empty"><div class="big">🧭</div><div>分析启动后，这里会实时展示智能体协作过程</div></div>';
  state.msgCount = 0;
  state.unreadLogs = 0;
  const badge = $('logBadge');
  if (badge) { badge.style.display = 'none'; badge.textContent = '0'; }
  updateProgress(0);
}

/* ================= 结果 ================= */
const REPORT_TITLES = {
  // 放在最前：先给结论，再给细节 —— 普通人只看第一张卡就够了
  plain_summary: '🗣 人话结论',
  // 放在最前：对已经持仓的人来说，"我手里这只怎么办" 比技术面分析更重要
  position_advice: '💼 持仓建议',
  market_report: '📈 市场分析报告',
  strategy_report: '🧩 策略信号报告',
  news_report: '📰 新闻分析报告',
  fundamentals_report: '💰 基本面分析报告',
  sentiment_report: '💬 舆情分析报告',
  investment_plan: '🎯 研究经理投资计划',
  trader_investment_plan: '⚡ 交易员执行方案',
};
function clearResultTab() {
  state.lastResult = null;
  state.plainText = false;
  hideFastPreview();
  const head = $('resultHead');
  if (head) head.style.display = 'none';
  $('resultBody').innerHTML = '<div class="result-tab-empty">分析完成后，这里会展示最终决策与完整报告。</div>';
  const badge = $('decisionBadge');
  badge.className = 'decision hold';
  badge.textContent = '⚖️ 持有 HOLD';
}
function decisionPlanHtml(plan) {
  if (!plan) return '';
  const score = Number(plan.score || 0);
  const scoreCls = score >= 60 ? 'up' : score <= 40 ? 'down' : '';
  const reasons = (plan.reasons || []).map(r => `<li>${escapeHtml(r)}</li>`).join('');
  // 每个指标都带一句白话解释：鼠标悬停即可看到"这个数字是什么意思"
  const tips = {
    score: '综合参考分：把所有信号合起来看有多一致。50 分是"多空差不多"，越高说明看涨的理由越充分',
    confidence: '置信度：系统自己有多大把握。低于 35 表示基本没把握，建议小仓位',
    consensus: '策略共识：技术指标-rules 整体偏多、偏空还是中性',
    entry: '参考价：本次分析对应的价格基准',
    stop_loss: '止损参考：跌到这附近就该认亏离场（规则估算，不是保证）',
    take_profit: '目标参考：涨到这附近可以考虑了结（规则估算，不是保证）',
    risk_reward: '风险收益比：赚 1 块大概要冒多少亏的风险，越大越划算',
    position: '建议仓位：建议投入的钱占全部资金的比例',
  };
  const tip = key => tips[key] ? ` title="${escapeHtml(tips[key])}"` : '';
  return `<div class="decision-plan">
    <div class="section-title">决策卡</div>
    <div class="plan-grid">
      <div class="plan-item"${tip('score')}><div class="k">综合参考分</div><div class="v ${scoreCls}">${score} / 100</div></div>
      <div class="plan-item"${tip('confidence')}><div class="k">置信度</div><div class="v">${escapeHtml(plan.confidence || 0)}%</div></div>
      <div class="plan-item"${tip('consensus')}><div class="k">策略共识</div><div class="v">${escapeHtml(plan.consensus || '中性')}</div></div>
      <div class="plan-item"${tip('entry')}><div class="k">参考价</div><div class="v">${escapeHtml(plan.entry || 0)}</div></div>
      <div class="plan-item"${tip('stop_loss')}><div class="k">止损参考</div><div class="v">${escapeHtml(plan.stop_loss || 0)}</div></div>
      <div class="plan-item"${tip('take_profit')}><div class="k">目标参考</div><div class="v">${escapeHtml(plan.take_profit || 0)}</div></div>
      <div class="plan-item"${tip('risk_reward')}><div class="k">风险收益比</div><div class="v">${escapeHtml(plan.risk_reward || 0)}</div></div>
      <div class="plan-item"${tip('position')}><div class="k">建议仓位</div><div class="v">${Math.round((plan.position_pct || 0) * 100)}%</div></div>
    </div>
    ${reasons ? `<ul class="plan-reasons">${reasons}</ul>` : ''}
  </div>`;
}
function plainSummaryHtml(summary) {
  if (!summary) return '';
  const esc = escapeHtml;
  const section = (title, items) => {
    if (!items || !items.length) return '';
    return `<div class="plain-section"><div class="t">${esc(title)}</div><ul>${items.map(i => `<li>${esc(i)}</li>`).join('')}</ul></div>`;
  };
  const numbers = summary.numbers || [];
  const terms = summary.terms || [];
  return `<div class="plain-card">
    <div class="plain-headline">${esc(summary.headline || '')}</div>
    ${summary.action ? `<div class="plain-action">👉 该怎么做：${esc(summary.action)}</div>` : ''}
    ${summary.action_holding ? `<div class="plain-action">💼 你手里有这只：${esc(summary.action_holding)}</div>` : ''}
    ${section('具体怎么做', summary.do_list)}
    ${section('为什么', summary.why)}
    ${section('要当心', summary.risks)}
    ${numbers.length ? `<div class="plain-section"><div class="t">关键数字</div><div class="plain-numbers">${numbers.map(n => `<div class="plain-num"><div class="k">${esc(n.label || '')}</div><div class="v">${esc(n.value || '')}</div><div class="p">${esc(n.plain || '')}</div></div>`).join('')}</div></div>` : ''}
    ${summary.confidence_note ? `<div class="plain-section"><div class="t">把握程度</div><div class="plain-action">${esc(summary.confidence_note)}</div></div>` : ''}
    ${terms.length ? `<details class="plain-terms"><summary>术语对照：看不懂的词都在这里（${terms.length} 个）</summary><ul>${terms.map(t => `<li><b>${esc(t.term)}</b>：${esc(t.meaning)}</li>`).join('')}</ul></details>` : ''}
    <div class="plain-note">${esc(summary.reliability || '')}${summary.disclaimer ? ' · ' + esc(summary.disclaimer) : ''}</div>
  </div>`;
}
function togglePlainText() {
  if (!state.lastResult) return;
  state.plainText = !state.plainText;
  renderResult(state.lastResult);
}
function asRecord(value) {
  return value && typeof value === 'object' && !Array.isArray(value) ? value : {};
}
function asList(value) {
  return Array.isArray(value) ? value : [];
}
function valueText(value) {
  if (value === undefined || value === null) return '';
  if (Array.isArray(value)) return value.map(valueText).filter(Boolean).join('；');
  if (typeof value === 'object') {
    try { return JSON.stringify(value); } catch (e) { return ''; }
  }
  return String(value);
}
function decisionValue(value) {
  const record = asRecord(value);
  return valueText(value && typeof value === 'object' ? (record.decision || record.label || value) : value);
}
function sameDecision(left, right) {
  return String(left || '').trim().toUpperCase() === String(right || '').trim().toUpperCase();
}
function finiteNumber(value) {
  if (value === undefined || value === null || value === '') return null;
  const number = Number(value);
  return Number.isFinite(number) ? number : null;
}
function reportView(data) {
  const source = asRecord(data);
  const meta = asRecord(source.meta);
  const reports = asRecord(source.reports);
  const pick = key => source[key] !== undefined && source[key] !== null ? source[key] : meta[key];
  return {
    source, meta, reports,
    decision: pick('decision'),
    plain_summary: pick('plain_summary'),
    decision_plan: pick('decision_plan'),
    position_advice: pick('position_advice'),
    decision_structured: pick('decision_structured'),
    decision_diff: pick('decision_diff'),
    decision_validation: pick('decision_validation'),
    evidence_assessment: pick('evidence_assessment'),
    model_decision: pick('model_decision'),
    run_metrics: pick('run_metrics'),
    decision_text_plain: pick('decision_text_plain'),
    shadow_factor_score: pick('shadow_factor_score'),
    citation_audit: pick('citation_audit'),
  };
}
function shadowFactorCardHtml(shadow) {
  const s = asRecord(shadow);
  if (!Object.keys(s).length) return '';
  if (s.status === 'not_point_in_time_safe') {
    return `<section class="trust-block shadow-factor-card" aria-label="实验性影子因子分"><h4>实验性影子因子分（未验证，不参与评级/仓位）</h4><p class="muted">历史日期或策略日期不匹配：影子分不可用（非 point-in-time）。</p></section>`;
  }
  const comps = asRecord(s.components);
  const labels = { market_environment: '市场环境', industry: '行业', company: '公司', technical: '技术' };
  const rows = Object.keys(labels).map(key => {
    const c = asRecord(comps[key]);
    const score = finiteNumber(c.score);
    const source = asRecord(c.source);
    const status = c.status === 'ok' && score !== null ? '有效' : '不可用';
    return `<tr><td>${labels[key]}</td><td style="text-align:right;">${score !== null ? escapeHtml(String(score)) : '—'}</td><td>${status}</td><td>${escapeHtml(valueText(source.name))}${source.data_date ? ' · ' + escapeHtml(valueText(source.data_date)) : ''}</td></tr>`;
  }).join('');
  const composite = finiteNumber(s.composite_score);
  return `<section class="trust-block shadow-factor-card" aria-label="实验性影子因子分">
    <h4>实验性影子因子分（未验证，不参与评级/仓位）</h4>
    <p>综合影子分：<b>${composite !== null ? escapeHtml(String(composite)) : '不可用'}</b> · 覆盖度 ${escapeHtml(valueText(s.component_coverage ?? '—'))} · mask <code>${escapeHtml(valueText(s.component_mask || '—'))}</code></p>
    <div class="table-wrap"><table class="data"><thead><tr><th>分项</th><th style="text-align:right;">分数</th><th>状态</th><th>来源 / 日期</th></tr></thead><tbody>${rows}</tbody></table></div>
    <p class="muted">该分数仅用于诊断与后续探索性评估，与最终评级/仓位无关，也不与模型评级做对照。</p>
  </section>`;
}
function citationAuditHtml(audit) {
  const a = asRecord(audit);
  if (!Object.keys(a).length) return '';
  const items = asList(a.items);
  if (!items.length) return '';
  const summary = asRecord(a.summary);
  const rows = items.map(item => {
    const rec = asRecord(item);
    return `<tr><td>${escapeHtml(valueText(rec.citation))}</td><td>${escapeHtml(valueText(rec.category) || '未归类')}</td><td>${escapeHtml(valueText(rec.status))}</td><td>${escapeHtml(valueText(rec.temporal_status))}</td></tr>`;
  }).join('');
  return `<details class="report-section" aria-label="引用来源核验"><summary>引用来源核验（仅类别一致性） · 匹配 ${escapeHtml(valueText(summary.matched ?? 0))} / 未匹配 ${escapeHtml(valueText(summary.unmatched ?? 0))} / 未归类 ${escapeHtml(valueText(summary.unmapped ?? 0))}</summary><div class="report-section-body"><p class="muted">仅核对来源类别与实际取数是否一致，不验证引用语义真实性；时间性未验证不代表来源不可用。</p><div class="table-wrap"><table class="data"><thead><tr><th>引用</th><th>类别</th><th>类别匹配</th><th>时间性</th></tr></thead><tbody>${rows}</tbody></table></div></div></details>`;
}
function markdownContent(value) {
  if (value === undefined || value === null || value === '') return '';
  if (typeof value === 'string') return value;
  const record = asRecord(value);
  if (typeof record.markdown === 'string') return record.markdown;
  try { return JSON.stringify(value, null, 2); } catch (e) { return ''; }
}
function directionalDecisionBlocked(view) {
  const evidence = asRecord(view && view.evidence_assessment);
  return evidence.level === 'blocked' || evidence.allow_directional === false;
}
function blockedDecisionText(view) {
  const evidence = asRecord(view && view.evidence_assessment);
  return valueText(evidence.summary) || '证据门禁未通过，本次不给出方向性决策，最终立场为 HOLD。';
}
function trustSummaryHtml(data) {
  const view = reportView(data);
  const evidence = asRecord(view.evidence_assessment);
  const validation = asRecord(view.decision_validation);
  const structured = asRecord(view.decision_structured);
  const diff = asRecord(view.decision_diff);
  const metrics = asRecord(view.run_metrics);
  const totals = asRecord(metrics.totals);
  const banners = [];
  const blocks = [];
  const listHtml = values => asList(values).map(value => `<li>${escapeHtml(valueText(value))}</li>`).join('');

  if (Object.keys(evidence).length) {
    const level = ['ok', 'warning', 'blocked'].includes(evidence.level) ? evidence.level : 'warning';
    const blocked = level === 'blocked' || evidence.allow_directional === false;
    const bannerLevel = blocked ? 'blocked' : level;
    const label = { ok: '证据完整', warning: '证据需注意', blocked: '证据阻断' }[bannerLevel];
    const fallback = blocked ? '证据不足，当前结论不能作为方向性依据。' : (level === 'ok' ? '本次分析所需证据已通过完整性检查。' : '部分证据可能影响结论稳定性。');
    const directionNote = evidence.allow_directional === false ? ' 当前不允许据此给出方向性结论。' : '';
    banners.push(`<div class="trust-banner ${bannerLevel}"><strong>${label}</strong><div>${escapeHtml(valueText(evidence.summary) || fallback)}${directionNote}</div></div>`);
    const statusInfo = item => {
      const record = asRecord(item);
      const status = ['ok', 'warning', 'missing'].includes(record.status) ? record.status : 'missing';
      return {
        status,
        label: valueText(record.label) || valueText(item) || '证据项',
        detail: valueText(record.detail),
        asOf: valueText(record.as_of),
      };
    };
    const items = asList(evidence.items).map(item => {
      const info = statusInfo(item);
      const statusLabel = { ok: '完整', warning: '需注意', missing: '缺失' }[info.status];
      return `<li class="trust-evidence-item"><strong>${escapeHtml(info.label)}</strong><span class="trust-status ${info.status}">${statusLabel}</span>${info.detail ? `<div class="detail">${escapeHtml(info.detail)}</div>` : ''}${info.asOf ? `<div class="trust-as-of">截至 ${escapeHtml(info.asOf)}</div>` : ''}</li>`;
    }).join('');
    const warnings = listHtml(evidence.warnings);
    if (items || warnings) {
      blocks.push(`<section class="trust-block"><h4>证据完整性</h4><ul class="trust-list">${items}${warnings ? `<li>${escapeHtml('警告')}：</li>${warnings}` : ''}</ul></section>`);
    }
  }

  if (Object.keys(validation).length) {
    const level = ['ok', 'warning', 'contradicted'].includes(validation.level) ? validation.level : 'warning';
    const label = { ok: '结论校验通过', warning: '结论需注意', contradicted: '结论存在冲突' }[level];
    const fallback = level === 'ok' ? '最终决策与决策卡、结构化结论未发现矛盾。' : (level === 'contradicted' ? '最终决策与相关来源存在冲突，请优先查看分歧说明。' : '结论校验发现需要人工复核的项目。');
    banners.push(`<div class="trust-banner ${level}"><strong>${label}</strong><div>${escapeHtml(valueText(validation.summary) || fallback)}</div></div>`);
    const mismatches = listHtml(validation.mismatches);
    const warnings = listHtml(validation.warnings);
    if (mismatches || warnings) {
      blocks.push(`<section class="trust-block"><h4>结论校验明细</h4><ul class="trust-list">${mismatches}${warnings}</ul></section>`);
    }
  }

  const preliminary = decisionValue(diff.preliminary_decision);
  const finalDecision = directionalDecisionBlocked(view) ? 'HOLD' : (decisionValue(view.decision) || decisionValue(diff.final_decision));
  const hasDiff = diff.has_diff === true || (!!preliminary && !!finalDecision && !sameDecision(preliminary, finalDecision));
  if (Object.keys(diff).length && (hasDiff || preliminary || finalDecision || diff.note)) {
    const known = !!preliminary || !!finalDecision || typeof diff.has_diff === 'boolean';
    const title = hasDiff ? '规则初判与最终决策存在分歧' : (known ? '规则初判与最终决策一致' : '规则初判与最终决策：信息不足');
    const comparison = preliminary || finalDecision ? `<div>规则初判 ${escapeHtml(preliminary || '未提供')} → 最终决策 ${escapeHtml(finalDecision || '未提供')}</div>` : '';
    blocks.push(`<section class="trust-block ${hasDiff ? 'trust-warning' : ''}"><h4>规则初判 vs 最终决策</h4><p><strong>${title}</strong></p>${comparison}${diff.note ? `<p>${escapeHtml(valueText(diff.note))}</p>` : ''}</section>`);
  }

  const structuredWarnings = listHtml(structured.warnings);
  const citations = asList(structured.citations).map(citation => `<li>${escapeHtml(valueText(citation))}</li>`).join('');
  if (structuredWarnings || citations) {
    blocks.push(`<section class="trust-block"><h4>结构化提示与引用</h4>${structuredWarnings ? `<p><strong>警告</strong></p><ul class="trust-list">${structuredWarnings}</ul>` : ''}${citations ? `<p><strong>引用</strong></p><ul class="trust-list">${citations}</ul>` : ''}</section>`);
  }

  const modelDecision = decisionValue(view.model_decision);
  if (modelDecision && finalDecision && !sameDecision(modelDecision, finalDecision)) {
    blocks.push(`<section class="trust-block trust-warning"><h4>模型原始决策已被门禁调整</h4><p>门禁前 ${escapeHtml(modelDecision)} → 门禁后 ${escapeHtml(finalDecision)}</p><p>页面最终决策以门禁后结果为准。</p></section>`);
  }

  const metricItems = [];
  const duration = finiteNumber(metrics.duration_ms);
  const callCount = finiteNumber(totals.call_count);
  const totalTokens = finiteNumber(totals.total_tokens);
  const estimatedCost = finiteNumber(totals.estimated_cost);
  if (duration !== null && duration >= 0) metricItems.push(['耗时', `${duration} ms`]);
  if (callCount !== null && callCount >= 0) metricItems.push(['调用次数', String(callCount)]);
  if (totalTokens !== null && totalTokens >= 0) metricItems.push(['Token', String(totalTokens)]);
  if (estimatedCost !== null) metricItems.push(['估算成本', `${estimatedCost}${metrics.currency ? ' ' + valueText(metrics.currency) : ''}`]);
  const metricsHtml = metricItems.length ? `<div class="trust-metrics">${metricItems.map(([label, value]) => `<span class="trust-metric"><b>${label}</b>${escapeHtml(value)}</span>`).join('')}</div>` : '';

  if (!banners.length && !blocks.length && !metricsHtml) return '';
  return `<section class="trust-card" aria-label="可信度与决策分歧"><h3 class="trust-title">可信度与分歧</h3>${banners.join('')}${blocks.length ? `<div class="trust-grid">${blocks.join('')}</div>` : ''}${metricsHtml}</section>`;
}
function trustSummaryMarkdown(data) {
  const view = reportView(data);
  const evidence = asRecord(view.evidence_assessment);
  const validation = asRecord(view.decision_validation);
  const structured = asRecord(view.decision_structured);
  const diff = asRecord(view.decision_diff);
  const metrics = asRecord(view.run_metrics);
  const totals = asRecord(metrics.totals);
  let md = '';
  const appendList = (title, values) => {
    const items = asList(values).map(value => `- ${valueText(value)}`).join('\n');
    if (items) md += `**${title}**\n\n${items}\n\n`;
  };
  if (Object.keys(evidence).length) {
    const level = ['ok', 'warning', 'blocked'].includes(evidence.level) ? evidence.level : 'warning';
    const blocked = level === 'blocked' || evidence.allow_directional === false;
    const label = { ok: '证据完整', warning: '证据需注意', blocked: '证据阻断' }[blocked ? 'blocked' : level];
    md += `## 可信度与证据\n\n**${label}**\n\n`;
    if (typeof evidence.allow_directional === 'boolean') md += `允许方向性判断：${evidence.allow_directional ? '是' : '否'}\n\n`;
    if (evidence.summary) md += `${valueText(evidence.summary)}\n\n`;
    asList(evidence.items).forEach(item => {
      const record = asRecord(item);
      const status = { ok: '完整', warning: '需注意', missing: '缺失' }[record.status] || '未知';
      const labelText = valueText(record.label) || valueText(item) || '证据项';
      md += `- ${status}｜${labelText}`;
      if (record.detail) md += `：${valueText(record.detail)}`;
      if (record.as_of) md += `（截至 ${valueText(record.as_of)}）`;
      md += '\n';
    });
    if (asList(evidence.items).length) md += '\n';
    appendList('证据警告', evidence.warnings);
  }
  if (Object.keys(validation).length) {
    const label = { ok: '结论校验通过', warning: '结论需注意', contradicted: '结论存在冲突' }[validation.level] || '结论需注意';
    md += `## 结论校验\n\n**${label}**\n\n`;
    if (validation.summary) md += `${valueText(validation.summary)}\n\n`;
    appendList('决策不一致项', validation.mismatches);
    appendList('校验警告', validation.warnings);
  }
  const preliminary = decisionValue(diff.preliminary_decision);
  const finalDecision = directionalDecisionBlocked(view) ? 'HOLD' : (decisionValue(view.decision) || decisionValue(diff.final_decision));
  const hasDiff = diff.has_diff === true || (!!preliminary && !!finalDecision && !sameDecision(preliminary, finalDecision));
  if (Object.keys(diff).length && (hasDiff || preliminary || finalDecision || diff.note)) {
    md += '## 规则初判与最终决策分歧\n\n';
    md += `规则初判：${preliminary || '未提供'}\n\n最终决策：${finalDecision || '未提供'}\n\n`;
    md += `是否存在分歧：${hasDiff ? '是' : '否'}\n\n`;
    if (diff.note) md += `${valueText(diff.note)}\n\n`;
  }
  appendList('结构化警告', structured.warnings);
  appendList('结构化引用', structured.citations);
  const modelDecision = decisionValue(view.model_decision);
  if (modelDecision && finalDecision && !sameDecision(modelDecision, finalDecision)) {
    md += `## 模型原始决策与门禁调整\n\n门禁前：${modelDecision}\n\n门禁后：${finalDecision}\n\n页面最终决策以门禁后结果为准。\n\n`;
  }
  const metricItems = [];
  const duration = finiteNumber(metrics.duration_ms);
  const callCount = finiteNumber(totals.call_count);
  const totalTokens = finiteNumber(totals.total_tokens);
  const estimatedCost = finiteNumber(totals.estimated_cost);
  if (duration !== null && duration >= 0) metricItems.push(`耗时：${duration} ms`);
  if (callCount !== null && callCount >= 0) metricItems.push(`调用次数：${callCount}`);
  if (totalTokens !== null && totalTokens >= 0) metricItems.push(`Token：${totalTokens}`);
  if (estimatedCost !== null) metricItems.push(`估算成本：${estimatedCost}${metrics.currency ? ' ' + valueText(metrics.currency) : ''}`);
  if (metricItems.length) md += `## 运行指标\n\n${metricItems.join('\n')}\n\n`;
  return md;
}
function reportDetailsHtml(title, content, open = false, className = '') {
  if (!content) return '';
  return `<details class="report-section${className ? ' ' + className : ''}"${open ? ' open' : ''}><summary>${escapeHtml(title)}</summary><div class="report-section-body">${content}</div></details>`;
}
function plainSummaryMarkdown(summary) {
  const record = asRecord(summary);
  if (!Object.keys(record).length) return '';
  const parts = [];
  if (record.headline) parts.push(`**${valueText(record.headline)}**`);
  if (record.action) parts.push(`该怎么做：${valueText(record.action)}`);
  if (record.action_holding) parts.push(`持仓建议：${valueText(record.action_holding)}`);
  const section = (title, values) => {
    const items = asList(values).map(value => `- ${valueText(value)}`).join('\n');
    if (items) parts.push(`**${title}**\n\n${items}`);
  };
  section('具体怎么做', record.do_list);
  section('为什么', record.why);
  section('要当心', record.risks);
  if (asList(record.numbers).length) {
    parts.push(asList(record.numbers).map(number => `- ${valueText(asRecord(number).label)}：${valueText(asRecord(number).value)} ${valueText(asRecord(number).plain)}`).join('\n'));
  }
  if (record.confidence_note) parts.push(`把握程度：${valueText(record.confidence_note)}`);
  return parts.join('\n\n');
}
function plainSummarySectionHtml(view) {
  if (directionalDecisionBlocked(view)) {
    return `<div class="plain-card"><div class="plain-headline">最终立场：HOLD</div><div class="plain-action">${escapeHtml(blockedDecisionText(view))}</div><div class="plain-note">原始方向性人话结论未展示。</div></div>`;
  }
  const summary = view.plain_summary;
  if (Object.keys(asRecord(summary)).length) return plainSummaryHtml(summary);
  const text = markdownContent(view.reports.plain_summary) || markdownContent(summary);
  return text ? reportDetailsHtml('人话结论', `<div class="md">${renderMarkdown(text)}</div>`, true, 'plain-details') : '';
}
function decisionSectionsHtml(view) {
  if (directionalDecisionBlocked(view)) {
    return `<div class="trust-banner blocked"><strong>方向性决策已阻断</strong><div>${escapeHtml(blockedDecisionText(view))} 决策卡与持仓建议未展示，最终立场为 HOLD。</div></div>`;
  }
  let html = '';
  const plan = view.decision_plan;
  if (Object.keys(asRecord(plan)).length) {
    html += decisionPlanHtml(plan);
  } else {
    const text = markdownContent(view.reports.decision_plan) || markdownContent(plan);
    html += reportDetailsHtml('决策卡', `<div class="md">${renderMarkdown(text)}</div>`, true);
  }
  const position = markdownContent(view.position_advice) || markdownContent(view.reports.position_advice);
  html += reportDetailsHtml('持仓建议', `<div class="md">${renderMarkdown(position)}</div>`, true);
  return html;
}
function finalDecisionSectionHtml(view, plainText = false) {
  if (directionalDecisionBlocked(view)) {
    return reportDetailsHtml('最终决策', `<div class="trust-banner blocked"><strong>最终决策：HOLD</strong><div>${escapeHtml(blockedDecisionText(view))}</div></div><div class="plain-note">原始最终决策文本未作为可执行结论展示。</div>`, true, 'final-decision blocked-decision');
  }
  const original = markdownContent(view.source.decision_text) || markdownContent(view.reports.final_trade_decision);
  const plain = markdownContent(view.decision_text_plain)
    || markdownContent(view.source.decision_text_plain)
    || markdownContent(view.meta.decision_text_plain);
  const text = plainText ? original : (plain || original);
  return reportDetailsHtml('最终决策', `<div class="md">${renderMarkdown(text)}</div>`, false, 'final-decision');
}
const EVIDENCE_REPORT_KEYS = ['market_report', 'strategy_report', 'news_report', 'fundamentals_report', 'sentiment_report'];
const DEBATE_REPORT_KEYS = ['investment_plan', 'trader_investment_plan'];
const ANALYST_REPORT_KEYS = [...EVIDENCE_REPORT_KEYS, ...DEBATE_REPORT_KEYS];
function analystSectionsHtml(view, keys = ANALYST_REPORT_KEYS) {
  const blocked = directionalDecisionBlocked(view);
  return keys.map(key => {
    const text = markdownContent(view.reports[key]);
    const title = blocked ? `${REPORT_TITLES[key]} · 原始分析，已被门禁阻断` : REPORT_TITLES[key];
    return text ? reportDetailsHtml(title, `<div class="md">${renderMarkdown(text)}</div>`, false, blocked ? 'blocked-raw' : '') : '';
  }).join('');
}
function structuredDecisionSectionHtml(view) {
  const blocked = directionalDecisionBlocked(view);
  const text = markdownContent(view.reports.decision_structured) || markdownContent(view.decision_structured);
  const title = blocked ? '原始结构化块（已被门禁阻断）' : '原始结构化块';
  return reportDetailsHtml(title, `<div class="md">${renderMarkdown(text)}</div>`, false, blocked ? 'raw-structured blocked-raw' : 'raw-structured');
}
const RESULT_GROUP_LABELS = { summary: '结论', decision: '决策卡', evidence: '证据', debate: '辩论与计划' };
function resultGroupHtml(id, title, content) {
  if (!content) return '';
  return `<section class="result-group" id="result-group-${id}"><h3 class="result-group-title">${escapeHtml(title)}</h3>${content}</section>`;
}
function resultNavHtml(ids) {
  if (!ids.length) return '';
  const buttons = ids.map(id => `<button class="range-btn" onclick="jumpResult('${id}')">${escapeHtml(RESULT_GROUP_LABELS[id] || id)}</button>`).join('');
  return `<div class="result-nav">${buttons}<span class="nav-spacer"></span><button class="range-btn" onclick="toggleAllResultSections(true)">展开全部</button><button class="range-btn" onclick="toggleAllResultSections(false)">收起全部</button><button class="range-btn" onclick="exportResultMarkdown()">导出</button></div>`;
}
function jumpResult(id) {
  const target = document.getElementById('result-group-' + id);
  if (target) target.scrollIntoView({ behavior: 'smooth', block: 'start' });
}
function toggleAllResultSections(open) {
  document.querySelectorAll('#resultBody details.report-section').forEach(detail => {
    detail.open = !!open;
  });
}
function renderResult(data) {
  state.lastResult = data;
  const view = reportView(data);
  const head = $('resultHead');
  if (head) head.style.display = 'flex';
  switchTab('result');
  const workspace = document.querySelector('.workspace-card');
  if (workspace) setTimeout(() => workspace.scrollIntoView({ behavior: 'smooth', block: 'start' }), 60);
  const blocked = directionalDecisionBlocked(view);
  const decision = blocked ? 'HOLD' : (view.decision || 'HOLD');
  const cls = decisionClass(decision);
  $('decisionBadge').className = 'decision ' + cls;
  $('decisionBadge').textContent = decisionLabel(decision);

  const plainAvailable = !blocked && !!String((view.decision_text_plain || view.source.decision_text_plain || '')).trim();
  const toggleBtn = $('textModeBtn');
  if (toggleBtn) {
    toggleBtn.style.display = plainAvailable ? '' : 'none';
    toggleBtn.textContent = state.plainText ? '看原版' : '看白话版';
  }
  const groups = [
    {
      id: 'summary',
      title: '结论',
      html: [
        plainSummarySectionHtml(view),
        shadowFactorCardHtml(view.shadow_factor_score),
        citationAuditHtml(view.citation_audit),
        trustSummaryHtml(data),
      ].filter(Boolean).join(''),
    },
    {
      id: 'decision',
      title: '决策卡与最终决策',
      html: [decisionSectionsHtml(view), finalDecisionSectionHtml(view, state.plainText)].filter(Boolean).join(''),
    },
    {
      id: 'evidence',
      title: '证据与原始分析',
      html: [analystSectionsHtml(view, EVIDENCE_REPORT_KEYS), structuredDecisionSectionHtml(view)].filter(Boolean).join(''),
    },
    {
      id: 'debate',
      title: '研究计划与交易员',
      html: analystSectionsHtml(view, DEBATE_REPORT_KEYS),
    },
  ].filter(group => group.html);
  $('resultBody').innerHTML = resultNavHtml(groups.map(group => group.id))
    + groups.map(group => resultGroupHtml(group.id, group.title, group.html)).join('');
  const reducedMotion = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  $('tab-result').scrollIntoView({ behavior: reducedMotion ? 'auto' : 'smooth', block: 'nearest' });
  updateProgress(100);
}
function exportResultMarkdown(data = state.lastResult) {
  const d = data || state.lastResult;
  if (!d) return;
  const view = reportView(d);
  const blocked = directionalDecisionBlocked(view);
  const company = view.source.company || view.source.ticker || $('company').value;
  const date = view.source.date || view.source.trade_date || $('date').value;
  let md = `# ${company} ${date} 分析报告\n\n`;
  md += `**决策：${blocked ? 'HOLD' : (view.decision || 'HOLD')}**\n\n`;
  const plainMd = markdownContent(view.reports.plain_summary) || plainSummaryMarkdown(view.plain_summary);
  if (blocked) md += `## 人话结论\n\n最终立场：HOLD\n\n${blockedDecisionText(view)}\n\n原始方向性人话结论未展示。\n\n`;
  else if (plainMd) md += `## 人话结论\n\n${plainMd}\n\n`;
  md += trustSummaryMarkdown(d);
  if (blocked) {
    md += `## 中性提示\n\n方向性决策已阻断，决策卡与持仓建议未展示，最终立场为 HOLD。\n\n`;
  } else {
    const planMd = markdownContent(view.reports.decision_plan) || markdownContent(view.decision_plan);
    if (planMd) md += `## 决策卡\n\n${planMd}\n\n`;
    const positionMd = markdownContent(view.position_advice) || markdownContent(view.reports.position_advice);
    if (positionMd) md += `## 持仓建议\n\n${positionMd}\n\n`;
  }
  const finalMd = blocked
    ? `最终决策：HOLD\n\n${blockedDecisionText(view)}\n\n原始最终决策文本未作为可执行结论展示。`
    : (markdownContent(view.decision_text_plain) || markdownContent(view.source.decision_text_plain) || markdownContent(view.source.decision_text) || markdownContent(view.reports.final_trade_decision));
  if (finalMd) md += `## 最终决策\n\n${finalMd}\n\n`;
  ANALYST_REPORT_KEYS.forEach(key => {
    const text = markdownContent(view.reports[key]);
    const title = blocked ? `${REPORT_TITLES[key]} · 原始分析，已被门禁阻断` : REPORT_TITLES[key];
    if (text) md += `## ${title}\n\n${text}\n\n`;
  });
  const shadowMd = markdownContent(view.reports.shadow_factor_score);
  if (shadowMd) md += `## 实验性影子因子分（不参与评级/仓位）\n\n${shadowMd}\n\n`;
  const citationMd = markdownContent(view.reports.citation_audit);
  if (citationMd) md += `## 引用来源核验（仅类别一致性）\n\n${citationMd}\n\n`;
  const structuredMd = markdownContent(view.reports.decision_structured) || markdownContent(view.decision_structured);
  if (structuredMd) md += `## ${blocked ? '原始结构化块（已被门禁阻断）' : '原始结构化块'}\n\n${structuredMd}\n\n`;
  const blob = new Blob([md], { type: 'text/markdown;charset=utf-8' });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = `${String(company || 'analysis').replace(/[\\/:*?"<>|]/g, '_')}_${date || ''}.md`;
  a.click();
  URL.revokeObjectURL(a.href);
}

/* ================= K 线 ================= */
function setKlineRange(range) {
  state.klineRange = range;
  document.querySelectorAll('.range-btn').forEach(b => b.classList.toggle('active', b.dataset.range === range));
  loadKline();
}
function zoomKlineAll() {
  if (state.klineChartInstance) {
    state.klineChartInstance.dispatchAction({ type: 'dataZoom', start: 0, end: 100 });
  }
}
function toggleChartFullscreen() {
  const card = $('klineCard');
  const on = card.classList.toggle('fullscreen');
  $('chartFullBtn').textContent = on ? '退出全屏' : '全屏';
  setTimeout(() => state.klineChartInstance && state.klineChartInstance.resize(), 120);
}
function calcMA(closes, period) {
  return closes.map((_, i) => {
    if (i < period - 1) return '-';
    let sum = 0;
    for (let j = i - period + 1; j <= i; j++) sum += closes[j];
    return +(sum / period).toFixed(2);
  });
}
let companySearchTimer = null;
function scheduleCompanySearch() {
  clearTimeout(companySearchTimer);
  companySearchTimer = setTimeout(searchCompanySuggest, 240);
}
async function searchCompanySuggest() {
  const q = $('company').value.trim();
  const box = $('companySuggest');
  if (!box || !q) { if (box) box.classList.remove('show'); return; }
  try {
    const data = await apiFetch('/api/market/stock-search?q=' + encodeURIComponent(q) + '&limit=8');
    const items = data.items || [];
    if (!items.length) { box.classList.remove('show'); return; }
    box.innerHTML = items.map(item => `
      <div class="suggest-item" data-ticker="${escapeHtml(item.ticker)}" onmousedown="pickCompany(this.dataset.ticker)">
        <span>${escapeHtml(item.name || '')}</span>
        <span><span class="code">${escapeHtml(item.ticker)}</span> <span class="market">${escapeHtml(item.market || '')}</span></span>
      </div>`).join('');
    box.classList.add('show');
  } catch (e) {
    box.classList.remove('show');
  }
}
function pickCompany(ticker) {
  $('company').value = ticker;
  rememberTicker(ticker);
  hideCompanySuggest();
  updateHeroIdentity();
  updateWorkbenchEmptyState();
  saveWorkbenchState();
  loadKline();
}
function hideCompanySuggest() {
  const box = $('companySuggest');
  if (box) box.classList.remove('show');
}

async function loadKline() {
  const ticker = $('company').value.trim();
  if (!ticker) return;
  const box = $('klineChart');
  const hasEcharts = typeof echarts !== 'undefined';
  if (hasEcharts) {
    if (!state.klineChartInstance) {
      box.innerHTML = '';
      state.klineChartInstance = echarts.init(box, null, { renderer: 'canvas' });
    }
    state.klineChartInstance.showLoading('default', {
      text: '加载 K 线…', color: '#4f8cff', textColor: '#a9b6cb', maskColor: 'rgba(7,11,20,0.35)',
    });
  } else {
    box.innerHTML = '<div class="empty"><div>加载 K 线中…</div></div>';
  }
  try {
    const endDate = $('date').value;
    const url = `/api/market/kline?ticker=${encodeURIComponent(ticker)}&range=${state.klineRange}`
      + (endDate ? `&end_date=${encodeURIComponent(endDate)}` : '');
    const data = await apiFetch(url);
    if (!data.success || !(data.items || []).length) {
      if (state.klineChartInstance) {
        state.klineChartInstance.dispose();
        state.klineChartInstance = null;
      }
      box.innerHTML = `<div class="empty"><div>${escapeHtml(data.message || '暂无 K 线数据')}</div></div>`;
      return;
    }
    const items = data.items;
    state.lastKlineItems = items;
    updateHeroStats(items);
    // 日线源滞后时，最后一根是收盘快照补的临时 bar：明确标注，避免被误读为
    // "当日日线已更新"。
    if (data.realtime_bar) {
      $('heroDate').textContent = `${$('heroDate').textContent}（实时快照）`;
    }
    const last = items[items.length - 1];
    const prev = items[items.length - 2] || last;
    const change = prev.close ? (last.close / prev.close - 1) * 100 : 0;
    $('klineTitle').textContent = `${data.ticker || ticker} · K 线`;
    const realtimeNote = data.realtime_bar ? ' · <span class="muted">含收盘快照</span>' : '';
    $('klineSub').innerHTML = `${escapeHtml(last.date)} · 收盘 <b>${last.close.toFixed(2)}</b> · <span style="color:${change >= 0 ? '#fca5a5' : '#86efac'}">${change >= 0 ? '+' : ''}${change.toFixed(2)}%</span> · 共 ${items.length} 根${realtimeNote}`;
    if (hasEcharts) {
      renderEchartsKline(items);
      state.klineChartInstance.hideLoading();
    } else {
      box.innerHTML = klineSvg(items);
    }
  } catch (e) {
    if (state.klineChartInstance) {
      state.klineChartInstance.dispose();
      state.klineChartInstance = null;
    }
    box.innerHTML = `<div class="empty"><div>K 线加载失败: ${escapeHtml(String(e))}</div></div>`;
  }
}
function renderEchartsKline(items) {
  const chart = state.klineChartInstance;
  if (!chart) return;
  const light = document.body.classList.contains('light');
  const colors = {
    axis: light ? '#64748b' : '#718096',
    axisLine: light ? 'rgba(15,23,42,.18)' : 'rgba(148,163,184,.2)',
    grid: light ? 'rgba(15,23,42,.08)' : 'rgba(148,163,184,.08)',
    legend: light ? '#475569' : '#a9b6cb',
    tooltipBg: light ? '#ffffff' : 'rgba(13,20,34,.95)',
    tooltipBorder: light ? 'rgba(15,23,42,.15)' : 'rgba(148,163,184,.25)',
    tooltipText: light ? '#0f172a' : '#e6edf7',
    cross: light ? 'rgba(15,23,42,.35)' : 'rgba(148,163,184,.4)',
    zoomBorder: light ? 'rgba(15,23,42,.15)' : 'rgba(148,163,184,.18)',
    zoomBg: light ? 'rgba(15,23,42,.03)' : 'rgba(7,11,20,.35)',
    zoomFill: light ? 'rgba(37,99,235,.12)' : 'rgba(79,140,255,.14)',
    zoomHandle: light ? '#2563eb' : '#4f8cff',
    zoomDataLine: light ? 'rgba(15,23,42,.25)' : 'rgba(148,163,184,.3)',
    zoomDataArea: light ? 'rgba(15,23,42,.06)' : 'rgba(148,163,184,.08)',
  };
  const dates = items.map(i => i.date);
  const closes = items.map(i => i.close);
  const values = items.map(i => [i.open, i.close, i.low, i.high]);
  const volumes = items.map(i => ({
    value: i.volume || 0,
    itemStyle: { color: i.close >= i.open ? 'rgba(239,68,68,.55)' : 'rgba(34,197,94,.55)' },
  }));
  const ma = (period) => ({
    name: 'MA' + period, type: 'line', data: calcMA(closes, period),
    smooth: true, showSymbol: false, lineStyle: { width: 1.2 }, emphasis: { disabled: true },
  });
  const visibleBars = { '1m': 30, '3m': 92, '6m': 183, '1y': 365, '3y': 300, '5y': 300, 'all': 300 }[state.klineRange] || 300;
  const defaultStart = items.length > visibleBars
    ? Math.max(0, 100 - (visibleBars / items.length) * 100)
    : 0;
  const option = {
    animation: false,
    backgroundColor: 'transparent',
    legend: {
      top: 2, left: 12, itemWidth: 10, itemHeight: 6,
      textStyle: { color: colors.legend, fontSize: 10 },
      data: ['K线', 'MA5', 'MA10', 'MA20', 'MA60'],
    },
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'cross', crossStyle: { color: colors.cross } },
      backgroundColor: colors.tooltipBg,
      borderColor: colors.tooltipBorder,
      textStyle: { color: colors.tooltipText, fontSize: 11 },
      formatter: (params) => {
        const idx = params[0] && params[0].dataIndex;
        const it = items[idx];
        if (!it) return '';
        const prev = items[idx - 1] || it;
        const chg = prev.close ? (it.close / prev.close - 1) * 100 : 0;
        const color = chg >= 0 ? '#fca5a5' : '#86efac';
        return `<div style="font-weight:700;margin-bottom:4px;">${it.date}</div>`
          + `<div>开 ${it.open.toFixed(2)}　高 ${it.high.toFixed(2)}</div>`
          + `<div>低 ${it.low.toFixed(2)}　收 <b style="color:${color}">${it.close.toFixed(2)}</b></div>`
          + `<div>涨跌 <b style="color:${color}">${chg >= 0 ? '+' : ''}${chg.toFixed(2)}%</b></div>`
          + `<div>量 ${fmtAmount(it.volume)}</div>`;
      },
    },
    axisPointer: { link: [{ xAxisIndex: 'all' }] },
    grid: [
      { left: 52, right: 16, top: 28, height: '60%' },
      { left: 52, right: 16, top: '76%', height: '14%' },
    ],
    xAxis: [
      { type: 'category', data: dates, boundaryGap: true, axisLine: { lineStyle: { color: colors.axisLine } }, axisLabel: { color: colors.axis, fontSize: 10 }, axisTick: { show: false }, splitLine: { show: false } },
      { type: 'category', gridIndex: 1, data: dates, axisLine: { lineStyle: { color: colors.axisLine } }, axisLabel: { show: false }, axisTick: { show: false }, splitLine: { show: false } },
    ],
    yAxis: [
      { scale: true, position: 'left', axisLabel: { color: colors.axis, fontSize: 10 }, splitLine: { lineStyle: { color: colors.grid } }, axisLine: { show: false } },
      { scale: true, gridIndex: 1, axisLabel: { show: false }, splitLine: { show: false }, axisLine: { show: false } },
    ],
    dataZoom: [
      { type: 'inside', xAxisIndex: [0, 1], start: defaultStart, end: 100, minValueSpan: 10 },
      {
        type: 'slider', xAxisIndex: [0, 1], start: defaultStart, end: 100,
        bottom: 4, height: 18, borderColor: colors.zoomBorder,
        backgroundColor: colors.zoomBg, fillerColor: colors.zoomFill,
        handleStyle: { color: colors.zoomHandle }, textStyle: { color: colors.axis, fontSize: 9 },
        dataBackground: { lineStyle: { color: colors.zoomDataLine }, areaStyle: { color: colors.zoomDataArea } },
      },
    ],
    series: [
      { name: 'K线', type: 'candlestick', data: values, itemStyle: { color: '#ef4444', color0: '#22c55e', borderColor: '#ef4444', borderColor0: '#22c55e' }, barMaxWidth: 14 },
      ma(5), ma(10), ma(20), ma(60),
      { name: '成交量', type: 'bar', xAxisIndex: 1, yAxisIndex: 1, data: volumes, barMaxWidth: 14 },
    ],
  };
  chart.setOption(option, { notMerge: true });
  chart.resize();
}
function klineSvg(items) {
  const W = 1000, H = 300, padL = 46, padR = 14, padT = 14, volH = 54, gap = 12;
  const priceH = H - padT - volH - gap - 24;
  const highs = items.map(i => i.high), lows = items.map(i => i.low);
  const maxP = Math.max(...highs), minP = Math.min(...lows);
  const span = maxP - minP || 1;
  const x = i => padL + (i + 0.5) * ((W - padL - padR) / items.length);
  const y = v => padT + (maxP - v) / span * priceH;
  const maxV = Math.max(...items.map(i => i.volume || 0), 1);
  const volY = H - 24;
  let grid = '', candles = '', vols = '', labels = '';
  for (let g = 0; g <= 4; g++) {
    const value = minP + span * g / 4;
    const yy = y(value);
    grid += `<line x1="${padL}" y1="${yy.toFixed(1)}" x2="${W - padR}" y2="${yy.toFixed(1)}" stroke="rgba(148,163,184,.10)"/>`;
    labels += `<text x="${padL - 6}" y="${(yy + 3).toFixed(1)}" fill="#718096" font-size="10" text-anchor="end">${value.toFixed(1)}</text>`;
  }
  const step = (W - padL - padR) / items.length;
  const bw = Math.max(2, step * 0.62);
  items.forEach((it, i) => {
    const cx = x(i), up = it.close >= it.open;
    const color = up ? '#ef4444' : '#22c55e';
    candles += `<line x1="${cx.toFixed(1)}" y1="${y(it.high).toFixed(1)}" x2="${cx.toFixed(1)}" y2="${y(it.low).toFixed(1)}" stroke="${color}" stroke-width="1"/>`;
    const yo = y(it.open), yc = y(it.close);
    candles += `<rect x="${(cx - bw / 2).toFixed(1)}" y="${Math.min(yo, yc).toFixed(1)}" width="${bw.toFixed(1)}" height="${Math.max(1, Math.abs(yo - yc)).toFixed(1)}" fill="${color}" rx="1"/>`;
    const vh = (it.volume || 0) / maxV * volH;
    vols += `<rect x="${(cx - bw / 2).toFixed(1)}" y="${(volY - vh).toFixed(1)}" width="${bw.toFixed(1)}" height="${vh.toFixed(1)}" fill="${up ? 'rgba(239,68,68,.38)' : 'rgba(34,197,94,.38)'}"/>`;
    if (i % Math.ceil(items.length / 7) === 0 || i === items.length - 1) {
      labels += `<text x="${cx.toFixed(1)}" y="${H - 6}" fill="#718096" font-size="10" text-anchor="middle">${escapeHtml(String(it.date).slice(5))}</text>`;
    }
  });
  return `<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img">
    ${grid}${candles}${vols}${labels}
    <line x1="${padL}" y1="${volY}" x2="${W - padR}" y2="${volY}" stroke="rgba(148,163,184,.18)"/>
  </svg>`;
}

/* ================= 资金流 ================= */
async function loadCapitalFlow() {
  const ticker = $('company').value.trim();
  if (!ticker) { showToast('请先填写股票代码', 'err'); return; }
  const card = $('flowCard'), box = $('flowChart');
  card.classList.add('show');
  box.innerHTML = '<div class="empty"><div>加载资金流向中…</div></div>';
  try {
    const data = await apiFetch(`/api/market/capital-flow?ticker=${encodeURIComponent(ticker)}&days=60`);
    if (!data.success || !(data.items || []).length) {
      box.innerHTML = `<div class="empty"><div>${escapeHtml(data.message || '暂无资金流向数据')}</div></div>`;
      return;
    }
    box.innerHTML = flowSvg(data.items);
    const last = data.items[data.items.length - 1];
    const total = data.items.reduce((a, b) => a + b.main_net, 0);
    $('flowSub').innerHTML = `最新 ${escapeHtml(last.date)}：<b class="${last.main_net >= 0 ? 'up' : 'down'}">${fmtAmount(last.main_net)}</b> · 近${data.items.length}日合计 <b class="${total >= 0 ? 'up' : 'down'}">${fmtAmount(total)}</b>`;
  } catch (e) {
    box.innerHTML = `<div class="empty"><div>资金流加载失败: ${escapeHtml(String(e))}</div></div>`;
  }
}
function flowSvg(items) {
  const W = 640, H = 200, padL = 12, padR = 12, mid = H / 2, padV = 24;
  const maxAbs = Math.max(...items.map(i => Math.abs(i.main_net)), 1);
  const step = (W - padL - padR) / items.length;
  const bw = Math.max(3, step * 0.62);
  let bars = '';
  items.forEach((it, i) => {
    const v = it.main_net;
    const h = Math.abs(v) / maxAbs * (mid - padV);
    const cx = padL + i * step + step / 2;
    const y = v >= 0 ? mid - h : mid;
    bars += `<rect x="${(cx - bw / 2).toFixed(1)}" y="${y.toFixed(1)}" width="${bw.toFixed(1)}" height="${Math.max(1, h).toFixed(1)}" fill="${v >= 0 ? '#ef4444' : '#22c55e'}" rx="1"><title>${escapeHtml(it.date)}：${fmtAmount(v)}</title></rect>`;
  });
  return `<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none">
    <line x1="${padL}" y1="${mid}" x2="${W - padR}" y2="${mid}" stroke="rgba(148,163,184,.2)"/>
    ${bars}
  </svg>`;
}

/* ================= 市场复盘 ================= */
async function loadNorthbound() {
  $('northboundCard').classList.add('show');
  $('northboundSub').textContent = '加载中…';
  try {
    const data = await apiFetch('/api/market/northbound?days=10');
    if (!data.success) throw new Error(data.message || '北向资金加载失败');
    const items = data.items || [];
    $('northboundSub').textContent = items.length
      ? `近 ${items.length} 个交易日 · 正值净流入 / 负值净流出（亿元）`
      : '暂无数据';
    if (!state.northboundChart) state.northboundChart = echarts.init($('northboundChart'));
    state.northboundChart.setOption({
      backgroundColor: 'transparent',
      grid: { left: 64, right: 20, top: 20, bottom: 30 },
      tooltip: { trigger: 'axis', valueFormatter: v => Number(v).toFixed(2) + ' 亿' },
      xAxis: { type: 'category', data: items.map(x => x.date), axisLabel: { color: '#8a9ab4', fontSize: 10 } },
      yAxis: { type: 'value', axisLabel: { color: '#8a9ab4', fontSize: 10 }, splitLine: { lineStyle: { color: 'rgba(148,163,184,.12)' } } },
      series: [{
        type: 'bar',
        data: items.map(x => ({
          value: x.net,
          itemStyle: { color: Number(x.net) >= 0 ? '#ef4444' : '#22c55e' },
        })),
        barMaxWidth: 24,
      }],
    });
    setTimeout(() => state.northboundChart.resize(), 30);
  } catch (e) {
    $('northboundSub').innerHTML = `<span class="down">加载失败: ${escapeHtml(String(e))}</span>`;
  }
}

async function loadEarnings() {
  const ticker = requireTicker();
  if (!ticker) return;
  $('earningsCard').classList.add('show');
  $('earningsStats').innerHTML = '<span class="muted">加载中…</span>';
  $('earningsBody').innerHTML = '';
  try {
    const data = await apiFetch('/api/earnings/forecast?ticker=' + encodeURIComponent(ticker));
    const forecast = data.forecast || {};
    $('earningsStats').innerHTML = `<span>${escapeHtml(forecast.summary || data.message || '')}</span>`;
    const items = forecast.items || [];
    if (!items.length) {
      $('earningsBody').innerHTML = '<div class="hint">暂无业绩预告/快报记录。</div>';
      return;
    }
    $('earningsBody').innerHTML = `<div class="table-wrap"><table class="data">
      <thead><tr><th>报告期</th><th>类型</th><th>指标</th><th style="text-align:right;">变动幅度</th><th>预告值</th><th>公告日</th><th>摘要</th></tr></thead>
      <tbody>${items.map(item => `<tr>
        <td>${escapeHtml(item.report_period || '')}</td>
        <td>${escapeHtml(item.kind || '')}</td>
        <td>${escapeHtml(item.indicator || '')}</td>
        <td style="text-align:right;" class="${Number(item.change_pct || 0) >= 0 ? 'up' : 'down'}">${item.change_pct === null || item.change_pct === undefined ? '—' : Number(item.change_pct).toFixed(2) + '%'}</td>
        <td>${escapeHtml(item.forecast_value || '')}</td>
        <td>${escapeHtml(item.announce_date || '')}</td>
        <td class="muted">${escapeHtml(item.summary || '')}</td>
      </tr>`).join('')}</tbody>
    </table></div>`;
  } catch (e) {
    $('earningsStats').innerHTML = `<span class="down">加载失败: ${escapeHtml(String(e))}</span>`;
  }
}

async function loadDisclosure() {
  const ticker = requireTicker();
  if (!ticker) return;
  $('disclosureCard').classList.add('show');
  $('disclosureStats').innerHTML = '<span class="muted">加载中…</span>';
  $('disclosureBody').innerHTML = '';
  try {
    const data = await apiFetch('/api/disclosure/summary?ticker=' + encodeURIComponent(ticker) + '&days=30');
    const ann = data.announcements || {};
    const research = data.research || {};
    const holders = data.shareholders || {};
    const counts = ann.counts || {};
    $('disclosureStats').innerHTML = `
      <span>公告 <b>${counts.total || 0}</b> 条</span>
      <span class="down">利空 <b>${counts.negative || 0}</b></span>
      <span class="up">利好 <b>${counts.positive || 0}</b></span>
      <span>研报 <b>${(research.reports || []).length}</b> 篇</span>
      <span>机构判断 <b>${escapeHtml(research.consensus || '--')}</b></span>
      <span>股东 <b>${escapeHtml(holders.trend || '--')}</b></span>`;
    $('disclosureSub').textContent = `${escapeHtml(data.as_of || '')} · ${ann.summary || ''}`;

    const high = ann.high_impact || [];
    const announcements = (ann.items || []).slice(0, 6);
    const ratings = research.ratings || {};
    const forecasts = research.forecasts || {};
    const reports = (research.reports || []).slice(0, 6);
    const top10 = (holders.top10 || []).slice(0, 6);

    $('disclosureBody').innerHTML = `
      <div style="display:grid;grid-template-columns:1fr 1fr;gap:16px;">
        <div>
          <div class="chart-title" style="font-size:13px;margin-bottom:6px;">高影响公告</div>
          ${high.length ? `<ul style="list-style:none;padding:0;">${high.map(item => `<li style="margin:4px 0;"><span class="pill ${item.impact === 'positive' ? 'buy' : item.impact === 'negative' ? 'sell' : 'hold'}">${escapeHtml(item.impact_label)}</span> ${escapeHtml(item.date)} ${escapeHtml(item.title)}</li>`).join('')}</ul>` : '<div class="hint">近期无高影响公告</div>'}
          <div class="chart-title" style="font-size:13px;margin:10px 0 6px;">最近公告</div>
          ${announcements.length ? `<ul style="list-style:none;padding:0;">${announcements.map(item => `<li style="margin:3px 0;">${escapeHtml(item.date)} ${item.url ? `<a href="${escapeHtml(item.url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(item.title)}</a>` : escapeHtml(item.title)} <span class="muted">${escapeHtml(item.type || '')}</span></li>`).join('')}</ul>` : '<div class="hint">暂无公告</div>'}
        </div>
        <div>
          <div class="chart-title" style="font-size:13px;margin-bottom:6px;">研报一致预期</div>
          <div class="hint">${escapeHtml(research.summary || '暂无研报')}</div>
          ${Object.keys(ratings).length ? `<div style="margin:6px 0;">${Object.entries(ratings).map(([k, v]) => `<span class="hero-chip">${escapeHtml(k)} ${v}</span>`).join(' ')}</div>` : ''}
          ${Object.keys(forecasts).length ? `<div class="table-wrap" style="margin:6px 0;"><table class="data"><thead><tr><th>年度</th><th style="text-align:right;">EPS</th><th style="text-align:right;">PE</th><th style="text-align:right;">样本</th></tr></thead><tbody>${Object.entries(forecasts).map(([year, item]) => `<tr><td>${escapeHtml(year)}</td><td style="text-align:right;">${item.eps ?? '--'}</td><td style="text-align:right;">${item.pe ?? '--'}</td><td style="text-align:right;">${item.count || 0}</td></tr>`).join('')}</tbody></table></div>` : ''}
          ${reports.length ? `<div class="hint" style="margin-top:6px;">最近研报</div><ul style="list-style:none;padding:0;">${reports.map(item => `<li style="margin:3px 0;">${escapeHtml(item.date)} ${escapeHtml(item.institution)} [${escapeHtml(item.rating)}] ${item.pdf ? `<a href="${escapeHtml(item.pdf)}" target="_blank" rel="noopener noreferrer">${escapeHtml(item.title)}</a>` : escapeHtml(item.title)}</li>`).join('')}</ul>` : ''}
          <div class="chart-title" style="font-size:13px;margin:10px 0 6px;">股东变化</div>
          <div class="hint">${escapeHtml(holders.summary || '暂无股东数据')}</div>
          ${top10.length ? `<ul style="list-style:none;padding:0;">${top10.map(item => `<li style="margin:3px 0;">${escapeHtml(item.rank)}. ${escapeHtml(item.name)} ${item.ratio ?? '--'}%</li>`).join('')}</ul>` : ''}
        </div>
      </div>
      ${(data.warnings || []).length ? `<div class="hint down">${data.warnings.map(escapeHtml).join('；')}</div>` : ''}`;
  } catch (e) {
    $('disclosureStats').innerHTML = `<span class="down">加载失败: ${escapeHtml(String(e))}</span>`;
  }
}

async function loadMacro() {
  $('macroCard').classList.add('show');
  $('macroStats').innerHTML = '<span class="muted">加载中…</span>';
  $('macroBody').innerHTML = '';
  try {
    const data = await apiFetch('/api/macro/dashboard');
    const macro = data.macro || {};
    const margin = data.margin || {};
    const rotation = data.rotation || {};
    const etf = data.etf || {};
    const items = macro.items || [];
    const pick = key => items.find(item => item.key === key) || {};
    $('macroStats').innerHTML = `
      <span>PMI <b>${pick('制造业 PMI').value ?? '--'}</b></span>
      <span>CPI <b>${pick('CPI 同比').value ?? '--'}%</b></span>
      <span>M2 <b>${pick('M2 同比').value ?? '--'}%</b></span>
      <span>两融 <b>${margin.balance_wanyi ?? '--'} 万亿</b></span>
      <span>5日变化 <b class="${Number(margin.change_5d || 0) >= 0 ? 'up' : 'down'}">${margin.change_5d === null || margin.change_5d === undefined ? '--' : Number(margin.change_5d).toFixed(2) + '%'}</b></span>
      <span>中国 10Y <b>${pick('中国 10Y 国债').value ?? '--'}%</b></span>`;
    $('macroSub').textContent = data.summary || '';
    $('macroBody').innerHTML = `
      <div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:10px;">
        ${items.map(item => `<span class="hero-chip">${escapeHtml(item.label || '')} ${escapeHtml(String(item.value ?? '--'))}${escapeHtml(item.unit || '')}</span>`).join('')}
      </div>
      <div style="display:grid;grid-template-columns:1fr 1fr;gap:16px;">
        <div>
          <div class="chart-title" style="font-size:13px;margin-bottom:6px;">行业轮动（5日）</div>
          <div class="table-wrap"><table class="data"><thead><tr><th>行业</th><th style="text-align:right;">5日</th><th style="text-align:right;">10日</th><th style="text-align:right;">主力净流入(亿)</th><th style="text-align:right;">轮动分</th></tr></thead><tbody>
            ${(rotation.items || []).slice(0, 10).map(item => `<tr><td>${escapeHtml(item.name || '')}</td><td style="text-align:right;" class="${Number(item.change_5d || 0) >= 0 ? 'up' : 'down'}">${Number(item.change_5d || 0).toFixed(2)}%</td><td style="text-align:right;">${Number(item.change_10d || 0).toFixed(2)}%</td><td style="text-align:right;">${Number(item.main_net_5d_yi || 0).toFixed(2)}</td><td style="text-align:right;">${Number(item.rotation_score || 0).toFixed(1)}</td></tr>`).join('') || '<tr><td colspan="5" class="muted">暂无数据</td></tr>'}
          </tbody></table></div>
        </div>
        <div>
          <div class="chart-title" style="font-size:13px;margin-bottom:6px;">ETF 主力净流入</div>
          <div class="table-wrap"><table class="data"><thead><tr><th>代码</th><th>名称</th><th style="text-align:right;">涨跌</th><th style="text-align:right;">净流入(亿)</th></tr></thead><tbody>
            ${(etf.items || []).slice(0, 10).map(item => `<tr><td>${escapeHtml(item.code || '')}</td><td>${escapeHtml(item.name || '')}</td><td style="text-align:right;" class="${Number(item.change_pct || 0) >= 0 ? 'up' : 'down'}">${Number(item.change_pct || 0).toFixed(2)}%</td><td style="text-align:right;">${Number(item.main_net_yi || 0).toFixed(2)}</td></tr>`).join('') || '<tr><td colspan="4" class="muted">暂无数据</td></tr>'}
          </tbody></table></div>
        </div>
      </div>
      ${(data.warnings || []).length ? `<div class="hint down" style="margin-top:8px;">${data.warnings.map(escapeHtml).join('；')}</div>` : ''}`;
    renderMarginChart((margin.series || []));
  } catch (e) {
    $('macroStats').innerHTML = `<span class="down">加载失败: ${escapeHtml(String(e))}</span>`;
  }
}
function renderMarginChart(series) {
  if (!state.macroChart) state.macroChart = echarts.init($('marginChart'));
  if (!series.length) {
    state.macroChart.clear();
    return;
  }
  state.macroChart.setOption({
    backgroundColor: 'transparent',
    grid: { left: 62, right: 18, top: 18, bottom: 28 },
    tooltip: { trigger: 'axis', valueFormatter: v => Number(v).toFixed(0) + ' 亿' },
    xAxis: { type: 'category', data: series.map(x => x.date), axisLabel: { color: '#8a9ab4', fontSize: 10 } },
    yAxis: { type: 'value', scale: true, axisLabel: { color: '#8a9ab4', fontSize: 10 }, splitLine: { lineStyle: { color: 'rgba(148,163,184,.12)' } } },
    series: [{ name: '两融余额', type: 'line', smooth: true, symbol: 'none', data: series.map(x => x.balance_yi), lineStyle: { width: 2, color: '#8b5cf6' }, areaStyle: { color: 'rgba(139,92,246,.12)' } }],
  }, true);
  setTimeout(() => state.macroChart.resize(), 30);
}

async function loadSocial() {
  const ticker = requireTicker();
  if (!ticker) return;
  $('socialCard').classList.add('show');
  $('socialStats').innerHTML = '<span class="muted">加载中…</span>';
  $('socialBody').innerHTML = '';
  try {
    const [sentiment, history] = await Promise.all([
      apiFetch('/api/social/sentiment?ticker=' + encodeURIComponent(ticker)),
      apiFetch('/api/social/history?ticker=' + encodeURIComponent(ticker) + '&days=60'),
    ]);
    if (!sentiment.success) {
      $('socialStats').innerHTML = `<span class="muted">${escapeHtml(sentiment.message || '社媒数据不可用')}</span>`;
      return;
    }
    $('socialStats').innerHTML = `
      <span>综合热度 <b class="${Number(sentiment.heat_score || 0) >= 65 ? 'up' : ''}">${Number(sentiment.heat_score || 0).toFixed(0)}</b>（${escapeHtml(sentiment.attention || '--')}）</span>
      <span>情绪 <b class="${Number(sentiment.sentiment_score || 0) >= 58 ? 'up' : Number(sentiment.sentiment_score || 0) < 42 ? 'down' : ''}">${Number(sentiment.sentiment_score || 0).toFixed(0)}</b>（${escapeHtml(sentiment.sentiment || '--')}）</span>
      <span>人气榜 <b>${sentiment.guba_rank ? '第 ' + sentiment.guba_rank : '未上榜'}</b></span>
      <span>微博 <b>${sentiment.weibo_rate === null || sentiment.weibo_rate === undefined ? '--' : Number(sentiment.weibo_rate).toFixed(2)}</b></span>
      <span>趋势 <b>${escapeHtml(sentiment.abnormal || '--')}</b></span>`;
    $('socialSub').textContent = `${sentiment.name || ticker} · ${sentiment.as_of || ''}`;
    const keywords = sentiment.keywords || [];
    const baseline = sentiment.baseline || {};
    $('socialBody').innerHTML = `
      <div class="hint" style="margin-bottom:8px;">${escapeHtml(sentiment.summary || '')}</div>
      <div style="display:flex;gap:6px;flex-wrap:wrap;">${keywords.length ? keywords.map(item => `<span class="hero-chip">${escapeHtml(item.name || '')} ${Number(item.heat || 0).toFixed(0)}</span>`).join('') : '<span class="muted">暂无概念热度</span>'}</div>
      <div class="hint" style="margin-top:8px;">历史基线：${baseline.count ? `${baseline.count} 次快照 · 热度均值 ${baseline.heat_avg}` : '暂无快照，点击“记录快照”开始积累'}</div>`;
    renderSocialHistory(history.items || []);
  } catch (e) {
    $('socialStats').innerHTML = `<span class="down">加载失败: ${escapeHtml(String(e))}</span>`;
  }
}
function renderSocialHistory(items) {
  if (!state.socialChart) state.socialChart = echarts.init($('socialHistoryChart'));
  if (!items.length) {
    state.socialChart.clear();
    return;
  }
  state.socialChart.setOption({
    backgroundColor: 'transparent',
    grid: { left: 48, right: 48, top: 18, bottom: 28 },
    tooltip: { trigger: 'axis' },
    legend: { data: ['热度', '情绪'], textStyle: { color: '#8a9ab4', fontSize: 10 } },
    xAxis: { type: 'category', data: items.map(x => x.snapshot_date), axisLabel: { color: '#8a9ab4', fontSize: 10 } },
    yAxis: [
      { type: 'value', min: 0, max: 100, axisLabel: { color: '#8a9ab4', fontSize: 10 }, splitLine: { lineStyle: { color: 'rgba(148,163,184,.12)' } } },
      { type: 'value', min: 0, max: 100, show: false },
    ],
    series: [
      { name: '热度', type: 'line', smooth: true, symbol: 'circle', data: items.map(x => x.heat_score), lineStyle: { color: '#f59e0b' } },
      { name: '情绪', type: 'line', smooth: true, symbol: 'none', yAxisIndex: 1, data: items.map(x => x.sentiment_score), lineStyle: { color: '#4f8cff' } },
    ],
  }, true);
  setTimeout(() => state.socialChart.resize(), 30);
}
async function snapshotSocial() {
  const ticker = requireTicker();
  if (!ticker) return;
  try {
    const data = await apiFetch('/api/social/snapshot', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ticker }),
    });
    if (!data.success) throw new Error(data.message || '快照失败');
    showToast('社媒快照已记录', 'ok');
    loadSocial();
  } catch (e) { showToast('快照失败: ' + e, 'err'); }
}

async function loadMarketReview() {
  const card = $('marketReviewCard');
  card.classList.add('show');
  $('marketReviewSummary').innerHTML = '<span class="muted">加载市场复盘中…</span>';
  $('marketReviewBody').innerHTML = '';
  try {
    const date = $('date') ? $('date').value : '';
    const data = await apiFetch('/api/market/review' + (date ? '?date=' + encodeURIComponent(date) : ''));
    if (!data.success) throw new Error(data.message || '复盘加载失败');
    state.lastMarketReview = data;
    renderMarketReview(data);
    loadSectorNames();
  } catch (e) {
    $('marketReviewSummary').innerHTML = `<span class="down">复盘加载失败: ${escapeHtml(String(e))}</span>`;
  }
}
function reviewPct(value) {
  const n = Number(value || 0);
  return `<span class="${n >= 0 ? 'up' : 'down'}">${n >= 0 ? '+' : ''}${n.toFixed(2)}%</span>`;
}
function renderMarketReview(data) {
  const b = data.breadth || {};
  const s = data.summary || {};
  $('marketReviewSub').textContent = `${data.as_of || ''} · 实时快照`;
  $('marketReviewSummary').innerHTML = `
    <span>日期 <b>${escapeHtml(data.as_of || '-')}</b></span>
    <span>市场 <b>${escapeHtml(s.tone || '未知')}</b></span>
    <span>上涨 <b class="up">${b.up || 0}</b> / 下跌 <b class="down">${b.down || 0}</b></span>
    <span>涨停 <b class="up">${b.limit_up || 0}</b> / 跌停 <b class="down">${b.limit_down || 0}</b></span>
    <span>活跃度 <b>${escapeHtml(b.activity || '-')}</b></span>`;

  const indices = (data.indices || []).map(item => `
    <div class="review-index">
      <div class="name">${escapeHtml(item.name || '')}</div>
      <div class="value">${Number(item.close || 0).toFixed(2)}</div>
      <div class="chg">${reviewPct(item.change_pct)}</div>
    </div>`).join('');

  const fundFlow = data.fund_flow || {};
  const fundTable = (title, items) => {
    if (!items || !items.length) return '';
    const rows = items.map(item => `
      <tr>
        <td>${escapeHtml(item.name || '')}</td>
        <td class="num"><span class="${Number(item.net_yi) >= 0 ? 'up' : 'down'}">${Number(item.net_yi || 0) >= 0 ? '+' : ''}${Number(item.net_yi || 0).toFixed(1)} 亿</span></td>
        <td class="num">${Number(item.inflow_yi || 0).toFixed(1)} 亿</td>
        <td class="num">${Number(item.outflow_yi || 0).toFixed(1)} 亿</td>
        <td class="num">${reviewPct(item.change_pct)}</td>
        <td class="num">${escapeHtml(item.leader || '-')}</td>
      </tr>`).join('');
    return `<div class="review-sector"><h5>${title}</h5>
      <table><thead><tr><th>行业</th><th style="text-align:right;">净额</th><th style="text-align:right;">流入</th><th style="text-align:right;">流出</th><th style="text-align:right;">涨跌幅</th><th style="text-align:right;">领涨股</th></tr></thead>
      <tbody>${rows}</tbody></table></div>`;
  };

  const sectorTable = (title, items) => {
    if (!items || !items.length) return '';
    const rows = items.map(item => `
      <tr>
        <td>${escapeHtml(item.name || '')}</td>
        <td class="num">${reviewPct(item.change_pct)}</td>
        <td class="num">${Number(item.turnover_yi || 0).toFixed(1)} 亿</td>
        <td class="num">${escapeHtml(item.leader || '-')} ${reviewPct(item.leader_change_pct)}</td>
      </tr>`).join('');
    return `<div class="review-sector"><h5>${title}</h5>
      <table><thead><tr><th>行业</th><th style="text-align:right;">涨跌幅</th><th style="text-align:right;">成交额</th><th style="text-align:right;">领涨股</th></tr></thead>
      <tbody>${rows}</tbody></table></div>`;
  };

  const sectors = data.sectors || {};
  const concept = sectors.concept || {};
  const industries = (data.limit_up_industries || []).map(item =>
    `<span class="strategy-tag">${escapeHtml(item.name || '')} · ${item.count || 0}</span>`
  ).join('');
  const warnings = (data.warnings || []).map(w => `<li>${escapeHtml(w)}</li>`).join('');
  const summaryText = s.text ? `<div class="hint" style="padding:0 16px 12px;">${escapeHtml(s.text)}</div>` : '';

  $('marketReviewBody').innerHTML = `
    ${indices ? `<div class="review-indices">${indices}</div>` : ''}
    ${summaryText}
    <div class="review-sectors">
      ${sectorTable('行业领涨', sectors.top)}
      ${sectorTable('行业领跌', sectors.bottom)}
      ${sectorTable('概念领涨', concept.top)}
      ${sectorTable('概念领跌', concept.bottom)}
      ${fundTable('资金净流入居前', fundFlow.top)}
      ${fundTable('资金净流出居前', fundFlow.bottom)}
    </div>
    ${industries ? `<div style="padding:0 16px 16px;"><div class="chart-sub" style="margin-bottom:6px;">涨停行业分布</div><div style="display:flex;flex-wrap:wrap;gap:6px;">${industries}</div></div>` : ''}
    ${warnings ? `<div class="hint" style="padding:0 16px 16px;"><ul class="strategy-reasons">${warnings}</ul></div>` : ''}`;
}
async function copyMarketReview() {
  const md = state.lastMarketReview && state.lastMarketReview.markdown;
  if (!md) { showToast('请先加载市场复盘', 'err'); return; }
  try {
    await navigator.clipboard.writeText(md);
    showToast('复盘 Markdown 已复制');
  } catch (e) {
    showToast('复制失败，请手动导出', 'err');
  }
}
async function notifyMarketReview() {
  const card = $('marketReviewCard');
  card.classList.add('show');
  $('marketReviewSummary').innerHTML = '<span class="muted">生成并推送复盘中…</span>';
  try {
    const date = $('date') ? $('date').value : '';
    const data = await apiFetch('/api/market/review/notify', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ date: date || null }),
    });
    if (!data.success) throw new Error(data.message || '复盘推送失败');
    state.lastMarketReview = data;
    renderMarketReview(data);
    const notify = data.notify || {};
    const channels = Object.keys(notify).filter(k => notify[k] && notify[k].ok);
    if (channels.length) showToast('复盘已推送：' + channels.join('、'));
    else if (notify.skipped) showToast(notify.skipped);
    else showToast('推送结果：' + JSON.stringify(notify));
  } catch (e) {
    $('marketReviewSummary').innerHTML = `<span class="down">复盘推送失败: ${escapeHtml(String(e))}</span>`;
  }
}

async function loadSectorNames() {
  const select = $('sectorHistoryName');
  if (!select || select.dataset.loaded === '1') return;
  try {
    const data = await apiFetch('/api/market/sectors');
    if (!data.success) throw new Error(data.message || '行业列表加载失败');
    const items = data.items || [];
    select.innerHTML = items.map(item =>
      `<option value="${escapeHtml(item.name)}">${escapeHtml(item.name)}</option>`
    ).join('');
    select.dataset.loaded = '1';
  } catch (e) {
    $('sectorHistoryStatus').textContent = '行业列表加载失败';
  }
}
/* ================= A 股研判：估值 / 排雷 / 事件 / 持仓 / 情绪 ================= */

function currentTicker() {
  const el = $('company');
  return el ? el.value.trim() : '';
}

function requireTicker() {
  const ticker = currentTicker();
  if (!ticker) showToast('请先填写股票代码或名称', 'err');
  return ticker;
}

const LEVEL_CLASS = { ok: 'ok', warn: 'warn', danger: 'down', info: 'muted' };

function levelBadge(level) {
  const text = { ok: '正常', warn: '关注', danger: '风险', info: '提示' }[level] || level;
  const cls = LEVEL_CLASS[level] || 'muted';
  return `<span class="${cls}">${escapeHtml(String(text))}</span>`;
}

async function loadValuation() {
  const ticker = requireTicker();
  if (!ticker) return;
  $('valuationCard').classList.add('show');
  $('valuationStats').innerHTML = '<span class="muted">查询中…</span>';
  $('valuationBody').innerHTML = '';
  try {
    const data = await apiFetch(
      '/api/valuation/percentile?ticker=' + encodeURIComponent(ticker) + '&years=5'
    );
    renderValuation(data.valuation || {});
  } catch (e) {
    $('valuationStats').innerHTML =
      `<span class="down">查询失败: ${escapeHtml(String(e))}</span>`;
  }
}

function renderValuation(v) {
  const sub = $('valuationSub');
  if (sub) sub.textContent = `${v.ticker || ''} · ${v.as_of || ''} · 近 ${v.window_years || 5} 年 · ${v.samples || 0} 个样本`;
  if (!v.success) {
    $('valuationStats').innerHTML =
      `<span class="down">${escapeHtml(v.summary || '估值数据不可用')}</span>`;
    return;
  }
  const block = (label, b) => {
    if (!b || b.value === null || b.value === undefined) return '';
    const pct = Number(b.percentile || 0);
    return `<span>${label} <b>${Number(b.value).toFixed(2)}</b>
      · 分位 <b class="${pct >= 80 ? 'down' : pct <= 20 ? 'up' : ''}">${pct.toFixed(1)}%</b>
      · 区间 ${Number(b.min).toFixed(1)}~${Number(b.max).toFixed(1)}</span>`;
  };
  $('valuationStats').innerHTML =
    block('PE-TTM', v.pe_ttm) + block('PB', v.pb) +
    `<span>判定 ${levelBadge(v.level === '低估' || v.level === '偏低' ? 'ok' : v.level === '高估' || v.level === '偏高' ? 'danger' : 'info')} <b>${escapeHtml(v.level || '')}</b></span>`;
  $('valuationBody').innerHTML =
    `<div class="md">${renderMarkdown(v.summary || '')}</div>` +
    (v.warnings && v.warnings.length
      ? `<div class="hint">${v.warnings.map(escapeHtml).join('；')}</div>`
      : '');
}

async function loadRedFlags() {
  const ticker = requireTicker();
  if (!ticker) return;
  $('valuationCard').classList.add('show');
  $('redFlagsBody').innerHTML = '<span class="muted">排查中…</span>';
  try {
    const data = await apiFetch(
      '/api/fundamentals/red-flags?ticker=' + encodeURIComponent(ticker)
    );
    renderRedFlags(data.red_flags || {});
  } catch (e) {
    $('redFlagsBody').innerHTML =
      `<span class="down">排查失败: ${escapeHtml(String(e))}</span>`;
  }
}

function renderRedFlags(r) {
  if (!r.success) {
    $('redFlagsBody').innerHTML =
      `<span class="down">${escapeHtml(r.summary || '排雷数据不可用')}</span>`;
    return;
  }
  const rows = (r.checks || []).map(c => `
    <tr>
      <td>${escapeHtml(c.name)}</td>
      <td>${levelBadge(c.level)}</td>
      <td>${c.value === null || c.value === undefined ? '--' : escapeHtml(String(c.value))}</td>
      <td class="muted">${escapeHtml(c.message || '')}</td>
    </tr>`).join('');
  const scoreCls = Number(r.risk_score || 0) >= 70 ? 'down' : Number(r.risk_score || 0) >= 30 ? 'warn' : 'ok';
  $('redFlagsBody').innerHTML = `
    <div class="tool-stats" style="padding:0 0 8px;">
      <span>风险分 <b class="${scoreCls}">${r.risk_score}/100</b></span>
      <span>判定 <b>${escapeHtml(r.level || '')}</b></span>
    </div>
    <div class="table-wrap"><table>
      <thead><tr><th>检查项</th><th>等级</th><th>数值</th><th>说明</th></tr></thead>
      <tbody>${rows || '<tr><td colspan="4" class="muted">无数据</td></tr>'}</tbody>
    </table></div>
    <div class="hint">${escapeHtml(r.summary || '')}</div>`;
}

async function loadEventCalendar() {
  const ticker = requireTicker();
  if (!ticker) return;
  $('eventCalendarCard').classList.add('show');
  $('eventCalendarStats').innerHTML = '<span class="muted">加载中…</span>';
  $('eventCalendarBody').innerHTML = '';
  try {
    const data = await apiFetch(
      '/api/events/calendar?ticker=' + encodeURIComponent(ticker) + '&days=30'
    );
    renderEventCalendar(data.calendar || {});
  } catch (e) {
    $('eventCalendarStats').innerHTML =
      `<span class="down">加载失败: ${escapeHtml(String(e))}</span>`;
  }
}

function renderEventCalendar(c) {
  const sub = $('eventCalendarSub');
  if (sub) sub.textContent = `${c.ticker || ''} · 未来 ${c.horizon_days || 30} 天`;
  const counts = c.counts || {};
  $('eventCalendarStats').innerHTML =
    `<span>事件 <b>${(c.events || []).length}</b></span>` +
    Object.keys(counts).map(k => `<span>${escapeHtml(k)} <b>${counts[k]}</b></span>`).join('');
  if (!c.success) {
    $('eventCalendarBody').innerHTML =
      `<span class="down">${escapeHtml(c.summary || '事件数据不可用')}</span>`;
    return;
  }
  const rows = (c.events || []).map(e => `
    <tr>
      <td>${escapeHtml(String(e.date || ''))}</td>
      <td>${escapeHtml(String(e.type || ''))}</td>
      <td>${escapeHtml(String(e.title || ''))}</td>
      <td class="muted">${escapeHtml(String(e.detail || ''))}</td>
    </tr>`).join('');
  $('eventCalendarBody').innerHTML = `
    <div class="table-wrap"><table>
      <thead><tr><th>日期</th><th>类型</th><th>事件</th><th>细节</th></tr></thead>
      <tbody>${rows || '<tr><td colspan="4" class="muted">未来 30 天没有已知事件</td></tr>'}</tbody>
    </table></div>
    <div class="hint">${escapeHtml(c.summary || '')}</div>`;
}

function fillFromCompany() {
  const ticker = currentTicker();
  if (!ticker) { showToast('请先填写股票代码', 'err'); return; }
  $('posTicker').value = ticker;
}

async function savePosition() {
  const ticker = ($('posTicker').value || '').trim();
  const quantity = Number($('posQty').value);
  const avgCost = Number($('posCost').value);
  if (!ticker) { showToast('请填写代码', 'err'); return; }
  if (!(quantity > 0)) { showToast('股数需大于 0', 'err'); return; }
  if (!(avgCost > 0)) { showToast('成本价需大于 0', 'err'); return; }

  const payload = {
    ticker,
    quantity,
    avg_cost: avgCost,
  };
  const stop = Number($('posStop').value);
  const target = Number($('posTarget').value);
  const cash = $('posCash').value;
  if (stop > 0) payload.stop_loss = stop;
  if (target > 0) payload.take_profit = target;
  if (cash !== '' && Number(cash) >= 0) payload.cash = Number(cash);

  try {
    const data = await apiFetch('/api/portfolio/position', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    if (!data.success) throw new Error(data.message || '保存失败');
    showToast('持仓已保存', 'ok');
    loadPositionAdvice();
  } catch (e) {
    showToast('保存失败: ' + String(e), 'err');
  }
}

async function removePosition() {
  const ticker = ($('posTicker').value || '').trim() || currentTicker();
  if (!ticker) { showToast('请填写代码', 'err'); return; }
  try {
    const data = await apiFetch(
      '/api/portfolio/position/' + encodeURIComponent(ticker),
      { method: 'DELETE' }
    );
    showToast(data.success ? '持仓已删除' : (data.message || '未找到该持仓'),
      data.success ? 'ok' : 'err');
    loadPositionAdvice();
  } catch (e) {
    showToast('删除失败: ' + String(e), 'err');
  }
}

async function loadPositionAdvice() {
  const ticker = requireTicker();
  if (!ticker) return;
  $('positionAdviceCard').classList.add('show');
  $('positionAdviceStats').innerHTML = '<span class="muted">评估中…</span>';
  $('positionAdviceBody').innerHTML = '';
  try {
    const data = await apiFetch(
      '/api/position/advice?ticker=' + encodeURIComponent(ticker)
    );
    renderPositionAdvice(data.advice || {});
  } catch (e) {
    $('positionAdviceStats').innerHTML =
      `<span class="down">评估失败: ${escapeHtml(String(e))}</span>`;
  }
}

function renderPositionAdvice(a) {
  if (!a.success) {
    $('positionAdviceStats').innerHTML =
      `<span class="down">${escapeHtml(a.message || '评估失败')}</span>`;
    return;
  }
  const actionCls = a.action === '加仓' || a.action === '建仓'
    ? 'up' : a.action === '减仓' || a.action === '清仓' ? 'down' : '';
  const pnlCls = Number(a.unrealised_pnl_pct || 0) >= 0 ? 'up' : 'down';
  $('positionAdviceStats').innerHTML = `
    <span>建议动作 <b class="${actionCls}">${escapeHtml(a.action || '-')}</b></span>
    <span>当前 <b>${a.current_qty || 0}</b> 股 · 权重 ${(Number(a.current_weight || 0) * 100).toFixed(1)}%</span>
    <span>目标 <b>${a.target_qty || 0}</b> 股 · 权重 ${(Number(a.target_weight || 0) * 100).toFixed(1)}%</span>
    <span>调整 <b class="${actionCls}">${a.delta_qty > 0 ? '+' : ''}${a.delta_qty || 0}</b> 股</span>
    <span>浮盈 <b class="${pnlCls}">${(Number(a.unrealised_pnl_pct || 0) * 100).toFixed(2)}%</b></span>
    <span>止损 ${a.stop_loss || '--'} / 目标 ${a.take_profit || '--'}</span>`;
  const alerts = (a.alerts || []).map(x =>
    `<li>${levelBadge(x.level)} ${escapeHtml(x.message || '')}</li>`).join('');
  const reasons = (a.reasons || []).map(r => `<li>${escapeHtml(r)}</li>`).join('');
  $('positionAdviceBody').innerHTML = `
    ${alerts ? `<div class="chart-title" style="font-size:13px;margin:8px 0 6px;">提醒</div><ul class="hint" style="list-style:none;padding-left:0;">${alerts}</ul>` : ''}
    <div class="chart-title" style="font-size:13px;margin:8px 0 6px;">依据</div>
    <ul class="hint" style="list-style:none;padding-left:0;">${reasons}</ul>
    <div class="hint">${escapeHtml(a.disclaimer || '')}</div>`;
}

async function loadPortfolioAlerts() {
  $('positionAdviceCard').classList.add('show');
  $('positionAdviceBody').innerHTML = '<span class="muted">检查中…</span>';
  try {
    const data = await apiFetch('/api/portfolio/alerts');
    const summary = data.summary || {};
    const alerts = data.alerts || [];
    $('positionAdviceStats').innerHTML =
      `<span>提醒 <b>${summary.total || 0}</b> 条</span>
       <span class="down">止损 <b>${summary.danger || 0}</b></span>
       <span class="warn">关注 <b>${summary.warn || 0}</b></span>
       <span class="muted">提示 <b>${summary.info || 0}</b></span>`;
    $('positionAdviceBody').innerHTML = alerts.length
      ? `<div class="table-wrap"><table>
          <thead><tr><th>标的</th><th>等级</th><th>说明</th></tr></thead>
          <tbody>${alerts.map(x => `<tr>
            <td>${escapeHtml(x.ticker || '')} ${escapeHtml(x.name || '')}</td>
            <td>${levelBadge(x.level)}</td>
            <td class="muted">${escapeHtml(x.message || '')}</td>
          </tr>`).join('')}</tbody>
        </table></div>`
      : '<div class="hint">当前没有触发任何持仓提醒。</div>';
  } catch (e) {
    $('positionAdviceBody').innerHTML =
      `<span class="down">检查失败: ${escapeHtml(String(e))}</span>`;
  }
}

async function loadSentimentHistory() {
  $('sentimentCard').classList.add('show');
  $('sentimentStats').innerHTML = '<span class="muted">加载中…</span>';
  try {
    const data = await apiFetch('/api/market/sentiment/history?days=60');
    renderSentimentHistory(data);
  } catch (e) {
    $('sentimentStats').innerHTML =
      `<span class="down">加载失败: ${escapeHtml(String(e))}</span>`;
  }
}

function renderSentimentHistory(data) {
  const stats = data.stats || {};
  const latest = stats.latest || {};
  const reliable = data.reliable !== false && data.level_reliable !== false;
  const levelText = reliable
    ? (data.level || '--')
    : `${data.level || '--'}（样本不足）`;
  $('sentimentStats').innerHTML = `
    <span>状态 <b class="${reliable ? '' : 'warn'}">${escapeHtml(levelText)}</b></span>
    <span>趋势 <b>${escapeHtml(data.trend || '--')}</b></span>
    <span>上涨占比 <b>${(Number(latest.up_ratio || 0) * 100).toFixed(1)}%</b></span>
    <span>涨停 <b class="up">${latest.limit_up || 0}</b> / 跌停 <b class="down">${latest.limit_down || 0}</b></span>
    <span>样本 <b>${stats.samples || 0}</b> / ${data.min_samples || 20} 天</span>
    <span>分位 <b>${stats.percentile === undefined ? '--' : Number(stats.percentile).toFixed(1)}%</b></span>`;
  const series = data.series || [];
  if (typeof echarts !== 'undefined' && series.length) {
    const box = $('sentimentChart');
    if (box) {
      if (!state.sentimentChart) {
        box.innerHTML = '';
        state.sentimentChart = echarts.init(box, null, { renderer: 'canvas' });
      }
      state.sentimentChart.setOption({
        animation: false,
        backgroundColor: 'transparent',
        grid: { left: 48, right: 48, top: 16, bottom: 28 },
        tooltip: { trigger: 'axis' },
        legend: { data: ['上涨占比', '涨停家数'], textStyle: { color: '#a9b6cb' }, right: 8, top: 0 },
        xAxis: {
          type: 'category',
          data: series.map(x => x.date),
          axisLabel: { color: '#8a9ab4', fontSize: 10 },
          axisLine: { lineStyle: { color: '#2a3448' } }
        },
        yAxis: [
          { type: 'value', axisLabel: { color: '#8a9ab4', fontSize: 10, formatter: v => (v * 100).toFixed(0) + '%' }, splitLine: { lineStyle: { color: '#1b2436' } } },
          { type: 'value', axisLabel: { color: '#8a9ab4', fontSize: 10 }, splitLine: { show: false } }
        ],
        series: [
          { name: '上涨占比', type: 'line', smooth: true, showSymbol: false, data: series.map(x => x.up_ratio), lineStyle: { color: '#4f8cff' }, itemStyle: { color: '#4f8cff' } },
          { name: '涨停家数', type: 'bar', yAxisIndex: 1, data: series.map(x => x.limit_up), itemStyle: { color: 'rgba(239,68,68,.55)' } }
        ]
      });
    }
  }
  const warnings = data.warnings || [];
  $('sentimentBody').innerHTML =
    `<div class="hint">${escapeHtml(data.summary || '')}</div>` +
    (warnings.length ? `<div class="hint">${warnings.map(escapeHtml).join('；')}</div>` : '');
}

async function recordSentimentSnapshot() {
  try {
    const data = await apiFetch('/api/market/sentiment/snapshot', { method: 'POST' });
    if (data.success && data.saved) {
      showToast('已记录今日情绪快照', 'ok');
      loadSentimentHistory();
    } else {
      showToast(data.message || '记录失败', 'err');
    }
  } catch (e) {
    showToast('记录失败: ' + String(e), 'err');
  }
}

async function loadSectorHistory() {
  await loadSectorNames();
  const select = $('sectorHistoryName');
  const name = select ? select.value : '';
  if (!name) { showToast('请选择行业', 'err'); return; }
  $('sectorHistoryStatus').textContent = '查询中…';
  $('sectorHistoryStats').innerHTML = '';
  try {
    const data = await apiFetch('/api/market/sector-history?name=' + encodeURIComponent(name) + '&days=60');
    if (!data.success) throw new Error(data.message || '查询失败');
    renderSectorHistory(data);
  } catch (e) {
    $('sectorHistoryStatus').innerHTML = `<span class="down">查询失败: ${escapeHtml(String(e))}</span>`;
  }
}
function renderSectorHistory(data) {
  const pct = v => v === null || v === undefined
    ? '<span class="muted">--</span>'
    : `<span class="${Number(v) >= 0 ? 'up' : 'down'}">${Number(v) >= 0 ? '+' : ''}${Number(v).toFixed(2)}%</span>`;
  $('sectorHistoryStatus').textContent = `${data.name} · ${data.as_of} · ${data.days} 个交易日`;
  $('sectorHistoryStats').innerHTML = `
    <span>收盘 <b>${Number(data.close || 0).toFixed(2)}</b></span>
    <span>1 日 ${pct(data.change_1d)}</span>
    <span>5 日 ${pct(data.change_5d)}</span>
    <span>20 日 ${pct(data.change_20d)}</span>
    <span>成交额 <b>${Number(data.turnover_yi || 0).toFixed(1)} 亿</b></span>`;
  if (typeof echarts === 'undefined') return;
  const box = $('sectorHistoryChart');
  if (!box) return;
  if (!state.sectorHistoryChart) {
    box.innerHTML = '';
    state.sectorHistoryChart = echarts.init(box, null, { renderer: 'canvas' });
  }
  const series = data.series || [];
  const light = document.body.classList.contains('light');
  const color = Number(data.change_20d || 0) >= 0 ? '#ef4444' : '#22c55e';
  state.sectorHistoryChart.setOption({
    animation: false,
    backgroundColor: 'transparent',
    grid: { left: 46, right: 16, top: 16, bottom: 28 },
    tooltip: { trigger: 'axis' },
    xAxis: {
      type: 'category',
      data: series.map(i => i.date),
      axisLabel: { color: light ? '#64748b' : '#8b9bb4', fontSize: 10 },
      axisLine: { lineStyle: { color: 'rgba(148,163,184,.25)' } },
    },
    yAxis: {
      type: 'value',
      scale: true,
      axisLabel: { color: light ? '#64748b' : '#8b9bb4', fontSize: 10 },
      splitLine: { lineStyle: { color: light ? 'rgba(15,23,42,.06)' : 'rgba(148,163,184,.08)' } },
    },
    series: [{
      type: 'line',
      data: series.map(i => i.close),
      smooth: true,
      showSymbol: false,
      lineStyle: { color, width: 2 },
      areaStyle: { color: light ? 'rgba(79,140,255,.08)' : 'rgba(79,140,255,.12)' },
    }],
  }, true);
}

/* ================= 热门股 / 涨停池 ================= */
async function loadHotStocks() {
  const card = $('hotStocksCard');
  card.classList.add('show');
  $('hotStocksSummary').innerHTML = '<span class="muted">加载涨停池中…</span>';
  $('hotStocksTable').innerHTML = '';
  try {
    const data = await apiFetch('/api/market/hot-stocks?limit=30');
    if (!data.success) throw new Error(data.message || '加载失败');
    renderHotStocks(data);
  } catch (e) {
    $('hotStocksSummary').innerHTML = `<span class="down">加载失败: ${escapeHtml(String(e))}</span>`;
  }
}
function renderHotStocks(data) {
  const items = data.items || [];
  $('hotStocksSub').textContent = `${data.date || ''} · ${items.length} 只涨停`;
  $('hotStocksSummary').innerHTML = `
    <span>日期 <b>${escapeHtml(data.date || '-')}</b></span>
    <span>涨停 <b class="up">${items.length}</b> 只</span>
    <span class="muted">按连板数 / 封板资金排序</span>`;
  if (!items.length) {
    $('hotStocksTable').innerHTML = '<div class="empty" style="padding:20px;"><div>该交易日暂无涨停池数据</div></div>';
    return;
  }
  const rows = items.map(item => `
    <tr>
      <td><b>${escapeHtml(item.ticker)}</b><div class="muted" style="font-size:10px;">${escapeHtml(item.name || '')}</div></td>
      <td><span class="up">+${Number(item.change_pct || 0).toFixed(2)}%</span></td>
      <td>${Number(item.price || 0).toFixed(2)}</td>
      <td><b>${item.streak || 0}</b> 连板</td>
      <td>${Number(item.seal_fund_yi || 0).toFixed(2)} 亿</td>
      <td>${item.break_count || 0} 次</td>
      <td class="muted">${escapeHtml(item.industry || '')}</td>
    </tr>`).join('');
  $('hotStocksTable').innerHTML = `<table class="data">
    <thead><tr><th>股票</th><th>涨跌幅</th><th>最新价</th><th>连板</th><th>封板资金</th><th>炸板</th><th>行业</th></tr></thead>
    <tbody>${rows}</tbody></table>`;
}

/* ================= 每日盘后简报 ================= */
async function loadDailyBriefing() {
  const card = $('dailyBriefingCard');
  card.classList.add('show');
  $('dailyBriefingSummary').innerHTML = '<span class="muted">生成每日简报中…</span>';
  $('dailyBriefingBody').innerHTML = '';
  try {
    const date = $('date') ? $('date').value : '';
    const data = await apiFetch('/api/daily-briefing' + (date ? '?date=' + encodeURIComponent(date) : ''));
    if (!data.success) throw new Error(data.message || '简报生成失败');
    state.lastDailyBriefing = data;
    renderDailyBriefing(data);
  } catch (e) {
    $('dailyBriefingSummary').innerHTML = `<span class="down">简报生成失败: ${escapeHtml(String(e))}</span>`;
  }
}
function renderDailyBriefing(data) {
  const s = data.summary || {};
  $('dailyBriefingSub').textContent = `${data.as_of || ''} · 盘后简报`;
  $('dailyBriefingSummary').innerHTML = `
    <span>日期 <b>${escapeHtml(data.as_of || '-')}</b></span>
    <span>市场 <b>${escapeHtml(s.tone || '未知')}</b></span>
    <span>上涨 <b class="up">${s.up || 0}</b> / 下跌 <b class="down">${s.down || 0}</b></span>
    <span>涨停 <b class="up">${s.limit_up || 0}</b> / 跌停 <b class="down">${s.limit_down || 0}</b></span>
    <span>预警 <b>${s.alerts || 0}</b> 只 / <b>${s.signals || 0}</b> 信号</span>
    <span class="muted">${escapeHtml(s.top_sector || '')}</span>
    ${s.top_inflow ? `<span class="muted">流入 ${escapeHtml(s.top_inflow)}</span>` : ''}`;
  $('dailyBriefingBody').innerHTML = `<div class="md">${renderMarkdown(data.markdown || '')}</div>`;
}
async function copyDailyBriefing() {
  const md = state.lastDailyBriefing && state.lastDailyBriefing.markdown;
  if (!md) { showToast('请先加载每日简报', 'err'); return; }
  try {
    await navigator.clipboard.writeText(md);
    showToast('简报 Markdown 已复制');
  } catch (e) {
    showToast('复制失败，请手动导出', 'err');
  }
}
async function archiveDailyBriefing() {
  const card = $('dailyBriefingCard');
  card.classList.add('show');
  $('dailyBriefingSummary').innerHTML = '<span class="muted">生成并归档简报中…</span>';
  try {
    const date = $('date') ? $('date').value : '';
    const data = await apiFetch('/api/daily-briefing/archive', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ date: date || null }),
    });
    if (!data.success) throw new Error(data.message || '简报归档失败');
    state.lastDailyBriefing = data;
    renderDailyBriefing(data);
    loadBriefings();
    showToast(data.briefing_id ? `简报已归档 #${data.briefing_id}` : '简报已归档');
  } catch (e) {
    $('dailyBriefingSummary').innerHTML = `<span class="down">简报归档失败: ${escapeHtml(String(e))}</span>`;
  }
}
async function notifyDailyBriefing() {
  const card = $('dailyBriefingCard');
  card.classList.add('show');
  $('dailyBriefingSummary').innerHTML = '<span class="muted">生成并推送简报中…</span>';
  try {
    const date = $('date') ? $('date').value : '';
    const data = await apiFetch('/api/daily-briefing/notify', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ date: date || null }),
    });
    if (!data.success) throw new Error(data.message || '简报推送失败');
    state.lastDailyBriefing = data;
    renderDailyBriefing(data);
    const notify = data.notify || {};
    const channels = Object.keys(notify).filter(k => notify[k] && notify[k].ok);
    if (channels.length) showToast('简报已推送：' + channels.join('、'));
    else if (notify.skipped) showToast(notify.skipped);
    else showToast('推送结果：' + JSON.stringify(notify));
  } catch (e) {
    $('dailyBriefingSummary').innerHTML = `<span class="down">简报推送失败: ${escapeHtml(String(e))}</span>`;
  }
}

/* ================= 策略扫描 ================= */
async function loadStrategies() {
  const ticker = $('company').value.trim();
  if (!ticker) { showToast('请先填写股票代码', 'err'); return; }
  const card = $('strategyCard');
  card.classList.add('show');
  $('strategySummary').innerHTML = '<span class="muted">策略扫描中…</span>';
  $('strategyGrid').innerHTML = '';
  try {
    const end = $('date').value;
    const params = new URLSearchParams({ ticker });
    if (end) params.set('end_date', end);
    const keys = selectedStrategies();
    if (keys.length) params.set('strategies', keys.join(','));
    const data = await apiFetch('/api/strategies?' + params.toString());
    if (!data.success) throw new Error(data.message || '策略扫描失败');
    renderStrategies(data);
  } catch (e) {
    $('strategySummary').innerHTML = `<span class="down">策略扫描失败: ${escapeHtml(String(e))}</span>`;
  }
}
function renderStrategies(data) {
  const s = data.summary || {};
  const price = data.price || {};
  const cls = s.consensus === '偏多' ? 'dir-bullish' : s.consensus === '偏空' ? 'dir-bearish' : 'dir-neutral';
  const selectedCount = (data.selected_strategies || []).length;
  $('strategySub').textContent = `${data.ticker} · ${data.as_of} · 共识 ${s.consensus} · ${selectedCount} 项策略`;
  $('strategySummary').innerHTML = `
    <span class="consensus-pill ${cls}">${escapeHtml(s.consensus)} · 强度 ${s.strength}%</span>
    <span>触发 <b>${s.triggered}</b> 个（多 ${s.bullish} / 空 ${s.bearish}）</span>
    <span>价格 <b>${price.close}</b>（${price.change_pct}%）</span>
    <span>MA20 <b>${price.ma20}</b></span>
    <span>RSI <b>${price.rsi}</b></span>
    <span class="muted">${escapeHtml(data.as_of)} · ${data.bars} 根</span>`;
  const triggered = (data.signals || []).filter(x => x.triggered);
  const watch = (data.signals || []).filter(x => !x.triggered).slice(0, 6);
  const items = [...triggered, ...watch];
  if (!items.length) {
    $('strategyGrid').innerHTML = '<div class="muted" style="padding:4px;">暂无可用信号</div>';
    return;
  }
  $('strategyGrid').innerHTML = items.map(x => {
    const dir = x.direction === 'bullish' ? 'dir-bullish' : x.direction === 'bearish' ? 'dir-bearish' : 'dir-neutral';
    const dirLabel = x.direction === 'bullish' ? '偏多' : x.direction === 'bearish' ? '偏空' : '中性';
    const triggeredCls = x.triggered ? `triggered ${x.direction}` : '';
    return `<div class="strategy-item ${triggeredCls}">
      <div class="strategy-head">
        <span class="strategy-name">${escapeHtml(x.name)}</span>
        <span class="strategy-score">${x.score} 分</span>
      </div>
      <div style="margin-top:4px;display:flex;gap:6px;align-items:center;">
        <span class="dir-pill ${dir}">${dirLabel}</span>
        ${x.triggered
          ? '<span class="dir-pill" style="background:rgba(79,140,255,.12);color:var(--accent);">已触发</span>'
          : '<span class="muted" style="font-size:10px;">观察中</span>'}
      </div>
      <div class="strategy-summary">${escapeHtml(x.summary)}</div>
      ${(x.reasons || []).length ? `<ul class="strategy-reasons">${x.reasons.slice(0, 2).map(r => `<li>${escapeHtml(r)}</li>`).join('')}</ul>` : ''}
    </div>`;
  }).join('');
}

async function loadWatchlistStrategies() {
  const card = $('strategyCard');
  card.classList.add('show');
  $('strategySummary').innerHTML = '<span class="muted">批量扫描自选股中…（数量较多时需要一些时间）</span>';
  $('strategyGrid').innerHTML = '';
  try {
    const end = $('date').value;
    const params = new URLSearchParams();
    if (end) params.set('end_date', end);
    const keys = selectedStrategies();
    if (keys.length) params.set('strategies', keys.join(','));
    const qs = params.toString();
    const data = await apiFetch('/api/strategies/watchlist' + (qs ? '?' + qs : ''));
    if (!data.success) throw new Error(data.message || '批量扫描失败');
    renderWatchlistStrategies(data.items || []);
  } catch (e) {
    $('strategySummary').innerHTML = `<span class="down">批量扫描失败: ${escapeHtml(String(e))}</span>`;
  }
}
function renderWatchlistStrategies(items) {
  if (!items.length) {
    $('strategySummary').innerHTML = '<span class="muted">自选股为空</span>';
    return;
  }
  $('strategySub').textContent = `自选股策略扫描 · 共 ${items.length} 只`;
  $('strategySummary').innerHTML = `<span>共 <b>${items.length}</b> 只标的</span>
    <span>偏多 <b>${items.filter(i => i.consensus === '偏多').length}</b></span>
    <span>偏空 <b>${items.filter(i => i.consensus === '偏空').length}</b></span>
    <span class="muted">按共识强度排序</span>`;
  const rows = items.map(item => {
    if (item.error) {
      return `<tr><td>${escapeHtml(item.ticker)}</td><td colspan="5" class="muted">${escapeHtml(item.error)}</td></tr>`;
    }
    const cls = item.consensus === '偏多' ? 'pill buy' : item.consensus === '偏空' ? 'pill sell' : 'pill hold';
    return `<tr>
      <td><b>${escapeHtml(item.ticker)}</b></td>
      <td>${escapeHtml(String(item.close ?? ''))}</td>
      <td>${escapeHtml(String(item.change_pct ?? ''))}%</td>
      <td><span class="${cls}">${escapeHtml(item.consensus)}</span></td>
      <td>${item.strength}%</td>
      <td class="muted">${escapeHtml((item.top || []).join('、'))}</td>
    </tr>`;
  }).join('');
  $('strategyGrid').innerHTML = `<div style="grid-column:1/-1;overflow-x:auto;">
    <table class="data">
      <thead><tr><th>股票</th><th>现价</th><th>涨跌</th><th>共识</th><th>强度</th><th>触发策略</th></tr></thead>
      <tbody>${rows}</tbody>
    </table>
  </div>`;
}

/* ================= 自选股策略预警 ================= */
async function loadWatchlistAlerts() {
  const card = $('strategyCard');
  card.classList.add('show');
  $('strategySummary').innerHTML = '<span class="muted">扫描自选股触发信号中…</span>';
  $('strategyGrid').innerHTML = '';
  try {
    const params = new URLSearchParams({ only_triggered: 'true' });
    const end = $('date').value;
    if (end) params.set('end_date', end);
    const keys = selectedStrategies();
    if (keys.length) params.set('strategies', keys.join(','));
    const data = await apiFetch('/api/strategy-alerts?' + params.toString());
    if (!data.success) throw new Error(data.message || '预警扫描失败');
    state.lastAlerts = data;
    renderWatchlistAlerts(data);
  } catch (e) {
    $('strategySummary').innerHTML = `<span class="down">预警扫描失败: ${escapeHtml(String(e))}</span>`;
  }
}
function renderWatchlistAlerts(data) {
  const items = data.items || [];
  const summary = data.summary || {};
  const asOf = data.as_of ? ` · ${data.as_of}` : '';
  $('strategySub').textContent = `自选股触发预警${asOf}`;
  $('strategySummary').innerHTML = `
    <span>自选 <b>${summary.total || 0}</b> 只</span>
    <span>触发 <b>${summary.triggered || 0}</b> 只</span>
    <span>偏多 <b class="up">${summary.bullish || 0}</b></span>
    <span>偏空 <b class="down">${summary.bearish || 0}</b></span>
    <span>信号 <b>${summary.signals || 0}</b> 个</span>
    ${(data.errors || []).length ? `<span class="down">失败 ${data.errors.length}</span>` : ''}
    <span class="muted">${escapeHtml(data.message || '')}</span>`;

  if (!items.length) {
    $('strategyGrid').innerHTML = '<div class="empty" style="grid-column:1/-1;padding:24px;"><div class="big">🛡️</div><div>本次扫描未发现触发策略信号的自选股</div><div class="muted" style="margin-top:6px;">可调整策略组合或稍后再试</div></div>';
    return;
  }

  const rows = items.map(item => {
    const cls = item.consensus === '偏多' ? 'pill buy' : item.consensus === '偏空' ? 'pill sell' : 'pill hold';
    const signals = (item.top_signals || []).map(s => {
      const dir = s.direction === 'bullish' ? '偏多' : s.direction === 'bearish' ? '偏空' : '中性';
      const dirCls = s.direction === 'bullish' ? 'buy' : s.direction === 'bearish' ? 'sell' : 'hold';
      return `<div class="alert-signal"><span class="pill ${dirCls}">${dir}</span> <b>${escapeHtml(s.name || '')}</b> <span class="muted">${s.score || 0} 分</span><div class="muted" style="margin-top:2px;">${escapeHtml(s.summary || '')}</div></div>`;
    }).join('');
    return `<tr>
      <td><b>${escapeHtml(item.ticker)}</b><div class="muted" style="font-size:10px;">${escapeHtml(item.name || '')}</div></td>
      <td>${escapeHtml(String(item.close ?? ''))}</td>
      <td class="${Number(item.change_pct) >= 0 ? 'up' : 'down'}">${Number(item.change_pct || 0).toFixed(2)}%</td>
      <td><span class="${cls}">${escapeHtml(item.consensus || '中性')}</span></td>
      <td>${item.strength || 0}%</td>
      <td style="min-width:260px;">${signals || '<span class="muted">无明细</span>'}</td>
    </tr>`;
  }).join('');

  $('strategyGrid').innerHTML = `<div style="grid-column:1/-1;overflow-x:auto;">
    <table class="data">
      <thead><tr><th>股票</th><th>收盘</th><th>涨跌</th><th>共识</th><th>强度</th><th>触发信号</th></tr></thead>
      <tbody>${rows}</tbody>
    </table>
  </div>`;
}
async function notifyWatchlistAlerts() {
  const card = $('strategyCard');
  card.classList.add('show');
  $('strategySummary').innerHTML = '<span class="muted">推送预警中…</span>';
  try {
    const body = { only_triggered: true };
    const end = $('date').value;
    if (end) body.end_date = end;
    const keys = selectedStrategies();
    if (keys.length) body.strategies = keys;
    const data = await apiFetch('/api/strategy-alerts/notify', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    if (!data.success) throw new Error(data.message || '推送失败');
    state.lastAlerts = data;
    renderWatchlistAlerts(data);
    const notify = data.notify || {};
    const channels = Object.keys(notify).filter(k => notify[k] && notify[k].ok);
    if (channels.length) showToast('预警已推送：' + channels.join('、'));
    else if (notify.skipped) showToast(notify.skipped);
    else showToast('推送结果：' + JSON.stringify(notify));
  } catch (e) {
    $('strategySummary').innerHTML = `<span class="down">推送失败: ${escapeHtml(String(e))}</span>`;
  }
}

/* ================= 策略回测 ================= */
async function loadStrategyBacktest() {
  const ticker = $('company').value.trim();
  if (!ticker) { showToast('请先填写股票代码', 'err'); return; }
  const card = $('strategyBacktestCard');
  card.classList.add('show');
  $('strategyBacktestSummary').innerHTML = '<span class="muted">回测中…（按当前选择的策略）</span>';
  $('strategyBacktestTable').innerHTML = '';
  try {
    // 不传 days —— 服务端会使用与实盘扫描一致的 500 自然日窗口。
    // 此前写死 250 根 bar，会把样本外有效样本量压到门槛以下。
    const params = new URLSearchParams({ ticker });
    const end = $('date').value;
    if (end) params.set('end_date', end);
    const keys = selectedStrategies();
    if (keys.length) params.set('strategies', keys.join(','));
    const data = await apiFetch('/api/strategy-backtest?' + params.toString());
    if (!data.success) throw new Error(data.message || '回测失败');
    renderStrategyBacktest(data);
  } catch (e) {
    $('strategyBacktestSummary').innerHTML = `<span class="down">回测失败: ${escapeHtml(String(e))}</span>`;
  }
}
function pctCell(value) {
  const num = Number(value || 0) * 100;
  const cls = num >= 0 ? 'up' : 'down';
  return `<span class="${cls}">${num >= 0 ? '+' : ''}${num.toFixed(2)}%</span>`;
}
function pitWarningsHtml(data) {
  const source = (data.pit && data.pit.warnings) || data.warnings || data.data_warnings || [];
  const warnings = [...new Set((source || []).map(item => String(item || '').trim()).filter(Boolean))];
  if (!warnings.length) return '';
  return `<div class="pit-warnings"><div class="hint" style="margin:0;">样本口径提示</div>${warnings.map(item => `<div class="pit-warning">⚠ ${escapeHtml(item)}</div>`).join('')}</div>`;
}
function renderStrategyBacktest(data) {
  const strategies = data.strategies || [];
  $('strategyBacktestSub').textContent = `${data.ticker} · ${data.start_date} ~ ${data.end_date} · ${data.bars} 根`;
  $('strategyBacktestSummary').innerHTML = `
    <span>区间 <b>${escapeHtml(data.start_date)} ~ ${escapeHtml(data.end_date)}</b></span>
    <span>基准收益 <b class="${data.benchmark_return >= 0 ? 'up' : 'down'}">${(data.benchmark_return * 100).toFixed(2)}%</b></span>
    <span class="muted">多头=信号触发买入，止损/最长持有退出；看空=避险；A 股不做空回测</span>
    ${pitWarningsHtml(data)}`;

  if (!strategies.length) {
    $('strategyBacktestTable').innerHTML = '<span class="muted">暂无回测结果</span>';
    return;
  }
  const rows = strategies.map(s => {
    const f5 = s.forward['5'] || {};
    const f10 = s.forward['10'] || {};
    const f20 = s.forward['20'] || {};
    const eq = s.equity;
    const dirValue = s.recent_direction || s.direction;
    const dir = dirValue === 'bullish' ? '偏多' : dirValue === 'bearish' ? '偏空' : '中性';
    return `<tr>
      <td><b>${escapeHtml(s.name)}</b><div class="muted" style="font-size:10px;">${escapeHtml(s.category || '')}</div></td>
      <td>${dir}</td>
      <td>${s.signal_count}</td>
      <td>${pctCell(f5.avg)}<div class="muted" style="font-size:10px;">胜率 ${((f5.win_rate || 0) * 100).toFixed(0)}%</div></td>
      <td>${pctCell(f10.avg)}<div class="muted" style="font-size:10px;">胜率 ${((f10.win_rate || 0) * 100).toFixed(0)}%</div></td>
      <td>${pctCell(f20.avg)}<div class="muted" style="font-size:10px;">胜率 ${((f20.win_rate || 0) * 100).toFixed(0)}%</div></td>
      <td>${eq ? pctCell(eq.total_return) : '<span class="muted">--</span>'}</td>
      <td>${eq ? pctCell(eq.max_drawdown) : '<span class="muted">--</span>'}</td>
      <td>${eq ? eq.trade_count : '--'}</td>
    </tr>`;
  }).join('');
  $('strategyBacktestTable').innerHTML = `<table class="data">
    <thead><tr>
      <th>策略</th><th>最近信号</th><th>信号数</th>
      <th>5 日</th><th>10 日</th><th>20 日</th>
      <th>跟随/避险收益</th><th>最大回撤</th><th>交易数</th>
    </tr></thead><tbody>${rows}</tbody></table>`;

  if (typeof echarts === 'undefined') return;
  const box = $('strategyBacktestChart');
  if (!box) return;
  if (!state.strategyBacktestChart) {
    box.innerHTML = '';
    state.strategyBacktestChart = echarts.init(box, null, { renderer: 'canvas' });
  }
  const light = document.body.classList.contains('light');
  const names = strategies.map(s => s.name);
  const values = strategies.map(s => +((s.forward['10'] || {}).avg * 100 || 0).toFixed(2));
  state.strategyBacktestChart.setOption({
    animation: false,
    backgroundColor: 'transparent',
    grid: { left: 52, right: 20, top: 18, bottom: 44 },
    tooltip: {
      trigger: 'axis',
      backgroundColor: light ? '#ffffff' : 'rgba(13,20,34,.95)',
      borderColor: light ? 'rgba(15,23,42,.15)' : 'rgba(148,163,184,.25)',
      textStyle: { color: light ? '#0f172a' : '#e6edf7', fontSize: 11 },
      formatter: (params) => {
        const p = params[0];
        const s = strategies[p.dataIndex];
        return `<b>${s.name}</b><br/>10 日平均：${p.value}%<br/>信号数：${s.signal_count}`;
      },
    },
    xAxis: {
      type: 'category', data: names,
      axisLabel: { color: light ? '#475569' : '#a9b6cb', fontSize: 10, interval: 0, rotate: names.length > 6 ? 25 : 0 },
      axisLine: { lineStyle: { color: light ? 'rgba(15,23,42,.18)' : 'rgba(148,163,184,.2)' } },
    },
    yAxis: {
      type: 'value', name: '10日平均(%)',
      nameTextStyle: { color: light ? '#64748b' : '#718096', fontSize: 10 },
      axisLabel: { color: light ? '#64748b' : '#718096', fontSize: 10 },
      splitLine: { lineStyle: { color: light ? 'rgba(15,23,42,.08)' : 'rgba(148,163,184,.08)' } },
    },
    series: [{
      type: 'bar',
      data: values.map(v => ({ value: v, itemStyle: { color: v >= 0 ? '#ef4444' : '#22c55e', borderRadius: [3,3,0,0] } })),
      barMaxWidth: 26,
      label: { show: true, position: 'top', color: light ? '#475569' : '#a9b6cb', fontSize: 10, formatter: '{c}%' },
    }],
  }, { notMerge: true });
  state.strategyBacktestChart.resize();
}

/* ================= 回测 ================= */
async function runBacktestQuick() {
  const ticker = $('company').value.trim();
  if (!ticker) { showToast('请先填写股票代码', 'err'); return; }
  const card = $('backtestCard');
  card.classList.add('show');
  $('backtestStats').innerHTML = '<span class="muted">回测中…</span>';
  $('backtestChart').innerHTML = '';
  const end = new Date(), start = new Date();
  start.setFullYear(start.getFullYear() - 2);
  try {
    const data = await apiFetch('/api/backtest', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ticker, start_date: localDateStr(start), end_date: localDateStr(end), strategy: 'ma_cross', fast: 5, slow: 20 }),
    });
    if (!data.success) throw new Error(data.message || '回测失败');
    renderBacktest(data.result);
  } catch (e) {
    $('backtestStats').innerHTML = `<span class="down">回测失败: ${escapeHtml(String(e))}</span>`;
  }
}
function renderBacktest(r) {
  const color = r.total_return >= 0 ? 'up' : 'down';
  $('backtestSub').textContent = `${r.ticker} · ${r.start_date} ~ ${r.end_date}`;
  $('backtestStats').innerHTML = `
    <span>总收益 <b class="${color}">${fmtPct(r.total_return)}</b></span>
    <span>年化 <b>${fmtPct(r.annualized_return)}</b></span>
    <span>最大回撤 <b class="down">${fmtPct(r.max_drawdown)}</b></span>
    <span>夏普 <b>${Number(r.sharpe).toFixed(2)}</b></span>
    <span>交易 <b>${r.trade_count}</b> 次</span>
    <span>胜率 <b>${fmtPct(r.win_rate)}</b></span>
    ${pitWarningsHtml(r)}`;
  const curve = r.equity_curve || [];
  if (curve.length < 2) { $('backtestChart').innerHTML = '<div class="empty"><div>数据不足</div></div>'; return; }
  const W = 640, H = 190, pad = 26;
  const vals = curve.map(p => p.equity);
  const maxV = Math.max(...vals), minV = Math.min(...vals);
  const span = maxV - minV || 1;
  const x = i => pad + i / (curve.length - 1) * (W - pad * 2);
  const y = v => pad + (maxV - v) / span * (H - pad * 2);
  const line = curve.map((p, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(p.equity).toFixed(1)}`).join(' ');
  const area = `M${x(0).toFixed(1)},${H - pad} ` + line.replace(/^M/, 'L') + ` L${x(curve.length - 1).toFixed(1)},${H - pad} Z`;
  const stroke = r.total_return >= 0 ? '#ef4444' : '#22c55e';
  $('backtestChart').innerHTML = `<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none">
    <line x1="${pad}" y1="${H - pad}" x2="${W - pad}" y2="${H - pad}" stroke="rgba(148,163,184,.16)"/>
    <path d="${area}" fill="${stroke}" opacity=".12"/>
    <path d="${line}" fill="none" stroke="${stroke}" stroke-width="2"/>
    <text x="${pad}" y="${pad + 4}" fill="#718096" font-size="10">${maxV.toFixed(0)}</text>
    <text x="${pad}" y="${H - pad - 4}" fill="#718096" font-size="10">${minV.toFixed(0)}</text>
    <text x="${W - pad - 76}" y="${pad + 4}" fill="#718096" font-size="10">期末 ${vals[vals.length - 1].toFixed(0)}</text>
  </svg>`;
}

/* ================= 意图/自选股 ================= */
async function parseIntent() {
  const query = $('intentQuery').value.trim();
  if (!query) return;
  const btn = $('intentBtn');
  const oldText = btn.textContent;
  btn.disabled = true;
  btn.textContent = '解析中…';
  try {
    const data = await apiFetch('/api/intent', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ query }) });
    const intent = data.intent || {};
    if (intent.ticker) {
      $('company').value = intent.ticker;
      updateHeroIdentity();
      updateHeroChips();
      updateWorkbenchEmptyState();
      saveWorkbenchState();
      // 回填后立即刷新 K 线（后台加载，不阻塞解析按钮）
      loadKline();
    } else {
      showToast('未能从描述中识别股票，请检查名称或直接输入代码', 'err');
    }
    if (intent.horizons && intent.horizons.length === 1) $('horizon').value = intent.horizons[0];
    const hMap = { short: '短线', medium: '中线', long: '长线' };
    const fMap = { technical: '技术面', fundamental: '基本面', news: '新闻', sentiment: '舆情', capital: '资金面' };
    showToast(`识别：${intent.ticker || '未识别'} · ${(intent.horizons || []).map(h => hMap[h] || h).join('、')} · ${(intent.focus_areas || []).map(f => fMap[f] || f).join('、')}`);
  } catch (e) {
    showToast('意图解析失败: ' + e, 'err');
  } finally {
    btn.disabled = false;
    btn.textContent = oldText;
  }
}
const watchExtrasCache = { quotes: { at: 0, items: {} }, sparks: new Map(), codes: new Map() };
const WATCH_EXTRAS_TTL = 60 * 1000;
function watchCode(value) {
  const match = String(value || '').match(/(\d{6})/);
  return match ? match[1] : '';
}
async function loadWatchlist() {
  const boxes = [$('watchList'), $('watchListEmpty')].filter(Boolean);
  try {
    const data = await apiFetch('/api/watchlist');
    const items = data.items || [];
    const html = items.length
      ? items.map(item => {
        const code = watchCode(item.ticker) || watchCode(item.name);
        return `
      <span class="watch-chip" data-ticker="${escapeHtml(item.ticker)}" onclick="pickWatch(this.dataset.ticker)">
        <span class="watch-label">${escapeHtml(item.ticker)} ${escapeHtml(item.name || '')}</span>
        <span class="watch-price" data-quote="${escapeHtml(code)}"></span>
        <svg class="watch-spark" data-spark="${escapeHtml(code)}" viewBox="0 0 44 16" preserveAspectRatio="none" aria-hidden="true"></svg>
        <span class="x" data-ticker="${escapeHtml(item.ticker)}" onclick="event.stopPropagation();removeWatch(this.dataset.ticker)">×</span>
      </span>`;
      }).join('')
      : '<span class="muted">暂无自选股</span>';
    boxes.forEach(box => { box.innerHTML = html; });
    if (items.length) loadWatchlistExtras(items);
  } catch (e) { boxes.forEach(box => { box.innerHTML = '<span class="muted">自选股加载失败</span>'; }); }
}
async function loadWatchlistExtras(items) {
  const resolved = await Promise.all(items.map(async item => {
    let code = watchCode(item.ticker) || watchCode(item.name);
    if (!code) {
      const query = String(item.name || item.ticker || '').trim();
      if (query) {
        if (watchExtrasCache.codes.has(query)) {
          code = watchExtrasCache.codes.get(query);
        } else {
          try {
            const data = await apiFetch('/api/market/stock-search?q=' + encodeURIComponent(query) + '&limit=1');
            const hit = (data.items || [])[0];
            code = hit ? String(hit.ticker || '') : '';
          } catch (e) { code = ''; }
          watchExtrasCache.codes.set(query, code);
        }
      }
    }
    return { item, code };
  }));
  resolved.forEach(({ item, code }) => {
    if (!code) return;
    document.querySelectorAll('.watch-chip').forEach(chip => {
      if (chip.dataset.ticker !== String(item.ticker)) return;
      const price = chip.querySelector('.watch-price');
      const spark = chip.querySelector('.watch-spark');
      if (price) price.setAttribute('data-quote', code);
      if (spark) spark.setAttribute('data-spark', code);
    });
  });
  const tickers = [...new Set(resolved.map(entry => entry.code).filter(Boolean))].slice(0, 12);
  if (!tickers.length) return;
  loadWatchlistQuotes(tickers);
  loadWatchlistSparks(tickers);
}
async function loadWatchlistQuotes(tickers) {
  const now = Date.now();
  let quotes = null;
  const cached = watchExtrasCache.quotes;
  if (now - cached.at < WATCH_EXTRAS_TTL && tickers.every(ticker => cached.items[ticker])) {
    quotes = cached.items;
  } else {
    try {
      const data = await apiFetch('/api/realtime/quote?tickers=' + encodeURIComponent(tickers.join(',')));
      quotes = data.items || {};
      watchExtrasCache.quotes = { at: now, items: quotes };
    } catch (e) { quotes = null; }
  }
  if (!quotes) return;
  tickers.forEach(ticker => {
    const quote = quotes[ticker];
    document.querySelectorAll(`.watch-price[data-quote="${ticker}"]`).forEach(el => {
      const price = quote && Number(quote.price);
      if (!Number.isFinite(price)) { el.textContent = ''; return; }
      const pct = Number(quote.change_pct);
      const pctText = Number.isFinite(pct) ? `${pct >= 0 ? '+' : ''}${pct.toFixed(2)}%` : '';
      el.textContent = `${price.toFixed(2)} ${pctText}`.trim();
      el.className = 'watch-price ' + (!Number.isFinite(pct) || pct === 0 ? '' : pct > 0 ? 'up' : 'down');
    });
  });
}
async function loadWatchlistSparks(tickers) {
  const now = Date.now();
  const pending = tickers.filter(ticker => {
    const cached = watchExtrasCache.sparks.get(ticker);
    return !cached || now - cached.at > WATCH_EXTRAS_TTL;
  }).slice(0, 8);
  for (const ticker of pending) {
    try {
      const data = await apiFetch(`/api/market/kline?ticker=${encodeURIComponent(ticker)}&range=1m`);
      const closes = (data.items || []).map(item => Number(item.close)).filter(Number.isFinite);
      watchExtrasCache.sparks.set(ticker, { at: Date.now(), closes });
    } catch (e) {
      watchExtrasCache.sparks.set(ticker, { at: Date.now(), closes: [] });
    }
  }
  tickers.forEach(ticker => {
    const cached = watchExtrasCache.sparks.get(ticker);
    if (cached) renderWatchSpark(ticker, cached.closes);
  });
}
function renderWatchSpark(ticker, closes) {
  document.querySelectorAll(`.watch-spark[data-spark="${ticker}"]`).forEach(svg => {
    if (!closes || closes.length < 2) { svg.innerHTML = ''; return; }
    const min = Math.min(...closes);
    const max = Math.max(...closes);
    const span = max - min || 1;
    const points = closes.map((close, index) => {
      const x = (index / (closes.length - 1)) * 44;
      const y = 14 - ((close - min) / span) * 12;
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    }).join(' ');
    const rising = closes[closes.length - 1] >= closes[0];
    svg.innerHTML = `<polyline points="${points}" stroke="${rising ? '#ef4444' : '#22c55e'}"></polyline>`;
  });
}
function pickWatch(ticker) {
  $('company').value = ticker;
  rememberTicker(ticker);
  updateHeroIdentity();
  updateWorkbenchEmptyState();
  saveWorkbenchState();
  loadKline();
  showToast('已填入 ' + ticker);
}
async function addWatch() {
  const ticker = $('watchTicker').value.trim();
  if (!ticker) return;
  await apiFetch('/api/watchlist', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ ticker }) });
  $('watchTicker').value = '';
  loadWatchlist();
}
async function removeWatch(ticker) {
  await apiFetch('/api/watchlist/' + encodeURIComponent(ticker), { method: 'DELETE' });
  loadWatchlist();
}

/* ================= 报告中心 ================= */
async function loadReports() {
  try {
    const data = await apiFetch('/api/reports?limit=200');
    state.reports = data.reports || [];
    const today = localDateStr();
    const total = state.reports.length;
    const todayCount = state.reports.filter(r => String(r.created_at || '').startsWith(today)).length;
    const bull = state.reports.filter(r => ['BUY', 'OVERWEIGHT'].includes(String(r.decision || '').toUpperCase())).length;
    const bear = state.reports.filter(r => ['SELL', 'UNDERWEIGHT'].includes(String(r.decision || '').toUpperCase())).length;
    $('statTotal').textContent = total;
    $('statToday').textContent = todayCount;
    $('statBull').textContent = bull;
    $('statBear').textContent = bear;
    renderReportsTable();
  } catch (e) {
    $('reportsTable').innerHTML = tableErrorHtml('加载失败: ' + String(e), 6, 'loadReports()');
  }
  loadBriefings();
}
async function loadBriefings() {
  try {
    const data = await apiFetch('/api/briefings?limit=50');
    if (!data.success) throw new Error(data.message || '简报加载失败');
    state.briefings = data.items || [];
    renderBriefingsTable();
  } catch (e) {
    $('briefingsTable').innerHTML = tableErrorHtml('加载失败: ' + String(e), 5, 'loadBriefings()');
  }
}
function renderBriefingsTable() {
  if (!state.briefings.length) {
    $('briefingsTable').innerHTML = '<tr><td colspan="5" class="muted">暂无归档简报</td></tr>';
    return;
  }
  $('briefingsTable').innerHTML = state.briefings.map(b => {
    const s = b.summary || {};
    return `<tr>
      <td><b>${escapeHtml(b.briefing_date || '')}</b></td>
      <td>${escapeHtml(s.tone || '-')}</td>
      <td>${s.alerts || 0} 只 / ${s.signals || 0} 信号</td>
      <td class="muted">${escapeHtml(b.updated_at || '')}</td>
      <td><button class="icon-btn" onclick="openBriefing(${b.id})">查看</button>
          <button class="icon-btn" onclick="deleteBriefing(${b.id})">删除</button></td>
    </tr>`;
  }).join('');
}
async function openBriefing(id) {
  try {
    const data = await apiFetch(`/api/briefings/${id}`);
    if (!data.success) throw new Error(data.message || '简报不存在');
    const b = data.briefing;
    state.modalReport = null;
    $('modalTitle').textContent = `每日简报 · ${b.briefing_date || b.as_of || ''}`;
    $('modalBody').innerHTML = `<div class="md">${renderMarkdown(b.markdown || '')}</div>`;
    $('modal').classList.add('show');
  } catch (e) { showToast('简报加载失败: ' + e, 'err'); }
}
async function deleteBriefing(id) {
  if (!(await confirmDialog('确定删除这条简报？'))) return;
  await apiFetch(`/api/briefings/${id}`, { method: 'DELETE' });
  loadBriefings();
}
function renderReportsTable() {
  const q = ($('reportSearch').value || '').trim().toLowerCase();
  const rows = state.reports.filter(r => !q || String(r.ticker).toLowerCase().includes(q) || String(r.decision || '').toLowerCase().includes(q));
  if (!rows.length) {
    $('reportsTable').innerHTML = '<tr><td colspan="6" class="muted">暂无匹配记录</td></tr>';
    return;
  }
  $('reportsTable').innerHTML = rows.map(r => {
    const cls = decisionClass(r.decision);
    return `<tr>
      <td><b>${escapeHtml(r.ticker)}</b></td>
      <td>${escapeHtml(r.trade_date)}</td>
      <td><span class="pill ${cls}">${escapeHtml(r.decision || '未知')}</span></td>
      <td>${escapeHtml(r.source || '')}</td>
      <td class="muted">${escapeHtml(r.created_at || '')}</td>
      <td><button class="icon-btn" onclick="openReport(${r.id})">查看</button>
          <button class="icon-btn" onclick="deleteReport(${r.id})">删除</button></td>
    </tr>`;
  }).join('');
}
function reportMetricsHtml(r) {
  if (directionalDecisionBlocked(reportView(r))) {
    return '<div class="metric-strip"><div class="metric-card"><div class="k">最终立场</div><div class="v">HOLD</div></div><div class="metric-card"><div class="k">方向性决策</div><div class="v">已阻断</div><div class="p">以证据门禁结果为准</div></div></div>';
  }
  const meta = r.meta || {};
  const plan = (meta.decision_plan && typeof meta.decision_plan === 'object') ? meta.decision_plan : {};
  const ps = (meta.plain_summary && typeof meta.plain_summary === 'object') ? meta.plain_summary : {};
  const items = [];
  if (plan.score !== undefined && plan.score !== null) items.push({ k: '综合参考分', v: `${plan.score} / 100`, p: '' });
  if (plan.confidence !== undefined && plan.confidence !== null) items.push({ k: '置信度', v: `${plan.confidence}%`, p: '' });
  if (plan.risk_reward !== undefined && plan.risk_reward !== null) items.push({ k: '风险收益比', v: `${plan.risk_reward}`, p: '' });
  if (plan.position_pct !== undefined && plan.position_pct !== null) items.push({ k: '建议仓位', v: `${Math.round((plan.position_pct || 0) * 100)}%`, p: '' });
  (ps.numbers || []).slice(0, 6).forEach(n => items.push({ k: n.label || '', v: n.value || '', p: n.plain || '' }));
  if (!items.length) return '';
  const unique = new Map();
  const loose = [];
  items.forEach(item => {
    const key = String(item.k || '').trim();
    if (!key) { loose.push(item); return; }
    const existing = unique.get(key);
    if (!existing || (!existing.p && item.p)) unique.set(key, item);
  });
  const list = [...unique.values(), ...loose];
  return `<div class="metric-strip">${list.map(i => `<div class="metric-card"><div class="k">${escapeHtml(String(i.k))}</div><div class="v">${escapeHtml(String(i.v))}</div>${i.p ? `<div class="p">${escapeHtml(String(i.p))}</div>` : ''}</div>`).join('')}</div>`;
}
const REPORT_GROUP_LABELS = { summary: '结论', decision: '决策卡', evidence: '证据', raw: '结构化原文' };
function reportGroupHtml(id, title, content) {
  if (!content) return '';
  return `<section class="report-group" id="report-group-${id}"><h3 class="report-group-title">${escapeHtml(title)}</h3>${content}</section>`;
}
function reportNavHtml(ids) {
  if (!ids.length) return '';
  const buttons = ids.map(id => `<button class="range-btn" onclick="jumpReportSection('${id}')">${escapeHtml(REPORT_GROUP_LABELS[id] || id)}</button>`).join('');
  return `<div class="report-nav">${buttons}<span class="nav-spacer"></span><button class="range-btn" onclick="toggleAllReportSections(true)">展开全部</button><button class="range-btn" onclick="toggleAllReportSections(false)">收起全部</button></div>`;
}
function jumpReportSection(id) {
  const target = document.getElementById('report-group-' + id);
  if (target) target.scrollIntoView({ behavior: 'smooth', block: 'start' });
}
function toggleAllReportSections(open) {
  document.querySelectorAll('#modalBody details.report-section').forEach(detail => {
    detail.open = !!open;
  });
}
async function shareReport(id) {
  const url = `${location.origin}${location.pathname}#report=${id}`;
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(url);
    } else {
      const input = document.createElement('textarea');
      input.value = url;
      document.body.appendChild(input);
      input.select();
      document.execCommand('copy');
      input.remove();
    }
    showToast('报告链接已复制', 'ok');
  } catch (e) {
    showToast('复制链接失败: ' + e, 'err');
  }
}
function reportIdFromHash() {
  const match = String(location.hash || '').match(/^#report=(\d+)$/);
  return match ? Number(match[1]) : null;
}
async function handleReportDeepLink() {
  const id = reportIdFromHash();
  if (id) await openReport(id);
}
async function openReport(id) {
  try {
    const data = await apiFetch(`/api/reports/${id}`);
    if (!data.success) throw new Error(data.message || '报告不存在');
    const r = data.report;
    const view = reportView(r);
    const displayDecision = directionalDecisionBlocked(view) ? 'HOLD' : (r.decision || '未知');
    state.modalReport = r;
    $('modalTitle').textContent = `${r.ticker} · ${r.trade_date}`;
    let html = `<div class="report-actions"><span class="pill ${decisionClass(displayDecision)}">${escapeHtml(displayDecision)}</span><span class="muted">${escapeHtml(r.created_at || '')}</span><span class="muted">来源 ${escapeHtml(r.source || '')}</span><button class="icon-btn" onclick="exportResultMarkdown(state.modalReport)">导出 Markdown</button><button class="icon-btn" onclick="window.print()">打印 / PDF</button><button class="icon-btn" onclick="shareReport(${id})">复制链接</button></div>`;
    html += reportMetricsHtml(r);
    const plainSummary = view.plain_summary || view.reports.plain_summary;
    const summaryParts = [];
    if (Object.keys(asRecord(plainSummary)).length) {
      summaryParts.push(plainSummaryHtml(plainSummary));
    } else if (plainSummary) {
      summaryParts.push(reportDetailsHtml('人话结论', `<div class="md">${renderMarkdown(markdownContent(plainSummary))}</div>`, true, 'plain-details'));
    }
    summaryParts.push(shadowFactorCardHtml(view.shadow_factor_score));
    summaryParts.push(citationAuditHtml(view.citation_audit));
    summaryParts.push(trustSummaryHtml(r));
    const decisionParts = [decisionSectionsHtml(view)];
    const finalTradeDecision = view.source.decision_text || view.reports.final_trade_decision;
    if (directionalDecisionBlocked(view) || finalTradeDecision || view.decision_text_plain || view.source.decision_text_plain) {
      decisionParts.push(finalDecisionSectionHtml(view));
    }
    const groups = [
      { id: 'summary', title: '结论', html: summaryParts.filter(Boolean).join('') },
      { id: 'decision', title: '决策卡与最终决策', html: decisionParts.filter(Boolean).join('') },
      { id: 'evidence', title: '证据与原始分析', html: analystSectionsHtml(view) },
      { id: 'raw', title: '结构化原文', html: structuredDecisionSectionHtml(view) },
    ].filter(group => group.html);
    html += reportNavHtml(groups.map(group => group.id));
    html += groups.map(group => reportGroupHtml(group.id, group.title, group.html)).join('');
    $('modalBody').innerHTML = html;
    $('modal').classList.add('show');
    history.replaceState(null, '', `#report=${id}`);
  } catch (e) { showToast('报告加载失败: ' + e, 'err'); }
}
async function deleteReport(id) {
  if (!(await confirmDialog('确定删除这条报告？'))) return;
  await apiFetch(`/api/reports/${id}`, { method: 'DELETE' });
  loadReports();
}
function closeModal() {
  state.modalReport = null;
  $('modal').classList.remove('show');
  if (String(location.hash || '').startsWith('#report=')) {
    history.replaceState(null, '', location.pathname + location.search);
  }
}
let confirmResolver = null;
function confirmDialog(message, options = {}) {
  return new Promise(resolve => {
    if (confirmResolver) { confirmResolver(false); confirmResolver = null; }
    confirmResolver = resolve;
    $('confirmTitle').textContent = options.title || '确认操作';
    $('confirmText').textContent = message;
    const ok = $('confirmOk');
    ok.textContent = options.confirmText || '确定';
    ok.className = 'btn ' + (options.danger === false ? 'btn-primary' : 'btn-danger');
    $('confirmModal').classList.add('show');
    setTimeout(() => ok.focus(), 30);
  });
}
function resolveConfirm(value) {
  $('confirmModal').classList.remove('show');
  const resolve = confirmResolver;
  confirmResolver = null;
  if (resolve) resolve(!!value);
}

/* 访问密钥：仅保存在本机 localStorage，不上传服务器 */
function saveApiKey() {
  const input = $('apiKeyInput');
  const value = (input.value || '').trim();
  clearActiveJob();
  window.Core.setApiKey(value);
  showToast(value ? '访问密钥已保存到本机' : '访问密钥已清除', 'ok');
  // 重新建立 WebSocket，让鉴权立即生效
  if (state.ws) { try { state.ws.close(); } catch (e) { /* ignore */ } }
  connectWS();
}
function clearApiKey() {
  clearActiveJob();
  window.Core.setApiKey('');
  $('apiKeyInput').value = '';
  showToast('访问密钥已清除', 'ok');
  if (state.ws) { try { state.ws.close(); } catch (e) { /* ignore */ } }
  connectWS();
}

/* ================= 全市场选股 ================= */
async function loadLatestScreener() {
  try {
    const data = await apiFetch('/api/screener/latest');
    if (data.success && data.run) {
      state.screenerRun = data.run;
      renderScreener(data.run);
    } else {
      $('screenerTable').innerHTML = '<tr><td colspan="12" class="muted">暂无选股记录，点击“运行选股”生成候选池</td></tr>';
    }
  } catch (e) {
    $('screenerTable').innerHTML = tableErrorHtml('加载失败: ' + String(e), 12, 'loadLatestScreener()');
  }
}
async function runScreener() {
  const style = $('screenerStyle').value;
  const top = Number($('screenerTop').value || 30);
  const minAmount = Number($('screenerMinAmount').value || 0);
  const minCap = Number($('screenerMinCap').value || 0);
  $('screenerTable').innerHTML = '<tr><td colspan="12" class="muted">全市场扫描中，首次可能需要十几秒…</td></tr>';
  $('screenerWarnings').style.display = 'none';
  try {
    const data = await apiFetch('/api/screener/run', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        top,
        style,
        min_amount_yi: minAmount,
        min_market_cap_yi: minCap,
        exclude_st: $('screenerExcludeSt').checked,
        exclude_limit: $('screenerExcludeLimit').checked,
        include_financials: $('screenerFinancials').checked,
        include_fund_flow: $('screenerFundFlow').checked,
        industry_neutral: $('screenerIndustryNeutral').checked,
        save: true,
      }),
    });
    if (!data.success) throw new Error(data.message || '选股失败');
    state.screenerRun = data;
    renderScreener(data);
    showToast(`选股完成：${(data.items || []).length} 只候选`, 'ok');
  } catch (e) {
    $('screenerTable').innerHTML = tableErrorHtml('选股失败: ' + String(e), 12, 'runScreener()');
  }
}
function factorCell(value) {
  return value === null || value === undefined ? '<span class="muted">--</span>' : Number(value).toFixed(0);
}
function renderScreener(run) {
  const summary = run.summary || {};
  const items = run.items || [];
  $('screenerUniverse').textContent = summary.universe || 0;
  $('screenerFiltered').textContent = summary.after_filters || 0;
  $('screenerCoverage').textContent = pct(summary.average_coverage || 0, 0);
  $('screenerDate').textContent = run.run_date || '--';
  $('screenerSub').textContent = `${summary.style_label || summary.style || ''} · 因子权重 ${JSON.stringify(summary.weights || {})}`;
  const warnings = summary.warnings || [];
  $('screenerWarnings').style.display = warnings.length ? 'block' : 'none';
  $('screenerWarnings').innerHTML = warnings.map(item => '• ' + escapeHtml(item)).join('<br>');
  if (!items.length) {
    $('screenerTable').innerHTML = '<tr><td colspan="12" class="muted">没有符合条件的标的，尝试放宽成交额/市值或关闭过滤</td></tr>';
    return;
  }
  $('screenerTable').innerHTML = items.map(item => {
    const factors = item.factor_scores || {};
    const flags = item.flags || [];
    const reasons = item.reasons || [];
    const factorText = Object.entries(factors).map(([key, value]) => `${key}=${Number(value || 0).toFixed(0)}`).join(' ');
    return `<tr title="${escapeHtml(factorText)}">
      <td class="muted">${item.rank}</td>
      <td><b>${escapeHtml(item.ticker || '')}</b><br><span class="muted">${escapeHtml(item.name || '')}</span></td>
      <td>${escapeHtml(item.industry || '')}</td>
      <td style="text-align:right;">${Number(item.price || 0).toFixed(2)}</td>
      <td style="text-align:right;" class="${Number(item.change_pct || 0) >= 0 ? 'up' : 'down'}">${Number(item.change_pct || 0).toFixed(2)}%</td>
      <td style="text-align:right;"><b class="${Number(item.score || 0) >= 70 ? 'up' : ''}">${Number(item.score || 0).toFixed(1)}</b></td>
      <td style="text-align:right;">${factorCell(factors.value)}</td>
      <td style="text-align:right;">${factorCell(factors.quality)}</td>
      <td style="text-align:right;">${factorCell(factors.growth)}</td>
      <td style="text-align:right;">${factorCell(factors.momentum)}</td>
      <td><span class="muted">${reasons.map(escapeHtml).join('；') || '—'}</span>${flags.length ? `<br><span class="down">${flags.map(escapeHtml).join('、')}</span>` : ''}</td>
      <td>
        <button class="icon-btn" data-ticker="${escapeHtml(item.ticker)}" onclick="addScreenerWatch(this.dataset.ticker)">加自选</button>
        <button class="icon-btn" data-ticker="${escapeHtml(item.ticker)}" onclick="analyzeScreener(this.dataset.ticker)">分析</button>
      </td>
    </tr>`;
  }).join('');
}
async function addScreenerWatch(ticker) {
  try {
    const data = await apiFetch('/api/watchlist', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ticker }),
    });
    if (!data.success) throw new Error(data.message || '添加失败');
    showToast(`${ticker} 已加入自选`, 'ok');
  } catch (e) { showToast('加入自选失败: ' + e, 'err'); }
}
function analyzeScreener(ticker) {
  $('company').value = ticker;
  switchView('workbench');
  updateHeroIdentity();
  loadKline();
  showToast(`已填入 ${ticker}，点击“开始分析”运行多智能体研判`, 'ok');
}

/* ================= 实时行情 / 盘中告警 ================= */
const ALERT_RULE_LABELS = {
  price_above: '价格上穿',
  price_below: '价格下穿',
  change_pct_above: '涨幅超过',
  change_pct_below: '跌幅超过',
  volume_ratio_above: '量比超过',
  turnover_above: '换手率超过',
  amount_above: '成交额超过',
  stop_loss: '触及止损',
  take_profit: '触及止盈',
};

async function loadRealtime() {
  const ticker = requireTicker();
  if (!ticker) return;
  $('realtimeCard').classList.add('show');
  $('realtimeStats').innerHTML = '<span class="muted">加载中…</span>';
  $('realtimeSub').textContent = '盘中快照 · 分时';
  const period = $('realtimePeriod').value || '5';
  try {
    const [quoteData, intradayData, session] = await Promise.all([
      apiFetch('/api/realtime/quote?ticker=' + encodeURIComponent(ticker)),
      apiFetch(`/api/realtime/intraday?ticker=${encodeURIComponent(ticker)}&period=${period}&days=3`),
      apiFetch('/api/realtime/session'),
    ]);
    const quote = Object.values(quoteData.items || {})[0] || {};
    renderRealtimeQuote(ticker, quote);
    renderIntraday(intradayData.items || [], period);
    $('realtimeSession').textContent = `${session.label || ''} · ${session.date || ''} ${session.time || ''}${session.is_open ? ' · 盘中检查可用' : ' · 当前非连续竞价时段'}`;
  } catch (e) {
    $('realtimeStats').innerHTML = `<span class="down">加载失败: ${escapeHtml(String(e))}</span>`;
  }
}
function renderRealtimeQuote(ticker, q) {
  if (!q || !q.price) {
    $('realtimeStats').innerHTML = `<span class="muted">${escapeHtml(ticker)} 暂无实时行情（可能停牌或不在快照中）</span>`;
    return;
  }
  const change = Number(q.change_pct || 0);
  const amountYi = Number(q.amount || 0) / 1e8;
  $('realtimeStats').innerHTML = `
    <span class="hero-price ${change >= 0 ? 'up' : 'down'}">${Number(q.price).toFixed(2)} <small>${change >= 0 ? '+' : ''}${change.toFixed(2)}%</small></span>
    <span>今开 <b>${Number(q.open || 0).toFixed(2)}</b></span>
    <span>昨收 <b>${Number(q.prev_close || 0).toFixed(2)}</b></span>
    <span>最高 <b class="up">${Number(q.high || 0).toFixed(2)}</b></span>
    <span>最低 <b class="down">${Number(q.low || 0).toFixed(2)}</b></span>
    <span>量比 <b>${Number(q.volume_ratio || 0).toFixed(2)}</b></span>
    <span>换手 <b>${Number(q.turnover || 0).toFixed(2)}%</b></span>
    <span>成交额 <b>${amountYi.toFixed(2)} 亿</b></span>`;
  $('realtimeSub').textContent = `${q.name || ticker} · 快照时间 ${q.as_of || ''}`;
}
function renderIntraday(items, period) {
  if (!state.realtimeChart) state.realtimeChart = echarts.init($('realtimeChart'));
  if (!items.length) {
    state.realtimeChart.clear();
    return;
  }
  const dates = items.map(x => x.datetime.slice(5));
  const closes = items.map(x => x.close);
  state.realtimeChart.setOption({
    backgroundColor: 'transparent',
    grid: { left: 58, right: 18, top: 18, bottom: 30 },
    tooltip: { trigger: 'axis' },
    xAxis: { type: 'category', data: dates, axisLabel: { color: '#8a9ab4', fontSize: 10 } },
    yAxis: { type: 'value', scale: true, axisLabel: { color: '#8a9ab4', fontSize: 10 }, splitLine: { lineStyle: { color: 'rgba(148,163,184,.12)' } } },
    series: [{
      name: `${period} 分钟收盘`,
      type: 'line', smooth: true, symbol: 'none',
      data: closes,
      lineStyle: { width: 2, color: '#22d3ee' },
      areaStyle: { color: 'rgba(34,211,238,.10)' },
    }],
  }, true);
  setTimeout(() => state.realtimeChart.resize(), 30);
}

async function loadAlerts() {
  $('alertRulesTable').innerHTML = '<tr><td colspan="7" class="muted">加载中…</td></tr>';
  $('alertEventsTable').innerHTML = '<tr><td colspan="7" class="muted">加载中…</td></tr>';
  try {
    const unacked = $('alertUnackedOnly') && $('alertUnackedOnly').checked ? '&unacked_only=true' : '';
    const [summary, rules, events, session] = await Promise.all([
      apiFetch('/api/alerts/summary'),
      apiFetch('/api/alerts/rules'),
      apiFetch('/api/alerts/events?limit=100' + unacked),
      apiFetch('/api/realtime/session'),
    ]);
    state.alertRules = rules.items || [];
    $('alertRulesCount').textContent = summary.enabled_rules || 0;
    $('alertTodayCount').textContent = summary.today_events || 0;
    $('alertUnackedCount').textContent = summary.unacknowledged || 0;
    $('alertSession').textContent = session.label || '--';
    renderAlertRules(state.alertRules);
    renderAlertEvents(events.items || []);
  } catch (e) {
    $('alertRulesTable').innerHTML = tableErrorHtml('加载失败: ' + String(e), 7, 'loadAlerts()');
    $('alertEventsTable').innerHTML = tableErrorHtml('加载失败: ' + String(e), 7, 'loadAlerts()');
  }
}
function alertRuleUnit(type) {
  if (type === 'amount_above') return '亿元';
  if (type === 'volume_ratio_above') return '倍';
  if (type === 'price_above' || type === 'price_below') return '元';
  return '%';
}
function renderAlertRules(rules) {
  if (!rules.length) {
    $('alertRulesTable').innerHTML = '<tr><td colspan="7" class="muted">暂无规则，先添加一条价格或量能条件</td></tr>';
    return;
  }
  $('alertRulesTable').innerHTML = rules.map(rule => `<tr>
    <td><b>${escapeHtml(rule.ticker || '')}</b></td>
    <td>${escapeHtml(ALERT_RULE_LABELS[rule.rule_type] || rule.rule_type || '')}</td>
    <td style="text-align:right;">${Number(rule.threshold || 0).toFixed(2)} ${escapeHtml(alertRuleUnit(rule.rule_type))}</td>
    <td style="text-align:right;">${rule.cooldown_minutes || 30} 分钟</td>
    <td><span class="pill ${rule.enabled ? 'buy' : 'hold'}">${rule.enabled ? '启用' : '暂停'}</span></td>
    <td class="muted">${escapeHtml(rule.last_triggered_at || '--')}</td>
    <td>
      <button class="icon-btn" onclick="toggleAlertRule(${rule.id}, ${!rule.enabled})">${rule.enabled ? '暂停' : '启用'}</button>
      <button class="icon-btn" onclick="deleteAlertRule(${rule.id})">删除</button>
    </td>
  </tr>`).join('');
}
function renderAlertEvents(events) {
  if (!events.length) {
    $('alertEventsTable').innerHTML = '<tr><td colspan="7" class="muted">暂无告警事件</td></tr>';
    return;
  }
  $('alertEventsTable').innerHTML = events.map(item => {
    const cls = item.level === 'danger' ? 'sell' : item.level === 'warn' ? 'hold' : 'buy';
    return `<tr>
      <td class="muted">${escapeHtml(item.triggered_at || '')}</td>
      <td><b>${escapeHtml(item.ticker || '')}</b></td>
      <td>${escapeHtml(ALERT_RULE_LABELS[item.rule_type] || item.rule_type || '')}</td>
      <td><span class="pill ${cls}">${escapeHtml(item.level || '')}</span></td>
      <td>${escapeHtml(item.message || '')}</td>
      <td style="text-align:right;">${Number(item.price || 0).toFixed(2)}</td>
      <td>${item.acknowledged ? '<span class="muted">已确认</span>' : `<button class="icon-btn" onclick="ackAlert(${item.id})">确认</button>`}</td>
    </tr>`;
  }).join('');
}
async function addAlertRule() {
  const ticker = ($('alertTicker').value || currentTicker() || '').trim();
  const threshold = Number($('alertThreshold').value);
  if (!ticker) { showToast('请填写代码', 'err'); return; }
  if (!Number.isFinite(threshold)) { showToast('请填写阈值', 'err'); return; }
  try {
    const data = await apiFetch('/api/alerts/rules', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        ticker,
        rule_type: $('alertType').value,
        threshold,
        cooldown_minutes: Number($('alertCooldown').value || 30),
      }),
    });
    if (!data.success) throw new Error(data.message || '添加失败');
    $('alertTicker').value = '';
    $('alertThreshold').value = '';
    showToast('告警规则已保存', 'ok');
    loadAlerts();
  } catch (e) { showToast('添加失败: ' + e, 'err'); }
}
async function toggleAlertRule(id, enabled) {
  try {
    const data = await apiFetch(`/api/alerts/rules/${id}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ enabled: !!enabled }),
    });
    if (!data.success) throw new Error(data.message || '更新失败');
    loadAlerts();
  } catch (e) { showToast('更新失败: ' + e, 'err'); }
}
async function deleteAlertRule(id) {
  if (!(await confirmDialog('确定删除这条告警规则？'))) return;
  try {
    const data = await apiFetch(`/api/alerts/rules/${id}`, { method: 'DELETE' });
    if (!data.success) throw new Error(data.message || '删除失败');
    loadAlerts();
  } catch (e) { showToast('删除失败: ' + e, 'err'); }
}
async function checkAlertsNow() {
  try {
    const data = await apiFetch('/api/alerts/check', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ notify: false, include_portfolio: true }),
    });
    if (!data.success) throw new Error(data.message || '检查失败');
    showToast(`检查完成：触发 ${data.triggered || 0} 条`, data.triggered ? 'warn' : 'ok');
    loadAlerts();
  } catch (e) { showToast('检查失败: ' + e, 'err'); }
}
async function ackAlert(id) {
  try {
    await apiFetch(`/api/alerts/events/${id}/ack`, { method: 'POST' });
    loadAlerts();
  } catch (e) { showToast('确认失败: ' + e, 'err'); }
}
async function ackAllAlerts() {
  try {
    const data = await apiFetch('/api/alerts/events/ack-all', { method: 'POST' });
    showToast(`已确认 ${data.acknowledged || 0} 条`, 'ok');
    loadAlerts();
  } catch (e) { showToast('确认失败: ' + e, 'err'); }
}

/* ================= 组合 / 模拟盘 ================= */
function money(value, digits = 2) {
  const number = Number(value || 0);
  return number.toLocaleString('zh-CN', { minimumFractionDigits: digits, maximumFractionDigits: digits });
}
function pct(value, digits = 2) {
  return (Number(value || 0) * 100).toFixed(digits) + '%';
}
function ensurePortfolioChart() {
  if (!state.portfolioChart) {
    const el = $('pfPerfChart');
    if (!el) return null;
    state.portfolioChart = echarts.init(el);
  }
  return state.portfolioChart;
}
async function loadPortfolio() {
  $('pfPositionsTable').innerHTML = '<tr><td colspan="8" class="muted">加载中…</td></tr>';
  try {
    const [portfolio, performance, transactions] = await Promise.all([
      apiFetch('/api/portfolio'),
      apiFetch('/api/portfolio/performance'),
      apiFetch('/api/portfolio/transactions').catch(() => ({ items: [] })),
    ]);
    if (!portfolio.success) throw new Error(portfolio.message || '组合加载失败');
    renderPortfolio(portfolio.portfolio || {});
    renderPortfolioPerformance(performance || {});
    renderPortfolioTransactions((transactions && transactions.items) || []);
  } catch (e) {
    $('pfPositionsTable').innerHTML = tableErrorHtml('加载失败: ' + String(e), 8, 'loadPortfolio()');
    $('pfRisk').innerHTML = `<span class="down">加载失败: ${escapeHtml(String(e))}</span>`;
  }
  loadPaper();
}
function renderPortfolio(portfolio) {
  const positions = portfolio.positions || [];
  $('pfEquity').textContent = money(portfolio.equity);
  $('pfCash').textContent = money(portfolio.cash);
  if (!positions.length) {
    $('pfPositionsTable').innerHTML = '<tr><td colspan="8" class="muted">暂无持仓。可在工作台“持仓建议”卡中录入，或通过成交接口记录买入。</td></tr>';
  } else {
    $('pfPositionsTable').innerHTML = positions.map(p => {
      const pnl = Number(p.unrealised_pnl || 0);
      return `<tr>
        <td><b>${escapeHtml(p.ticker || '')}</b></td>
        <td>${escapeHtml(p.name || '')}</td>
        <td style="text-align:right;">${Number(p.quantity || 0).toLocaleString('zh-CN')}</td>
        <td style="text-align:right;">${Number(p.avg_cost || 0).toFixed(3)}</td>
        <td style="text-align:right;">${Number(p.last_price || 0).toFixed(3)}</td>
        <td style="text-align:right;">${money(p.market_value)}</td>
        <td style="text-align:right;" class="${pnl >= 0 ? 'up' : 'down'}">${pnl >= 0 ? '+' : ''}${money(pnl)} (${pct(p.unrealised_pnl_pct)})</td>
        <td class="muted">${p.stop_loss || '--'} / ${p.take_profit || '--'}</td>
      </tr>`;
    }).join('');
  }
  const health = portfolio.health || {};
  const breaches = health.breaches || [];
  const sectors = Object.entries(health.sector_weights || {})
    .sort((a, b) => b[1] - a[1])
    .map(([name, weight]) => `<span class="hero-chip">${escapeHtml(name)} ${pct(weight, 1)}</span>`)
    .join(' ');
  $('pfRisk').innerHTML = `
    <div class="hint">总仓位 <b>${pct(health.total_weight, 1)}</b> · 现金 <b>${pct(health.cash_weight, 1)}</b> · 浮盈 <b class="${Number(health.unrealised_pnl || 0) >= 0 ? 'up' : 'down'}">${money(health.unrealised_pnl)}</b></div>
    <div style="margin:8px 0;display:flex;gap:6px;flex-wrap:wrap;">${sectors || '<span class="muted">暂无行业暴露</span>'}</div>
    ${breaches.length
      ? `<div class="down" style="font-size:12px;">${breaches.map(x => '• ' + escapeHtml(x)).join('<br>')}</div>`
      : '<div class="up" style="font-size:12px;">✓ 未触发单票 / 行业 / 总仓位上限</div>'}
    <div class="hint" style="margin-top:8px;">单票 ${pct((health.limits || {}).max_single_weight, 0)} · 行业 ${pct((health.limits || {}).max_sector_weight, 0)} · 总仓位 ${pct((health.limits || {}).max_total_weight, 0)}</div>`;
}
function renderPortfolioTransactions(items) {
  const el = $('pfTransactionsTable');
  if (!el) return;
  if (!items.length) {
    el.innerHTML = '<tr><td colspan="7" class="muted">暂无成交流水。通过“记录成交”或成交接口产生后会显示在这里。</td></tr>';
    return;
  }
  const sideLabel = s => {
    const v = String(s || '').toUpperCase();
    if (v === 'BUY') return '<span class="up">买入</span>';
    if (v === 'SELL') return '<span class="down">卖出</span>';
    return escapeHtml(String(s || ''));
  };
  el.innerHTML = items.map(t => {
    const pnl = Number(t.realized_pnl || 0);
    return `<tr>
      <td>${escapeHtml(String(t.trade_date || ''))}</td>
      <td><b>${escapeHtml(String(t.ticker || ''))}</b></td>
      <td>${sideLabel(t.side)}</td>
      <td style="text-align:right;">${Number(t.quantity || 0).toLocaleString('zh-CN')}</td>
      <td style="text-align:right;">${Number(t.price || 0).toFixed(3)}</td>
      <td style="text-align:right;">${money(t.fee)}</td>
      <td style="text-align:right;" class="${pnl >= 0 ? 'up' : 'down'}">${pnl >= 0 ? '+' : ''}${money(pnl)}</td>
    </tr>`;
  }).join('');
}
function renderPortfolioPerformance(data) {
  const perf = data.performance || {};
  const total = Number(perf.total_return || 0);
  $('pfReturn').textContent = pct(total);
  $('pfReturn').className = 'v ' + (total >= 0 ? 'up' : 'down');
  $('pfDrawdown').textContent = pct(perf.max_drawdown);
  const curve = perf.equity_curve || [];
  $('pfPerfSub').textContent = curve.length
    ? `${perf.start_date} ~ ${perf.end_date} · ${perf.points} 个快照 · 年化 ${pct(perf.annualized_return)} · 夏普 ${Number(perf.sharpe || 0).toFixed(2)}`
    : '暂无快照，点击“记录快照”开始积累';
  const chart = ensurePortfolioChart();
  if (!chart) return;
  if (!curve.length) {
    chart.clear();
    return;
  }
  chart.setOption({
    backgroundColor: 'transparent',
    grid: { left: 54, right: 18, top: 18, bottom: 28 },
    tooltip: { trigger: 'axis', valueFormatter: v => money(v) },
    xAxis: { type: 'category', data: curve.map(x => x.date), axisLabel: { color: '#8a9ab4', fontSize: 10 } },
    yAxis: { type: 'value', scale: true, axisLabel: { color: '#8a9ab4', fontSize: 10 }, splitLine: { lineStyle: { color: 'rgba(148,163,184,.12)' } } },
    series: [{
      type: 'line', smooth: true, symbol: 'none',
      data: curve.map(x => x.equity),
      lineStyle: { width: 2, color: '#4f8cff' },
      areaStyle: { color: 'rgba(79,140,255,.14)' },
    }],
  });
  setTimeout(() => chart.resize(), 30);
}
async function refreshPortfolio() {
  try {
    const data = await apiFetch('/api/portfolio/refresh', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
    if (!data.success) throw new Error(data.message || '刷新失败');
    const count = Object.keys(data.prices || {}).length;
    showToast(`已刷新 ${count} 只持仓最新价`, 'ok');
    await loadPortfolio();
  } catch (e) { showToast('刷新失败: ' + e, 'err'); }
}
async function snapshotPortfolio() {
  try {
    const data = await apiFetch('/api/portfolio/snapshot', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
    if (!data.success) throw new Error(data.message || '快照失败');
    showToast('组合快照已记录', 'ok');
    await loadPortfolio();
  } catch (e) { showToast('快照失败: ' + e, 'err'); }
}

async function loadPortfolioRisk() {
  $('portfolioRiskBody').innerHTML = '<span class="muted">计算中，首次需要读取持仓历史行情…</span>';
  try {
    const method = $('rebalanceMethod').value || 'equal';
    const data = await apiFetch(`/api/portfolio/risk?lookback=252&rebalance_method=${encodeURIComponent(method)}`);
    if (!data.success) {
      $('portfolioRiskBody').innerHTML = `<span class="muted">${escapeHtml(data.message || '暂无持仓')}</span>`;
      return;
    }
    const m = data.metrics || {};
    const stress = data.stress || [];
    const rebalance = data.rebalance || {};
    const rebalanceItems = rebalance.items || [];
    $('portfolioRiskBody').innerHTML = `
      <div class="tool-stats" style="padding:0 0 10px;">
        <span>年化收益 <b class="${Number(m.annual_return || 0) >= 0 ? 'up' : 'down'}">${pct(m.annual_return)}</b></span>
        <span>年化波动 <b>${pct(m.annual_volatility)}</b></span>
        <span>最大回撤 <b class="down">${pct(m.max_drawdown)}</b></span>
        <span>1日 VaR95 <b class="down">${pct(m.var_95_1d)}</b>（约 ${money(m.var_95_amount, 0)}）</span>
        <span>CVaR95 <b class="down">${pct(m.cvar_95_1d)}</b></span>
        <span>Beta <b>${m.beta === null || m.beta === undefined ? '--' : Number(m.beta).toFixed(2)}</b></span>
        <span>有效持仓 <b>${Number(m.effective_positions || 0).toFixed(1)}</b></span>
      </div>
      <div style="display:grid;grid-template-columns:1fr 1fr;gap:16px;">
        <div>
          <div class="chart-title" style="font-size:13px;margin-bottom:6px;">压力测试</div>
          <div class="table-wrap"><table class="data"><thead><tr><th>情景</th><th style="text-align:right;">估算亏损</th><th style="text-align:right;">比例</th></tr></thead><tbody>
            ${stress.map(item => `<tr><td>${escapeHtml(item.scenario || '')}<br><span class="muted">${escapeHtml(item.note || '')}</span></td><td style="text-align:right;" class="down">${money(item.loss_amount, 0)}</td><td style="text-align:right;">${Number(item.loss_pct || 0).toFixed(2)}%</td></tr>`).join('') || '<tr><td colspan="3" class="muted">暂无数据</td></tr>'}
          </tbody></table></div>
        </div>
        <div>
          <div class="chart-title" style="font-size:13px;margin-bottom:6px;">再平衡建议（${escapeHtml(rebalance.method || method)}）</div>
          <div class="table-wrap"><table class="data"><thead><tr><th>代码</th><th>动作</th><th style="text-align:right;">当前→目标</th><th style="text-align:right;">股数</th><th style="text-align:right;">金额</th></tr></thead><tbody>
            ${rebalanceItems.map(item => `<tr><td>${escapeHtml(item.ticker || '')}</td><td>${escapeHtml(item.action || '')}</td><td style="text-align:right;">${pct(item.current_weight, 1)}→${pct(item.target_weight, 1)}</td><td style="text-align:right;" class="${Number(item.delta_quantity || 0) > 0 ? 'up' : Number(item.delta_quantity || 0) < 0 ? 'down' : ''}">${Number(item.delta_quantity || 0) > 0 ? '+' : ''}${item.delta_quantity || 0}</td><td style="text-align:right;">${money(item.amount, 0)}</td></tr>`).join('') || '<tr><td colspan="5" class="muted">暂无建议</td></tr>'}
          </tbody></table></div>
          <div class="hint">再平衡按最新价估算；A 股 T+1 与涨跌停会限制实际成交。</div>
        </div>
      </div>
      ${(data.warnings || []).length ? `<div class="hint down" style="margin-top:8px;">${data.warnings.map(escapeHtml).join('；')}</div>` : ''}`;
  } catch (e) {
    $('portfolioRiskBody').innerHTML = `<span class="down">计算失败: ${escapeHtml(String(e))}</span>`;
  }
}

async function loadPaper() {
  try {
    const data = await apiFetch('/api/paper');
    if (!data.success) throw new Error(data.message || '模拟盘加载失败');
    state.paperReport = data;
    renderPaper(data);
  } catch (e) {
    $('paperSummary').innerHTML = `<span class="down">模拟盘加载失败: ${escapeHtml(String(e))}</span>`;
  }
}
function renderPaper(report) {
  const account = report.account || {};
  const positions = report.positions || [];
  const orders = report.orders || [];
  $('paperSummary').innerHTML = `
    <span>模拟权益 <b>${money(account.equity)}</b></span>
    <span>现金 <b>${money(account.cash)}</b></span>
    <span>冻结 <b>${money(account.frozen_cash)}</b></span>
    <span>累计费用 <b>${money(account.total_fees)}</b></span>
    <span>胜率 <b>${pct(account.win_rate, 1)}</b></span>
    <span>成交 <b>${account.trade_count || 0}</b> 笔</span>`;
  $('paperPositionsTable').innerHTML = positions.length
    ? positions.map(p => `<tr>
        <td><b>${escapeHtml(p.ticker || '')}</b></td>
        <td>${Number(p.quantity || 0).toLocaleString('zh-CN')}</td>
        <td>${Number(p.sellable_qty || 0).toLocaleString('zh-CN')}</td>
        <td style="text-align:right;">${Number(p.avg_cost || 0).toFixed(3)}</td>
        <td style="text-align:right;">${Number(p.last_price || 0).toFixed(3)}</td>
        <td style="text-align:right;">${money(p.market_value)}</td>
        <td style="text-align:right;" class="${Number(p.unrealised_pnl || 0) >= 0 ? 'up' : 'down'}">${money(p.unrealised_pnl)}</td>
      </tr>`).join('')
    : '<tr><td colspan="7" class="muted">暂无模拟持仓</td></tr>';
  $('paperOrdersTable').innerHTML = orders.length
    ? orders.slice().reverse().map(o => `<tr>
        <td class="muted">${escapeHtml(o.id || '')}</td>
        <td><b>${escapeHtml(o.ticker || '')}</b></td>
        <td>${o.side === 'buy' ? '买入' : '卖出'}</td>
        <td style="text-align:right;">${Number(o.quantity || 0).toLocaleString('zh-CN')}</td>
        <td>${o.order_type === 'limit' ? '限价 ' + Number(o.limit_price || 0).toFixed(2) : '市价'}</td>
        <td><span class="pill ${o.status === 'filled' ? 'buy' : o.status === 'rejected' ? 'sell' : 'hold'}">${escapeHtml(o.status || '')}</span></td>
        <td class="muted">${escapeHtml(o.note || o.reason || '')}</td>
        <td>${o.status === 'pending' ? `<button class="icon-btn" data-order-id="${escapeHtml(o.id)}" onclick="cancelPaperOrder(this.dataset.orderId)">撤单</button>` : ''}</td>
      </tr>`).join('')
    : '<tr><td colspan="8" class="muted">暂无委托</td></tr>';
}
async function submitPaperOrder() {
  const ticker = ($('paperTicker').value || currentTicker() || '').trim();
  const quantity = Number($('paperQty').value || 0);
  if (!ticker) { showToast('请填写代码', 'err'); return; }
  if (!(quantity > 0)) { showToast('数量需大于 0', 'err'); return; }
  const payload = {
    ticker,
    side: $('paperSide').value,
    quantity,
    order_type: $('paperType').value,
  };
  const price = Number($('paperPrice').value);
  if (payload.order_type === 'limit' && price > 0) payload.limit_price = price;
  try {
    const data = await apiFetch('/api/paper/order', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) });
    if (!data.success) throw new Error(data.message || '委托失败');
    const order = data.order || {};
    showToast(order.status === 'rejected' ? `委托被拒：${order.note || order.reason}` : `委托已提交（${order.status}）`, order.status === 'rejected' ? 'err' : 'ok');
    state.paperReport = data.report;
    renderPaper(data.report);
  } catch (e) { showToast('委托失败: ' + e, 'err'); }
}
async function cancelPaperOrder(orderId) {
  try {
    const data = await apiFetch('/api/paper/cancel?order_id=' + encodeURIComponent(orderId), { method: 'POST' });
    showToast(data.success ? '已撤单' : (data.message || '撤单失败'), data.success ? 'ok' : 'err');
    if (data.report) { state.paperReport = data.report; renderPaper(data.report); }
  } catch (e) { showToast('撤单失败: ' + e, 'err'); }
}
async function markPaper() {
  try {
    const data = await apiFetch('/api/paper/mark', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
    if (!data.success) throw new Error(data.message || '盯市失败');
    showToast(data.error ? '盯市完成（部分行情缺失）' : '模拟盘已按最新价盯市', data.error ? 'warn' : 'ok');
    state.paperReport = data.report;
    renderPaper(data.report);
  } catch (e) { showToast('盯市失败: ' + e, 'err'); }
}
async function advancePaper() {
  const start = $('paperStart').value;
  const end = $('paperEnd').value;
  if (!start || !end) { showToast('请选择开始和结束日期', 'err'); return; }
  try {
    const data = await apiFetch('/api/paper/advance', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ start_date: start, end_date: end }) });
    if (!data.success) throw new Error(data.message || '推进失败');
    showToast(`已推进 ${data.tickers.length} 只标的的行情`, 'ok');
    state.paperReport = data.report;
    renderPaper(data.report);
  } catch (e) { showToast('推进失败: ' + e, 'err'); }
}
async function resetPaper() {
  if (!(await confirmDialog('确定重置模拟盘？当前持仓、委托与净值曲线会清空。'))) return;
  try {
    const data = await apiFetch('/api/paper/reset', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ initial_cash: 100000 }) });
    if (!data.success) throw new Error(data.message || '重置失败');
    state.paperReport = data;
    renderPaper(data);
    showToast('模拟盘已重置（初始资金 10 万）', 'ok');
  } catch (e) { showToast('重置失败: ' + e, 'err'); }
}

/* ================= 推荐评估 ================= */
async function loadEvaluation() {
  const ticker = ($('evalTicker').value || '').trim();
  const writeMemory = !!$('evalWriteMemory').checked;
  $('evalRowsTable').innerHTML = '<tr><td colspan="8" class="muted">评估中，首次可能需要抓取行情…</td></tr>';
  try {
    let data;
    if (writeMemory) {
      data = await apiFetch('/api/evaluation/run', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ticker: ticker || null, limit: 100, write_memory: true }),
      });
    } else {
      const query = new URLSearchParams({ limit: '100' });
      if (ticker) query.set('ticker', ticker);
      data = await apiFetch('/api/evaluation?' + query.toString());
    }
    if (!data.success) throw new Error(data.message || '评估失败');
    state.evaluation = data;
    renderEvaluation(data);
    loadShadowFactorEvaluation(ticker);
  } catch (e) {
    $('evalRowsTable').innerHTML = tableErrorHtml('评估失败: ' + String(e), 8, 'loadEvaluation()');
    $('evalHorizonTable').innerHTML = tableErrorHtml('评估失败', 6, 'loadEvaluation()');
    $('evalWarning').style.display = 'none';
    loadShadowFactorEvaluation(ticker);
  }
}
async function loadShadowFactorEvaluation(ticker) {
  const table = $('evalShadowTable');
  const meta = $('evalShadowMeta');
  if (!table) return;
  try {
    const query = new URLSearchParams({ limit: '200', horizons: '5,10,20' });
    if (ticker) query.set('ticker', ticker);
    const data = await apiFetch('/api/evaluation/shadow-factors?' + query.toString());
    if (!data.success) throw new Error(data.message || '影子因子评估失败');
    const groups = data.groups || [];
    const factorLabels = { composite: '影子综合分', market_environment: '市场环境', industry: '行业', company: '公司', technical: '技术' };
    if (meta) {
      meta.textContent = `评估时点 ${data.evaluation_as_of || ''} · 报告快照 ${(data.population && data.population.input_count) || 0} 条 · 残余风险：${data.residual_risk_warning || ''}`;
    }
    table.innerHTML = groups.length
      ? groups.map(g => `<tr>
          <td>${escapeHtml(factorLabels[g.factor] || g.factor || '')}</td>
          <td>${escapeHtml(valueText(g.score_band))}</td>
          <td><code>${escapeHtml(valueText(g.component_mask || '—'))}</code></td>
          <td>${escapeHtml(valueText(g.horizon))} 日</td>
          <td style="text-align:right;">${g.input_count || 0}</td>
          <td style="text-align:right;">${g.effective_n || 0}</td>
          <td style="text-align:right;" class="${Number(g.mean_net_forward_return || 0) >= 0 ? 'up' : 'down'}">${g.mean_net_forward_return === null || g.mean_net_forward_return === undefined ? '—' : pct(g.mean_net_forward_return)}</td>
          <td style="text-align:right;">${g.net_positive_rate === null || g.net_positive_rate === undefined ? '—' : pct(g.net_positive_rate, 1)}</td>
          <td>${g.sample_insufficient ? '<span class="down">样本不足</span>' : '<span class="up">探索性</span>'}</td>
        </tr>`).join('')
      : '<tr><td colspan="9" class="muted">暂无影子因子样本（历史日期不生成影子分）</td></tr>';
  } catch (e) {
    if (meta) meta.textContent = '';
    table.innerHTML = tableErrorHtml('影子因子评估失败: ' + String(e), 9, 'loadShadowFactorEvaluation()');
  }
}
function renderEvaluation(data) {
  const summary = data.summary || {};
  const overall = summary.overall || {};
  const hit = Number(overall.hit_rate || 0);
  $('evalSamples').textContent = summary.raw_count || 0;
  $('evalHitRate').textContent = pct(hit, 1);
  $('evalHitRate').className = 'v ' + (hit >= 0.5 ? 'up' : 'down');
  $('evalAvgReturn').textContent = pct(overall.avg_forward_return);
  $('evalAvgReturn').className = 'v ' + (Number(overall.avg_forward_return || 0) >= 0 ? 'up' : 'down');
  $('evalEffective').textContent = summary.effective_sample_size || 0;
  const warning = summary.sample_insufficient
    ? `有效样本量 ${summary.effective_sample_size} < ${summary.min_effective_sample || 8}，命中率仅作观察，不能当结论。`
    : '';
  $('evalWarning').style.display = warning ? 'block' : 'none';
  $('evalWarning').textContent = warning;

  const horizons = Object.entries(summary.by_horizon || {}).sort((a, b) => Number(a[0]) - Number(b[0]));
  $('evalHorizonTable').innerHTML = horizons.length
    ? horizons.map(([key, item]) => `<tr>
        <td><b>${key} 日</b></td>
        <td style="text-align:right;">${item.count || 0}</td>
        <td style="text-align:right;">${pct(item.hit_rate, 1)}</td>
        <td style="text-align:right;" class="${Number(item.avg_forward_return || 0) >= 0 ? 'up' : 'down'}">${pct(item.avg_forward_return)}</td>
        <td style="text-align:right;">${item.effective_sample_size || 0}</td>
        <td>${item.sample_insufficient ? '<span class="down">样本不足</span>' : '<span class="up">可用</span>'}</td>
      </tr>`).join('')
    : '<tr><td colspan="6" class="muted">暂无可用周期</td></tr>';

  const decisions = Object.entries(summary.by_decision || {});
  $('evalDecisionTable').innerHTML = decisions.length
    ? decisions.map(([key, item]) => `<tr>
        <td><span class="pill ${decisionClass(key)}">${escapeHtml(key)}</span></td>
        <td style="text-align:right;">${item.count || 0}</td>
        <td style="text-align:right;">${pct(item.hit_rate, 1)}</td>
        <td style="text-align:right;" class="${Number(item.avg_forward_return || 0) >= 0 ? 'up' : 'down'}">${pct(item.avg_forward_return)}</td>
      </tr>`).join('')
    : '<tr><td colspan="4" class="muted">暂无决策样本</td></tr>';

  const rows = data.rows || [];
  $('evalRowsTable').innerHTML = rows.length
    ? rows.map(row => {
        const cells = [5, 10, 20].map(horizon => {
          const item = (row.horizons || {})[String(horizon)] || {};
          const value = item.forward_return;
          return value === null || value === undefined
            ? '<td style="text-align:right;" class="muted">—</td>'
            : `<td style="text-align:right;" class="${Number(value) >= 0 ? 'up' : 'down'}">${pct(value)}</td>`;
        }).join('');
        const correct = row.correct;
        return `<tr>
          <td><b>${escapeHtml(row.ticker || '')}</b></td>
          <td>${escapeHtml(row.entry_date || '')}</td>
          <td><span class="pill ${decisionClass(row.normalized_decision)}">${escapeHtml(row.normalized_decision || row.decision || '')}</span></td>
          ${cells}
          <td>${correct === true ? '✅' : correct === false ? '❌' : '—'}</td>
          <td>${row.report_id ? `<button class="icon-btn" onclick="openReport(${row.report_id})">查看</button>` : ''}</td>
        </tr>`;
      }).join('')
    : '<tr><td colspan="8" class="muted">暂无可评估记录</td></tr>';
}

/* ================= 运行指标 ================= */
async function loadRuns() {
  try {
    const [aggregate, runs, budget] = await Promise.all([
      apiFetch('/api/runs/aggregate'),
      apiFetch('/api/runs?limit=20'),
      apiFetch('/api/runs/budget'),
    ]);
    const totals = (aggregate && aggregate.aggregate && aggregate.aggregate.totals) || {};
    const currency = (runs.runs && runs.runs[0] && runs.runs[0].currency) || 'USD';
    const policy = budget.policy || {};
    const budgetText = policy.max_cost_per_run === null && policy.max_tokens_per_run === null
      ? '未设置'
      : `成本≤${policy.max_cost_per_run ?? '不限'} / token≤${policy.max_tokens_per_run ?? '不限'}`;
    $('runsSummary').innerHTML = `
      <span>运行 <b>${totals.runs || 0}</b> 次</span>
      <span>调用 <b>${totals.call_count || 0}</b> 次</span>
      <span>token <b>${Number(totals.total_tokens || 0).toLocaleString('zh-CN')}</b></span>
      <span>成本 <b>${money(totals.estimated_cost, 4)} ${escapeHtml(currency)}</b></span>
      <span>平均耗时 <b>${(Number(totals.avg_duration_ms || 0) / 1000).toFixed(1)}s</b></span>
      <span>单次预算 <b>${escapeHtml(budgetText)}</b></span>`;
    const rows = (runs && runs.runs) || [];
    $('runsTable').innerHTML = rows.length
      ? rows.map(r => `<tr>
          <td class="muted">${escapeHtml(r.started_at || '')}</td>
          <td>${escapeHtml(r.ticker || '')}</td>
          <td>${escapeHtml(r.model || '')}</td>
          <td style="text-align:right;">${Number(r.total_tokens || 0).toLocaleString('zh-CN')}</td>
          <td style="text-align:right;">${money(r.estimated_cost, 4)} ${escapeHtml(r.currency || '')}</td>
          <td style="text-align:right;">${(Number(r.duration_ms || 0) / 1000).toFixed(1)}s</td>
        </tr>`).join('')
      : '<tr><td colspan="6" class="muted">暂无运行记录</td></tr>';
  } catch (e) {
    $('runsSummary').innerHTML = `<span class="down">运行指标加载失败: ${escapeHtml(String(e))}</span>`;
  }
}

/* ================= 本地数据仓库 ================= */
async function loadDataStatus() {
  try {
    const data = await apiFetch('/api/data/status');
    const cache = data.cache || {};
    $('dataStatus').innerHTML = `
      <span>标的 <b>${cache.symbols || 0}</b></span>
      <span>K 线 <b>${Number(cache.bars || 0).toLocaleString('zh-CN')}</b></span>
      <span>覆盖 <b>${escapeHtml(cache.first_date || '--')} ~ ${escapeHtml(cache.last_date || '--')}</b></span>
      <span>缓存 <b>${cache.enabled ? '开启' : '关闭'}</b></span>
      <div class="hint" style="margin-top:6px;">${escapeHtml(cache.path || '')}</div>`;
  } catch (e) {
    $('dataStatus').innerHTML = `<span class="down">数据仓库状态读取失败: ${escapeHtml(String(e))}</span>`;
  }
}
async function syncData() {
  const ticker = ($('dataSyncTicker').value || currentTicker() || '').trim();
  if (!ticker) { showToast('请填写股票代码', 'err'); return; }
  $('dataQuality').innerHTML = `<span class="muted">同步 ${escapeHtml(ticker)} 中，首次可能需要几十秒…</span>`;
  try {
    const data = await apiFetch('/api/data/sync', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ticker }),
    });
    const item = (data.items || [])[0] || {};
    if (!data.success && !item.success) throw new Error(item.message || data.message || '同步失败');
    const after = item.after || [];
    $('dataQuality').innerHTML = `<span class="up">已同步 ${escapeHtml(ticker)}：${item.written || 0} 行</span> · 覆盖 ${escapeHtml(after[0] || '--')} ~ ${escapeHtml(after[1] || '--')}`;
    loadDataStatus();
  } catch (e) {
    $('dataQuality').innerHTML = `<span class="down">同步失败: ${escapeHtml(String(e))}</span>`;
  }
}
async function checkDataQuality() {
  const ticker = ($('dataSyncTicker').value || currentTicker() || '').trim();
  if (!ticker) { showToast('请填写股票代码', 'err'); return; }
  $('dataQuality').innerHTML = '<span class="muted">检查中…</span>';
  try {
    const data = await apiFetch('/api/data/quality?ticker=' + encodeURIComponent(ticker));
    if (!data.success) throw new Error(data.message || '检查失败');
    const issues = data.issues || [];
    const levelClass = { error: 'down', warn: 'warn', info: 'muted' };
    $('dataQuality').innerHTML = `
      <div>${escapeHtml(ticker)}：${data.rows || 0} 根 K 线 · ${escapeHtml(data.first_date || '--')} ~ ${escapeHtml(data.last_date || '--')} · <b class="${data.healthy ? 'up' : 'down'}">${data.healthy ? '健康' : '有问题'}</b></div>
      ${issues.length ? `<ul style="margin:6px 0 0 16px;">${issues.map(item => `<li class="${levelClass[item.level] || 'muted'}">${escapeHtml(item.message)}</li>`).join('')}</ul>` : '<div class="hint">未发现异常</div>'}`;
  } catch (e) {
    $('dataQuality').innerHTML = `<span class="down">检查失败: ${escapeHtml(String(e))}</span>`;
  }
}

/* ================= 用户与审计（管理员） ================= */
async function loadAdminPanel() {
  const card = $('adminCard');
  if (!state.multiUser || !state.user || state.user.role !== 'admin') {
    card.style.display = 'none';
    return;
  }
  card.style.display = 'block';
  try {
    const [users, audit] = await Promise.all([
      apiFetch('/api/users'),
      apiFetch('/api/audit?limit=30'),
    ]);
    $('adminUsersTable').innerHTML = (users.items || []).map(item => `<tr>
      <td><b>${escapeHtml(item.username)}</b></td>
      <td>${escapeHtml(item.role)}</td>
      <td><span class="pill ${item.enabled ? 'buy' : 'hold'}">${item.enabled ? '启用' : '禁用'}</span></td>
      <td class="muted">${escapeHtml(item.risk_ack_at || '未确认')}</td>
      <td class="muted">${escapeHtml(item.last_login_at || '--')}</td>
      <td>
        <button class="icon-btn" data-username="${escapeHtml(item.username)}" onclick="toggleAdminUser(this.dataset.username, ${!item.enabled})">${item.enabled ? '禁用' : '启用'}</button>
        <button class="icon-btn" data-username="${escapeHtml(item.username)}" onclick="deleteAdminUser(this.dataset.username)">删除</button>
      </td>
    </tr>`).join('') || '<tr><td colspan="6" class="muted">暂无用户</td></tr>';
    $('adminAuditTable').innerHTML = (audit.items || []).map(item => `<tr>
      <td class="muted">${escapeHtml(item.created_at || '')}</td>
      <td>${escapeHtml(item.username || '')}</td>
      <td>${escapeHtml(item.role || '')}</td>
      <td>${escapeHtml(item.action || '')}</td>
      <td style="text-align:right;">${item.status || ''}</td>
    </tr>`).join('') || '<tr><td colspan="5" class="muted">暂无审计</td></tr>';
  } catch (e) {
    $('adminUsersTable').innerHTML = `<tr><td colspan="6" class="down">加载失败: ${escapeHtml(String(e))}</td></tr>`;
  }
}
async function createAdminUser() {
  const username = ($('newUsername').value || '').trim();
  const password = $('newUserPassword').value || '';
  if (!username || password.length < 8) { showToast('用户名必填，密码至少 8 位', 'err'); return; }
  try {
    const data = await apiFetch('/api/users', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username, password, role: $('newUserRole').value }),
    });
    if (!data.success) throw new Error(data.message || '创建失败');
    $('newUsername').value = ''; $('newUserPassword').value = '';
    showToast('用户已创建', 'ok');
    loadAdminPanel();
  } catch (e) { showToast('创建失败: ' + e, 'err'); }
}
async function toggleAdminUser(username, enabled) {
  try {
    const data = await apiFetch('/api/users/' + encodeURIComponent(username), {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ enabled: !!enabled }),
    });
    if (!data.success) throw new Error(data.message || '更新失败');
    loadAdminPanel();
  } catch (e) { showToast('更新失败: ' + e, 'err'); }
}
async function deleteAdminUser(username) {
  if (!(await confirmDialog('确定删除用户 ' + username + '？'))) return;
  try {
    const data = await apiFetch('/api/users/' + encodeURIComponent(username), { method: 'DELETE' });
    if (!data.success) throw new Error(data.message || '删除失败');
    loadAdminPanel();
  } catch (e) { showToast('删除失败: ' + e, 'err'); }
}

/* ================= 设置 ================= */
async function loadSettings() {
  try {
    // 回填本机已保存的访问密钥（不回显明文，只提示是否已设置）
    const savedKey = window.Core.getApiKey();
    const keyInput = $('apiKeyInput');
    if (keyInput && !keyInput.value) {
      keyInput.value = savedKey;
      keyInput.placeholder = savedKey ? '已保存（留空则不修改）' : '后端设置了 WEBUI_API_KEY 时填写';
    }
    const data = await apiFetch('/api/settings/status');
    const labels = { anthropic: 'Anthropic / MiniMax', openai: 'OpenAI', google: 'Google Gemini', xai: 'xAI', openrouter: 'OpenRouter', ollama: 'Ollama（本地）' };
    const envs = { anthropic: 'ANTHROPIC_API_KEY / MINIMAX_API_KEY', openai: 'OPENAI_API_KEY', google: 'GOOGLE_API_KEY', xai: 'XAI_API_KEY', openrouter: 'OPENROUTER_API_KEY', ollama: '无需密钥' };
    const providerCards = (data.providers || []).map(p => `
      <div class="provider">
        <div class="top"><span class="name">${labels[p.provider] || p.provider}</span>
          <span class="${p.configured ? 'badge-ok' : 'badge-no'}">${p.configured ? '已配置' : '未配置'}</span></div>
        <div class="env">${envs[p.provider] || ''}</div>
        ${p.provider === 'anthropic' && data.minimax_configured ? '<div class="env" style="color:var(--green)">检测到 MINIMAX_API_KEY</div>' : ''}
      </div>`);
    providerCards.push(`
      <div class="provider">
        <div class="top"><span class="name">Tavily 联网搜索</span>
          <span class="${data.tavily_configured ? 'badge-ok' : 'badge-no'}">${data.tavily_configured ? '已配置' : '未配置'}</span></div>
        <div class="env">TAVILY_API_KEY</div>
      </div>`);
    $('providerGrid').innerHTML = providerCards.join('');
  } catch (e) {
    $('providerGrid').innerHTML = `<div class="note">设置加载失败: ${escapeHtml(String(e))}</div>`;
  }
  try {
    const d = await apiFetch('/api/config/defaults');
    $('modelDefaults').innerHTML = `
      <div class="hero-chips" style="margin:0;">
        <span class="hero-chip">提供商：${escapeHtml(d.llm_provider || '-')}</span>
        <span class="hero-chip">深度模型：${escapeHtml(d.deep_think_llm || '-')}</span>
        <span class="hero-chip">快速模型：${escapeHtml(d.quick_think_llm || '-')}</span>
        <span class="hero-chip">Base URL：${escapeHtml(d.backend_url || '自动')}</span>
        <span class="hero-chip">辩论：${escapeHtml(String(d.max_debate_rounds ?? 1))} 轮</span>
        <span class="hero-chip">风控：${escapeHtml(String(d.max_risk_discuss_rounds ?? 1))} 轮</span>
      </div>`;
  } catch (e) {
    $('modelDefaults').textContent = '默认配置读取失败';
  }
  try {
    const s = await apiFetch('/api/scheduler/status');
    $('schedulerInfo').innerHTML = `启用：<b>${escapeHtml(String(s.enabled))}</b> · 时间：<b>${escapeHtml(s.time || '')}</b> · 环境股票：<b>${escapeHtml(s.stocks || '未配置')}</b>`;
  } catch (e) {
    $('schedulerInfo').textContent = '定时任务状态读取失败';
  }
  loadScheduledJobs();
  loadRuns();
  loadDataStatus();
  loadAdminPanel();
  $('envHelp').innerHTML = renderMarkdown([
    '- `ANTHROPIC_API_KEY` / `MINIMAX_API_KEY`：MiniMax 或官方 Anthropic',
    '- `OPENAI_API_KEY`：OpenAI 及兼容端点',
    '- `GOOGLE_API_KEY`：Google Gemini',
    '- `TA_DB_PATH`：SQLite 报告库路径',
    '- `TA_MARKET_DB` / `TA_MARKET_CACHE`：本地行情库路径与缓存开关',
    '- `TRADINGAGENTS_PARALLEL_ANALYSTS` / `_WORKERS`：分析师并行与并发度',
    '- `SCHEDULE_ENABLED` / `SCHEDULE_TIME` / `SCHEDULE_STOCKS`：每日定时分析',
  ].join('\n'));
}

async function loadScheduledJobs() {
  const box = $('scheduledList');
  if (!box) return;
  try {
    const data = await apiFetch('/api/scheduled');
    const items = data.items || [];
    if (!items.length) {
      box.innerHTML = '<span class="muted">暂无定时分析任务</span>';
      return;
    }
    const rows = items.map(item => `
      <tr>
        <td><b>${escapeHtml(item.ticker)}</b><div class="muted" style="font-size:10px;">${escapeHtml(item.name || '')}</div></td>
        <td>${escapeHtml(item.schedule_time || '')}</td>
        <td><span class="${item.enabled ? 'badge-ok' : 'badge-no'}">${item.enabled ? '启用' : '暂停'}</span></td>
        <td class="muted">${escapeHtml(item.last_run_date || '-')}</td>
        <td>
          <button class="icon-btn" onclick="toggleScheduledJob(${item.id}, ${item.enabled ? 'false' : 'true'})">${item.enabled ? '暂停' : '启用'}</button>
          <button class="icon-btn" onclick="deleteScheduledJob(${item.id})">删除</button>
        </td>
      </tr>`).join('');
    box.innerHTML = `<table class="data">
      <thead><tr><th>股票</th><th>时间</th><th>状态</th><th>上次运行</th><th>操作</th></tr></thead>
      <tbody>${rows}</tbody></table>`;
  } catch (e) {
    box.innerHTML = `<span class="down">定时任务加载失败: ${escapeHtml(String(e))}</span>`;
  }
}
async function addScheduledJob() {
  const ticker = $('scheduledTicker').value.trim();
  const time = $('scheduledTime').value.trim() || '18:00';
  if (!ticker) { showToast('请填写股票代码', 'err'); return; }
  try {
    const data = await apiFetch('/api/scheduled', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ticker, schedule_time: time }),
    });
    if (!data.success) throw new Error(data.message || '添加失败');
    $('scheduledTicker').value = '';
    loadScheduledJobs();
    showToast('已添加定时分析');
  } catch (e) {
    showToast('添加定时任务失败: ' + e, 'err');
  }
}
async function toggleScheduledJob(id, enabled) {
  try {
    const data = await apiFetch(`/api/scheduled/${id}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ enabled }),
    });
    if (!data.success) throw new Error(data.message || '更新失败');
    loadScheduledJobs();
  } catch (e) {
    showToast('更新定时任务失败: ' + e, 'err');
  }
}
async function deleteScheduledJob(id) {
  if (!(await confirmDialog('确定删除这个定时分析任务？'))) return;
  try {
    const data = await apiFetch(`/api/scheduled/${id}`, { method: 'DELETE' });
    if (!data.success) throw new Error(data.message || '删除失败');
    loadScheduledJobs();
  } catch (e) {
    showToast('删除定时任务失败: ' + e, 'err');
  }
}

/* ================= 初始化 ================= */
async function loadPresets() {
  try {
    const data = await apiFetch('/api/pipeline/presets');
    state.presets = data.presets || {};
  } catch (e) { /* 使用内置回退 */ }
}
function setupScrollListener() {
  const body = $('logBody');
  body.addEventListener('scroll', () => {
    const atBottom = body.scrollHeight - body.scrollTop - body.clientHeight < 32;
    state.autoScroll = atBottom;
    $('scrollBtn').textContent = atBottom ? '跟随中' : '已暂停';
  });
}
(async function init() {
  let savedTheme = 'dark';
  try { savedTheme = localStorage.getItem('alphaagents.theme') || 'dark'; } catch (e) {}
  applyTheme(savedTheme);
  $('date').value = localDateStr();
  restoreWorkbenchState();
  if ($('paperEnd')) $('paperEnd').value = localDateStr();
  if ($('paperStart')) $('paperStart').value = localDateStr(new Date(Date.now() - 14 * 86400000));
  $('company').addEventListener('input', updateHeroIdentity);
  $('date').addEventListener('change', updateHeroIdentity);
  document.querySelector('.tabs').addEventListener('keydown', handleTabKeydown);
  window.addEventListener('resize', () => {
    if (state.klineChartInstance) state.klineChartInstance.resize();
    if (state.sectorHistoryChart) state.sectorHistoryChart.resize();
    if (state.portfolioChart) state.portfolioChart.resize();
    if (state.northboundChart) state.northboundChart.resize();
    if (state.realtimeChart) state.realtimeChart.resize();
    if (state.socialChart) state.socialChart.resize();
    if (state.macroChart) state.macroChart.resize();
  });
  document.addEventListener('keydown', e => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
      e.preventDefault();
      openCommandPalette();
      return;
    }
    if (e.key !== 'Escape') return;
    if ($('cmdModal') && $('cmdModal').classList.contains('show')) { closeCommandPalette(); return; }
    if ($('confirmModal') && $('confirmModal').classList.contains('show')) { resolveConfirm(false); return; }
    if ($('modal').classList.contains('show')) closeModal();
    if ($('klineCard').classList.contains('fullscreen')) toggleChartFullscreen();
  });
  // 弹窗焦点管理：打开时把焦点移入弹窗，关闭时归还给触发元素，
  // 并在弹窗内循环 Tab，避免键盘用户 Tab 到背景内容。
  $('modal').addEventListener('keydown', e => {
    if (e.key !== 'Tab') return;
    const focusables = $('modal').querySelectorAll(
      'a[href], button:not([disabled]), input:not([disabled]), textarea, select, [tabindex]:not([tabindex="-1"])'
    );
    if (!focusables.length) return;
    const first = focusables[0];
    const last = focusables[focusables.length - 1];
    if (e.shiftKey && document.activeElement === first) {
      e.preventDefault(); last.focus();
    } else if (!e.shiftKey && document.activeElement === last) {
      e.preventDefault(); first.focus();
    }
  });
  ['cmdModal', 'confirmModal'].forEach(id => {
    const modal = $(id);
    if (!modal) return;
    modal.addEventListener('keydown', e => {
      if (e.key !== 'Tab') return;
      const focusables = [...modal.querySelectorAll('button:not([disabled]), input:not([disabled]), [tabindex]:not([tabindex="-1"])')]
        .filter(el => el.offsetParent !== null);
      if (!focusables.length) return;
      const first = focusables[0];
      const last = focusables[focusables.length - 1];
      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault(); last.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault(); first.focus();
      }
    });
  });
/* ================= P1/P2：7×24 消息流 / 小作文核查 / 持仓冲击 / 产业链 / 早报 / 战绩 ================= */
async function syncNewsCenter() {
  const card = $('newsTimelineCard');
  if (card) card.classList.add('show');
  $('newsTimelineStats').innerHTML = '<span class="muted">正在多源并行同步财联社电报与自选/持仓公告…</span>';
  try {
    const ticker = currentTicker();
    const qs = ticker ? '?tickers=' + encodeURIComponent(ticker) : '';
    const data = await apiFetch('/api/news/sync' + qs, { method: 'POST' });
    showToast(`消息同步完成：新增 ${data.inserted || 0} 条，去重 ${data.deduplicated || 0} 条`, 'ok');
    await loadNewsTimeline();
  } catch (e) {
    $('newsTimelineStats').innerHTML = `<span class="down">同步失败: ${escapeHtml(String(e))}</span>`;
  }
}

async function loadNewsTimeline() {
  const card = $('newsTimelineCard');
  if (card) card.classList.add('show');
  $('newsTimelineStats').innerHTML = '<span class="muted">加载 7×24 统一事件流…</span>';
  $('newsTimelineBody').innerHTML = '';
  try {
    const data = await apiFetch('/api/timeline?days=7&limit=60');
    const items = data.items || [];
    const st = data.stats || {};
    $('newsTimelineSub').textContent = `统一时间轴 · 共 ${items.length} 条 · 涉及持仓 ${data.holdings_related_count || 0} 条`;
    $('newsTimelineStats').innerHTML = `
      <span>消息库总量 <b>${st.total || 0}</b></span>
      <span>未读 <b>${st.unread || 0}</b></span>
      <span>影响持仓 <b class="warn">${data.holdings_related_count || 0}</b></span>
      <span class="muted">最新采集 ${escapeHtml(st.latest_fetched_at || '-')}</span>`;
    if (!items.length) {
      $('newsTimelineBody').innerHTML = '<div class="hint">暂无持久化消息，请点击上方「同步最新消息」拉取财联社 7×24 电报与官方公告。</div>';
      return;
    }
    const rows = items.map(item => `
      <tr>
        <td class="muted">${escapeHtml(String(item.published_at || '').slice(5, 16))}</td>
        <td><span class="badge">${escapeHtml(item.authority_label || item.source_name || '')}</span></td>
        <td>${item.affects_holdings ? '<span class="warn">[持仓]</span> ' : ''}<b>${escapeHtml(item.title || '')}</b>
            ${item.summary ? `<div class="muted" style="font-size:11px;">${escapeHtml(item.summary.slice(0, 120))}</div>` : ''}</td>
        <td>${escapeHtml((item.tickers || []).join(', ') || '-')}</td>
        <td>${levelBadge(item.impact_level === 'high' ? 'danger' : item.impact_level === 'medium' ? 'warn' : 'ok')}</td>
      </tr>`).join('');
    $('newsTimelineBody').innerHTML = `<div class="table-wrap"><table>
      <thead><tr><th>时间</th><th>信源分级</th><th>事件标题与摘要</th><th>标的</th><th>级别</th></tr></thead>
      <tbody>${rows}</tbody></table></div>`;
  } catch (e) {
    $('newsTimelineStats').innerHTML = `<span class="down">加载失败: ${escapeHtml(String(e))}</span>`;
  }
}

async function loadPortfolioNewsImpact() {
  const card = $('newsTimelineCard');
  if (card) card.classList.add('show');
  $('newsTimelineStats').innerHTML = '<span class="muted">正在分析近期消息对当前持仓的冲击…</span>';
  $('newsTimelineBody').innerHTML = '';
  try {
    const data = await apiFetch('/api/portfolio/news-impact?days=3&limit=20');
    const items = data.items || [];
    $('newsTimelineSub').textContent = '持仓新闻与公告冲击归因';
    $('newsTimelineStats').innerHTML = `
      <span>命中持仓消息 <b>${data.total || 0}</b> 条</span>
      <span>高危利空 <b class="down">${data.high_risk_count || 0}</b> 条</span>
      <span class="muted">${escapeHtml(data.summary || '')}</span>`;
    if (!items.length) {
      $('newsTimelineBody').innerHTML = '<div class="hint">近 3 天暂无直接命中当前组合持仓或所属产业链的高影响消息。</div>';
      return;
    }
    const rows = items.map(item => `
      <tr>
        <td class="muted">${escapeHtml(String(item.published_at || '').slice(5, 16))}</td>
        <td><b>${escapeHtml(item.title || '')}</b><div class="muted" style="font-size:11px;">${escapeHtml(item.source_name || '')}</div></td>
        <td>${escapeHtml((item.affected_holdings || []).map(h => `${h.name}(${h.weight_pct}% · ${h.relation})`).join('；'))}</td>
        <td><b>${Number(item.exposed_weight_pct || 0).toFixed(1)}%</b></td>
      </tr>`).join('');
    $('newsTimelineBody').innerHTML = `<div class="table-wrap"><table>
      <thead><tr><th>时间</th><th>消息</th><th>受影响持仓与关联路径</th><th>合计敞口</th></tr></thead>
      <tbody>${rows}</tbody></table></div>`;
  } catch (e) {
    $('newsTimelineStats').innerHTML = `<span class="down">分析失败: ${escapeHtml(String(e))}</span>`;
  }
}

async function loadRumorVerifier() {
  const ticker = requireTicker();
  if (!ticker) return;
  const card = $('rumorVerifyCard');
  if (card) card.classList.add('show');
  const claim = ($('rumorClaimInput') && $('rumorClaimInput').value || '').trim();
  $('rumorVerifyStats').innerHTML = '<span class="muted">多级信源交叉核查中…</span>';
  $('rumorVerifyBody').innerHTML = '';
  try {
    const data = await apiFetch(
      '/api/rumor/verify?ticker=' + encodeURIComponent(ticker) +
      (claim ? '&claim=' + encodeURIComponent(claim) : '')
    );
    const cls = data.verdict === 'official_confirmed' ? 'ok'
      : data.verdict === 'officially_debunked' || data.verdict === 'social_rumor_only' ? 'down' : 'warn';
    $('rumorVerifySub').textContent = `${data.ticker || ticker} · 小作文与传闻多源核查`;
    $('rumorVerifyStats').innerHTML = `
      <span>核查结论 <b class="${cls}">${escapeHtml(data.label || '-')}</b></span>
      <span>置信度 <b>${data.confidence || 0}%</b></span>
      <span>官方证据 <b>${(data.official_evidence || []).length}</b> 条</span>
      <span>权威媒体 <b>${(data.media_evidence || []).length}</b> 条</span>`;
    const evList = [...(data.official_evidence || []), ...(data.media_evidence || [])]
      .map(e => `<li>[${escapeHtml(e.source_name || '')}] ${escapeHtml(e.title || '')} <span class="muted">(${escapeHtml(String(e.published_at || '').slice(0, 10))})</span></li>`)
      .join('');
    $('rumorVerifyBody').innerHTML = `
      <div class="hint">${escapeHtml(data.summary || '')}</div>
      ${evList ? `<ul class="hint" style="margin-top:8px;">${evList}</ul>` : ''}`;
  } catch (e) {
    $('rumorVerifyStats').innerHTML = `<span class="down">核查失败: ${escapeHtml(String(e))}</span>`;
  }
}

async function loadSectorGraph() {
  const card = $('rumorVerifyCard');
  if (card) card.classList.add('show');
  const ticker = currentTicker();
  $('rumorVerifyStats').innerHTML = '<span class="muted">加载行业与产业链图谱…</span>';
  $('rumorVerifyBody').innerHTML = '';
  try {
    const qs = ticker ? '?ticker=' + encodeURIComponent(ticker) : '';
    const data = await apiFetch('/api/sectors/graph' + qs);
    $('rumorVerifySub').textContent = data.sector ? `${data.sector} · 产业链上下游映射` : 'A 股核心行业与产业链图谱';
    if (data.sector && data.leaders) {
      $('rumorVerifyStats').innerHTML = `
        <span>板块 <b>${escapeHtml(data.sector)}</b>（${escapeHtml(data.category || '')}）</span>
        <span>上游 <b>${(data.upstream || []).map(u => escapeHtml(u.sector)).join(' / ') || '无'}</b></span>
        <span>下游 <b>${(data.downstream || []).map(d => escapeHtml(d.sector)).join(' / ') || '无'}</b></span>`;
      $('rumorVerifyBody').innerHTML = `
        <div class="hint">代表龙头：${(data.leaders || []).map(l => `${escapeHtml(l.name)}(${escapeHtml(l.ticker)})`).join('、')}</div>
        <div class="hint" style="margin-top:6px;">关联关键词：${(data.keywords || []).map(escapeHtml).join('、')}</div>`;
    } else {
      const rows = (data.sectors || []).map(s => `
        <tr>
          <td><b>${escapeHtml(s.sector)}</b></td>
          <td class="muted">${escapeHtml((s.upstream || []).join('、') || '-')}</td>
          <td class="muted">${escapeHtml((s.downstream || []).join('、') || '-')}</td>
          <td>${(s.leaders || []).map(l => `${escapeHtml(l.name)}(${escapeHtml(l.ticker)})`).join('、')}</td>
        </tr>`).join('');
      $('rumorVerifyStats').innerHTML = `<span>已收录核心板块 <b>${data.total || 0}</b> 个</span>`;
      $('rumorVerifyBody').innerHTML = `<div class="table-wrap"><table>
        <thead><tr><th>板块</th><th>上游</th><th>下游</th><th>代表龙头</th></tr></thead>
        <tbody>${rows}</tbody></table></div>`;
    }
  } catch (e) {
    $('rumorVerifyStats').innerHTML = `<span class="down">加载失败: ${escapeHtml(String(e))}</span>`;
  }
}

async function loadMorningBriefing() {
  const card = $('dailyBriefingCard');
  if (card) card.classList.add('show');
  $('dailyBriefingSummary').innerHTML = '<span class="muted">生成盘前早报中…</span>';
  $('dailyBriefingBody').innerHTML = '';
  try {
    const data = await apiFetch('/api/briefings/morning');
    state.lastDailyBriefing = data;
    $('dailyBriefingSub').textContent = `${data.as_of || ''} · 盘前投研早报`;
    $('dailyBriefingSummary').innerHTML = `
      <span>日期 <b>${escapeHtml(data.as_of || '-')}</b></span>
      <span>持仓冲击 <b>${data.portfolio_impact_count || 0}</b> 条</span>
      <span>自选公告/新闻 <b>${data.watchlist_news_count || 0}</b> 条</span>
      <span>隔夜快讯 <b>${data.macro_count || 0}</b> 条</span>`;
    $('dailyBriefingBody').innerHTML = `<div class="md">${renderMarkdown(data.markdown || '')}</div>`;
  } catch (e) {
    $('dailyBriefingSummary').innerHTML = `<span class="down">早报生成失败: ${escapeHtml(String(e))}</span>`;
  }
}

async function loadTrackRecordCard() {
  const card = $('rumorVerifyCard');
  if (card) card.classList.add('show');
  $('rumorVerifyStats').innerHTML = '<span class="muted">计算防篡改历史战绩（实盘 vs 回测）…</span>';
  $('rumorVerifyBody').innerHTML = '';
  try {
    const data = await apiFetch('/api/evaluation/track-record?limit=60');
    const live = (data.live_calls && data.live_calls.overall) || {};
    const back = (data.backfills && data.backfills.overall) || {};
    const scr = data.screener_track_record || {};
    $('rumorVerifySub').textContent = '防篡改分口径历史推荐战绩（次日开盘成交 · 扣费后净收益）';
    $('rumorVerifyStats').innerHTML = `
      <span>实盘前瞻 <b>${data.live_count || 0}</b> 条（命中率 ${(Number(live.hit_rate || 0) * 100).toFixed(1)}%）</span>
      <span>历史补跑 <b>${data.backfill_count || 0}</b> 条（命中率 ${(Number(back.hit_rate || 0) * 100).toFixed(1)}%）</span>
      <span>可成交率 <b>${(Number(data.tradable_ratio || 1) * 100).toFixed(1)}%</b></span>
      <span>选股池命中 <b>${(Number(scr.hit_rate || 0) * 100).toFixed(1)}%</b>（${scr.evaluated_picks || 0} 样本）</span>`;
    $('rumorVerifyBody').innerHTML = `
      <div class="hint">实盘平均前瞻收益：${(Number(live.avg_forward_return || 0) * 100).toFixed(2)}%
      ${data.avg_excess_return !== null && data.avg_excess_return !== undefined ? ` · 相对沪深300超额 ${(Number(data.avg_excess_return) * 100).toFixed(2)}%` : ''}</div>
      <div class="hint" style="margin-top:6px;">${escapeHtml(data.disclaimer || '')}</div>`;
  } catch (e) {
    $('rumorVerifyStats').innerHTML = `<span class="down">战绩计算失败: ${escapeHtml(String(e))}</span>`;
  }
}

Object.assign(window, {
  syncNewsCenter,
  loadNewsTimeline,
  loadPortfolioNewsImpact,
  loadRumorVerifier,
  loadSectorGraph,
  loadMorningBriefing,
  loadTrackRecordCard,
});

  await initAuth();
  await loadPresets();
  await loadDefaults();
  await loadStrategyMeta();
  applyEnvDefaults(true);
  applyPreset('standard');
  updateHeroIdentity();
  updateHeroChips();
  switchTab('progress');
  loadWatchlist();
  loadKline();
  updateWorkbenchEmptyState();
  resumeActiveJob();
  connectWS();
  setupScrollListener();
  initTableEnhancer();
  switchView(savedView());
  await handleReportDeepLink();
  window.addEventListener('hashchange', handleReportDeepLink);
})();
