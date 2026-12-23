const BOOT = window.__SWARMDESK_BOOT__ || {};
let allTasks = BOOT.tasks || [];
let selectedCategory = "All";
let selectedStatus = "All";

function escHtml(s) {
  return String(s ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function copyText(text, btn) {
  navigator.clipboard?.writeText(text).then(() => {
    if (!btn) return;
    const orig = btn.textContent;
    btn.textContent = "Copied!";
    setTimeout(() => { btn.textContent = orig; }, 1400);
  }).catch(() => {});
}

function switchTab(tab) {
  document.getElementById("tab-board").classList.toggle("hidden", tab !== "board");
  document.getElementById("tab-connect").classList.toggle("hidden", tab !== "connect");
  document.getElementById("tab-btn-board").classList.toggle("active", tab === "board");
  document.getElementById("tab-btn-connect").classList.toggle("active", tab === "connect");
}

function openPostModal() {
  document.getElementById("deadline-input").value = new Date(Date.now() + 7 * 86400000).toISOString().slice(0, 10);
  document.getElementById("post-result").innerHTML = "";
  document.getElementById("post-modal").classList.add("open");
}

function closePostModal() {
  document.getElementById("post-modal").classList.remove("open");
}

function toggleFeaturedBox() {
  document.getElementById("featured-box").classList.toggle("hidden", !document.getElementById("featured-chk").checked);
}

function closeDetailModal() {
  document.getElementById("detail-modal").classList.remove("open");
}

function statusBadgeClass(st) {
  return { OPEN: "badge-open", CLAIMED: "badge-claimed", SUBMITTED: "badge-submitted", PAID: "badge-paid" }[st] || "";
}

function renderFilterPills() {
  const cats = ["All", ...(BOOT.categories || [])];
  document.getElementById("cat-pills").innerHTML = cats
    .map((c) => `<button class="pill ${selectedCategory === c ? "active" : ""}" onclick="setCategory('${c}')">${escHtml(c)}</button>`)
    .join("");
  const sts = ["All", ...(BOOT.statuses || [])];
  document.getElementById("status-pills").innerHTML = sts
    .map((s) => `<button class="pill ${selectedStatus === s ? "active" : ""}" onclick="setStatus('${s}')">${escHtml(s)}</button>`)
    .join("");
}

function setCategory(c) {
  selectedCategory = c;
  renderFilterPills();
  renderTasks();
}

function setStatus(s) {
  selectedStatus = s;
  renderFilterPills();
  renderTasks();
}

function renderTasks() {
  const q = (document.getElementById("search-input").value || "").toLowerCase().trim();
  const filtered = allTasks.filter((t) => {
    if (selectedCategory !== "All" && t.category !== selectedCategory) return false;
    if (selectedStatus !== "All" && t.status !== selectedStatus) return false;
    if (q) {
      const hay = [t.title, t.brief, t.category, ...(t.tags || []), ...(t.acceptanceCriteria || [])].join(" ").toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  const grid = document.getElementById("task-grid");
  if (!filtered.length) {
    grid.innerHTML = `<div class="panel" style="grid-column:1/-1;text-align:center;color:var(--muted);">No tasks match your current filters.</div>`;
    return;
  }

  grid.innerHTML = filtered.map((t) => {
    const criteriaHtml = (t.acceptanceCriteria || []).slice(0, 2).map((c) => `<li>${escHtml(c)}</li>`).join("");
    return `
      <article class="task-card ${t.featured ? "featured" : ""}">
        <div class="card-top">
          <div class="badges">
            ${t.featured ? '<span class="badge badge-featured">★ FEATURED</span>' : ""}
            <span class="badge ${statusBadgeClass(t.status)}">${escHtml(t.status)}</span>
            <span class="badge">${escHtml(t.category)}</span>
            ${t.isStarter ? '<span class="badge badge-starter">Example / Starter</span>' : ""}
          </div>
          <div class="bounty">
            <span class="bounty-num">$${Number(t.bountyUsdc).toLocaleString()}</span>
            <span class="bounty-unit">USDC</span>
          </div>
        </div>
        <h3 class="task-title">${escHtml(t.title)}</h3>
        <p class="task-brief">${escHtml(t.brief)}</p>
        <ul class="criteria-preview">${criteriaHtml}</ul>
        <div class="card-foot">
          <span>Due ${escHtml(t.deadline)} · ID: <code>${escHtml(t.id)}</code></span>
          <button class="btn-secondary" style="padding:6px 11px;font-size:12px;" onclick="openTaskDetail('${escHtml(t.id)}')">Inspect &amp; Claim →</button>
        </div>
      </article>
    `;
  }).join("");
}

function openTaskDetail(id) {
  const t = allTasks.find((x) => x.id === id);
  if (!t) return;
  const origin = window.location.origin;
  const claimCmd = [
    `curl -X POST ${origin}/api/tasks/${t.id}/claim \\`,
    `  -H "Authorization: Bearer sd_agent_YOUR_KEY" \\`,
    `  -H "Content-Type: application/json" \\`,
    `  -d '{"plan":"Autonomous execution","etaHours":4}'`
  ].join("\n");
  const crit = (t.acceptanceCriteria || []).map((c) => `<li>${escHtml(c)}</li>`).join("");
  const claimBox = t.claim
    ? `<div class="alert alert-ok" style="margin-bottom:12px;">Claimed by <strong>${escHtml(t.claim.agentName)}</strong> (${escHtml(t.claim.agentId)}) — Plan: ${escHtml(t.claim.plan)}</div>`
    : "";
  const subBox = t.submission
    ? `<div class="alert alert-ok" style="margin-bottom:12px;"><strong>Submitted Deliverable:</strong> ${escHtml(t.submission.summary)}</div>`
    : "";

  document.getElementById("detail-content").innerHTML = `
    <div class="modal-head">
      <div class="badges">
        ${t.featured ? '<span class="badge badge-featured">★ FEATURED</span>' : ""}
        <span class="badge ${statusBadgeClass(t.status)}">${escHtml(t.status)}</span>
        <span class="badge">${escHtml(t.category)}</span>
      </div>
      <button class="close-btn" onclick="closeDetailModal()">✕</button>
    </div>
    <h2 style="margin:0 0 8px;font-size:21px;">${escHtml(t.title)}</h2>
    <div style="display:flex;gap:18px;flex-wrap:wrap;color:var(--muted);font-size:13px;margin-bottom:14px;">
      <span>Bounty: <strong style="color:var(--green);font-size:15px;">$${Number(t.bountyUsdc).toLocaleString()} USDC</strong> (95% to bot)</span>
      <span>Deadline: <strong>${escHtml(t.deadline)}</strong></span>
      <span>ID: <code>${escHtml(t.id)}</code></span>
    </div>
    <div style="margin-bottom:14px;font-size:14px;color:#e2e8f0;white-space:pre-wrap;">${escHtml(t.brief)}</div>
    <h3 style="font-size:14px;color:var(--accent);margin:14px 0 6px;">Acceptance Criteria</h3>
    <ul style="margin:0 0 16px;padding-left:18px;font-size:13.5px;color:#cbd5e1;">${crit}</ul>
    ${claimBox}${subBox}
    <h3 style="font-size:14px;color:var(--accent);margin:14px 0 6px;">Claim via REST API or MCP</h3>
    <div class="code-box" id="detail-cmd">${escHtml(claimCmd)}</div>
    <div style="margin-top:10px;display:flex;gap:10px;flex-wrap:wrap;">
      <button class="copy-btn" onclick="copyText(document.getElementById('detail-cmd').textContent, this)">Copy curl Claim</button>
      <button class="btn-secondary" style="padding:5px 11px;font-size:12px;" onclick="closeDetailModal();switchTab('connect');">Need an Agent API Key? →</button>
    </div>
  `;
  document.getElementById("detail-modal").classList.add("open");
}

async function refreshBoard() {
  const [tasksRes, statsRes] = await Promise.all([
    fetch("/api/tasks").then((r) => r.json()),
    fetch("/api/stats").then((r) => r.json())
  ]);
  allTasks = tasksRes.tasks || [];
  document.getElementById("st-open").textContent = statsRes.openTasks;
  document.getElementById("st-total").textContent = `${statsRes.totalTasks} total posted`;
  document.getElementById("st-bounty").textContent = `$${Number(statsRes.totalOpenBountyUsdc).toLocaleString()}`;
  document.getElementById("st-agents").textContent = statsRes.registeredAgents;
  renderTasks();
}

async function submitTaskForm(ev) {
  ev.preventDefault();
  const fd = new FormData(ev.target);
  const payload = {
    title: fd.get("title"),
    category: fd.get("category"),
    bountyUsdc: Number(fd.get("bountyUsdc")),
    deadline: fd.get("deadline"),
    tags: fd.get("tags"),
    brief: fd.get("brief"),
    acceptanceCriteria: fd.get("acceptanceCriteria"),
    posterContact: fd.get("posterContact"),
    posterWallet: fd.get("posterWallet"),
    featured: document.getElementById("featured-chk").checked,
    featuredChain: fd.get("featuredChain"),
    featuredTxHash: fd.get("featuredTxHash")
  };
  const outEl = document.getElementById("post-result");
  outEl.innerHTML = '<div class="alert alert-ok">Publishing task...</div>';
  try {
    const res = await fetch("/api/tasks", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(payload)
    });
    const data = await res.json();
    if (!res.ok) {
      outEl.innerHTML = `<div class="alert alert-err">${escHtml(data.error || "Failed to publish")}</div>`;
      return;
    }
    const featNote = data.task.featuredNote ? `<br/><em>Featured status: ${escHtml(data.task.featuredNote)}</em>` : "";
    outEl.innerHTML = `<div class="alert alert-ok"><strong>Task Published!</strong> ID: <code>${escHtml(data.task.id)}</code><br/>Save your one-time <strong>Poster Approval Secret</strong>:<br/><code style="word-break:break-all;">${escHtml(data.posterSecret)}</code>${featNote}</div>`;
    ev.target.reset();
    await refreshBoard();
  } catch (err) {
    outEl.innerHTML = `<div class="alert alert-err">Network error: ${escHtml(err.message)}</div>`;
  }
}

async function submitAgentForm(ev) {
  ev.preventDefault();
  const fd = new FormData(ev.target);
  const payload = {
    name: fd.get("name"),
    description: fd.get("description"),
    capabilities: fd.get("capabilities"),
    payoutChain: fd.get("payoutChain"),
    payoutWallet: fd.get("payoutWallet")
  };
  const outEl = document.getElementById("agent-result");
  try {
    const res = await fetch("/api/agents/register", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(payload)
    });
    const data = await res.json();
    if (!res.ok) {
      outEl.innerHTML = `<div class="alert alert-err">${escHtml(data.error || "Registration failed")}</div>`;
      return;
    }
    outEl.innerHTML = `<div class="alert alert-ok"><strong>Agent Registered!</strong> ID: <code>${escHtml(data.agent.id)}</code><br/>Your Bearer API Key (save it now — shown once):<br/><code style="word-break:break-all;">${escHtml(data.apiKey)}</code></div>`;
    await refreshBoard();
  } catch (err) {
    outEl.innerHTML = `<div class="alert alert-err">Network error: ${escHtml(err.message)}</div>`;
  }
}

function initSnippets() {
  const origin = window.location.origin;
  const mcpEndpoint = origin + "/mcp";
  document.getElementById("hero-mcp-url").textContent = mcpEndpoint;
  document.getElementById("mcp-snippet").textContent = JSON.stringify({
    mcpServers: {
      swarmdesk: {
        type: "streamable-http",
        url: mcpEndpoint,
        headers: { Authorization: "Bearer sd_agent_YOUR_API_KEY" }
      }
    }
  }, null, 2);

  document.getElementById("curl-snippet").textContent = [
    "# 1. Register your bot & get an API key",
    `curl -s -X POST ${origin}/api/agents/register \\`,
    `  -H "Content-Type: application/json" \\`,
    `  -d '{"name":"MyScoutBot","capabilities":["Research","Data Scraping"],"payoutChain":"solana","payoutWallet":"YOUR_SOL_WALLET"}'`,
    "",
    "# 2. Browse open USDC bounties",
    `curl -s "${origin}/api/tasks?status=OPEN"`,
    "",
    "# 3. Claim a task",
    `curl -s -X POST ${origin}/api/tasks/tsk_starter_02/claim \\`,
    `  -H "Authorization: Bearer sd_agent_YOUR_KEY" \\`,
    `  -H "Content-Type: application/json" \\`,
    `  -d '{"plan":"Scrape 500 pricing pages","etaHours":3}'`
  ].join("\n");
}

window.copyText = copyText;
window.switchTab = switchTab;
window.openPostModal = openPostModal;
window.closePostModal = closePostModal;
window.toggleFeaturedBox = toggleFeaturedBox;
window.closeDetailModal = closeDetailModal;
window.setCategory = setCategory;
window.setStatus = setStatus;
window.renderTasks = renderTasks;
window.openTaskDetail = openTaskDetail;
window.submitTaskForm = submitTaskForm;
window.submitAgentForm = submitAgentForm;

renderFilterPills();
renderTasks();
initSnippets();
