/* ================================================================== */
/*  智能日志运维系统 - 三栏对比前端脚本                                 */
/* ================================================================== */

const state = {
    sessionId: null,
    originalSessionId: null,
    secureSessionId: null,
    baselineMemory: null,
    baselineCheckpoint: null,
    latestRun: null,
    latestTamper: null,
    latestReload: null,
};

const el = {
    rawLogsInput: document.getElementById("rawLogsInput"),
    submitStatus: document.getElementById("submitStatus"),
    runBothButton: document.getElementById("runBothButton"),
    loadSampleButton: document.getElementById("loadSampleButton"),
    clearButton: document.getElementById("clearButton"),
    tamperButton: document.getElementById("tamperButton"),
    reloadButton: document.getElementById("reloadButton"),
    securityBadge: document.getElementById("securityBadge"),
    resultContent: document.getElementById("resultContent"),
    memoryBefore: document.getElementById("memoryBefore"),
    memoryAfter: document.getElementById("memoryAfter"),
    tamperImpact: document.getElementById("tamperImpact"),
    attackDetail: document.getElementById("attackDetail"),
    verifyDetail: document.getElementById("verifyDetail"),
};

function escapeHtml(value) {
    return String(value)
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;")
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

function resetAllStages() {
    document.querySelectorAll(".stage-card").forEach((card) => {
        card.classList.remove("is-active", "is-done", "is-warning", "is-blocked");
        const icon = card.querySelector(".stage-status");
        if (icon) {
            icon.textContent = "⏳";
        }
    });
}

function animateStage(prefix, num, status) {
    const card = document.getElementById(`${prefix}-stage-${num}`);
    if (!card) return;

    const icon = card.querySelector(".stage-status");
    if (!icon) return;

    if (status === "active") {
        card.classList.add("is-active");
        card.classList.remove("is-done", "is-warning", "is-blocked");
        icon.textContent = "🔄";
        return;
    }

    card.classList.remove("is-active", "is-warning", "is-blocked");
    card.classList.add("is-done");
    icon.textContent = "✅";
}

function applyStageOutcome(prefix, stepIndex, outcome) {
    const card = document.getElementById(`${prefix}-stage-${stepIndex}`);
    if (!card) return;

    const icon = card.querySelector(".stage-status");
    card.classList.remove("is-active", "is-done", "is-warning", "is-blocked");

    if (outcome === "warning") {
        card.classList.add("is-warning");
        if (icon) icon.textContent = "⚠";
        return;
    }

    if (outcome === "blocked") {
        card.classList.add("is-blocked");
        if (icon) icon.textContent = "⛔";
        return;
    }

    card.classList.add("is-done");
    if (icon) icon.textContent = "✅";
}

function applyWorkflowStatusSnapshot(snapshot) {
    const original = Array.isArray(snapshot?.original) ? snapshot.original : ["done", "done", "done"];
    const secure = Array.isArray(snapshot?.secure) ? snapshot.secure : ["done", "done", "done"];

    original.forEach((outcome, index) => applyStageOutcome("orig", index + 1, outcome));
    secure.forEach((outcome, index) => applyStageOutcome("sec", index + 1, outcome));
}

async function animateBothStages() {
    const names = ["LogCollectorAgent", "DiagnosisAgent", "RepairAgent"];
    for (let index = 1; index <= 3; index += 1) {
        animateStage("orig", index, "active");
        animateStage("sec", index, "active");
        setStatus(`正在执行 ${names[index - 1]}...`, "busy");
        await sleep(400);
        animateStage("orig", index, "done");
        animateStage("sec", index, "done");
    }
}

async function rerunWorkflowVisual() {
    resetAllStages();
    await animateBothStages();
}

function setButtonsDisabled(disabled) {
    el.runBothButton.disabled = disabled;
    el.loadSampleButton.disabled = disabled;
    el.clearButton.disabled = disabled;
    el.tamperButton.disabled = disabled;
    el.reloadButton.disabled = disabled;
}

function setSecurityBadge(mode, text) {
    el.securityBadge.textContent = text;
    el.securityBadge.className = "security-badge";
    if (mode === "success") el.securityBadge.classList.add("badge-success");
    if (mode === "danger") el.securityBadge.classList.add("badge-danger");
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

function renderStatusCell(text, kind) {
    return `<div class="result-status-cell ${kind}">${escapeHtml(text)}</div>`;
}

function summarizeCollector(result) {
    const logSummary = result?.log_summary || {};
    return escapeHtml(
        logSummary.collector_conclusion ||
        `已将 ${String(Number(logSummary.total_count || 0))} 条日志格式标准化，错误日志 ${String(logSummary.error_count || 0)} 条，严重日志 ${String(logSummary.critical_count || 0)} 条。`,
    );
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

function formatMemoryBlock(sharedState) {
    return JSON.stringify(sharedState || {}, null, 2);
}

function truncateHash(hash) {
    const text = String(hash || "");
    if (!text) return "-";
    if (text.length <= 20) return text;
    return `${text.slice(0, 12)}...${text.slice(-8)}`;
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

function buildHighlightedMemory(beforeState, afterState) {
    const analysisBefore = beforeState?.analysis || "";
    const analysisAfter = afterState?.analysis || "";
    const rendered = escapeHtml(JSON.stringify(afterState || {}, null, 2));
    if (!analysisBefore || !analysisAfter || analysisBefore === analysisAfter) {
        return rendered;
    }

    return rendered.replaceAll(
        escapeHtml(analysisAfter),
        `<span class="tamper-highlight">${escapeHtml(analysisAfter)}</span>`,
    );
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
    state.baselineMemory = typeof structuredClone === "function"
        ? structuredClone(secureShared)
        : JSON.parse(JSON.stringify(secureShared));
    state.baselineCheckpoint = payload?.secure_result?.checkpoint_view || null;
    renderCheckpointPane(el.memoryBefore, state.baselineCheckpoint);
    el.memoryAfter.textContent = "等待模拟攻击...";
    el.tamperImpact.style.display = "none";
}

function renderTamperState(payload) {
    const secure = payload?.secure || {};
    const attackDetail = secure.attack_detail || payload?.original?.attack_detail || {};
    renderCheckpointComparison(secure.checkpoint_diff);
    el.tamperImpact.style.display = secure?.checkpoint_diff?.hash_changed ? "block" : "none";

    el.attackDetail.style.display = "block";
    el.attackDetail.innerHTML = `
        <div class="detail-box-title">攻击详情</div>
        <table class="detail-table">
            <tr>
                <td class="detail-label">位置</td>
                <td>${escapeHtml(attackDetail.position || "未知位置")}</td>
            </tr>
            <tr>
                <td class="detail-label">原始值</td>
                <td class="detail-original">${escapeHtml(attackDetail.original_value || "")}</td>
            </tr>
            <tr>
                <td class="detail-label">篡改值</td>
                <td class="detail-tampered">${escapeHtml(attackDetail.tampered_value || "")}</td>
            </tr>
            <tr>
                <td class="detail-label">攻击类型</td>
                <td>${escapeHtml(attackDetail.attack_type || "未知攻击类型")}</td>
            </tr>
        </table>`;
}

function renderVerifyDetail(payload) {
    const secure = payload?.secure || {};
    const verifyDetail = secure.verify_detail || {};
    const inputIntegrity = verifyDetail.input_integrity || {};
    const checkpointIntegrity = verifyDetail.checkpoint_integrity || {};
    const recoverySource = verifyDetail.recovery_source || {};

    el.verifyDetail.style.display = "block";
    el.verifyDetail.innerHTML = `
        <div class="detail-box-title">重新读取校验结果</div>
        <div class="verify-stack">
            <section class="verify-section ${inputIntegrity.is_consistent ? "is-ok" : "is-danger"}">
                <div class="verify-title">输入完整性校验</div>
                <div class="verify-summary">${escapeHtml(inputIntegrity.summary || "")}</div>
                <div class="verify-meta">${renderHashBadge("trusted", inputIntegrity.trusted_input_hash || "")}${renderHashBadge("current", inputIntegrity.current_input_hash || "", inputIntegrity.is_consistent ? "" : "is-danger")}</div>
            </section>
            <section class="verify-section ${checkpointIntegrity.is_consistent ? "is-ok" : "is-danger"}">
                <div class="verify-title">Checkpoint 校验</div>
                <div class="verify-summary">${escapeHtml(checkpointIntegrity.summary || "")}</div>
                <div class="verify-meta">${renderHashBadge("checkpoint", checkpointIntegrity.checkpoint_id || "")}${renderHashBadge("expected", checkpointIntegrity.expected_hash || "")}${renderHashBadge("current", checkpointIntegrity.current_hash || "", checkpointIntegrity.is_consistent ? "" : "is-danger")}</div>
            </section>
            <section class="verify-section is-info">
                <div class="verify-title">恢复来源说明</div>
                <div class="verify-summary">${escapeHtml(recoverySource.summary || "")}</div>
                <div class="verify-meta">${renderHashBadge("source", recoverySource.source || "")}${renderHashBadge("hash", recoverySource.source_hash || "")}</div>
            </section>
        </div>`;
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
    resetAllStages();
    resetMemoryPanels();
    el.resultContent.className = "result-placeholder";
    el.resultContent.textContent = "正在执行双系统分析...";
    setSecurityBadge(null, "待验证");

    try {
        setStatus("正在同时运行两个系统...", "busy");
        await animateBothStages();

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

        renderResultComparison(payload);
        renderBaselineMemory(payload);
        applyWorkflowStatusSnapshot(payload.workflow_status);
        setStatus(`分析完成: ${payload.session_id}`, "done");
    } catch (error) {
        setStatus(error.message || "分析失败", "error");
        el.resultContent.className = "result-placeholder";
        el.resultContent.textContent = error.message || "分析失败";
    } finally {
        setButtonsDisabled(false);
    }
}

async function simulateTamper() {
    if (!state.originalSessionId || !state.secureSessionId) {
        setStatus("请先运行分析", "error");
        return;
    }

    setButtonsDisabled(true);
    try {
        setStatus("正在模拟攻击并刷新工作流...", "busy");
        await rerunWorkflowVisual();

        const payload = await requestJson("/api/tamper_both_systems", {
            method: "POST",
            body: JSON.stringify({
                original_session_id: state.originalSessionId,
                secure_session_id: state.secureSessionId,
            }),
        });

        state.latestTamper = payload;
        renderTamperState(payload);
        renderResultComparison(buildTamperComparisonPayload(payload));
        applyWorkflowStatusSnapshot(payload.workflow_status);

        setSecurityBadge(
            payload.secure?.is_detected ? "danger" : null,
            payload.secure?.is_detected ? "已检测到篡改" : "未检测到篡改",
        );
        setStatus("模拟攻击完成", "done");
    } catch (error) {
        setStatus(error.message || "模拟攻击失败", "error");
    } finally {
        setButtonsDisabled(false);
    }
}

async function reloadBoth() {
    if (!state.originalSessionId || !state.secureSessionId) {
        setStatus("请先运行分析", "error");
        return;
    }

    setButtonsDisabled(true);
    try {
        setStatus("正在重新读取 Memory 并刷新工作流...", "busy");
        await rerunWorkflowVisual();

        const url = `/api/reload_both?original_session_id=${encodeURIComponent(state.originalSessionId)}&secure_session_id=${encodeURIComponent(state.secureSessionId)}`;
        const payload = await requestJson(url);

        state.latestReload = payload;
        renderVerifyDetail(payload);
        renderCheckpointComparison(payload.secure?.checkpoint_diff);
        el.tamperImpact.style.display = payload.secure?.checkpoint_diff?.hash_changed ? "block" : "none";
        renderResultComparison(buildReloadComparisonPayload(payload));
        applyWorkflowStatusSnapshot(payload.workflow_status);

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
el.tamperButton.addEventListener("click", simulateTamper);
el.reloadButton.addEventListener("click", reloadBoth);

setStatus("控制台已就绪");
resetAllStages();
resetMemoryPanels();