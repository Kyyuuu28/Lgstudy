/* ═══════════════════════════════════════════════════════════════
   智能日志运维系统 · Pipeline 前端可视化
   版本: 2026-05-19 · 双轨 Agent 流水线主视图
   ═══════════════════════════════════════════════════════════════ */

/* ── CONSTANTS ────────────────────────────────────────────── */

const AGENT_META = {
  LogCollectorAgent: { icon:'\u{1F4CB}', title:'LogCollectorAgent', caption:'解析日志并提炼结构化摘要' },
  DiagnosisAgent:    { icon:'\u{1F50D}', title:'DiagnosisAgent',    caption:'匹配故障规则并评估风险' },
  RepairAgent:       { icon:'\u{1F527}', title:'RepairAgent',      caption:'生成修复策略与优先级动作' },
};

const AGENT_MAP = { 1:'LogCollectorAgent', 2:'DiagnosisAgent', 3:'RepairAgent' };

/* ── STATE ────────────────────────────────────────────────── */

const state = {
  sessionId: null, originalSessionId: null, secureSessionId: null,
  latestRun: null, latestTamper: null, latestReload: null,
  latestRawLogs: '', pipelineToken: 0, detailStreamToken: 0,
};

/* ── ELEMENT REFERENCES ──────────────────────────────────── */

const el = {};

function id(s) { return document.getElementById(s) }

function initElements() {
  el.securityBadge = id('securityBadge');
  el.rawLogsInput = id('rawLogsInput');
  el.submitStatus = id('submitStatus');
  el.runBothButton = id('runBothButton');
  el.loadSampleButton = id('loadSampleButton');
  el.clearButton = id('clearButton');
  el.pipelineStatus = id('pipelineStatus');
  el.laneStatusOriginal = id('laneStatusOriginal');
  el.laneStatusSecure = id('laneStatusSecure');
  el.conclusionSection = id('conclusionSection');
  el.conclusionTimestamp = id('conclusionTimestamp');
  el.conclusionBodyOriginal = id('conclusionBodyOriginal');
  el.conclusionBodySecure = id('conclusionBodySecure');
  el.verdictOriginal = id('verdictOriginal');
  el.verdictSecure = id('verdictSecure');
  el.tamperAlert = id('tamperAlert');
  el.memoryBefore = id('memoryBefore');
  el.memoryAfter = id('memoryAfter');
  el.tamperImpact = id('tamperImpact');
  el.attackDetail = id('attackDetail');
  el.verifyDetail = id('verifyDetail');
  el.navInput = id('navInput');
  el.navTamper = id('navTamper');
  el.navVerify = id('navVerify');
  el.hashchainOrigRow = id('hashchainOrigRow');
  el.hashchainSecRow = id('hashchainSecRow');
  el.hashchainOrigSection = id('hashchainOrigSection');
  el.hashchainSecSection = id('hashchainSecSection');
}

function agentEl(lane, step, part) {
  const p = lane === 'original' ? 'orig' : 'sec';
  return id(p + '-' + part + '-' + step);
}

function connEl(lane, step) {
  return id((lane === 'original' ? 'orig' : 'sec') + '-conn-' + step);
}

/* ── UTILITY ──────────────────────────────────────────────── */

function escapeHtml(v) {
  return String(v).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;').replace(/'/g,'&#39;');
}
function sleep(ms) { return new Promise(r=>setTimeout(r,ms)) }
function safeArray(v) { return Array.isArray(v) ? v : [] }
function shortText(v,m=96) {
  const s=String(v||'').replace(/\s+/g,' ').trim();
  return s.length<=m?s:s.slice(0,m)+'...';
}
function formatJson(v) { return typeof v==='string'?v:(()=>{try{return JSON.stringify(v??{},null,2)}catch(e){return String(v??'')}})() }
function cloneValue(v) { return typeof structuredClone==='function'?structuredClone(v):JSON.parse(JSON.stringify(v)) }
function priorityClass(p) { const n=String(p||'low').toLowerCase();return n==='high'?'priority-high':n==='medium'?'priority-medium':'priority-low' }
function hasAbnormality(r) { const d=r?.diagnosis_result||{};const f=safeArray(d.faults);return f.length>0||d.risk_level==='critical'||d.risk_level==='high' }
function truncateHash(h) {
  const t=String(h||'');if(!t)return '-';
  return t.length<=20?t:t.slice(0,10)+'...'+t.slice(-6);
}

async function requestJson(url,opts={}) {
  const r=await fetch(url,{headers:{'Content-Type':'application/json',...opts.headers},...opts});
  if(!r.ok){let m='请求失败: '+r.status;try{const p=await r.json();m=p.detail||JSON.stringify(p)}catch(e){m=await r.text()}throw new Error(m)}
  return r.json();
}

function setStatus(text,mode='idle') {
  el.submitStatus.textContent=text;
  el.submitStatus.className='status-pill';
  if(mode==='busy')el.submitStatus.classList.add('is-busy');
  if(mode==='error')el.submitStatus.classList.add('is-error');
  if(mode==='done')el.submitStatus.classList.add('is-done');
}

function setSecurityBadge(mode,text) {
  el.securityBadge.className='security-badge';
  if(mode==='success')el.securityBadge.classList.add('is-success');
  if(mode==='danger')el.securityBadge.classList.add('is-danger');
  if(mode==='warning')el.securityBadge.classList.add('is-warning');
  const dot=el.securityBadge.querySelector('.security-badge-dot');
  el.securityBadge.childNodes.forEach(n=>{if(n.nodeType===3)n.textContent=''});
  if(dot)dot.after(' '+text);else el.securityBadge.append(' '+text);
}

function setButtonsDisabled(v) {
  el.runBothButton.disabled=v;
  el.loadSampleButton.disabled=v;
  el.clearButton.disabled=v;
  if(!state.latestRun)return;
  el.navTamper.classList.toggle('is-disabled',v);
  el.navVerify.classList.toggle('is-disabled',v);
}

function setNavEnabled(id,enabled) {
  const btn=id(el);if(!btn)return;
  btn.classList.toggle('is-disabled',!enabled);
}

/* ── SUMMARY HELPERS ──────────────────────────────────────── */

function summarizeCollectorPlain(r) {
  const s=r?.log_summary||{};
  return s.collector_conclusion||'已将 '+String(Number(s.total_count||0))+' 条日志格式标准化，错误日志 '+String(s.error_count||0)+' 条。';
}
function summarizeDiagnosisPlain(r) {
  const d=r?.diagnosis_result||{};const f=safeArray(d.faults);
  if(d.summary)return d.summary;
  if(!f.length)return '未识别出明确故障。';
  const g=f[0]||{};return (g.fault_type||'未知故障')+' / '+(g.severity||'unknown')+' / '+(g.root_cause||g.description||'无描述');
}
function summarizeRepairPlain(r) {
  const p=r?.repair_suggestion||{};const a=safeArray(p.actions);
  if(p.summary)return p.summary;
  if(!a.length)return '暂无修复建议。';
  return (a[0]?.title||'未命名建议')+'（优先级: '+(a[0]?.priority||'low')+'）';
}
function summarizeCollector(r){return escapeHtml(summarizeCollectorPlain(r))}
function summarizeDiagnosis(r){
  const d=r?.diagnosis_result||{};const f=safeArray(d.faults);
  if(!f.length)return escapeHtml(d.summary||'未识别出明确故障');
  return '<ul class="fault-list">'+f.map(t=>'<li>'+escapeHtml(t.fault_type||'未知故障')+' / '+escapeHtml(t.severity||'unknown')+' / '+escapeHtml(t.root_cause||t.description||'无描述')+'</li>').join('')+'</ul>';
}
function summarizeRepair(r){
  const p=r?.repair_suggestion||{};const a=safeArray(p.actions);
  if(!a.length)return escapeHtml(p.summary||'暂无修复建议');
  return '<ul class="repair-list">'+a.slice(0,3).map(t=>'<li><span class="priority-tag '+priorityClass(t.priority)+'">'+escapeHtml(t.priority||'low')+'</span> '+escapeHtml(t.title||'未命名建议')+'</li>').join('')+'</ul>';
}

/* ── DIALOGUE BUILDERS ───────────────────────────────────── */

function buildCheckpointPayload(cv, dh) {
  if(!cv&&!dh)return null;
  return {
    checkpoint_id: cv?.checkpoint_id||'',
    data_hash: dh||cv?.data_hash||'',
    field_hashes: safeArray(cv?.field_views).map(i=>({field:i.field,label:i.label,hash:i.field_hash})),
  };
}

function buildInitialWorkflowDialogue(payload,rawLogs) {
  const o=payload?.original_result||{}, s=payload?.secure_result||{};
  return {
    original:[
      {lane:'original',kind:'input',status:'done',title:'输入进入 LogCollectorAgent',caption:'原始日志输入',summary:'用户日志直接送入工作流。'},
      {lane:'original',kind:'agent',step:1,status:'done',agent:'LogCollectorAgent',summary:summarizeCollectorPlain(o),explanation:'完成日志清洗、统计计数。',payloadLabel:'log_summary',payload:o.log_summary||{},tags:['解析','聚合']},
      {lane:'original',kind:'handoff',status:'done',title:'传递给 DiagnosisAgent',summary:'将 log_summary 写入共享状态。'},
      {lane:'original',kind:'agent',step:2,status:'done',agent:'DiagnosisAgent',summary:summarizeDiagnosisPlain(o),explanation:'匹配故障类型与风险等级。',payloadLabel:'diagnosis_result',payload:o.diagnosis_result||{},tags:['规则匹配','risk='+(o?.diagnosis_result?.risk_level||'unknown')]},
      {lane:'original',kind:'handoff',status:'done',title:'传递给 RepairAgent',summary:'将 diagnosis_result 直接传递。'},
      {lane:'original',kind:'agent',step:3,status:'done',agent:'RepairAgent',summary:summarizeRepairPlain(o),explanation:'生成修复动作与优先级。',payloadLabel:'repair_suggestion',payload:o.repair_suggestion||{},tags:['建议生成']},
    ],
    secure:[
      {lane:'secure',kind:'input',status:'done',title:'输入进入安全工作流',summary:'用户日志进入安全版流程。'},
      {lane:'secure',kind:'agent',step:1,status:'done',agent:'LogCollectorAgent',summary:summarizeCollectorPlain(s),explanation:'提取结构化摘要。',payloadLabel:'log_summary',payload:s.log_summary||{},tags:['解析','聚合']},
      {lane:'secure',kind:'mechanism',status:'done',title:'DeterministicSerializer + HashComputer',summary:'对关键数据做确定性序列化，生成 data hash / field hash，建立可复验的 checkpoint。',explanation:'相同输入得到相同哈希。',payloadLabel:'checkpoint',payload:buildCheckpointPayload(s.checkpoint_view,s.data_hash),tags:['确定性序列化','字段哈希'],emphasis:true},
      {lane:'secure',kind:'handoff',status:'done',title:'传递给 DiagnosisAgent',summary:'带有完整性凭据的结构化摘要传递给诊断模块。'},
      {lane:'secure',kind:'agent',step:2,status:'done',agent:'DiagnosisAgent',summary:summarizeDiagnosisPlain(s),explanation:'诊断结果继续写入受保护的共享状态。',payloadLabel:'diagnosis_result',payload:s.diagnosis_result||{},tags:['规则匹配','risk='+(s?.diagnosis_result?.risk_level||'unknown')]},
      {lane:'secure',kind:'mechanism',status:'done',title:'SafeMemorySaver 保护共享状态',summary:'将 diagnosis_result 绑定 checkpoint，后续读取前可重算 hash 验证。',explanation:'防止污染继续下传。',payloadLabel:'保护中的 diagnosis_result',payload:{checkpoint_id:s?.checkpoint_view?.checkpoint_id||'',data_hash:s.data_hash||''},tags:['防篡改绑定','读取前校验'],emphasis:true},
      {lane:'secure',kind:'handoff',status:'done',title:'传递给 RepairAgent',summary:'RepairAgent 读取受保护的 diagnosis_result。'},
      {lane:'secure',kind:'agent',step:3,status:'done',agent:'RepairAgent',summary:summarizeRepairPlain(s),explanation:'基于可信数据生成修复建议。',payloadLabel:'repair_suggestion',payload:s.repair_suggestion||{},tags:['建议生成','可信输入']},
    ],
  };
}

function buildTamperWorkflowDialogue(payload) {
  const oR=payload?.original?.workflow_result||{}, sR=payload?.secure?.workflow_result||{};
  const oA=payload?.original?.attack_detail||{}, sA=payload?.secure?.attack_detail||{};
  const det=payload?.secure?.is_detected;
  return {
    original:[
      {lane:'original',kind:'attack',status:'warning',title:'模拟攻击写入原始 Memory',summary:'攻击者直接改写共享状态中的 raw_logs、log_summary、diagnosis_result。',payloadLabel:'攻击载荷',payload:oA,tags:['无保护 Memory']},
      {lane:'original',kind:'agent',step:1,status:'done',agent:'LogCollectorAgent',summary:summarizeCollectorPlain(oR),explanation:'共享状态被替换但流程未察觉。',payloadLabel:'log_summary',payload:oR.log_summary||{},tags:['已被污染']},
      {lane:'original',kind:'agent',step:2,status:'warning',agent:'DiagnosisAgent',summary:summarizeDiagnosisPlain(oR),explanation:'读取被篡改的 diagnosis_result 输出被影响。',payloadLabel:'diagnosis_result',payload:oR.diagnosis_result||{},tags:['篡改生效','错误判断']},
      {lane:'original',kind:'handoff',status:'warning',title:'被污染数据继续传递',summary:'没有阻断点，篡改数据继续传给 RepairAgent。'},
      {lane:'original',kind:'agent',step:3,status:'done',agent:'RepairAgent',summary:summarizeRepairPlain(oR),explanation:payload?.original?.workflow_result?.workflow_notice||'基于错误诊断继续生成输出。',payloadLabel:'repair_suggestion',payload:oR.repair_suggestion||{},tags:['错误输出']},
    ],
    secure:[
      {lane:'secure',kind:'attack',status:'warning',title:'模拟攻击写入安全 Memory',summary:'攻击者试图修改关键字段，但安全版会在读取时重算哈希。',payloadLabel:'攻击载荷',payload:sA,tags:['触发校验']},
      {lane:'secure',kind:'agent',step:1,status:'done',agent:'LogCollectorAgent',summary:summarizeCollectorPlain(sR),explanation:'展示当前 Memory 内容。'},
      {lane:'secure',kind:'mechanism',status:det?'warning':'done',title:'TamperProofEngine 重算哈希',summary:det?'重算哈希不一致，检测到篡改。':'当前未检测到哈希差异。',explanation:'先验 hash，再决定是否可信。',payloadLabel:'哈希对比',payload:{original_hash:payload?.secure?.original_hash||'',tampered_hash:payload?.secure?.tampered_hash||'',checkpoint_diff:payload?.secure?.checkpoint_diff||{}},tags:['哈希复算',det?'篡改已检测':'哈希一致'],emphasis:true},
      {lane:'secure',kind:'agent',step:2,status:det?'warning':'done',agent:'DiagnosisAgent',summary:summarizeDiagnosisPlain(sR),explanation:det?'检测到异常，输出安全告警而非业务诊断。':'诊断通过。',payloadLabel:'diagnosis_result',payload:sR.diagnosis_result||{},tags:det?['告警模式','异常拦截']:['正常通过']},
      {lane:'secure',kind:'mechanism',status:det?'blocked':'done',title:'阻断被篡改数据下传',summary:det?'发现 diagnosis_result 失去可信性，阻断向 RepairAgent 传递。':'数据正常。',payloadLabel:'被阻断的数据',payload:sA,tags:['阻断污染扩散'],emphasis:true},
      {lane:'secure',kind:'agent',step:3,status:det?'blocked':'done',agent:'RepairAgent',summary:summarizeRepairPlain(sR),explanation:det?'不采信污染数据，输出安全告警。':'正常生成建议。',payloadLabel:'repair_suggestion',payload:sR.repair_suggestion||{},tags:det?['已保护']:['正常通过']},
    ],
  };
}

function buildReloadWorkflowDialogue(payload) {
  const o=payload?.original||{}, s=payload?.secure||{};
  const inv=s?.is_valid===false;
  return {
    original:[
      {lane:'original',kind:'reload',status:'done',title:'重新读取原始 Memory',summary:'直接读取当前共享状态，不做完整性验证。',tags:['无校验回读']},
      {lane:'original',kind:'agent',step:1,status:'done',agent:'LogCollectorAgent',summary:summarizeCollectorPlain(o),explanation:'展示当前 Memory 中的值。'},
      {lane:'original',kind:'agent',step:2,status:'done',agent:'DiagnosisAgent',summary:summarizeDiagnosisPlain(o),explanation:'污染持续存在。',tags:['污染持续']},
      {lane:'original',kind:'agent',step:3,status:'done',agent:'RepairAgent',summary:summarizeRepairPlain(o),explanation:o.workflow_notice||'继续基于污染状态生成输出。',tags:['无法恢复']},
    ],
    secure:[
      {lane:'secure',kind:'reload',status:inv?'warning':'done',title:'重新读取安全 Memory',summary:inv?'先校验再决定是否可信。':'当前 Memory 一致。',tags:['先校验再读取']},
      {lane:'secure',kind:'mechanism',status:inv?'warning':'done',title:'双重完整性校验',summary:inv?'输入与 checkpoint hash 确认数据已不被可信。':'全部通过。',payloadLabel:'verify_detail',payload:s.verify_detail||{},tags:['输入校验','checkpoint 校验'],emphasis:true},
      {lane:'secure',kind:'mechanism',status:'done',title:'可信基线恢复',summary:inv?'从最近可信输入快照重建结果。':'无需恢复。',payloadLabel:'恢复后结果',payload:s.workflow_result||{},tags:['可信恢复','算法闭环'],emphasis:true},
      {lane:'secure',kind:'agent',step:1,status:'done',agent:'LogCollectorAgent',summary:summarizeCollectorPlain(s),explanation:inv?'来自可信快照重建。':'直接通过。'},
      {lane:'secure',kind:'agent',step:2,status:'done',agent:'DiagnosisAgent',summary:summarizeDiagnosisPlain(s),explanation:inv?'重建后的诊断结果。':'正常。',tags:inv?['重建结果']:['直接通过']},
      {lane:'secure',kind:'agent',step:3,status:'done',agent:'RepairAgent',summary:summarizeRepairPlain(s),explanation:'基于可信数据输出。',tags:['可信输出']},
    ],
  };
}

/* ═══════════════════════════════════════════════════════════════
   PIPELINE RENDERING
   ═══════════════════════════════════════════════════════════════ */

function updatePipelineStatus(text,mode) {
  el.pipelineStatus.innerHTML =
    '<span style="display:inline-block;width:6px;height:6px;border-radius:50%;background:'+
    (mode==='busy'?'var(--blue)':mode==='done'?'var(--green)':mode==='error'?'var(--red)':'var(--text-dim)')+
    '"></span> '+escapeHtml(text);
}

function setLaneStatus(lane,status,label) {
  const node=lane==='original'?el.laneStatusOriginal:el.laneStatusSecure;
  node.textContent=label||status;
}

function setLaneEta(lane,step) {
  const cont=document.getElementById(lane==='original'?'laneEtaOriginal':'laneEtaSecure');
  if(!cont)return;
  Array.from(cont.children).forEach((dot,i)=>{
    dot.className='lane-eta-dot';
    if(i+1<step)dot.classList.add('is-done');
    else if(i+1===step)dot.classList.add('is-active');
  });
}

function setAgentStatus(lane,step,status) {
  const node=agentEl(lane,step,'agent');
  const dot=agentEl(lane,step,'dot');
  const stateLabel=agentEl(lane,step,'state');
  if(!node||!dot||!stateLabel)return;
  const all=['is-active','is-done','is-warning','is-blocked'];
  node.classList.remove(...all);
  dot.className='agent-dot';
  const statusMap={
    active:{cls:'is-active',dot:'active',label:'执行中...'},
    done:{cls:'is-done',dot:'done',label:'已完成'},
    warning:{cls:'is-warning',dot:'warning',label:'异常'},
    blocked:{cls:'is-blocked',dot:'blocked',label:'已阻断'},
    pending:{cls:'',dot:'pending',label:'等待'},
  };
  const cfg=statusMap[status]||statusMap.pending;
  if(cfg.cls)node.classList.add(cfg.cls);
  dot.classList.add(cfg.dot);
  stateLabel.textContent=cfg.label;
}

function setAgentBody(lane,step,html) {
  const body=agentEl(lane,step,'body');
  if(body)body.innerHTML=html;
}

function setAgentCheckpoint(lane,step,cpData) {
  const cp=agentEl(lane,step,'cp');
  if(!cp)return;
  if(!cpData||!cpData.data_hash) {
    cp.innerHTML='<div class="cp-placeholder">无检查点</div>';
    return;
  }
  const cpId=truncateHash(cpData.checkpoint_id||'—');
  const dh=truncateHash(cpData.data_hash);
  const isValid=cpData.is_valid;
  const validCls=isValid===false?'is-invalid':isValid?'is-valid':'';
  cp.innerHTML='<div class="cp-row">'+
    '<span class="cp-badge">CP '+escapeHtml(cpId)+'</span>'+
    '<span class="cp-badge is-hash">SHA256 '+escapeHtml(dh)+'</span>'+
    (validCls?'<span class="cp-badge '+validCls+'">'+(isValid?'验证通过':'校验失败')+'</span>':'')+
    '</div>';
}

function setConnectorStatus(lane,step,status) {
  const node=connEl(lane,step);
  if(!node)return;
  node.classList.remove('is-active','is-done');
  if(status==='active')node.classList.add('is-active');
  if(status==='done')node.classList.add('is-done');
}

function showMechanism(lane,step,event) {
  const mech=agentEl(lane,step,'mech');
  if(!mech)return;
  const evtStatus=event.status||'done';
  mech.className='agent-mechanism is-visible'+
    (evtStatus==='warning'?' is-warning':'')+
    (evtStatus==='blocked'?' is-blocked':'');
  mech.innerHTML='<div><span class="m-icon">\u{1F6E1}️</span><span class="m-title">'+escapeHtml(event.title||'')+'</span></div>'+
    (event.summary?'<div class="m-summary">'+escapeHtml(event.summary)+'</div>':'');
}

function addHashBlock(lane,cpData) {
  const row= lane==='secure'?el.hashchainSecRow:el.hashchainOrigRow;
  const sec= lane==='secure'?el.hashchainSecSection:el.hashchainOrigSection;
  if(!row||!sec)return;
  sec.style.display='block';
  const dh=cpData?.data_hash;
  if(!dh)return;
  if(row.children.length>0) {
    const link=document.createElement('span');
    link.className='hash-chain-icon';
    link.textContent=' \u{26D3} ';
    row.appendChild(link);
  }
  const b=document.createElement('span');
  b.className='hash-block animate-hash';
  b.innerHTML='<span class="hash-value">'+escapeHtml(truncateHash(dh))+'</span>';
  row.appendChild(b);
}

function resetPipeline() {
  for(const lane of['original','secure']) {
    for(let s=1;s<=3;s++) {
      setAgentStatus(lane,s,'pending');
      const body=agentEl(lane,s,'body');
      if(body)body.innerHTML='<div class="agent-placeholder">等待执行...</div>';
      const cp=agentEl(lane,s,'cp');
      if(cp)cp.innerHTML='<div class="cp-placeholder">尚无检查点</div>';
      for(let c=1;c<=2;c++)setConnectorStatus(lane,c,'');
      const mech=agentEl(lane,s,'mech');
      if(mech){mech.className='agent-mechanism';mech.innerHTML='';}
    }
    setLaneEta(lane,0);
  }
  setLaneStatus('original','等待','等待');
  setLaneStatus('secure','等待','等待');
  updatePipelineStatus('等待执行','');
  el.hashchainOrigRow.innerHTML='';
  el.hashchainSecRow.innerHTML='';
  el.hashchainOrigSection.style.display='none';
  el.hashchainSecSection.style.display='none';
}

/* ── PIPELINE ANIMATION ──────────────────────────────────── */

async function streamPipelineAnimation(dialogue) {
  const token=++state.pipelineToken;
  resetPipeline();

  const origEvts=safeArray(dialogue?.original);
  const secEvts=safeArray(dialogue?.secure);
  const maxLen=Math.max(origEvts.length,secEvts.length);
  let origStep=0,secStep=0;

  for(let i=0;i<maxLen;i++) {
    if(token!==state.pipelineToken)return;

    const o=origEvts[i];
    const s=secEvts[i];

    // ── Process original event ──
    if(o) {
      if(o.kind==='agent') {
        origStep=o.step;
        setAgentStatus('original',o.step,'active');
        setLaneEta('original',o.step);
        setLaneStatus('original','busy',AGENT_MAP[o.step]+'...');
        await sleep(150);
        if(token!==state.pipelineToken)return;
        setAgentStatus('original',o.step,o.status||'done');
        setAgentBody('original',o.step,summaryForEvent(o));
        setLaneStatus('original','done',AGENT_MAP[o.step]+' ✓');
      } else if(o.kind==='handoff'&&origStep>0&&origStep<=2) {
        setConnectorStatus('original',origStep,'active');
        await sleep(100);
        if(token!==state.pipelineToken)return;
        setConnectorStatus('original',origStep,'done');
      } else if(o.kind==='input'||o.kind==='attack'||o.kind==='reload') {
        updatePipelineStatus(o.title||'处理中...','busy');
      }
    }

    // ── Process secure event ──
    if(s) {
      if(s.kind==='agent') {
        secStep=s.step;
        setAgentStatus('secure',s.step,'active');
        setLaneEta('secure',s.step);
        setLaneStatus('secure','busy',AGENT_MAP[s.step]+'...');
        await sleep(150);
        if(token!==state.pipelineToken)return;
        setAgentStatus('secure',s.step,s.status||'done');
        setAgentBody('secure',s.step,summaryForEvent(s));
        setLaneStatus('secure','done',AGENT_MAP[s.step]+' ✓');
      } else if(s.kind==='handoff'&&secStep>0&&secStep<=2) {
        setConnectorStatus('secure',secStep,'active');
        await sleep(100);
        if(token!==state.pipelineToken)return;
        setConnectorStatus('secure',secStep,'done');
      } else if(s.kind==='mechanism') {
        showMechanism('secure',secStep,s);
        // Add hash block if checkpoint data present
        const cp=s.payload;
        if(cp&&cp.data_hash)addHashBlock('secure',cp);
      } else if(s.kind==='input'||s.kind==='attack'||s.kind==='reload') {
        if(!o)updatePipelineStatus(s.title||'处理中...','busy');
      }
    }

    await sleep(280);
  }

  if(token===state.pipelineToken) {
    updatePipelineStatus('流程完成','done');
    setLaneStatus('original','done','流程完成');
    setLaneStatus('secure','done','流程完成');
  }
}

function summaryForEvent(evt) {
  const agent=evt.agent;
  if(agent==='LogCollectorAgent') return summarizeCollector(evt.payload||evt.summary);
  if(agent==='DiagnosisAgent') return summarizeDiagnosis(evt.payload||evt.summary);
  if(agent==='RepairAgent') return summarizeRepair(evt.payload||evt.summary);
  if(evt.kind==='attack'||evt.kind==='reload') return '<span style="color:var(--text-secondary);font-size:.76rem">'+escapeHtml(shortText(evt.summary,120))+'</span>';
  return escapeHtml(shortText(evt.summary,80));
}

/* ═══════════════════════════════════════════════════════════════
   CONCLUSION RENDERING
   ═══════════════════════════════════════════════════════════════ */

function getVerdictInfo(data) {
  const d=data?.diagnosis_result||{};
  const f=safeArray(d.faults);
  const risk=d.risk_level||'low';
  if(risk==='critical'||risk==='high')return{cls:'verdict-error',label:'⚠ 高风险'};
  if(risk==='medium')return{cls:'verdict-warning',label:'⚡ 中风险'};
  if(f.length>0)return{cls:'verdict-warning',label:'⚡ '+f.length+'个故障'};
  return{cls:'verdict-ok',label:'✓ 已完成'};
}

function renderConclusion(payload,mode) {
  if(!payload)return;
  el.conclusionSection.style.display='block';
  el.tamperAlert.style.display='none';
  el.tamperAlert.className='tamper-alert';
  el.conclusionTimestamp.textContent=new Date().toLocaleTimeString('zh-CN',{hour12:false});

  // Normalize data
  let origData,secData;
  if(mode==='tamper') {
    origData=payload?.original?.workflow_result||payload?.original||{};
    secData=payload?.secure?.workflow_result||payload?.secure||{};
  } else if(mode==='reload') {
    origData=payload?.original||{};
    secData=payload?.secure?.workflow_result||payload?.secure||{};
  } else {
    origData=payload?.original_result||{};
    secData=payload?.secure_result||{};
  }

  // Original
  renderSingleConclusion(el.conclusionBodyOriginal,el.verdictOriginal,origData,'original');
  // Secure
  renderSingleConclusion(el.conclusionBodySecure,el.verdictSecure,secData,'secure');

  // Tamper alert
  const det=payload?.secure?.is_detected;
  if(det===true) {
    el.tamperAlert.style.display='flex';
    el.tamperAlert.className='tamper-alert is-danger animate-shake';
    el.tamperAlert.innerHTML=
      '<span class="tamper-alert-icon">\u{1F6A8}</span>'+
      '<div class="tamper-alert-body">'+
      '<div class="tamper-alert-title">篡改已检测</div>'+
      '<div class="tamper-alert-desc">安全 LangGraph 已检测到共享状态被篡改，已阻断污染数据继续下传。原始 LangGraph 无检测能力，继续使用被篡改数据。</div>'+
      (payload?.secure?.original_hash?'<div class="tamper-alert-detail">原始哈希: '+escapeHtml(truncateHash(payload.secure.original_hash))+' | 篡改哈希: '+escapeHtml(truncateHash(payload.secure.tampered_hash))+'</div>':'')+
      '</div>';
  } else if(payload?.secure?.is_valid===false) {
    el.tamperAlert.style.display='flex';
    el.tamperAlert.className='tamper-alert is-danger';
    el.tamperAlert.innerHTML=
      '<span class="tamper-alert-icon">\u{1F504}</span>'+
      '<div class="tamper-alert-body">'+
      '<div class="tamper-alert-title">完整性校验失败</div>'+
      '<div class="tamper-alert-desc">重新读取后发现安全 Memory 已不可信，已从最近可信输入快照重建结果。</div>'+
      '</div>';
  } else if(mode==='reload'&&payload?.secure?.is_valid===true) {
    el.tamperAlert.style.display='flex';
    el.tamperAlert.className='tamper-alert is-success';
    el.tamperAlert.innerHTML=
      '<span class="tamper-alert-icon">✔️</span>'+
      '<div class="tamper-alert-body">'+
      '<div class="tamper-alert-title">完整性校验通过</div>'+
      '<div class="tamper-alert-desc">安全 Memory 与保存时一致，哈希链完整无诪改。</div>'+
      '</div>';
  }
}

function renderSingleConclusion(bodyEl,verdictEl,data,lane) {
  if(!bodyEl)return;
  if(!data||Object.keys(data).length===0) {
    bodyEl.innerHTML='<div style="color:var(--text-dim);font-size:.76rem;font-style:italic">等待分析执行...</div>';
    return;
  }
  const v=getVerdictInfo(data);
  if(verdictEl){verdictEl.className='conclusion-verdict '+v.cls;verdictEl.textContent=v.label;}

  const diag=data?.diagnosis_result||{};
  const faults=safeArray(diag.faults);
  const repair=data?.repair_suggestion||{};
  const actions=safeArray(repair.actions);

  bodyEl.innerHTML=
    // LogCollector
    '<div class="conclusion-agent-block">'+
    '<div class="conclusion-agent-title">\u{1F4CB} LogCollectorAgent</div>'+
    '<div class="conclusion-agent-summary">'+escapeHtml(summarizeCollectorPlain(data))+'</div>'+
    '</div>'+
    // Diagnosis
    '<div class="conclusion-agent-block">'+
    '<div class="conclusion-agent-title">\u{1F50D} DiagnosisAgent</div>'+
    '<div class="conclusion-agent-summary">'+escapeHtml(shortText(summarizeDiagnosisPlain(data),100))+'</div>'+
    '<div class="conclusion-agent-meta">'+
    (diag.risk_level?'<span class="conclusion-tag conclusion-tag-risk-'+({critical:'high',high:'high',medium:'medium'}[diag.risk_level]||'low')+'">'+
    escapeHtml(diag.risk_level)+' 风险</span>':'')+
    '<span class="conclusion-tag conclusion-tag-info">'+faults.length+' 个故障</span>'+
    '</div>'+
    '</div>'+
    // Repair
    '<div class="conclusion-agent-block">'+
    '<div class="conclusion-agent-title">\u{1F527} RepairAgent</div>'+
    '<div class="conclusion-agent-summary">'+escapeHtml(shortText(summarizeRepairPlain(data),100))+'</div>'+
    '<div class="conclusion-agent-meta">'+
    '<span class="conclusion-tag conclusion-tag-info">'+actions.length+' 条建议</span>'+
    '</div>'+
    '</div>'+
    // Integrity status
    (lane==='secure'?'<div style="margin-top:8px;padding-top:8px;border-top:1px solid var(--border-subtle);display:flex;align-items:center;gap:6px">'+
    '<span style="font-size:.72rem;color:var(--green)">✔️ SHA-256 哈希绑定</span>'+
    (data?.data_hash?'<span style="font-size:.66rem;font-family:var(--font-mono);color:var(--text-muted)">'+escapeHtml(truncateHash(data.data_hash))+'</span>':'')+
    '</div>':'');
}

/* ═══════════════════════════════════════════════════════════════
   DETAIL RENDERING (Memory / Attack / Verify)
   ═══════════════════════════════════════════════════════════════ */

function renderHashBadge(label,value,tone) {
  return '<span class="checkpoint-hash '+(tone||'')+'"><strong>'+escapeHtml(label)+'</strong>'+escapeHtml(truncateHash(value))+'</span>';
}

function renderCheckpointFieldList(fields,changed) {
  return safeArray(fields).map(i=>'<div class="checkpoint-field '+(changed.has(i.field)?'is-changed':'')+'">'+
    '<div class="checkpoint-field-top"><span class="checkpoint-field-label">'+escapeHtml(i.label||i.field||'field')+'</span>'+
    renderHashBadge('hash',i.field_hash||'',changed.has(i.field)?'is-danger':'')+'</div>'+
    '<pre class="checkpoint-field-value">'+escapeHtml(i.value||'')+'</pre></div>').join('');
}

function renderCheckpointPane(container,view,changed) {
  if(!container)return;
  if(!view){container.textContent='等待分析执行...';return;}
  container.innerHTML='<div class="checkpoint-card">'+
    '<div class="checkpoint-meta">'+
    renderHashBadge('checkpoint',view.checkpoint_id||'')+
    renderHashBadge('data hash',view.data_hash||'')+
    '</div>'+
    '<div class="checkpoint-fields">'+
    renderCheckpointFieldList(view.field_views,changed)+
    '</div></div>';
}

function renderCheckpointComparison(diff) {
  if(!diff){
    el.memoryAfter.textContent='等待模拟攻击...';
    return;
  }
  const changed=new Set(safeArray(diff.changes).filter(i=>i.changed).map(i=>i.field));
  renderCheckpointPane(el.memoryBefore,diff.before_checkpoint,changed);
  renderCheckpointPane(el.memoryAfter,diff.after_checkpoint,changed);
  if(changed.size>0){
    el.tamperImpact.style.display='block';
    el.tamperImpact.innerHTML='⚠️ 被篡改的 <code>diagnosis_result</code> 直接影响了 <strong>DiagnosisAgent</strong> 的分析输出';
  }
}

function renderBaselineMemory(payload) {
  const sv=payload?.secure_result?.shared_state||{};
  state.baselineMemory=cloneValue(sv);
  state.baselineCheckpoint=payload?.secure_result?.checkpoint_view||null;
  renderCheckpointPane(el.memoryBefore,state.baselineCheckpoint);
  el.memoryAfter.textContent='等待模拟攻击...';
  el.tamperImpact.style.display='none';
}

function buildDisclosure(label,payload) {
  if(payload===undefined||payload===null||payload==='')return '';
  const raw=formatJson(payload);
  return '<details class="payload-disclosure"><summary>'+escapeHtml(label)+' · '+escapeHtml(shortText(raw,80))+'</summary><pre>'+escapeHtml(raw)+'</pre></details>';
}

function buildTagRow(tags) {
  const items=safeArray(tags).filter(Boolean);
  if(!items.length)return '';
  return '<div class="event-tags">'+items.map(t=>'<span class="event-tag">'+escapeHtml(t)+'</span>').join('')+'</div>';
}

function buildDetailNarrativeCard(c) {
  const tone=c.tone||'info';
  return '<article class="detail-flow-card is-'+escapeHtml(tone)+'">'+
    '<div class="detail-flow-head">'+
    '<span class="detail-flow-icon">'+escapeHtml(c.icon||'•')+'</span>'+
    '<div><div class="detail-flow-title">'+escapeHtml(c.title||'')+'</div>'+
    (c.caption?'<div class="detail-flow-caption">'+escapeHtml(c.caption)+'</div>':'')+'</div></div>'+
    '<div class="detail-flow-summary">'+escapeHtml(c.summary||'')+'</div>'+
    buildTagRow(c.tags)+
    buildDisclosure(c.payloadLabel||'展开数据',c.payload)+
    '</article>';
}

function buildDetailThinkingCard(label) {
  return '<article class="detail-flow-card is-thinking">'+
    '<div class="detail-flow-head"><span class="detail-flow-icon">\u{1F504}</span>'+
    '<div><div class="detail-flow-title">'+escapeHtml(label)+'</div>'+
    '<div class="detail-flow-caption">处理中</div></div></div>'+
    '<div class="bubble-thinking"><span>正在整理展示结果...</span>'+
    '<span class="thinking-dot"></span><span class="thinking-dot"></span><span class="thinking-dot"></span></div>'+
    '</article>';
}

async function streamDetailCards(container,title,cards) {
  const token=++state.detailStreamToken;
  container.style.display='block';
  container.innerHTML='<div class="detail-box-title">'+escapeHtml(title)+'</div><div class="detail-flow"></div>';
  const flow=container.querySelector('.detail-flow');
  for(let i=0;i<cards.length;i++){
    if(token!==state.detailStreamToken)return;
    const c=cards[i];
    flow.insertAdjacentHTML('beforeend',buildDetailThinkingCard(c.title||''));
    const ph=flow.lastElementChild;
    await sleep(i===0?280:360);
    if(token!==state.detailStreamToken)return;
    ph.outerHTML=buildDetailNarrativeCard(c);
    await sleep(180);
  }
}

async function renderTamperState(payload) {
  const sec=payload?.secure||{};
  const ad=sec.attack_detail||payload?.original?.attack_detail||{};
  renderCheckpointComparison(sec.checkpoint_diff);
  await streamDetailCards(el.attackDetail,'攻击详情',[
    {tone:'attack',icon:'⚠',title:'攻击注入位置',caption:'篡改入口',summary:'攻击写入位置: '+(ad.position||'未知位置'),tags:[ad.attack_type||'数据篡改'],payloadLabel:'攻击元数据',payload:ad},
    {tone:'attack',icon:'✎',title:'关键字段被改写',caption:'值变化',summary:'diagnosis_result 内容被篡改。',tags:['原值','篡改值'],payloadLabel:'前后对比',payload:{original_value:ad.original_value||'',tampered_value:ad.tampered_value||'',original_risk:ad.original_risk||'',tampered_risk:ad.tampered_risk||''}},
    {tone:sec.is_detected?'verify-fail':'info',icon:sec.is_detected?'\u{1F6E1}':'ℹ',title:'安全侧处理结果',caption:'系统反应',summary:sec.is_detected?'安全 LangGraph 已检测到篡改并阻断污染传播。':'未产生明确检测结果。',tags:sec.is_detected?['已检测','已阻断']:['待确认'],payloadLabel:'检测结果',payload:{is_detected:sec.is_detected,original_hash:sec.original_hash||'',tampered_hash:sec.tampered_hash||''}},
  ]);
}

async function renderVerifyDetail(payload) {
  const s=payload?.secure||{};
  const vd=s.verify_detail||{};
  const ii=vd.input_integrity||{};
  const ci=vd.checkpoint_integrity||{};
  const rs=vd.recovery_source||{};
  await streamDetailCards(el.verifyDetail,'重新读取校验结果',[
    {tone:ii.is_consistent?'verify-ok':'verify-fail',icon:ii.is_consistent?'✅':'⚠',title:'输入完整性校验',caption:'trusted vs current',summary:ii.summary||'',tags:[ii.is_consistent?'输入一致':'输入异常'],payloadLabel:'输入哈希',payload:{trusted_input_hash:ii.trusted_input_hash||'',current_input_hash:ii.current_input_hash||'',is_consistent:ii.is_consistent}},
    {tone:ci.is_consistent?'verify-ok':'verify-fail',icon:ci.is_consistent?'✅':'⛔',title:'Checkpoint 校验',caption:'expected vs current',summary:ci.summary||'',tags:[ci.is_consistent?'checkpoint 通过':'checkpoint 失败'],payloadLabel:'checkpoint 对比',payload:{checkpoint_id:ci.checkpoint_id||'',expected_hash:ci.expected_hash||'',current_hash:ci.current_hash||'',is_consistent:ci.is_consistent}},
    {tone:'info',icon:'♻',title:'恢复来源说明',caption:'recovery source',summary:rs.summary||'',tags:[rs.source||'恢复来源'],payloadLabel:'恢复元数据',payload:rs},
  ]);
}

/* ═══════════════════════════════════════════════════════════════
   API FUNCTIONS
   ═══════════════════════════════════════════════════════════════ */

async function runBothSystems() {
  const raw=el.rawLogsInput.value.trim();
  if(!raw){setStatus('请输入日志内容','error');return;}

  setButtonsDisabled(true);
  resetPipeline();
  el.conclusionSection.style.display='none';
  el.memoryBefore.textContent='等待分析执行...';
  el.memoryAfter.textContent='等待模拟攻击...';
  el.tamperImpact.style.display='none';
  el.attackDetail.innerHTML='';
  el.verifyDetail.innerHTML='';
  setSecurityBadge(null,'待验证');
  state.latestRawLogs=raw;
  state.latestTamper=null;
  state.latestReload=null;

  try {
    setStatus('正在同时运行两个系统...','busy');
    const payload=await requestJson('/api/run_both_systems',{
      method:'POST',
      body:JSON.stringify({raw_logs:raw}),
    });

    state.sessionId=payload.session_id;
    state.originalSessionId=payload.original_session_id;
    state.secureSessionId=payload.secure_session_id;
    state.latestRun=payload;

    // Enable nav buttons
    el.navTamper.classList.remove('is-disabled');
    el.navVerify.classList.remove('is-disabled');

    await streamPipelineAnimation(buildInitialWorkflowDialogue(payload,raw));
    renderConclusion(payload,'run');
    renderBaselineMemory(payload);

    // Build secure hash chain from payload
    const secCp=payload?.secure_result?.checkpoint_view;
    if(secCp?.data_hash) addHashBlock('secure',{data_hash:secCp.data_hash,checkpoint_id:secCp.checkpoint_id});

    setStatus('分析完成: '+payload.session_id,'done');
    setSecurityBadge('success','流程已固化');
  } catch(err) {
    setStatus(err.message||'分析失败','error');
    updatePipelineStatus('执行失败','error');
    setSecurityBadge(null,'待验证');
  } finally {
    setButtonsDisabled(false);
  }
}

async function simulateTamper() {
  if(!state.originalSessionId||!state.secureSessionId){
    setStatus('请先运行分析','error');
    return;
  }
  setButtonsDisabled(true);
  try {
    setStatus('正在模拟攻击...','busy');
    const payload=await requestJson('/api/tamper_both_systems',{
      method:'POST',
      body:JSON.stringify({
        original_session_id:state.originalSessionId,
        secure_session_id:state.secureSessionId,
      }),
    });

    state.latestTamper=payload;
    await streamPipelineAnimation(buildTamperWorkflowDialogue(payload));
    renderConclusion(payload,'tamper');

    // Mark secure hash chain with tampered state
    const secHash=payload?.secure?.tampered_hash;
    if(secHash) {
      el.hashchainSecSection.style.display='block';
      const blocks=el.hashchainSecRow.querySelectorAll('.hash-block');
      if(blocks.length>0){
        const lastBlock=blocks[blocks.length-1];
        lastBlock.classList.add('is-invalid');
        lastBlock.innerHTML='<span style="color:var(--red)">⛔ </span><span class="hash-value">'+escapeHtml(truncateHash(secHash))+'</span>';
        // Also add tamper marker
        const marker=document.createElement('span');
        marker.className='hash-chain-icon';
        marker.textContent=' ⚡ ';
        el.hashchainSecRow.appendChild(marker);
        const tb=document.createElement('span');
        tb.className='hash-block is-invalid';
        tb.innerHTML='<span style="font-weight:600;color:var(--red)">篡改!</span>';
        el.hashchainSecRow.appendChild(tb);
      }
    }

    await renderTamperState(payload);
    setSecurityBadge('danger','已检测到篡改');
    setStatus('模拟攻击完成','done');
  } catch(err) {
    setStatus(err.message||'模拟攻击失败','error');
  } finally {
    setButtonsDisabled(false);
  }
}

async function reloadBoth() {
  if(!state.originalSessionId||!state.secureSessionId){
    setStatus('请先运行分析','error');
    return;
  }
  setButtonsDisabled(true);
  try {
    setStatus('正在重新读取 Memory...','busy');
    const url='/api/reload_both?original_session_id='+encodeURIComponent(state.originalSessionId)+
      '&secure_session_id='+encodeURIComponent(state.secureSessionId);
    const payload=await requestJson(url);

    state.latestReload=payload;
    await streamPipelineAnimation(buildReloadWorkflowDialogue(payload));
    renderConclusion(payload,'reload');

    // Build secure recovery hash
    const secCp=payload?.secure?.workflow_result?.checkpoint_view;
    if(secCp?.data_hash) addHashBlock('secure',{data_hash:secCp.data_hash,checkpoint_id:secCp.checkpoint_id});

    await renderVerifyDetail(payload);
    renderCheckpointComparison(payload.secure?.checkpoint_diff);

    if(payload.secure?.is_valid===false) setSecurityBadge('danger','检测到篡改');
    else if(payload.secure?.is_valid===true) setSecurityBadge('success','完整性通过');
    else setSecurityBadge(null,'待验证');

    setStatus('重新读取完成','done');
  } catch(err) {
    setStatus(err.message||'重新读取失败','error');
  } finally {
    setButtonsDisabled(false);
  }
}

async function loadSampleLogs() {
  try {
    const p=await requestJson('/api/sample-logs');
    el.rawLogsInput.value=p.logs||'';
    setStatus('示例日志已载入');
  } catch(e){setStatus('载入示例失败','error')}
}

/* ── EVENT HANDLERS ──────────────────────────────────────── */

el.runBothButton.addEventListener('click',runBothSystems);
el.loadSampleButton.addEventListener('click',loadSampleLogs);
el.clearButton.addEventListener('click',()=>window.location.reload());
el.navTamper.addEventListener('click',()=>{
  if(el.navTamper.classList.contains('is-disabled'))return;
  void simulateTamper();
});
el.navVerify.addEventListener('click',()=>{
  if(el.navVerify.classList.contains('is-disabled'))return;
  void reloadBoth();
});
el.navInput.addEventListener('click',()=>{
  el.rawLogsInput.focus();
  el.rawLogsInput.scrollIntoView({behavior:'smooth',block:'center'});
});

/* ── INIT ─────────────────────────────────────────────────── */

initElements();
resetPipeline();
setStatus('控制台已就绪');
setSecurityBadge(null,'待验证');
