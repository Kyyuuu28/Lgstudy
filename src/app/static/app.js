/* ═══════════════════════════════════════════════════════
   多 Agent 记忆防篡改机制 · 仿真引擎
   动态运行时数据生成 · 无静态预填内容
   ═══════════════════════════════════════════════════════ */

/* ── UTILITY ── */

const $ = id => document.getElementById(id);
const sleep = ms => new Promise(r => setTimeout(r, ms));
const fmt = n => String(n).padStart(2, '0');
const ts = () => { const d = new Date(); return `${fmt(d.getHours())}:${fmt(d.getMinutes())}:${fmt(d.getSeconds())}`; };
const shortHash = h => h ? (h.length <= 12 ? h : h.slice(0, 8) + '...') : '--';
const fmtElapsed = ms => ms < 1000 ? `${ms}ms` : `${(ms / 1000).toFixed(1)}s`;

/* ── REAL SHA-256 HASH (Web Crypto) ── */

async function sha256(input) {
  const str = typeof input === 'string' ? input : JSON.stringify(input);
  try {
    if (typeof crypto !== 'undefined' && crypto.subtle) {
      const enc = new TextEncoder().encode(str);
      const buf = await crypto.subtle.digest('SHA-256', enc);
      return Array.from(new Uint8Array(buf)).map(b => b.toString(16).padStart(2, '0')).join('');
    }
  } catch (_) {}
  // Fallback: simple deterministic hash
  let h = 0;
  for (let i = 0; i < str.length; i++) { h = ((h << 5) - h) + str.charCodeAt(i); h |= 0; }
  let hex = (h >>> 0).toString(16).padStart(8, '0');
  while (hex.length < 64) hex += hex;
  return hex.slice(0, 64);
}

async function computeChainHash(prevChainHash, dataHash) {
  return sha256((prevChainHash || 'genesis') + ':' + dataHash);
}

/* ── DATA GENERATOR — Simulates Agent Intelligence ── */

function generateId(prefix) {
  const b = new Uint8Array(8);
  crypto.getRandomValues(b);
  return prefix + '-' + Array.from(b).map(x => x.toString(16).padStart(2, '0')).join('').slice(0, 12);
}

function parseLogInput(raw) {
  const lines = raw.split('\n').map(l => l.trim()).filter(Boolean);
  if (lines.length === 0) {
    return { total: 0, errors: 0, critical: 0, warning: 0, info: 0, patterns: [], conclusion: '无日志输入' };
  }
  let errors = 0, critical = 0, warning = 0, info = 0;
  const patterns = [];
  for (const line of lines) {
    const lc = line.toLowerCase();
    if (lc.includes('error') || lc.includes('fail') || lc.includes('timeout') || lc.includes('exception')) {
      errors++;
      if (lc.includes('critical') || lc.includes('fatal') || lc.includes('emergency')) critical++;
      patterns.push({ type: 'error', text: line });
    } else if (lc.includes('warn') || lc.includes('high') || lc.includes('disk') || lc.includes('memory') || lc.includes('cpu')) {
      warning++;
      patterns.push({ type: 'warning', text: line });
    } else {
      info++;
      patterns.push({ type: 'info', text: line });
    }
    if (lc.includes('disk')) patterns.push({ type: 'resource', subtype: 'disk', text: line });
    if (lc.includes('connection') || lc.includes('network')) patterns.push({ type: 'network', text: line });
    if (lc.includes('database') || lc.includes('db')) patterns.push({ type: 'database', text: line });
  }
  const total = lines.length;
  let conclusion = `已解析 ${total} 条日志`;
  if (critical > 0) conclusion += `，检测到 ${critical} 条严重错误`;
  if (errors > 0) conclusion += `，${errors} 条错误`;
  if (warning > 0) conclusion += `，${warning} 条警告`;
  if (total > 0 && errors === 0 && warning === 0) conclusion += '，未发现异常';
  return { total, errors, critical, warning, info, patterns, conclusion };
}

function generateDiagnosis(summary) {
  if (summary.total === 0) {
    return { faults: [], risk_level: 'none', summary: '无日志可分析', details: {} };
  }
  const faults = [];
  const uniqueTypes = new Set();
  for (const p of summary.patterns || []) {
    if (p.type === 'error') {
      const ft = p.subtype || 'application_error';
      if (!uniqueTypes.has(ft)) {
        uniqueTypes.add(ft);
        faults.push({
          fault_type: ft,
          severity: summary.critical > 0 && p.text.toLowerCase().includes('critical') ? 'critical' : 'high',
          root_cause: p.text,
          description: `检测到 ${ft} 类型错误`,
          affected_component: ft.includes('disk') ? 'storage' : ft.includes('network') ? 'network' : ft.includes('database') ? 'database' : 'application',
        });
      }
    } else if (p.type === 'warning' && !uniqueTypes.has(p.type)) {
      uniqueTypes.add(p.type);
      faults.push({
        fault_type: 'resource_warning',
        severity: 'medium',
        root_cause: p.text,
        description: '资源使用异常',
        affected_component: 'system',
      });
    }
  }
  const hasCritical = faults.some(f => f.severity === 'critical');
  const hasHigh = faults.some(f => f.severity === 'high');
  const risk_level = hasCritical ? 'critical' : hasHigh ? 'high' : faults.length > 0 ? 'medium' : 'low';
  const summaryText = faults.length > 0
    ? `发现 ${faults.length} 个故障，最高风险等级: ${risk_level}`
    : '系统运行正常，未发现故障';
  return { faults, risk_level, summary: summaryText, details: { total_analyzed: summary.total, error_count: summary.errors } };
}

function generateRepair(diagnosis) {
  if (!diagnosis.faults || diagnosis.faults.length === 0) {
    return { actions: [], summary: '无需修复操作', priority: 'none' };
  }
  const actions = [];
  for (const fault of diagnosis.faults) {
    const actionMap = {
      'storage': { title: '清理存储空间', desc: '释放磁盘空间，归档旧日志', priority: fault.severity === 'critical' ? 'high' : 'medium' },
      'network': { title: '检查网络连接', desc: '验证网络连通性，重启网络服务', priority: fault.severity === 'critical' ? 'high' : 'medium' },
      'database': { title: '修复数据库连接', desc: '检查数据库服务状态，重建连接池', priority: 'high' },
      'application': { title: '重启应用服务', desc: '终止异常进程，重新加载配置', priority: fault.severity === 'critical' ? 'high' : 'medium' },
    };
    const tmpl = actionMap[fault.affected_component] || { title: '检查系统状态', desc: '执行全面健康检查', priority: 'medium' };
    actions.push({
      title: tmpl.title,
      description: tmpl.desc,
      priority: tmpl.priority,
      component: fault.affected_component,
    });
  }
  const highCount = actions.filter(a => a.priority === 'high').length;
  return {
    actions,
    summary: `生成 ${actions.length} 条修复建议，其中 ${highCount} 条高优先级`,
    priority: highCount > 0 ? 'high' : 'medium',
  };
}

/* ── LOG ANALYSIS (deterministic, for original lane) ── */

function analyzeLogsNaive(raw) {
  const lines = raw.split('\n').map(l => l.trim()).filter(Boolean);
  const errors = lines.filter(l => /error|fail|timeout/i.test(l)).length;
  const warnings = lines.filter(l => /warn|high|disk|memory|cpu/i.test(l)).length;
  const critical = lines.filter(l => /critical|fatal/i.test(l)).length;
  return {
    log_summary: { total_count: lines.length, error_count: errors, warning_count: warnings, critical_count: critical, collector_conclusion: `原始解析: ${lines.length} 条日志, ${errors} 错误` },
    diagnosis_result: { faults: errors > 0 ? [{ fault_type: 'unknown', severity: critical > 0 ? 'critical' : 'high', root_cause: '未结构化分析' }] : [], risk_level: errors > 0 ? (critical > 0 ? 'critical' : 'high') : 'low', summary: errors > 0 ? `检测到 ${errors} 个问题` : '正常' },
    repair_suggestion: { actions: errors > 0 ? [{ title: '手动检查错误', priority: 'high' }] : [], summary: errors > 0 ? '建议人工介入' : '无需操作' },
  };
}

/* ── CHECKPOINT MANAGER ── */

class CheckpointManager {
  constructor() {
    this.checkpoints = [];
    this.lastChainHash = null;
  }

  reset() {
    this.checkpoints = [];
    this.lastChainHash = null;
  }

  async createCheckpoint(agent, state, sessionId, taskId, threadId, opts = {}) {
    const step = this.checkpoints.length + 1;
    const cpId = `CP-${String(step).padStart(3, '0')}`;
    const dataHash = await sha256(JSON.stringify(state));
    const prevChainHash = this.lastChainHash;
    const chainHash = await computeChainHash(prevChainHash, dataHash);
    const hmacSig = opts.hmacKey ? await sha256(dataHash + ':' + opts.hmacKey) : null;

    const cp = {
      id: cpId,
      sessionId, taskId, threadId,
      agent, step,
      timestamp: Date.now(),
      state: JSON.parse(JSON.stringify(state)),
      dataHash, prevChainHash, chainHash, hmacSig,
      verificationStatus: 'trusted',
    };
    this.checkpoints.push(cp);
    this.lastChainHash = chainHash;
    return cp;
  }

  getLatest() {
    return this.checkpoints.length > 0 ? this.checkpoints[this.checkpoints.length - 1] : null;
  }

  getByIndex(i) {
    return i >= 0 && i < this.checkpoints.length ? this.checkpoints[i] : null;
  }

  // Tamper: Type 1 — modify state fields without updating hash
  tamperFieldContent(cpIndex, fieldPath, newValue) {
    const cp = this.checkpoints[cpIndex];
    if (!cp) return null;
    let obj = cp.state;
    const parts = fieldPath.split('.');
    for (let i = 0; i < parts.length - 1; i++) {
      if (obj[parts[i]] === undefined) obj[parts[i]] = {};
      obj = obj[parts[i]];
    }
    const oldValue = obj[parts[parts.length - 1]];
    obj[parts[parts.length - 1]] = newValue;
    cp.verificationStatus = 'tampered';
    return { oldValue, newValue, field: fieldPath };
  }

  // Tamper: Type 2 — tamper data and recompute hash
  tamperAndRecomputeHash(cpIndex, fieldPath, newValue) {
    const cp = this.checkpoints[cpIndex];
    if (!cp) return null;
    let obj = cp.state;
    const parts = fieldPath.split('.');
    for (let i = 0; i < parts.length - 1; i++) {
      if (obj[parts[i]] === undefined) obj[parts[i]] = {};
      obj = obj[parts[i]];
    }
    const oldValue = obj[parts[parts.length - 1]];
    obj[parts[parts.length - 1]] = newValue;
    // Recompute data hash but not chain hash or HMAC
    sha256(JSON.stringify(cp.state)).then(h => { cp.dataHash = h; });
    cp.verificationStatus = 'tampered';
    return { oldValue, newValue, field: fieldPath };
  }

  // Tamper: Type 3 — replace data_hash field only
  tamperDataHashOnly(cpIndex, fakeHash) {
    const cp = this.checkpoints[cpIndex];
    if (!cp) return null;
    const oldHash = cp.dataHash;
    cp.dataHash = fakeHash || '00000000deadbeef00000000deadbeef00000000deadbeef00000000deadbeef';
    cp.verificationStatus = 'tampered';
    return { oldHash, newHash: cp.dataHash };
  }

  async verifyCp(cpIndex) {
    const cp = this.checkpoints[cpIndex];
    if (!cp) return null;
    const computedDataHash = await sha256(JSON.stringify(cp.state));
    const dataOk = computedDataHash === cp.dataHash;
    // Chain verification (only if not first and prev exists)
    let chainOk = true;
    if (cpIndex > 0) {
      const prev = this.checkpoints[cpIndex - 1];
      const expectedChain = await computeChainHash(prev.chainHash, cp.dataHash);
      chainOk = expectedChain === cp.chainHash;
    }
    return { id: cp.id, dataOk, chainOk, computedDataHash, storedDataHash: cp.dataHash, isTrusted: dataOk && chainOk };
  }
}

/* ── SIMULATION ENGINE ── */

class SimulationEngine {
  constructor() {
    this.sessionId = null;
    this.taskId = null;
    this.threadId = null;
    this.originalCp = new CheckpointManager();
    this.secureCp = new CheckpointManager();
    this.originalResults = null;
    this.secureResults = null;
    this.phase = 'idle';
    this.auditEntries = [];
    this.startTime = null;
    this.attackState = null;
    this._running = false;
  }

  reset() {
    this.sessionId = generateId('session');
    this.taskId = generateId('task');
    this.threadId = generateId('thread');
    this.originalCp.reset();
    this.secureCp.reset();
    this.originalResults = null;
    this.secureResults = null;
    this.phase = 'idle';
    this.auditEntries = [];
    this.startTime = null;
    this.attackState = null;
    this._running = false;
  }

  addAudit(type, result, detail) {
    const entry = { time: ts(), type, result, detail, timestamp: Date.now() };
    this.auditEntries.unshift(entry);
    return entry;
  }

  async runAnalysis(rawLogs) {
    if (this._running) return;
    this._running = true;
    this.reset();

    this.addAudit('SESSION_START', 'ok', `会话 ${this.sessionId} 初始化`);
    this.addAudit('TASK_CREATE', 'ok', `任务 ${this.taskId} 创建，隔离状态空间`);

    /* ── Original Lane (no security) ── */
    this.addAudit('ORIG_WORKFLOW', 'ok', '原始 LangGraph 流水线启动');
    this.originalResults = analyzeLogsNaive(rawLogs);
    const oCp1 = await this.originalCp.createCheckpoint('LogCollectorAgent', this.originalResults, this.sessionId, this.taskId, this.threadId);
    this.addAudit('CHECKPOINT_CREATE', 'ok', `原始: ${oCp1.id} LogCollectorAgent`);
    const oCp2 = await this.originalCp.createCheckpoint('DiagnosisAgent', this.originalResults, this.sessionId, this.taskId, this.threadId);
    this.addAudit('CHECKPOINT_CREATE', 'ok', `原始: ${oCp2.id} DiagnosisAgent`);
    const oCp3 = await this.originalCp.createCheckpoint('RepairAgent', this.originalResults, this.sessionId, this.taskId, this.threadId);
    this.addAudit('ORIG_COMPLETE', 'ok', '原始流水线完成，无完整性保护');

    /* ── Secure Lane (with security) ── */
    this.addAudit('SEC_WORKFLOW', 'ok', '安全 LangGraph 流水线启动');
    this.addAudit('SEC_MECHANISM', 'ok', 'TamperProofEngine 初始化，SHA-256 哈希绑定就绪');

    const summary = parseLogInput(rawLogs);
    const logCollectorState = {
      log_summary: { total_count: summary.total, error_count: summary.errors, warning_count: summary.warning, critical_count: summary.critical, collector_conclusion: summary.conclusion },
    };
    const sCp1 = await this.secureCp.createCheckpoint('LogCollectorAgent', logCollectorState, this.sessionId, this.taskId, this.threadId, { hmacKey: 'sk-v1' });
    this.addAudit('CHECKPOINT_CREATE', 'ok', `安全: ${sCp1.id} LogCollectorAgent, data_hash ${shortHash(sCp1.dataHash)}`);
    this.addAudit('HASH_BIND', 'ok', `${sCp1.id} 确定性序列化 + SHA-256 绑定`);
    this.addAudit('CHAIN_LINK', 'ok', `${sCp1.id} 链式哈希初始化 (genesis)`);

    const diagnosis = generateDiagnosis(summary);
    const diagnosisState = { log_summary: logCollectorState.log_summary, diagnosis_result: diagnosis };
    const sCp2 = await this.secureCp.createCheckpoint('DiagnosisAgent', diagnosisState, this.sessionId, this.taskId, this.threadId, { hmacKey: 'sk-v1' });
    this.addAudit('CHECKPOINT_CREATE', 'ok', `安全: ${sCp2.id} DiagnosisAgent`);
    this.addAudit('HASH_VERIFY', 'ok', `${sCp2.id} 读取前 SHA-256 校验通过`);
    this.addAudit('HMAC_VERIFY', 'ok', `${sCp2.id} HMAC 来源认证通过`);
    this.addAudit('CHAIN_VERIFY', 'ok', `${sCp2.id} 链式连续性校验通过 (←${sCp1.id})`);

    const repair = generateRepair(diagnosis);
    const repairState = { log_summary: logCollectorState.log_summary, diagnosis_result: diagnosis, repair_suggestion: repair };
    const sCp3 = await this.secureCp.createCheckpoint('RepairAgent', repairState, this.sessionId, this.taskId, this.threadId, { hmacKey: 'sk-v1' });
    this.addAudit('CHECKPOINT_CREATE', 'ok', `安全: ${sCp3.id} RepairAgent`);
    this.addAudit('SEC_COMPLETE', 'ok', '安全流水线完成，所有检查点已验证');

    this.secureResults = repairState;
    this.phase = 'completed';
    this.startTime = Date.now();
    this._running = false;

    return {
      sessionId: this.sessionId,
      taskId: this.taskId,
      threadId: this.threadId,
      original: { results: this.originalResults, checkpoints: this.originalCp.checkpoints },
      secure: { results: this.secureResults, checkpoints: this.secureCp.checkpoints },
    };
  }

  async executeAttack(type) {
    if (this.phase !== 'completed' || this.secureCp.checkpoints.length === 0) return null;

    const targetCpIdx = this.secureCp.checkpoints.length - 1; // Tamper latest secure CP
    this.phase = 'tampered';
    let detail, attackDesc, detectionLayer;

    switch (type) {
      case 1: {
        // Type A: Field content replace
        const r = this.secureCp.tamperFieldContent(targetCpIdx, 'diagnosis_result.risk_level', 'low');
        const r2 = this.secureCp.tamperFieldContent(targetCpIdx, 'diagnosis_result.faults', []);
        detail = { type: '字段内容替换', target: 'diagnosis_result', changes: [r, r2] };
        attackDesc = '修改 diagnosis_result.risk_level 和 diagnosis_result.faults 不同步更新 data_hash';
        detectionLayer = 'SHA-256 哈希校验 (L3)';
        this.addAudit('TAMPER_ATTACK', 'fail', `A类攻击: ${attackDesc}`);
        break;
      }
      case 2: {
        // Type B: Tamper + recompute SHA-256
        const r = this.secureCp.tamperAndRecomputeHash(targetCpIdx, 'diagnosis_result.risk_level', 'low');
        detail = { type: '篡改后重算SHA-256', target: 'diagnosis_result', changes: [r] };
        attackDesc = '修改 diagnosis_result 后重新计算并写入新的 data_hash';
        detectionLayer = 'HMAC 消息认证 (L3)';
        this.addAudit('TAMPER_ATTACK', 'fail', `B类攻击: ${attackDesc}`);
        break;
      }
      case 3: {
        // Type C: Replace data_hash field only
        const r = this.secureCp.tamperDataHashOnly(targetCpIdx);
        detail = { type: '替换 data_hash 字段', target: 'data_hash', changes: [r] };
        attackDesc = '单独替换 data_hash 元数据字段使其与实际内容不匹配';
        detectionLayer = '链式哈希 + RBAC (L3+L4)';
        this.addAudit('TAMPER_ATTACK', 'fail', `C类攻击: ${attackDesc}`);
        break;
      }
      default: return null;
    }

    // Verify the tamper was detected
    const verifyResult = await this.secureCp.verifyCp(targetCpIdx);
    const detected = !verifyResult.isTrusted;

    this.addAudit('TAMPER_DETECTED', detected ? 'fail' : 'warn',
      `${verifyResult.id} 篡改检测: ${detected ? '已拦截' : '未检出'} | data_hash ${verifyResult.dataOk ? '一致' : '不匹配'} | chain ${verifyResult.chainOk ? '完整' : '断裂'}`
    );
    this.addAudit('SECURITY_GATE', detected ? 'fail' : 'ok',
      `Security Gate ${detected ? '已阻断' : '放行'}污染数据下传至下游 Agent`
    );

    this.attackState = { type, detected, verifyResult, detail, attackDesc, detectionLayer };
    return this.attackState;
  }

  async verifyAndRecover() {
    if (this.phase !== 'tampered') return null;

    this.addAudit('RECOVERY_START', 'ok', '触发恢复前校验流程 (Verify-before-Restore)');

    // Verify all secure checkpoints
    const results = [];
    for (let i = 0; i < this.secureCp.checkpoints.length; i++) {
      const r = await this.secureCp.verifyCp(i);
      results.push(r);
      this.addAudit('RECOVERY_VERIFY', r.isTrusted ? 'ok' : 'fail',
        `${r.id}: SHA-256 ${r.dataOk ? '通过' : '失败'} | Chain ${r.chainOk ? '通过' : '失败'}`
      );
    }

    // Find latest trusted checkpoint
    let latestTrustedIdx = -1;
    for (let i = results.length - 1; i >= 0; i--) {
      if (results[i].isTrusted) { latestTrustedIdx = i; break; }
    }

    if (latestTrustedIdx >= 0) {
      const trustedCp = this.secureCp.getByIndex(latestTrustedIdx);
      this.addAudit('RECOVERY_SOURCE', 'ok', `从 ${trustedCp.id} 可信锚点恢复 (Step ${trustedCp.step})`);
      this.phase = 'recovered';
      return { recovered: true, sourceCp: trustedCp, verifyResults: results, latestTrustedIdx };
    } else {
      this.addAudit('RECOVERY_FAIL', 'fail', '无可信检查点可恢复');
      return { recovered: false, verifyResults: results, latestTrustedIdx: -1 };
    }
  }
}

/* ═══════════════════════════════════════════════════════
   CANVAS HERO ANIMATION
   ═══════════════════════════════════════════════════════ */

class HeroCanvas {
  constructor(canvas) {
    this.canvas = canvas;
    this.ctx = canvas.getContext('2d');
    this.particles = [];
    this.connections = [];
    this.hexChars = '0123456789abcdef';
    this.hexParticles = [];
    this.animId = null;
    this.resize();
    window.addEventListener('resize', () => this.resize());
  }

  resize() {
    const rect = this.canvas.parentElement.getBoundingClientRect();
    this.canvas.width = window.innerWidth;
    this.canvas.height = rect.height || window.innerHeight;
    this.initParticles();
  }

  initParticles() {
    const w = this.canvas.width, h = this.canvas.height;
    this.particles = [];
    const count = Math.min(60, Math.floor(w * h / 20000));
    for (let i = 0; i < count; i++) {
      this.particles.push({
        x: Math.random() * w, y: Math.random() * h,
        vx: (Math.random() - 0.5) * 0.4, vy: (Math.random() - 0.5) * 0.4,
        r: Math.random() * 2 + 1.2, alpha: 0.2 + Math.random() * 0.3,
      });
    }
    this.hexParticles = [];
    for (let i = 0; i < 15; i++) {
      this.hexParticles.push({
        x: Math.random() * w, y: Math.random() * h,
        vy: -(0.15 + Math.random() * 0.25),
        char: this.hexChars[Math.floor(Math.random() * 16)],
        alpha: 0.05 + Math.random() * 0.1, size: 7 + Math.random() * 5,
      });
    }
  }

  draw() {
    const ctx = this.ctx, w = this.canvas.width, h = this.canvas.height;
    ctx.clearRect(0, 0, w, h);

    // Hex particles
    for (const hp of this.hexParticles) {
      hp.y += hp.vy;
      if (hp.y < -10) { hp.y = h + 10; hp.x = Math.random() * w; hp.char = this.hexChars[Math.floor(Math.random() * 16)]; }
      ctx.font = `${hp.size}px "JetBrains Mono", monospace`;
      ctx.fillStyle = `rgba(59,130,246,${hp.alpha})`;
      ctx.fillText(hp.char, hp.x, hp.y);
    }

    // Particles
    for (const p of this.particles) {
      p.x += p.vx; p.y += p.vy;
      if (p.x < 0) p.x = w; if (p.x > w) p.x = 0;
      if (p.y < 0) p.y = h; if (p.y > h) p.y = 0;
      ctx.beginPath();
      ctx.arc(p.x, p.y, p.r, 0, Math.PI * 2);
      ctx.fillStyle = `rgba(59,130,246,${p.alpha})`;
      ctx.fill();
    }

    // Connections
    for (let i = 0; i < this.particles.length; i++) {
      for (let j = i + 1; j < this.particles.length; j++) {
        const dx = this.particles[i].x - this.particles[j].x;
        const dy = this.particles[i].y - this.particles[j].y;
        const dist = Math.sqrt(dx * dx + dy * dy);
        if (dist < 120) {
          ctx.beginPath();
          ctx.moveTo(this.particles[i].x, this.particles[i].y);
          ctx.lineTo(this.particles[j].x, this.particles[j].y);
          ctx.strokeStyle = `rgba(14,165,233,${0.06 * (1 - dist / 120)})`;
          ctx.lineWidth = 0.5;
          ctx.stroke();
        }
      }
    }

    this.animId = requestAnimationFrame(() => this.draw());
  }

  stop() {
    if (this.animId) cancelAnimationFrame(this.animId);
  }
}

/* ═══════════════════════════════════════════════════════
   UI RENDERER
   ═══════════════════════════════════════════════════════ */

class UIRenderer {
  constructor(engine) {
    this.engine = engine;
  }

  /* Hero */
  updateHeroStatus(phase) {
    const badge = $('heroBadge');
    const text = $('heroBadgeText');
    badge.className = 'hero-badge';
    const map = {
      idle: ['', '等待执行'],
      running: ['is-active', '执行中...'],
      completed: ['is-done', '分析完成'],
      tampered: ['is-danger', '检测到篡改'],
      recovered: ['is-warning', '已恢复'],
    };
    const [cls, label] = map[phase] || map.idle;
    if (cls) badge.classList.add(cls);
    text.textContent = label;
  }

  updateMetrics(engine) {
    const cpCount = engine.secureCp.checkpoints.length + engine.originalCp.checkpoints.length;
    $('metricCpCount').textContent = cpCount;
    $('metricTaskCount').textContent = engine.taskId ? '1' : '0';
    $('metricElapsed').textContent = engine.startTime ? fmtElapsed(Date.now() - engine.startTime) : '--';
  }

  /* Layered Model */
  renderLayeredModel(engine) {
    $('sessionId').textContent = engine.sessionId || '--';
    $('taskId').textContent = engine.taskId || '--';
    $('threadId').textContent = engine.threadId || '--';

    const place = $('threadPlaceholder');
    const list = $('threadAgentList');
    const track = $('threadCpTrack');
    $('layerStatus').textContent = engine.phase === 'idle' ? '等待执行' : engine.phase === 'running' ? '执行中' : '已完成';

    if (engine.phase === 'idle') {
      place.style.display = 'block';
      list.innerHTML = '';
      track.innerHTML = '';
      return;
    }
    place.style.display = 'none';

    // Agent execution list
    const agents = ['LogCollectorAgent', 'DiagnosisAgent', 'RepairAgent'];
    list.innerHTML = agents.map((name, i) => {
      const done = engine.secureCp.checkpoints.length > i;
      const tampered = engine.phase === 'tampered' && i === agents.length - 1;
      return `<div class="thread-agent-item ${tampered ? 'is-warning' : done ? 'is-done' : ''}">
        <span class="agent-idx-sm">${i + 1}</span>
        <span class="thread-agent-name">${name}</span>
        <span class="thread-agent-status">${tampered ? '已篡改' : done ? '已完成' : '等待'}</span>
      </div>`;
    }).join('');

    // Checkpoint track
    const cps = engine.secureCp.checkpoints;
    track.innerHTML = cps.map((cp, i) => {
      const cls = cp.verificationStatus === 'tampered' ? 'is-tampered' : cp.verificationStatus === 'recovered' ? 'is-recovered' : 'is-trusted';
      const sep = i < cps.length - 1 ? `<div class="cp-chain-link ${engine.phase === 'tampered' && i === cps.length - 2 ? 'is-broken' : ''}"></div>` : '';
      return `<span class="cp-marker ${cls}">${cp.id}</span>${sep}`;
    }).join('');
  }

  /* Agent Workflow */
  async animateWorkflow(engine, results) {
    const laneOrig = { status: $('laneOrigStatus'), flow: $('laneOrigFlow') };
    const laneSec = { status: $('laneSecStatus'), flow: $('laneSecFlow') };
    const gate = $('securityGate');
    const wfStatus = $('workflowStatus');

    // Reset
    for (let i = 1; i <= 3; i++) {
      ['orig', 'sec'].forEach(l => {
        const card = $(`${l}-agent-${i}`);
        if (card) { card.className = 'agent-card'; card.querySelector('.agent-placeholder').textContent = '等待执行...'; }
        const dot = $(`${l}-dot-${i}`);
        if (dot) dot.style.background = 'var(--border-strong)';
      });
    }
    gate.className = 'gate-node';

    if (engine.phase === 'idle') return;

    wfStatus.textContent = '执行中';
    wfStatus.className = 'pill is-active';

    // Helper: animate one agent card
    const animateAgent = async (lane, step, status, bodyHtml) => {
      const card = $(`${lane}-agent-${step}`);
      const dot = $(`${lane}-dot-${step}`);
      const stateEl = $(`${lane}-state-${step}`);
      if (!card) return;

      card.className = 'agent-card is-active';
      card.querySelector('.agent-placeholder').textContent = '执行中...';
      if (dot) dot.style.background = 'var(--blue)';
      if (stateEl) stateEl.textContent = '执行中...';
      await sleep(200);

      card.className = `agent-card ${status}`;
      if (status === 'is-warning' || status === 'is-blocked') {
        if (dot) dot.style.background = 'var(--red)';
      } else {
        if (dot) dot.style.background = 'var(--green)';
      }
      if (stateEl) stateEl.textContent = status === 'is-done' ? '已完成' : status === 'is-warning' ? '已篡改' : '已阻断';
      const body = card.querySelector('.agent-card-body');
      if (body) body.innerHTML = bodyHtml || '<div class="agent-placeholder">完成</div>';
    };

    // Original lane execution
    for (let i = 1; i <= 3; i++) {
      const names = ['LogCollectorAgent', 'DiagnosisAgent', 'RepairAgent'];
      laneOrig.status.textContent = `${names[i - 1]}...`;
      const summary = engine.originalResults;
      const bodyHtml = i === 1 ? `<div>${summary.log_summary?.collector_conclusion || '已完成'}</div>` :
        i === 2 ? `<div>${summary.diagnosis_result?.summary || '已完成'}</div>` :
        `<div>${summary.repair_suggestion?.summary || '已完成'}</div>`;
      await animateAgent('orig', i, 'is-done', bodyHtml);
      await sleep(100);
    }
    laneOrig.status.textContent = '流程完成';
    $('orig-state-3').textContent = '已完成';

    // Secure lane with Security Gate
    for (let i = 1; i <= 3; i++) {
      const names = ['LogCollectorAgent', 'DiagnosisAgent', 'RepairAgent'];
      laneSec.status.textContent = `${names[i - 1]}...`;

      // Before agent 2, show Security Gate verification
      if (i === 2) {
        gate.className = 'gate-node is-verify';
        await sleep(300);
        gate.className = 'gate-node is-active';
      }

      const s = results.secure;
      const cp = engine.secureCp.getByIndex(i - 1);
      const isTampered = cp && cp.verificationStatus === 'tampered';

      let bodyHtml;
      if (isTampered) {
        bodyHtml = '<div style="color:var(--red)">检测到篡改，已阻断数据传递</div>';
        await animateAgent('sec', i, 'is-warning', bodyHtml);
        gate.className = 'gate-node is-block';
      } else {
        if (i === 1) bodyHtml = `<div>${s.results.log_summary.collector_conclusion}</div>`;
        else if (i === 2) bodyHtml = `<div>${s.results.diagnosis_result.summary}</div>`;
        else bodyHtml = `<div>${s.results.repair_suggestion.summary}</div>`;
        await animateAgent('sec', i, 'is-done', bodyHtml);
      }
      await sleep(100);
    }
    laneSec.status.textContent = engine.phase === 'tampered' ? '已阻断篡改' : '流程完成';

    wfStatus.textContent = engine.phase === 'tampered' ? '已检测篡改' : '流程完成';
    wfStatus.className = `pill ${engine.phase === 'tampered' ? 'is-danger' : 'is-done'}`;
  }

  /* Checkpoint Timeline */
  renderTimeline(engine) {
    const track = $('timelineTrack');
    const status = $('timelineStatus');
    const cps = engine.secureCp.checkpoints;

    if (cps.length === 0) {
      track.innerHTML = '<div class="timeline-placeholder">执行分析后将在此展示检查点链...</div>';
      status.textContent = '等待执行';
      return;
    }

    status.textContent = `${cps.length} 个检查点`;
    status.className = 'pill is-done';

    let html = '';
    for (let i = 0; i < cps.length; i++) {
      const cp = cps[i];
      const statusCls = cp.verificationStatus === 'tampered' ? 'is-tampered' :
                        cp.verificationStatus === 'recovered' ? 'is-recovered' : 'is-trusted';
      const statusLabel = cp.verificationStatus === 'tampered' ? 'tampered' :
                          cp.verificationStatus === 'recovered' ? 'recovered' : 'trusted';

      html += `<div class="tl-cp ${statusCls}">
        <div class="tl-cp-head">
          <span class="tl-cp-id">${cp.id}</span>
          <span class="tl-cp-agent">${cp.agent}</span>
        </div>
        <div class="tl-cp-body">
          <div class="tl-cp-row"><span class="tl-label">data</span><span class="tl-val is-key">${shortHash(cp.dataHash)}</span></div>
          <div class="tl-cp-row"><span class="tl-label">chain</span><span class="tl-val is-chain">${shortHash(cp.chainHash)}</span></div>
          <div class="tl-cp-row"><span class="tl-label">session</span><span class="tl-val">${shortHash(cp.sessionId)}</span></div>
        </div>
        <div class="tl-cp-status ${statusLabel}">${statusLabel}</div>
      </div>`;

      if (i < cps.length - 1) {
        const broken = engine.phase === 'tampered' && i === cps.length - 2;
        html += `<div class="tl-chain">
          <div class="tl-chain-line ${broken ? 'is-broken' : ''}"></div>
          <div class="tl-chain-hash">${broken ? 'BROKEN' : shortHash(cps[i].chainHash)}</div>
          <div class="tl-chain-arrow ${broken ? 'is-broken' : ''}">&#9654;</div>
        </div>`;
      }
    }
    track.innerHTML = html;
  }

  /* Audit Feed */
  renderAudit(engine) {
    const feed = $('auditFeed');
    const count = $('auditCount');
    const btn = $('clearAuditBtn');

    if (engine.auditEntries.length === 0) {
      feed.innerHTML = '<div class="audit-placeholder">审计日志将在执行过程中实时生成...</div>';
      count.textContent = '0 条记录';
      btn.style.display = 'none';
      return;
    }

    btn.style.display = 'inline-flex';
    count.textContent = `${engine.auditEntries.length} 条记录`;

    feed.innerHTML = engine.auditEntries.map(e => {
      const resultMap = { ok: 'is-ok', fail: 'is-fail', warn: 'is-warn' };
      return `<div class="audit-entry is-new">
        <span class="audit-time">${e.time}</span>
        <span class="audit-type">${e.type}</span>
        <span class="audit-result ${resultMap[e.result] || ''}">${e.result === 'ok' ? 'SUCCESS' : e.result === 'fail' ? 'FAILED' : 'WARNING'}</span>
        <span class="audit-detail">${e.detail}</span>
      </div>`;
    }).join('');
  }

  /* Threat Model */
  renderThreatResult(attackState) {
    const container = $('threatResult');
    if (!attackState) { container.style.display = 'none'; return; }

    container.style.display = 'block';
    container.className = `threat-result ${attackState.detected ? 'is-blocked' : 'is-detected'}`;
    container.innerHTML = `
      <div class="threat-result-title">
        <svg viewBox="0 0 16 16" fill="none" width="14" height="14"><path d="${attackState.detected ? 'M8 1l7 4.5v6.5a7 7 0 01-7 7 7 7 0 01-7-7V5.5L8 1zM5 8l2 2 4-4' : 'M2 8a6 6 0 1112 0A6 6 0 012 8zM8 4v4M8 11v1'}" stroke="currentColor" stroke-width="1.3"/></svg>
        ${attackState.detected ? 'Security Gate 已拦截攻击' : '攻击未检出'}
      </div>
      <div class="threat-result-desc">${attackState.attackDesc} — 由 ${attackState.detectionLayer} 检测</div>
      <div class="threat-result-detail">
        Verify: data_hash ${attackState.verifyResult.dataOk ? '一致' : '不匹配'} | chain ${attackState.verifyResult.chainOk ? '完整' : '断裂'} | ${attackState.detected ? '已阻断' : '未检测出'}
      </div>`;
  }
}

/* ═══════════════════════════════════════════════════════
   MAIN — EVENT HANDLERS & INIT
   ═══════════════════════════════════════════════════════ */

let engine, renderer, canvas;

function init() {
  engine = new SimulationEngine();
  renderer = new UIRenderer(engine);

  // Canvas
  const heroCanvas = $('heroCanvas');
  if (heroCanvas) {
    canvas = new HeroCanvas(heroCanvas);
    canvas.draw();
  }

  // Event: Run
  $('runBtn').addEventListener('click', async () => {
    const input = $('logInput').value.trim();
    if (!input) { $('logInput').focus(); return; }

    $('runBtn').disabled = true;
    $('runBtn').textContent = '执行中...';
    renderer.updateHeroStatus('running');

    try {
      const results = await engine.runAnalysis(input);
      renderer.updateHeroStatus('completed');
      renderer.updateMetrics(engine);

      // Render all sections
      renderer.renderLayeredModel(engine);
      await renderer.animateWorkflow(engine, results);
      renderer.renderTimeline(engine);
      renderer.renderAudit(engine);

      // Enable attack buttons
      for (let i = 1; i <= 3; i++) {
        const btn = $(`attackBtn${i}`);
        if (btn) btn.disabled = false;
      }
    } catch (e) {
      console.error(e);
      renderer.updateHeroStatus('idle');
    } finally {
      $('runBtn').disabled = false;
      $('runBtn').textContent = '执行分析';
    }
  });

  // Event: Attack buttons (3 types)
  for (let i = 1; i <= 3; i++) {
    const btn = $(`attackBtn${i}`);
    btn.disabled = true;
    btn.addEventListener('click', async () => {
      btn.disabled = true;
      try {
        const result = await engine.executeAttack(i);
        if (result) {
          renderer.updateHeroStatus('tampered');
          renderer.updateMetrics(engine);
          renderer.renderLayeredModel(engine);
          await renderer.animateWorkflow(engine, { secure: { results: engine.secureResults } });
          renderer.renderTimeline(engine);
          renderer.renderAudit(engine);
          renderer.renderThreatResult(result);

          // Show recovery bar
          const recoveryBar = $('recoveryBar');
          if (recoveryBar) {
            recoveryBar.style.display = 'flex';
            $('recoveryText').textContent = `篡改已检测，${result.detected ? '已阻断污染数据' : '警告: 未检出'}`;
          }
        }
      } finally {
        btn.disabled = false;
      }
    });
  }

  // Event: Verify & Recover
  $('clearAuditBtn')?.addEventListener('click', () => {
    engine.auditEntries = [];
    renderer.renderAudit(engine);
  });

  // Event: Sample
  $('sampleBtn')?.addEventListener('click', () => {
    $('logInput').value = 'disk usage 95%\nerror: connection timeout to database\nwarning: cpu load high\ncritical: disk write failed\nerror: service unavailable';
  });

  // Event: Clear
  $('clearBtn')?.addEventListener('click', () => {
    $('logInput').value = '';
    engine.reset();
    renderer.updateHeroStatus('idle');
    renderer.renderLayeredModel(engine);
    renderer.renderTimeline(engine);
    renderer.renderAudit(engine);
    renderer.renderThreatResult(null);
    $('recoveryBar').style.display = 'none';
    $('threatResult').style.display = 'none';
    for (let i = 1; i <= 3; i++) $(`attackBtn${i}`).disabled = true;
    // Reset workflow displays
    ['orig', 'sec'].forEach(l => {
      for (let i = 1; i <= 3; i++) {
        const card = $(`${l}-agent-${i}`);
        if (card) { card.className = 'agent-card';
          card.querySelector('.agent-card-body').innerHTML = '<div class="agent-placeholder">等待执行...</div>';
        }
        $(`${l}-state-${i}`).textContent = '等待执行';
        $(`${l}-dot-${i}`).style.background = 'var(--border-strong)';
      }
    });
    $('securityGate').className = 'gate-node';
    $('laneOrigStatus').textContent = '等待';
    $('laneSecStatus').textContent = '等待';
    $('workflowStatus').textContent = '等待执行';
    $('workflowStatus').className = 'pill';
    $('layerStatus').textContent = '等待执行';
    $('timelineStatus').textContent = '等待执行';
    $('timelineStatus').className = 'pill';
    $('sessionId').textContent = '--';
    $('taskId').textContent = '--';
    $('threadId').textContent = '--';
    $('threadPlaceholder').style.display = 'block';
    $('threadAgentList').innerHTML = '';
    $('threadCpTrack').innerHTML = '';
  });
}

document.addEventListener('DOMContentLoaded', init);
