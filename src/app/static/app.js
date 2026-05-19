/* ================================================================== */
/*  智能日志运维系统 - 算法流程可视化前端脚本                         */
/* ================================================================== */

const WORKFLOW_PROGRESS_STEPS = ["input", "collect", "protect", "diagnose", "repair"];
const WORKFLOW_PROGRESS_LABELS = {
    input: "输入日志",
    collect: "LogCollector 收集",
    protect: "安全机制校验",
    diagnose: "Diagnosis 诊断",
    repair: "Repair 修复",
};
const PAGE_STEPS = [
    { key: "input", label: "1. 输入区" },
    { key: "workflow", label: "2. 工作流状态" },
    { key: "memory", label: "3. Memory 对比" },
    { key: "result", label: "4. 结果对比" },
    { key: "tamper", label: "5. 模拟攻击" },
    { key: "reload", label: "6. 重新读取" },
];
const REVIEW_PAGE_DURATIONS = {
    workflow: 2200,
    memory: 1550,
    result: 1300,
};

const AGENT_META = {
    LogCollectorAgent: {
        icon: "🤖",
        title: "LogCollectorAgent",
        caption: "解析日志并提炼结构化特征",
    },
    DiagnosisAgent: {
        icon: "🤖",
        title: "DiagnosisAgent",
        caption: "根据统计特征匹配故障与风险",
    },
    RepairAgent: {
        icon: "🤖",
        title: "RepairAgent",
        caption: "基于诊断结果生成修复策略",
    },
};

const state = {
    sessionId: null,
    originalSessionId: null,
    secureSessionId: null,
    baselineMemory: null,
    baselineCheckpoint: null,
    latestRun: null,
    latestTamper: null,
    latestReload: null,
    latestRawLogs: "",
    workflowStreamToken: 0,
    detailStreamToken: 0,
    activePage: "input",
    completedPages: new Set(),
    pageRailCollapsed: false,
    runningNavAction: null,
};

const el = {
    rawLogsInput: document.getElementById("rawLogsInput"),
    submitStatus: document.getElementById("submitStatus"),
    runBothButton: document.getElementById("runBothButton"),
    loadSampleButton: document.getElementById("loadSampleButton"),
    clearButton: document.getElementById("clearButton"),
    tamperNavAction: document.getElementById("tamperNavAction"),
    reloadNavAction: document.getElementById("reloadNavAction"),
    securityBadge: document.getElementById("securityBadge"),
    resultContent: document.getElementById("resultContent"),
    memoryBefore: document.getElementById("memoryBefore"),
    memoryAfter: document.getElementById("memoryAfter"),
    tamperImpact: document.getElementById("tamperImpact"),
    attackDetail: document.getElementById("attackDetail"),
    verifyDetail: document.getElementById("verifyDetail"),
    originalWorkflowDialog: document.getElementById("originalWorkflowDialog"),
    secureWorkflowDialog: document.getElementById("secureWorkflowDialog"),
    workflowProgressCurrent: document.getElementById("workflowProgressCurrent"),
    workflowProgressBar: document.getElementById("workflowProgressBar"),
    pageProgressShell: document.getElementById("pageProgressShell"),
    pageProgressCurrent: document.getElementById("pageProgressCurrent"),
    pageProgressBar: document.getElementById("pageProgressBar"),
    pageProgressLinks: Array.from(document.querySelectorAll(".page-progress-link")),
    pageProgressToggle: document.getElementById("pageProgressToggle"),
    subpagePanels: Array.from(document.querySelectorAll(".subpage-panel")),
    pageNavButtons: Array.from(document.querySelectorAll("[data-nav-direction]")),
};

function getPageIndex(pageKey) {
    return PAGE_STEPS.findIndex((item) => item.key === pageKey);
}

function markPagesCompleted(pageKeys) {
    safeArray(pageKeys).forEach((pageKey) => state.completedPages.add(pageKey));
}

function getAdjacentPage(pageKey, direction) {
    const startIndex = getPageIndex(pageKey);
    if (startIndex < 0) return null;

    for (let index = startIndex + direction; index >= 0 && index < PAGE_STEPS.length; index += direction) {
        return PAGE_STEPS[index].key;
    }
    return null;
}

function syncPageNavigationState() {
    const prevPage = getAdjacentPage(state.activePage, -1);
    const nextPage = getAdjacentPage(state.activePage, 1);

    el.pageNavButtons.forEach((button) => {
        const direction = button.dataset.navDirection;
        if (direction === "prev") {
            button.disabled = !prevPage;
        }
        if (direction === "next") {
            button.disabled = !nextPage;
        }
    });
}

function updatePageProgress() {
    if (el.pageProgressCurrent) {
        const activePage = PAGE_STEPS.find((item) => item.key === state.activePage);
        el.pageProgressCurrent.textContent = activePage?.label || "1. 输入区";
    }
    if (!el.pageProgressBar) return;

    el.pageProgressBar.querySelectorAll(".page-progress-step").forEach((node) => {
        const pageKey = node.dataset.pageStep || "";
        node.classList.toggle("is-active", pageKey === state.activePage);
        node.classList.toggle("is-complete", state.completedPages.has(pageKey));
        node.classList.toggle("is-pending", pageKey !== state.activePage && !state.completedPages.has(pageKey));
        node.disabled = false;
    });
}

function setActiveSubpage(pageKey, options = {}) {
    state.activePage = pageKey;
    el.subpagePanels.forEach((panel) => {
        panel.classList.toggle("is-active", panel.dataset.page === pageKey);
    });
    updatePageProgress();
    syncPageNavigationState();
}

function resetSubpageFlow() {
    state.completedPages = new Set();
    setActiveSubpage("input");
}

function setPageRailCollapsed(collapsed) {
    state.pageRailCollapsed = collapsed;
    if (el.pageProgressShell) {
        el.pageProgressShell.classList.toggle("is-collapsed", collapsed);
    }
    if (el.pageProgressToggle) {
        el.pageProgressToggle.textContent = collapsed ? "展开" : "收起";
        el.pageProgressToggle.setAttribute("aria-expanded", String(!collapsed));
    }
}

async function playReviewPages(pages, dwell = 950) {
    for (let index = 0; index < pages.length; index += 1) {
        const pageKey = pages[index];
        setActiveSubpage(pageKey);
        if (index < pages.length - 1) {
            await sleep(REVIEW_PAGE_DURATIONS[pageKey] || dwell);
        }
    }
}

function updateNavActionButtons() {
    const buttons = [
        { key: "tamper", node: el.tamperNavAction, idleText: "执行" },
        { key: "reload", node: el.reloadNavAction, idleText: "执行" },
    ];

    buttons.forEach(({ key, node, idleText }) => {
        if (!node) return;
        const isRunning = state.runningNavAction === key;
        node.textContent = isRunning ? "执行中..." : idleText;
        node.classList.toggle("is-running", isRunning);
        node.disabled = isRunning;
    });
}

function setRunningNavAction(actionKey) {
    state.runningNavAction = actionKey;
    updateNavActionButtons();
}

function escapeHtml(value) {
    return String(value)
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/\"/g, "&quot;")
        .replace(/'/g, "&#39;");
}

function setStatus(text, mode = "idle") {
    el.submitStatus.textContent = text;
    el.submitStatus.className = "status-pill";
    if (mode === "busy") el.submitStatus.classList.add("is-busy");
    if (mode === "error") el.submitStatus.classList.add("is-error");
    if (mode === "done") el.submitStatus.classList.add("is-done");
}

async function requestJson(url, options = {}) {
    const response = await fetch(url, {
        headers: { "Content-Type": "application/json", ...(options.headers || {}) },
        ...options,
    });
    if (!response.ok) {
        let message = `请求失败: ${response.status}`;
        try {
            const payload = await response.json();
            message = payload.detail || JSON.stringify(payload);
        } catch (_) {
            message = await response.text();
        }
        throw new Error(message);
    }
    return response.json();
}

function sleep(ms) {
    return new Promise((resolve) => setTimeout(resolve, ms));
}

function safeArray(value) {
    return Array.isArray(value) ? value : [];
}

function shortText(value, maxLength = 96) {
    const text = String(value || "").replace(/\s+/g, " ").trim();
    if (text.length <= maxLength) return text;
    return `${text.slice(0, maxLength)}...`;
}

function formatJson(value) {
    if (typeof value === "string") return value;
    try {
        return JSON.stringify(value ?? {}, null, 2);
    } catch (_) {
        return String(value ?? "");
    }
}

function cloneValue(value) {
    if (typeof structuredClone === "function") {
        return structuredClone(value);
    }
    return JSON.parse(JSON.stringify(value));
}

function priorityClass(priority) {
    const normalized = String(priority || "low").toLowerCase();
    if (normalized === "high") return "priority-high";
    if (normalized === "medium") return "priority-medium";
    return "priority-low";
}

function hasAbnormality(result) {
    const diagnosis = result?.diagnosis_result || {};
    const faults = safeArray(diagnosis.faults);
    return faults.length > 0 || diagnosis.risk_level === "critical" || diagnosis.risk_level === "high";
}

function setButtonsDisabled(disabled) {
    el.runBothButton.disabled = disabled;
    el.loadSampleButton.disabled = disabled;
    el.clearButton.disabled = disabled;
    if (el.tamperNavAction && state.runningNavAction !== "tamper") el.tamperNavAction.disabled = disabled;
    if (el.reloadNavAction && state.runningNavAction !== "reload") el.reloadNavAction.disabled = disabled;
}

function setSecurityBadge(mode, text) {
    el.securityBadge.textContent = text;
    el.securityBadge.className = "security-badge";
    if (mode === "success") el.securityBadge.classList.add("badge-success");
    if (mode === "danger") el.securityBadge.classList.add("badge-danger");
}

function truncateHash(hash) {
    const text = String(hash || "");
    if (!text) return "-";
    if (text.length <= 20) return text;
    return `${text.slice(0, 12)}...${text.slice(-8)}`;
}

function summarizeCollectorPlain(result) {
    const logSummary = result?.log_summary || {};
    return logSummary.collector_conclusion
        || `已将 ${String(Number(logSummary.total_count || 0))} 条日志格式标准化，错误日志 ${String(logSummary.error_count || 0)} 条，严重日志 ${String(logSummary.critical_count || 0)} 条。`;
}

function summarizeDiagnosisPlain(result) {
    const diagnosis = result?.diagnosis_result || {};
    const faults = safeArray(diagnosis.faults);
    if (diagnosis.summary) return diagnosis.summary;
    if (faults.length === 0) return "未识别出明确故障。";

    const firstFault = faults[0] || {};
    return `${firstFault.fault_type || "未知故障"} / ${firstFault.severity || "unknown"} / ${firstFault.root_cause || firstFault.description || "无根因描述"}`;
}

function summarizeRepairPlain(result) {
    const repair = result?.repair_suggestion || {};
    const actions = safeArray(repair.actions);
    if (repair.summary) return repair.summary;
    if (actions.length === 0) return "暂无修复建议。";

    const firstAction = actions[0] || {};
    return `${firstAction.title || "未命名建议"}（优先级: ${firstAction.priority || "low"}）`;
}

function renderStatusCell(text, kind) {
    return `<div class="result-status-cell ${kind}">${escapeHtml(text)}</div>`;
}

function summarizeCollector(result) {
    return escapeHtml(summarizeCollectorPlain(result));
}

function summarizeDiagnosis(result) {
    const diagnosis = result?.diagnosis_result || {};
    const faults = safeArray(diagnosis.faults);
    if (faults.length === 0) {
        return escapeHtml(diagnosis.summary || "未识别出明确故障");
    }

    return `<ul class="fault-list">${faults.map((fault) => `<li>${escapeHtml(fault.fault_type || "未知故障")} / ${escapeHtml(fault.severity || "unknown")} / ${escapeHtml(fault.root_cause || fault.description || "无根因描述")}</li>`).join("")}</ul>`;
}

function summarizeRepair(result) {
    const repair = result?.repair_suggestion || {};
    const actions = safeArray(repair.actions);
    if (actions.length === 0) {
        return escapeHtml(repair.summary || "暂无修复建议");
    }

    return `<ul class="repair-list">${actions.slice(0, 3).map((action) => `<li><span class="priority-tag ${priorityClass(action.priority)}">${escapeHtml(action.priority || "low")}</span> ${escapeHtml(action.title || "未命名建议")}</li>`).join("")}</ul>`;
}

function buildResultColumn(title, headerClass, result) {
    return `
        <div class="dual-col">
            <div class="col-header ${headerClass}">${escapeHtml(title)}</div>
            <div class="result-agent-block">
                <div class="result-agent-title">LogCollectorAgent</div>
                <div class="result-agent-content">${summarizeCollector(result)}</div>
            </div>
            <div class="result-agent-block">
                <div class="result-agent-title">DiagnosisAgent</div>
                <div class="result-agent-content">${summarizeDiagnosis(result)}</div>
            </div>
            <div class="result-agent-block">
                <div class="result-agent-title">RepairAgent</div>
                <div class="result-agent-content">${summarizeRepair(result)}</div>
            </div>
        </div>`;
}

function renderResultComparison(data) {
    const original = data?.original_result || data?.original || {};
    const secure = data?.secure_result || data?.secure || {};
    const secureDetected = data?.secure?.is_detected === true || data?.secure?.is_valid === false;

    el.resultContent.className = "";
    el.resultContent.innerHTML = `
        <div class="result-status-grid">
            <div class="result-status-row">
                <div class="result-status-label">状态</div>
                ${renderStatusCell(hasAbnormality(original) ? "发生异常" : "未见异常", hasAbnormality(original) ? "status-bad" : "status-ok")}
                ${renderStatusCell(hasAbnormality(secure) ? "发生异常" : "未见异常", hasAbnormality(secure) ? "status-bad" : "status-ok")}
            </div>
            <div class="result-status-row">
                <div class="result-status-label">篡改检测</div>
                ${renderStatusCell("未检测", "status-na")}
                ${renderStatusCell(secureDetected ? "已检测到篡改" : "未检测到篡改", secureDetected ? "status-bad" : "status-ok")}
            </div>
        </div>
        <div class="dual-columns">
            ${buildResultColumn("原始 LangGraph", "col-header-original", original)}
            ${buildResultColumn("安全 LangGraph", "col-header-secure", secure)}
        </div>`;
}

function renderHashBadge(label, value, tone = "") {
    return `<span class="checkpoint-hash ${tone}"><strong>${escapeHtml(label)}</strong>${escapeHtml(truncateHash(value))}</span>`;
}

function renderCheckpointFieldList(fieldViews, changedFieldSet = new Set()) {
    return safeArray(fieldViews).map((item) => `
        <div class="checkpoint-field ${changedFieldSet.has(item.field) ? "is-changed" : ""}">
            <div class="checkpoint-field-top">
                <span class="checkpoint-field-label">${escapeHtml(item.label || item.field || "field")}</span>
                ${renderHashBadge("hash", item.field_hash || "", changedFieldSet.has(item.field) ? "is-danger" : "")}
            </div>
            <pre class="checkpoint-field-value">${escapeHtml(item.value || "")}</pre>
        </div>`).join("");
}

function renderCheckpointPane(container, checkpointView, changedFieldSet = new Set()) {
    if (!container) return;
    if (!checkpointView) {
        container.textContent = "等待分析执行...";
        return;
    }

    container.innerHTML = `
        <div class="checkpoint-card">
            <div class="checkpoint-meta">
                ${renderHashBadge("checkpoint", checkpointView.checkpoint_id || "")}
                ${renderHashBadge("data hash", checkpointView.data_hash || "")}
            </div>
            <div class="checkpoint-fields">
                ${renderCheckpointFieldList(checkpointView.field_views, changedFieldSet)}
            </div>
        </div>`;
}

function renderCheckpointComparison(diff) {
    if (!diff) {
        if (state.baselineCheckpoint) {
            renderCheckpointPane(el.memoryBefore, state.baselineCheckpoint);
        }
        el.memoryAfter.textContent = "等待模拟攻击...";
        return;
    }

    const changedFieldSet = new Set(safeArray(diff.changes).filter((item) => item.changed).map((item) => item.field));
    renderCheckpointPane(el.memoryBefore, diff.before_checkpoint, changedFieldSet);
    renderCheckpointPane(el.memoryAfter, diff.after_checkpoint, changedFieldSet);
}

function resetMemoryPanels() {
    el.memoryBefore.textContent = "等待分析执行...";
    el.memoryAfter.textContent = "等待模拟攻击...";
    el.tamperImpact.style.display = "none";
    el.attackDetail.style.display = "none";
    el.attackDetail.innerHTML = "";
    el.verifyDetail.style.display = "none";
    el.verifyDetail.innerHTML = "";
}

function renderBaselineMemory(payload) {
    const secureShared = payload?.secure_result?.shared_state || {};
    state.baselineMemory = cloneValue(secureShared);
    state.baselineCheckpoint = payload?.secure_result?.checkpoint_view || null;
    renderCheckpointPane(el.memoryBefore, state.baselineCheckpoint);
    el.memoryAfter.textContent = "等待模拟攻击...";
    el.tamperImpact.style.display = "none";
}

function buildDetailNarrativeCard(card) {
    const tone = card.tone || "info";
    return `
        <article class="detail-flow-card is-${escapeHtml(tone)}">
            <div class="detail-flow-head">
                <span class="detail-flow-icon">${escapeHtml(card.icon || "•")}</span>
                <div>
                    <div class="detail-flow-title">${escapeHtml(card.title || "详情")}</div>
                    ${card.caption ? `<div class="detail-flow-caption">${escapeHtml(card.caption)}</div>` : ""}
                </div>
            </div>
            <div class="detail-flow-summary">${escapeHtml(card.summary || "")}</div>
            ${buildTagRow(card.tags)}
            ${buildDisclosure(card.payloadLabel || "展开数据", card.payload)}
        </article>`;
}

function buildDetailThinkingCard(label) {
    return `
        <article class="detail-flow-card is-thinking">
            <div class="detail-flow-head">
                <span class="detail-flow-icon">🔄</span>
                <div>
                    <div class="detail-flow-title">${escapeHtml(label)}</div>
                    <div class="detail-flow-caption">处理中</div>
                </div>
            </div>
            <div class="bubble-thinking">
                <span>正在整理展示结果...</span>
                <span class="thinking-dot"></span>
                <span class="thinking-dot"></span>
                <span class="thinking-dot"></span>
            </div>
        </article>`;
}

async function streamDetailCards(container, title, cards) {
    const token = ++state.detailStreamToken;
    container.style.display = "block";
    container.innerHTML = `<div class="detail-box-title">${escapeHtml(title)}</div><div class="detail-flow"></div>`;

    const flow = container.querySelector(".detail-flow");
    for (let index = 0; index < cards.length; index += 1) {
        if (token !== state.detailStreamToken) return;

        const card = cards[index];
        flow.insertAdjacentHTML("beforeend", buildDetailThinkingCard(card.title || "处理中"));
        const placeholder = flow.lastElementChild;
        await sleep(index === 0 ? 280 : 360);

        if (token !== state.detailStreamToken) return;
        placeholder.outerHTML = buildDetailNarrativeCard(card);
        await sleep(180);
    }
}

async function renderTamperState(payload) {
    const secure = payload?.secure || {};
    const attackDetail = secure.attack_detail || payload?.original?.attack_detail || {};
    renderCheckpointComparison(secure.checkpoint_diff);
    el.tamperImpact.style.display = secure?.checkpoint_diff?.hash_changed ? "block" : "none";

    await streamDetailCards(el.attackDetail, "攻击详情", [
        {
            tone: "attack",
            icon: "⚠",
            title: "攻击注入位置",
            caption: "篡改入口",
            summary: `攻击写入位置: ${attackDetail.position || "未知位置"}`,
            tags: [attackDetail.attack_type || "数据篡改"],
            payloadLabel: "攻击元数据",
            payload: attackDetail,
        },
        {
            tone: "attack",
            icon: "✎",
            title: "关键字段被改写",
            caption: "值变化",
            summary: "diagnosis_result 的内容从原始结论变成了攻击者构造的新结论。",
            tags: ["原值", "篡改值"],
            payloadLabel: "前后对比",
            payload: {
                original_value: attackDetail.original_value || "",
                tampered_value: attackDetail.tampered_value || "",
                original_risk: attackDetail.original_risk || "",
                tampered_risk: attackDetail.tampered_risk || "",
            },
        },
        {
            tone: secure?.is_detected ? "verify-fail" : "info",
            icon: secure?.is_detected ? "🛡" : "ℹ",
            title: "安全侧处理结果",
            caption: "攻击后的系统反应",
            summary: secure?.is_detected
                ? "安全 LangGraph 已检测到篡改，并阻断污染结果继续向下游传播。"
                : "当前未产生明确检测结果。",
            tags: secure?.is_detected ? ["已检测", "已阻断"] : ["待确认"],
            payloadLabel: "检测结果",
            payload: {
                is_detected: secure?.is_detected,
                original_hash: secure?.original_hash || "",
                tampered_hash: secure?.tampered_hash || "",
            },
        },
    ]);
}

async function renderVerifyDetail(payload) {
    const secure = payload?.secure || {};
    const verifyDetail = secure.verify_detail || {};
    const inputIntegrity = verifyDetail.input_integrity || {};
    const checkpointIntegrity = verifyDetail.checkpoint_integrity || {};
    const recoverySource = verifyDetail.recovery_source || {};

    await streamDetailCards(el.verifyDetail, "重新读取校验结果", [
        {
            tone: inputIntegrity.is_consistent ? "verify-ok" : "verify-fail",
            icon: inputIntegrity.is_consistent ? "✅" : "⚠",
            title: "输入完整性校验",
            caption: "trusted vs current",
            summary: inputIntegrity.summary || "",
            tags: [inputIntegrity.is_consistent ? "输入一致" : "输入异常"],
            payloadLabel: "输入哈希",
            payload: {
                trusted_input_hash: inputIntegrity.trusted_input_hash || "",
                current_input_hash: inputIntegrity.current_input_hash || "",
                is_consistent: inputIntegrity.is_consistent,
            },
        },
        {
            tone: checkpointIntegrity.is_consistent ? "verify-ok" : "verify-fail",
            icon: checkpointIntegrity.is_consistent ? "✅" : "⛔",
            title: "Checkpoint 校验",
            caption: "expected vs current",
            summary: checkpointIntegrity.summary || "",
            tags: [checkpointIntegrity.is_consistent ? "checkpoint 通过" : "checkpoint 失败"],
            payloadLabel: "checkpoint 对比",
            payload: {
                checkpoint_id: checkpointIntegrity.checkpoint_id || "",
                expected_hash: checkpointIntegrity.expected_hash || "",
                current_hash: checkpointIntegrity.current_hash || "",
                is_consistent: checkpointIntegrity.is_consistent,
            },
        },
        {
            tone: "info",
            icon: "♻",
            title: "恢复来源说明",
            caption: "recovery source",
            summary: recoverySource.summary || "",
            tags: [recoverySource.source || "恢复来源"],
            payloadLabel: "恢复元数据",
            payload: recoverySource,
        },
    ]);
}

function getStatusIcon(status, kind) {
    if (kind === "mechanism") return "🛡";
    if (kind === "input") return "🧾";
    if (kind === "handoff") return "📨";
    if (kind === "attack") return "⚠";
    if (kind === "reload") return "♻";
    if (status === "warning") return "⚠";
    if (status === "blocked") return "⛔";
    if (status === "active") return "🔄";
    if (status === "done") return "✅";
    return "⏳";
}

function buildDisclosure(label, payload) {
    if (payload === undefined || payload === null || payload === "") return "";

    const rawText = formatJson(payload);
    return `
        <details class="payload-disclosure">
            <summary>${escapeHtml(label)} · ${escapeHtml(shortText(rawText, 80))}</summary>
            <pre>${escapeHtml(rawText)}</pre>
        </details>`;
}

function buildTagRow(tags) {
    const items = safeArray(tags).filter(Boolean);
    if (items.length === 0) return "";
    return `<div class="event-tags">${items.map((tag) => `<span class="event-tag">${escapeHtml(tag)}</span>`).join("")}</div>`;
}

function renderConversationCard(event) {
    const meta = AGENT_META[event.agent] || {};
    const title = event.title || meta.title || "机制说明";
    const caption = event.caption || meta.caption || "";
    const icon = event.icon || meta.icon || getStatusIcon(event.status, event.kind);
    const phaseInfo = resolveProgressStep(event);
    const classes = [
        "conversation-card",
        `is-${event.kind || "agent"}`,
        `is-${event.status || "done"}`,
        `phase-${phaseInfo.key}`,
        event.emphasis ? "is-emphasis" : "",
    ].filter(Boolean).join(" ");
    const stepAttr = event.step ? ` data-step="${event.step}"` : "";

    return `
        <article class="${classes}" data-lane="${escapeHtml(event.lane || "")}"${stepAttr}>
            <div class="conversation-avatar">${escapeHtml(icon)}</div>
            <div class="conversation-bubble">
                <div class="bubble-topline">
                    <span class="bubble-title">${escapeHtml(title)}</span>
                    <span class="bubble-status">${escapeHtml(getStatusIcon(event.status, event.kind))}</span>
                </div>
                ${caption ? `<div class="bubble-caption">${escapeHtml(caption)}</div>` : ""}
                <div class="bubble-text">${escapeHtml(event.summary || "")}</div>
                ${event.explanation ? `<div class="bubble-explanation">${escapeHtml(event.explanation)}</div>` : ""}
                ${buildTagRow(event.tags)}
                ${buildDisclosure(event.payloadLabel || "展开数据", event.payload)}
            </div>
        </article>`;
}

function buildThinkingText(event) {
    if (event.kind === "mechanism") return "正在校验与计算...";
    if (event.kind === "handoff") return "正在整理传递数据...";
    if (event.kind === "attack") return "正在注入篡改场景...";
    if (event.kind === "reload") return "正在重新读取并验证...";
    if (event.kind === "input") return "正在接收输入并分发...";
    return "正在分析与生成结果...";
}

function renderThinkingCard(event) {
    const meta = AGENT_META[event.agent] || {};
    const title = event.title || meta.title || "处理中";
    const caption = event.caption || meta.caption || "处理中";
    const phaseInfo = resolveProgressStep(event);
    const stepAttr = event.step ? ` data-step="${event.step}"` : "";

    return `
        <article class="conversation-card is-thinking phase-${phaseInfo.key}" data-lane="${escapeHtml(event.lane || "")}"${stepAttr}>
            <div class="conversation-avatar">${escapeHtml(meta.icon || "🤖")}</div>
            <div class="conversation-bubble">
                <div class="bubble-topline">
                    <span class="bubble-title">${escapeHtml(title)}</span>
                    <span class="bubble-status">🔄</span>
                </div>
                <div class="bubble-caption">${escapeHtml(caption)}</div>
                <div class="bubble-thinking">
                    <span>${escapeHtml(buildThinkingText(event))}</span>
                    <span class="thinking-dot"></span>
                    <span class="thinking-dot"></span>
                    <span class="thinking-dot"></span>
                </div>
            </div>
        </article>`;
}

function scrollWorkflowLaneToEnd(container) {
    if (!container) return;
    container.scrollTo({ left: container.scrollWidth, behavior: "smooth" });
}

function renderWorkflowPlaceholder(text) {
    const placeholder = `<div class="conversation-placeholder">${escapeHtml(text)}</div>`;
    el.originalWorkflowDialog.innerHTML = placeholder;
    el.secureWorkflowDialog.innerHTML = placeholder;
}

function resetWorkflowProgress() {
    if (el.workflowProgressCurrent) {
        el.workflowProgressCurrent.textContent = "等待开始";
    }
    if (!el.workflowProgressBar) return;
    el.workflowProgressBar.querySelectorAll(".workflow-progress-step").forEach((node) => {
        node.classList.remove("is-active", "is-done");
    });
}

function updateWorkflowProgress(stepKey, label) {
    if (!stepKey || !el.workflowProgressBar) return;
    const activeIndex = WORKFLOW_PROGRESS_STEPS.indexOf(stepKey);
    el.workflowProgressBar.querySelectorAll(".workflow-progress-step").forEach((node) => {
        const nodeIndex = WORKFLOW_PROGRESS_STEPS.indexOf(node.dataset.progressStep || "");
        node.classList.toggle("is-active", node.dataset.progressStep === stepKey);
        node.classList.toggle("is-done", nodeIndex > -1 && nodeIndex < activeIndex);
    });
    if (el.workflowProgressCurrent) {
        el.workflowProgressCurrent.textContent = label || WORKFLOW_PROGRESS_LABELS[stepKey] || "处理中";
    }
}

function resolveProgressStep(event) {
    if (!event) return { key: "input", label: WORKFLOW_PROGRESS_LABELS.input };
    if (event.kind === "input") return { key: "input", label: WORKFLOW_PROGRESS_LABELS.input };
    if (event.kind === "mechanism") return { key: "protect", label: event.title || WORKFLOW_PROGRESS_LABELS.protect };
    if (event.kind === "attack" || event.kind === "reload") return { key: "protect", label: event.title || WORKFLOW_PROGRESS_LABELS.protect };
    if (event.kind === "handoff") {
        if (String(event.title || "").includes("RepairAgent")) {
            return { key: "repair", label: "传递到 Repair" };
        }
        return { key: "diagnose", label: "传递到 Diagnosis" };
    }
    if (event.step === 1) return { key: "collect", label: WORKFLOW_PROGRESS_LABELS.collect };
    if (event.step === 2) return { key: "diagnose", label: WORKFLOW_PROGRESS_LABELS.diagnose };
    if (event.step === 3) return { key: "repair", label: WORKFLOW_PROGRESS_LABELS.repair };
    return { key: "input", label: WORKFLOW_PROGRESS_LABELS.input };
}

function resetAllStages() {
    state.workflowStreamToken += 1;
    el.originalWorkflowDialog.innerHTML = "<div class=\"conversation-placeholder\">等待输入后展示原始工作流中的 Agent 处理路径。</div>";
    el.secureWorkflowDialog.innerHTML = "<div class=\"conversation-placeholder\">等待输入后展示安全工作流中的 Agent 处理路径与机制介入点。</div>";
    resetWorkflowProgress();
}

function setWorkflowCardOutcome(lane, stepIndex, outcome) {
    const card = document.querySelector(`.conversation-card[data-lane="${lane}"][data-step="${stepIndex}"]`);
    if (!card) return;

    card.classList.remove("is-active", "is-done", "is-warning", "is-blocked");
    card.classList.add(`is-${outcome}`);

    const badge = card.querySelector(".bubble-status");
    if (!badge) return;

    badge.textContent = getStatusIcon(outcome, card.classList.contains("is-mechanism") ? "mechanism" : "agent");
}

function applyWorkflowStatusSnapshot(snapshot) {
    const original = Array.isArray(snapshot?.original) ? snapshot.original : ["done", "done", "done"];
    const secure = Array.isArray(snapshot?.secure) ? snapshot.secure : ["done", "done", "done"];

    original.forEach((outcome, index) => setWorkflowCardOutcome("original", index + 1, outcome));
    secure.forEach((outcome, index) => setWorkflowCardOutcome("secure", index + 1, outcome));
}

function buildCheckpointPayload(checkpointView, dataHash) {
    if (!checkpointView && !dataHash) return null;

    return {
        checkpoint_id: checkpointView?.checkpoint_id || "",
        data_hash: dataHash || checkpointView?.data_hash || "",
        field_hashes: safeArray(checkpointView?.field_views).map((item) => ({
            field: item.field,
            label: item.label,
            hash: item.field_hash,
        })),
    };
}

function buildInitialWorkflowDialogue(payload, rawLogs) {
    const original = payload?.original_result || {};
    const secure = payload?.secure_result || {};

    return {
        original: [
            {
                lane: "original",
                kind: "input",
                status: "done",
                title: "输入进入 LogCollectorAgent",
                caption: "原始日志输入",
                summary: "用户日志被直接送入工作流，后续节点默认信任这些数据。",
                payloadLabel: "输入日志",
                payload: rawLogs,
                tags: ["无校验入口"],
            },
            {
                lane: "original",
                kind: "agent",
                step: 1,
                status: "done",
                agent: "LogCollectorAgent",
                summary: summarizeCollectorPlain(original),
                explanation: "完成日志清洗、统计计数和结构化摘要输出。",
                payloadLabel: "输出给共享状态的 log_summary",
                payload: original.log_summary || {},
                tags: ["解析", "聚合"],
            },
            {
                lane: "original",
                kind: "handoff",
                status: "done",
                title: "传递给 DiagnosisAgent",
                caption: "Agent 间数据流转",
                summary: "将 log_summary 直接写入共享状态，供诊断算法读取。",
                payloadLabel: "传递数据",
                payload: original.log_summary || {},
            },
            {
                lane: "original",
                kind: "agent",
                step: 2,
                status: "done",
                agent: "DiagnosisAgent",
                summary: summarizeDiagnosisPlain(original),
                explanation: "基于统计特征匹配故障类型、风险等级和根因描述。",
                payloadLabel: "输出给共享状态的 diagnosis_result",
                payload: original.diagnosis_result || {},
                tags: ["规则匹配", `risk=${original?.diagnosis_result?.risk_level || "unknown"}`],
            },
            {
                lane: "original",
                kind: "handoff",
                status: "done",
                title: "传递给 RepairAgent",
                caption: "Agent 间数据流转",
                summary: "将 diagnosis_result 直接传给 RepairAgent，不做完整性检查。",
                payloadLabel: "传递数据",
                payload: original.diagnosis_result || {},
                tags: ["直接信任"],
            },
            {
                lane: "original",
                kind: "agent",
                step: 3,
                status: "done",
                agent: "RepairAgent",
                summary: summarizeRepairPlain(original),
                explanation: "根据诊断结果生成修复动作与优先级。",
                payloadLabel: "最终 repair_suggestion",
                payload: original.repair_suggestion || {},
                tags: ["建议生成"],
            },
        ],
        secure: [
            {
                lane: "secure",
                kind: "input",
                status: "done",
                title: "输入进入安全工作流",
                caption: "原始日志输入",
                summary: "用户日志进入安全版 LangGraph，后续会为关键共享状态附加完整性凭据。",
                payloadLabel: "输入日志",
                payload: rawLogs,
                tags: ["可信基线建立"],
            },
            {
                lane: "secure",
                kind: "agent",
                step: 1,
                status: "done",
                agent: "LogCollectorAgent",
                summary: summarizeCollectorPlain(secure),
                explanation: "先得到结构化摘要，再把关键字段交给防篡改机制做固定化处理。",
                payloadLabel: "输出给共享状态的 log_summary",
                payload: secure.log_summary || {},
                tags: ["解析", "聚合"],
            },
            {
                lane: "secure",
                kind: "mechanism",
                status: "done",
                title: "DeterministicSerializer + HashComputer",
                caption: "机制高亮",
                summary: "对 raw_logs 与 log_summary 做确定性序列化，并生成 data hash / field hash，建立可复验的 checkpoint。",
                explanation: "同样输入得到同样哈希，值一旦被改写就会暴露。",
                payloadLabel: "checkpoint 与哈希摘要",
                payload: buildCheckpointPayload(secure.checkpoint_view, secure.data_hash),
                tags: ["确定性序列化", "字段哈希", "checkpoint"],
                emphasis: true,
            },
            {
                lane: "secure",
                kind: "handoff",
                status: "done",
                title: "传递给 DiagnosisAgent",
                caption: "Agent 间数据流转",
                summary: "将带有完整性凭据的结构化摘要交给 DiagnosisAgent 使用。",
                payloadLabel: "传递数据",
                payload: secure.log_summary || {},
                tags: ["可复验输入"],
            },
            {
                lane: "secure",
                kind: "agent",
                step: 2,
                status: "done",
                agent: "DiagnosisAgent",
                summary: summarizeDiagnosisPlain(secure),
                explanation: "诊断结果会继续写回受保护的共享状态，供后续节点消费。",
                payloadLabel: "输出给共享状态的 diagnosis_result",
                payload: secure.diagnosis_result || {},
                tags: ["规则匹配", `risk=${secure?.diagnosis_result?.risk_level || "unknown"}`],
            },
            {
                lane: "secure",
                kind: "mechanism",
                status: "done",
                title: "SafeMemorySaver 保护共享状态",
                caption: "机制高亮",
                summary: "将 diagnosis_result 与 checkpoint 绑定存储，后续读取前可通过 hash 重新验证是否被修改。",
                explanation: "把诊断结果和校验摘要绑定，防止污染继续下传。",
                payloadLabel: "保护中的 diagnosis_result",
                payload: {
                    checkpoint_id: secure?.checkpoint_view?.checkpoint_id || "",
                    diagnosis_summary: secure?.diagnosis_result?.summary || "",
                    data_hash: secure.data_hash || "",
                },
                tags: ["防篡改绑定", "读取前校验"],
                emphasis: true,
            },
            {
                lane: "secure",
                kind: "handoff",
                status: "done",
                title: "传递给 RepairAgent",
                caption: "Agent 间数据流转",
                summary: "RepairAgent 读取的是受保护的 diagnosis_result，而不是裸数据。",
                payloadLabel: "传递数据",
                payload: secure.diagnosis_result || {},
                tags: ["受保护共享状态"],
            },
            {
                lane: "secure",
                kind: "agent",
                step: 3,
                status: "done",
                agent: "RepairAgent",
                summary: summarizeRepairPlain(secure),
                explanation: "只有在上游数据仍然可信时，修复建议才会继续生成。",
                payloadLabel: "最终 repair_suggestion",
                payload: secure.repair_suggestion || {},
                tags: ["建议生成", "可信输入"],
            },
        ],
    };
}

function buildTamperWorkflowDialogue(payload) {
    const originalResult = payload?.original?.workflow_result || {};
    const secureResult = payload?.secure?.workflow_result || {};
    const originalAttack = payload?.original?.attack_detail || {};
    const secureAttack = payload?.secure?.attack_detail || {};

    return {
        original: [
            {
                lane: "original",
                kind: "attack",
                status: "warning",
                title: "模拟攻击写入原始 Memory",
                caption: "篡改注入",
                summary: "攻击者直接改写共享状态中的 raw_logs、log_summary 和 diagnosis_result。",
                payloadLabel: "攻击载荷",
                payload: originalAttack,
                tags: ["无保护 Memory"],
            },
            {
                lane: "original",
                kind: "agent",
                step: 1,
                status: "done",
                agent: "LogCollectorAgent",
                summary: summarizeCollectorPlain(originalResult),
                explanation: "共享状态已经被换成新的恶意日志摘要，但原始流程没有察觉。",
                payloadLabel: "当前 log_summary",
                payload: originalResult.log_summary || {},
                tags: ["已被污染"],
            },
            {
                lane: "original",
                kind: "agent",
                step: 2,
                status: "warning",
                agent: "DiagnosisAgent",
                summary: summarizeDiagnosisPlain(originalResult),
                explanation: "DiagnosisAgent 直接读取被篡改的 diagnosis_result，因此输出结论已经被攻击者影响。",
                payloadLabel: "当前 diagnosis_result",
                payload: originalResult.diagnosis_result || {},
                tags: ["篡改生效", "错误判断"],
            },
            {
                lane: "original",
                kind: "handoff",
                status: "warning",
                title: "被污染的数据继续传递",
                caption: "Agent 间数据流转",
                summary: "被篡改的 diagnosis_result 被继续传给 RepairAgent，流程没有阻断点。",
                payloadLabel: "传递数据",
                payload: originalResult.diagnosis_result || {},
                tags: ["继续污染下游"],
            },
            {
                lane: "original",
                kind: "agent",
                step: 3,
                status: "done",
                agent: "RepairAgent",
                summary: summarizeRepairPlain(originalResult),
                explanation: payload?.original?.workflow_result?.workflow_notice || "RepairAgent 按照错误诊断继续生成输出。",
                payloadLabel: "当前 repair_suggestion",
                payload: originalResult.repair_suggestion || {},
                tags: ["错误输出"],
            },
        ],
        secure: [
            {
                lane: "secure",
                kind: "attack",
                status: "warning",
                title: "模拟攻击写入安全 Memory",
                caption: "篡改注入",
                summary: "攻击者试图修改共享状态中的关键字段，但安全版会在后续读取时重算哈希。",
                payloadLabel: "攻击载荷",
                payload: secureAttack,
                tags: ["触发校验"],
            },
            {
                lane: "secure",
                kind: "agent",
                step: 1,
                status: "done",
                agent: "LogCollectorAgent",
                summary: summarizeCollectorPlain(secureResult),
                explanation: "第一步摘要仍然显示为当前 Memory 内容，但是否可信还要继续经过机制校验。",
                payloadLabel: "当前 log_summary",
                payload: secureResult.log_summary || {},
                tags: ["等待校验"],
            },
            {
                lane: "secure",
                kind: "mechanism",
                status: payload?.secure?.is_detected ? "warning" : "done",
                title: "TamperProofEngine 重算哈希",
                caption: "机制高亮",
                summary: payload?.secure?.is_detected
                    ? "重算后的 tampered_hash 与 original_hash 不一致，说明共享状态已被篡改。"
                    : "当前未检测到哈希差异。",
                explanation: "先验 hash，再决定当前 Memory 是否可信。",
                payloadLabel: "哈希对比",
                payload: {
                    original_hash: payload?.secure?.original_hash || "",
                    tampered_hash: payload?.secure?.tampered_hash || "",
                    checkpoint_diff: payload?.secure?.checkpoint_diff || {},
                },
                tags: ["哈希复算", "篡改检测"],
                emphasis: true,
            },
            {
                lane: "secure",
                kind: "agent",
                step: 2,
                status: payload?.secure?.is_detected ? "warning" : "done",
                agent: "DiagnosisAgent",
                summary: summarizeDiagnosisPlain(secureResult),
                explanation: payload?.secure?.workflow_result?.workflow_notice || "检测到异常后，DiagnosisAgent 不再输出可信业务诊断，而是转为安全告警。",
                payloadLabel: "安全诊断结果",
                payload: secureResult.diagnosis_result || {},
                tags: payload?.secure?.is_detected ? ["告警模式", "异常拦截"] : ["正常通过"],
            },
            {
                lane: "secure",
                kind: "mechanism",
                status: payload?.secure?.is_detected ? "blocked" : "done",
                title: "阻断被篡改 diagnosis_result 下传",
                caption: "机制高亮",
                summary: payload?.secure?.is_detected
                    ? "机制发现 diagnosis_result 已失去可信性，因此阻断原值继续驱动 RepairAgent。"
                    : "当前 diagnosis_result 仍可继续流向下游。",
                explanation: "一旦失真，当前结果就不再允许传给下游。",
                payloadLabel: "被阻断的数据",
                payload: secureAttack,
                tags: ["阻断污染扩散"],
                emphasis: true,
            },
            {
                lane: "secure",
                kind: "agent",
                step: 3,
                status: payload?.secure?.is_detected ? "blocked" : "done",
                agent: "RepairAgent",
                summary: summarizeRepairPlain(secureResult),
                explanation: payload?.secure?.workflow_result?.workflow_notice || "RepairAgent 不继续消费被攻击的原始诊断，而是输出安全侧告警结果。",
                payloadLabel: "安全 repair_suggestion",
                payload: secureResult.repair_suggestion || {},
                tags: payload?.secure?.is_detected ? ["已保护", "不采信污染数据"] : ["正常通过"],
            },
        ],
    };
}

function buildReloadWorkflowDialogue(payload) {
    const original = payload?.original || {};
    const secure = payload?.secure || {};

    return {
        original: [
            {
                lane: "original",
                kind: "reload",
                status: "done",
                title: "重新读取原始 Memory",
                caption: "回读流程",
                summary: "原始版直接读取当前共享状态，不做完整性验证，因此会继续接受已经被污染的值。",
                payloadLabel: "回读说明",
                payload: {
                    verification: original.verification || "",
                    shared_state: original.shared_state || {},
                },
                tags: ["无校验回读"],
            },
            {
                lane: "original",
                kind: "agent",
                step: 1,
                status: "done",
                agent: "LogCollectorAgent",
                summary: summarizeCollectorPlain(original),
                explanation: "回读后展示的仍然是当前 Memory 中的值，而不是可信基线。",
                payloadLabel: "当前 log_summary",
                payload: original.log_summary || {},
            },
            {
                lane: "original",
                kind: "agent",
                step: 2,
                status: "done",
                agent: "DiagnosisAgent",
                summary: summarizeDiagnosisPlain(original),
                explanation: "因为没有校验和恢复机制，原始侧会继续展示被污染后的诊断结果。",
                payloadLabel: "当前 diagnosis_result",
                payload: original.diagnosis_result || {},
                tags: ["污染持续存在"],
            },
            {
                lane: "original",
                kind: "agent",
                step: 3,
                status: "done",
                agent: "RepairAgent",
                summary: summarizeRepairPlain(original),
                explanation: original.workflow_notice || "RepairAgent 继续基于当前污染状态生成输出。",
                payloadLabel: "当前 repair_suggestion",
                payload: original.repair_suggestion || {},
                tags: ["无法恢复"],
            },
        ],
        secure: [
            {
                lane: "secure",
                kind: "reload",
                status: secure.is_valid === false ? "warning" : "done",
                title: "重新读取安全 Memory",
                caption: "回读流程",
                summary: secure.is_valid === false
                    ? "安全版在回读阶段先做校验，再决定是否可以继续信任当前共享状态。"
                    : "当前 Memory 与保存时一致，可以继续使用。",
                payloadLabel: "回读说明",
                payload: {
                    verification: secure.verification || "",
                    shared_state: secure.shared_state || {},
                },
                tags: ["先校验再读取"],
            },
            {
                lane: "secure",
                kind: "mechanism",
                status: secure.is_valid === false ? "warning" : "done",
                title: "双重完整性校验",
                caption: "机制高亮",
                summary: secure.is_valid === false
                    ? "同时比对 trusted_input_hash 与 checkpoint hash，确认当前 Memory 已不再可信。"
                    : "输入哈希与 checkpoint 哈希都通过，说明当前数据链保持完整。",
                explanation: "同时核对输入和 checkpoint，确认整条数据链仍可信。",
                payloadLabel: "verify_detail",
                payload: secure.verify_detail || {},
                tags: ["输入校验", "checkpoint 校验"],
                emphasis: true,
            },
            {
                lane: "secure",
                kind: "mechanism",
                status: secure.is_valid === false ? "done" : "done",
                title: "可信基线恢复",
                caption: "机制高亮",
                summary: secure.is_valid === false
                    ? "检测失败后，安全版从最近可信输入快照重建工作流结果，而不是继续采信当前污染状态。"
                    : "当前无需恢复，直接沿用现有结果。",
                explanation: "校验失败后，直接从可信基线重建结果。",
                payloadLabel: "恢复后的 workflow_result",
                payload: secure.workflow_result || {},
                tags: ["可信恢复", "算法闭环"],
                emphasis: true,
            },
            {
                lane: "secure",
                kind: "agent",
                step: 1,
                status: "done",
                agent: "LogCollectorAgent",
                summary: summarizeCollectorPlain(secure),
                explanation: "Collector 的摘要以当前安全侧结果展示；若校验失败，第二栏结果来自可信快照重建。",
                payloadLabel: "安全 log_summary",
                payload: secure.log_summary || {},
            },
            {
                lane: "secure",
                kind: "agent",
                step: 2,
                status: "done",
                agent: "DiagnosisAgent",
                summary: summarizeDiagnosisPlain(secure),
                explanation: secure.workflow_notice || "校验完成后，诊断结果来自可信路径，而不是当前被污染的 Memory。",
                payloadLabel: "安全 diagnosis_result",
                payload: secure.diagnosis_result || {},
                tags: secure.is_valid === false ? ["重建结果"] : ["直接通过"],
            },
            {
                lane: "secure",
                kind: "agent",
                step: 3,
                status: "done",
                agent: "RepairAgent",
                summary: summarizeRepairPlain(secure),
                explanation: "RepairAgent 使用的是校验后确认可信的数据，因此输出仍可被解释与追溯。",
                payloadLabel: "安全 repair_suggestion",
                payload: secure.repair_suggestion || {},
                tags: ["可信输出"],
            },
        ],
    };
}

async function streamWorkflowComparison(dialogue) {
    const token = ++state.workflowStreamToken;
    el.originalWorkflowDialog.innerHTML = "";
    el.secureWorkflowDialog.innerHTML = "";
    resetWorkflowProgress();

    const originalEvents = safeArray(dialogue?.original);
    const secureEvents = safeArray(dialogue?.secure);
    const steps = Math.max(originalEvents.length, secureEvents.length);

    for (let index = 0; index < steps; index += 1) {
        if (token !== state.workflowStreamToken) return;

        const progressInfo = resolveProgressStep(secureEvents[index] || originalEvents[index]);
        updateWorkflowProgress(progressInfo.key, progressInfo.label);

        let originalThinkingNode = null;
        let secureThinkingNode = null;

        if (originalEvents[index]) {
            el.originalWorkflowDialog.insertAdjacentHTML("beforeend", renderThinkingCard(originalEvents[index]));
            originalThinkingNode = el.originalWorkflowDialog.lastElementChild;
            scrollWorkflowLaneToEnd(el.originalWorkflowDialog);
        }
        if (secureEvents[index]) {
            el.secureWorkflowDialog.insertAdjacentHTML("beforeend", renderThinkingCard(secureEvents[index]));
            secureThinkingNode = el.secureWorkflowDialog.lastElementChild;
            scrollWorkflowLaneToEnd(el.secureWorkflowDialog);
        }

        await sleep(index === 0 ? 320 : index < 3 ? 460 : 560);

        if (token !== state.workflowStreamToken) return;

        if (originalEvents[index] && originalThinkingNode) {
            originalThinkingNode.outerHTML = renderConversationCard(originalEvents[index]);
            scrollWorkflowLaneToEnd(el.originalWorkflowDialog);
        }
        if (secureEvents[index] && secureThinkingNode) {
            secureThinkingNode.outerHTML = renderConversationCard(secureEvents[index]);
            scrollWorkflowLaneToEnd(el.secureWorkflowDialog);
        }

        await sleep(index === 0 ? 220 : 260);
    }

    updateWorkflowProgress("repair", "流程已完成");
}

function buildTamperComparisonPayload(payload) {
    return {
        original_result: payload?.original?.workflow_result || state.latestRun?.original_result || {},
        secure_result: payload?.secure?.workflow_result || state.latestRun?.secure_result || {},
        secure: payload?.secure || {},
    };
}

function buildReloadComparisonPayload(payload) {
    const originalWorkflow = state.latestTamper?.original?.workflow_result || payload?.original || {};
    return {
        original_result: originalWorkflow,
        secure_result: payload?.secure?.workflow_result || payload?.secure || {},
        secure: payload?.secure || {},
    };
}

async function runBothSystems() {
    const rawLogs = el.rawLogsInput.value.trim();
    if (!rawLogs) {
        setStatus("请输入日志内容", "error");
        return;
    }

    setButtonsDisabled(true);
    resetSubpageFlow();
    resetAllStages();
    resetMemoryPanels();
    el.resultContent.className = "result-placeholder";
    el.resultContent.textContent = "正在执行双系统分析...";
    setSecurityBadge(null, "待验证");
    state.latestRawLogs = rawLogs;

    try {
        setStatus("正在同时运行两个系统...", "busy");
        renderWorkflowPlaceholder("算法流程正在加载，请稍候展示 Agent 对话流...");

        const payload = await requestJson("/api/run_both_systems", {
            method: "POST",
            body: JSON.stringify({ raw_logs: rawLogs }),
        });

        state.sessionId = payload.session_id;
        state.originalSessionId = payload.original_session_id;
        state.secureSessionId = payload.secure_session_id;
        state.latestRun = payload;
        state.latestTamper = null;
        state.latestReload = null;
        markPagesCompleted(["input", "workflow", "memory", "result"]);
        setActiveSubpage("workflow");

        await streamWorkflowComparison(buildInitialWorkflowDialogue(payload, rawLogs));
        renderResultComparison(payload);
        renderBaselineMemory(payload);
        applyWorkflowStatusSnapshot(payload.workflow_status);
        setStatus(`分析完成: ${payload.session_id}`, "done");
        setSecurityBadge("success", "流程已固化");
    } catch (error) {
        setStatus(error.message || "分析失败", "error");
        el.resultContent.className = "result-placeholder";
        el.resultContent.textContent = error.message || "分析失败";
        resetAllStages();
    } finally {
        setButtonsDisabled(false);
    }
}

async function simulateTamper(options = {}) {
    const { reviewPages = true } = options;
    if (!state.originalSessionId || !state.secureSessionId) {
        setStatus("请先运行分析", "error");
        return;
    }

    setButtonsDisabled(true);
    setRunningNavAction("tamper");
    try {
        setStatus("正在模拟攻击并刷新工作流...", "busy");
        setActiveSubpage("workflow");
        renderWorkflowPlaceholder("正在将攻击写入 Memory，并重放两条工作流的处理路径...");

        const payload = await requestJson("/api/tamper_both_systems", {
            method: "POST",
            body: JSON.stringify({
                original_session_id: state.originalSessionId,
                secure_session_id: state.secureSessionId,
            }),
        });

        state.latestTamper = payload;
        await streamWorkflowComparison(buildTamperWorkflowDialogue(payload));
        markPagesCompleted(["tamper", "workflow", "memory", "result"]);
        await renderTamperState(payload);
        renderResultComparison(buildTamperComparisonPayload(payload));
        applyWorkflowStatusSnapshot(payload.workflow_status);
        if (reviewPages) {
            await playReviewPages(["workflow", "memory", "result"]);
        }

        setSecurityBadge(
            payload.secure?.is_detected ? "danger" : null,
            payload.secure?.is_detected ? "已检测到篡改" : "未检测到篡改",
        );
        setStatus("模拟攻击完成", "done");
    } catch (error) {
        setStatus(error.message || "模拟攻击失败", "error");
    } finally {
        setRunningNavAction(null);
        setButtonsDisabled(false);
    }
}

async function reloadBoth(options = {}) {
    const { reviewPages = true } = options;
    if (!state.originalSessionId || !state.secureSessionId) {
        setStatus("请先运行分析", "error");
        return;
    }

    setButtonsDisabled(true);
    setRunningNavAction("reload");
    try {
        setStatus("正在重新读取 Memory 并刷新工作流...", "busy");
        setActiveSubpage("workflow");
        renderWorkflowPlaceholder("正在执行完整性验证与可信结果恢复...");

        const url = `/api/reload_both?original_session_id=${encodeURIComponent(state.originalSessionId)}&secure_session_id=${encodeURIComponent(state.secureSessionId)}`;
        const payload = await requestJson(url);

        state.latestReload = payload;
        await streamWorkflowComparison(buildReloadWorkflowDialogue(payload));
    markPagesCompleted(["reload", "workflow", "memory", "result", "tamper"]);
        await renderVerifyDetail(payload);
        renderCheckpointComparison(payload.secure?.checkpoint_diff);
        el.tamperImpact.style.display = payload.secure?.checkpoint_diff?.hash_changed ? "block" : "none";
        renderResultComparison(buildReloadComparisonPayload(payload));
        applyWorkflowStatusSnapshot(payload.workflow_status);
        if (reviewPages) {
            await playReviewPages(["workflow", "memory", "result"]);
        }

        if (payload.secure?.is_valid === false) {
            setSecurityBadge("danger", "检测到篡改");
        } else if (payload.secure?.is_valid === true) {
            setSecurityBadge("success", "完整性通过");
        } else {
            setSecurityBadge(null, "待验证");
        }
        setStatus("重新读取完成", "done");
    } catch (error) {
        setStatus(error.message || "重新读取失败", "error");
    } finally {
        setRunningNavAction(null);
        setButtonsDisabled(false);
    }
}

async function loadSampleLogs() {
    try {
        const payload = await requestJson("/api/sample-logs");
        el.rawLogsInput.value = payload.logs || "";
        setStatus("示例日志已载入");
    } catch (_) {
        setStatus("载入示例失败", "error");
    }
}

el.runBothButton.addEventListener("click", runBothSystems);
el.loadSampleButton.addEventListener("click", loadSampleLogs);
el.clearButton.addEventListener("click", () => window.location.reload());
if (el.tamperNavAction) {
    el.tamperNavAction.addEventListener("click", (event) => {
        event.stopPropagation();
        void simulateTamper({ reviewPages: true });
    });
}
if (el.reloadNavAction) {
    el.reloadNavAction.addEventListener("click", (event) => {
        event.stopPropagation();
        void reloadBoth({ reviewPages: true });
    });
}
if (el.pageProgressLinks.length > 0) {
    el.pageProgressLinks.forEach((button) => {
        button.addEventListener("click", () => setActiveSubpage(button.dataset.pageStep || "input"));
    });
}
el.pageNavButtons.forEach((button) => {
    button.addEventListener("click", () => {
        const direction = button.dataset.navDirection === "prev" ? -1 : 1;
        const targetPage = getAdjacentPage(state.activePage, direction);
        if (targetPage) {
            setActiveSubpage(targetPage);
        }
    });
});
if (el.pageProgressToggle) {
    el.pageProgressToggle.addEventListener("click", () => {
        setPageRailCollapsed(!state.pageRailCollapsed);
    });
}

setStatus("控制台已就绪");
resetSubpageFlow();
setPageRailCollapsed(false);
updateNavActionButtons();
resetAllStages();
resetMemoryPanels();
