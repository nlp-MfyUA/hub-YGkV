/* 购物助手前端交互逻辑：消费者友好对话体验 + 后台助手设置 */

const CATEGORY_ORDER = ["presale", "aftersale", "logistics", "return_exchange"];
const CONSUMER_ROLE_NAMES = {
  presale: "售前客服",
  aftersale: "售后客服",
  logistics: "物流客服",
  return_exchange: "退换货客服",
};

const state = {
  view: "chat",
  sidebarCollapsed: false, // 每次进入页面默认展开左侧菜单
  history: [],
  config: null,
  agentMeta: [],
  streaming: false,
  abortController: null,
  configDirty: false,
  agentCardsRendered: false,
};

const $ = (id) => document.getElementById(id);

function showToast(msg) {
  const el = $("toast");
  el.textContent = msg;
  el.classList.remove("hidden");
  clearTimeout(showToast._timer);
  showToast._timer = setTimeout(() => el.classList.add("hidden"), 2800);
}

function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function renderMarkdown(raw) {
  if (!raw) return "";
  const codeBlocks = [];
  let text = String(raw).replace(/```(\w*)\n([\s\S]*?)```/g, (_, _lang, code) => {
    const idx = codeBlocks.length;
    codeBlocks.push(`<pre><code>${escapeHtml(code.replace(/\n$/, ""))}</code></pre>`);
    return `@@CODEBLOCK_${idx}@@`;
  });

  text = escapeHtml(text);
  text = text.replace(/`([^`\n]+)`/g, "<code>$1</code>");
  text = text.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");

  const lines = text.split("\n");
  const out = [];
  let inUl = false;
  let inOl = false;

  const closeLists = () => {
    if (inUl) { out.push("</ul>"); inUl = false; }
    if (inOl) { out.push("</ol>"); inOl = false; }
  };

  for (const line of lines) {
    const trimmed = line.trim();
    const cbMatch = trimmed.match(/^@@CODEBLOCK_(\d+)@@$/);
    if (cbMatch) {
      closeLists();
      out.push(codeBlocks[Number(cbMatch[1])]);
      continue;
    }
    const hMatch = trimmed.match(/^(#{1,4})\s+(.+)$/);
    if (hMatch) {
      closeLists();
      out.push(`<h${hMatch[1].length}>${hMatch[2]}</h${hMatch[1].length}>`);
      continue;
    }
    const ulMatch = trimmed.match(/^[-*•]\s+(.+)$/);
    if (ulMatch) {
      if (inOl) { out.push("</ol>"); inOl = false; }
      if (!inUl) { out.push("<ul>"); inUl = true; }
      out.push(`<li>${ulMatch[1]}</li>`);
      continue;
    }
    const olMatch = trimmed.match(/^\d+[.)、]\s+(.+)$/);
    if (olMatch) {
      if (inUl) { out.push("</ul>"); inUl = false; }
      if (!inOl) { out.push("<ol>"); inOl = true; }
      out.push(`<li>${olMatch[1]}</li>`);
      continue;
    }
    if (!trimmed) {
      closeLists();
      continue;
    }
    closeLists();
    out.push(`<p>${line}</p>`);
  }
  closeLists();
  return out.join("");
}

function getConsumerLabel(category) {
  return CONSUMER_ROLE_NAMES[category] || "购物助手";
}

function setSidebarCollapsed(collapsed) {
  state.sidebarCollapsed = Boolean(collapsed);
  $("appShell").classList.toggle("sidebar-collapsed", state.sidebarCollapsed);
  const toggleBtn = $("btnToggleSidebar");
  toggleBtn.setAttribute("aria-expanded", String(!state.sidebarCollapsed));
  toggleBtn.setAttribute("title", state.sidebarCollapsed ? "展开菜单" : "折叠菜单");
}

function switchView(view) {
  state.view = view;
  $("viewChat").classList.toggle("active", view === "chat");
  $("viewConfig").classList.toggle("active", view === "config");
  $("tabChat").classList.toggle("active", view === "chat");
  $("tabConfig").classList.toggle("active", view === "config");
  $("tabChat").setAttribute("aria-selected", String(view === "chat"));
  $("tabConfig").setAttribute("aria-selected", String(view === "config"));
  $("btnNewChat").classList.toggle("hidden", view !== "chat");
  if (view === "chat") {
    $("pageTitle").textContent = "购物助手";
    $("pageSubtitle").textContent = "售前咨询 · 售后服务 · 物流配送 · 退换货";
  } else {
    $("pageTitle").textContent = "助手设置";
    $("pageSubtitle").textContent = "配置问题分流与各客服专员参数";
  }
}

function setDirty(flag) {
  state.configDirty = flag;
  $("dirtyDot").classList.toggle("hidden", !flag);
}

/* 数据驱动渲染 4 个专业客服设置卡片 */
function ensureAgentConfigCards(agentMeta) {
  if (state.agentCardsRendered) return;
  const container = $("agentConfigContainer");
  container.innerHTML = agentMeta
    .map((meta) => {
      const cat = escapeHtml(meta.category);
      const label = escapeHtml(meta.category_label);
      const roleTitle = escapeHtml(getConsumerLabel(meta.category));
      const focus = escapeHtml(meta.service_focus);
      return `
        <section class="cfg-card cfg-card-${cat}" data-role="${cat}">
          <div class="cfg-card-head">
            <div>
              <div class="cfg-badge badge-${cat}">${label}服务</div>
              <h3>${roleTitle}</h3>
              <p>${focus}</p>
            </div>
            <div class="cfg-card-actions">
              <button class="btn btn-subtle btn-sync-others" type="button" data-role="${cat}">同步连接到其余客服</button>
              <button class="btn btn-subtle btn-test" type="button" data-role="${cat}">测试连接</button>
              <button class="btn btn-subtle btn-reset" type="button" data-role="${cat}">恢复默认</button>
              <button class="btn btn-primary btn-save-one" type="button" data-role="${cat}">保存</button>
            </div>
          </div>

          <div class="cfg-grid">
            <label class="field">
              <span>客服名称</span>
              <input id="${cat}_display_name" type="text" />
            </label>

            <label class="field">
              <span>接口地址</span>
              <input id="${cat}_base_url" type="url" placeholder="https://api.example.com/v1" />
            </label>

            <label class="field">
              <span>模型名称</span>
              <div class="model-pick-row">
                <input id="${cat}_model" type="text" list="${cat}_models_list" />
                <datalist id="${cat}_models_list"></datalist>
                <button class="btn btn-subtle btn-fetch-models" type="button" data-role="${cat}">拉取列表</button>
              </div>
            </label>

            <label class="field">
              <span>访问密钥 <em id="${cat}_key_status" class="key-hint"></em></span>
              <div class="key-row">
                <input id="${cat}_api_key" type="password" placeholder="本地无鉴权服务可留空" autocomplete="new-password" />
                <label class="clear-key-toggle">
                  <input id="${cat}_clear_key" type="checkbox" /> 清空
                </label>
              </div>
            </label>

            <label class="field">
              <span>回复创意度（0–2）</span>
              <input id="${cat}_temperature" type="number" min="0" max="2" step="0.1" />
            </label>

            <label class="field">
              <span>最大输出长度</span>
              <input id="${cat}_max_tokens" type="number" min="64" max="32768" step="64" />
            </label>

            <label class="field">
              <span>请求超时（秒）</span>
              <input id="${cat}_timeout_sec" type="number" min="5" max="300" step="5" />
            </label>

            <label class="field field-span-2">
              <span>客服角色指令</span>
              <textarea id="${cat}_system_prompt" rows="4"></textarea>
            </label>
          </div>

          <div id="status_${cat}" class="test-status hidden"></div>
        </section>
      `;
    })
    .join("");

  container.querySelectorAll(".btn-save-one").forEach((btn) => {
    btn.addEventListener("click", async () => {
      try {
        await saveConfig(btn.getAttribute("data-role"));
      } catch (err) {
        showToast(err.message);
      }
    });
  });
  container.querySelectorAll(".btn-reset").forEach((btn) => {
    btn.addEventListener("click", () => resetConfig(btn.getAttribute("data-role")));
  });
  container.querySelectorAll(".btn-test").forEach((btn) => {
    btn.addEventListener("click", () => testRoleConnection(btn.getAttribute("data-role")));
  });
  container.querySelectorAll(".btn-fetch-models").forEach((btn) => {
    btn.addEventListener("click", () => fetchModelsForRole(btn.getAttribute("data-role")));
  });
  container.querySelectorAll(".btn-sync-others").forEach((btn) => {
    btn.addEventListener("click", () => syncConnectionToOtherAgents(btn.getAttribute("data-role")));
  });

  state.agentCardsRendered = true;
}

function populateConfigForm(cfg) {
  state.config = cfg;
  state.agentMeta = cfg.agent_meta || state.agentMeta;
  ensureAgentConfigCards(state.agentMeta);

  $("jev_endpoint").value = cfg.jev.endpoint || "";
  $("jev_model").value = cfg.jev.model || "";
  $("jev_api_key").value = "";
  $("jev_clear_key").checked = false;
  $("jev_key_status").textContent = cfg.jev.has_api_key
    ? `已配置 (${cfg.jev.api_key_masked})`
    : "未配置";
  $("jev_timeout_sec").value = cfg.jev.timeout_sec ?? 20;
  $("jev_history_rounds").value = cfg.jev.history_rounds ?? 3;
  $("jev_route_instructions").value = cfg.jev.route_instructions || "";
  $("jev_non_shopping_criteria").value = cfg.jev.non_shopping_criteria || "";
  $("jev_presale_criteria").value = cfg.jev.presale_criteria || "";
  $("jev_aftersale_criteria").value = cfg.jev.aftersale_criteria || "";
  $("jev_logistics_criteria").value = cfg.jev.logistics_criteria || "";
  $("jev_return_exchange_criteria").value = cfg.jev.return_exchange_criteria || "";

  for (const cat of CATEGORY_ORDER) {
    const aCfg = cfg.agents[cat];
    $(`${cat}_display_name`).value = aCfg.display_name || "";
    $(`${cat}_base_url`).value = aCfg.base_url || "";
    $(`${cat}_model`).value = aCfg.model || "";
    $(`${cat}_api_key`).value = "";
    $(`${cat}_clear_key`).checked = false;
    $(`${cat}_key_status`).textContent = aCfg.has_api_key
      ? `已配置 (${aCfg.api_key_masked})`
      : "未设置（本地无鉴权可留空）";
    $(`${cat}_temperature`).value = aCfg.temperature ?? 0.5;
    $(`${cat}_max_tokens`).value = aCfg.max_tokens ?? 4096;
    $(`${cat}_timeout_sec`).value = aCfg.timeout_sec ?? 60;
    $(`${cat}_system_prompt`).value = aCfg.system_prompt || "";
  }
  setDirty(false);
}

function collectJevPatch() {
  return {
    endpoint: $("jev_endpoint").value.trim(),
    model: $("jev_model").value.trim(),
    api_key: $("jev_api_key").value.trim() || null,
    clear_api_key: $("jev_clear_key").checked,
    timeout_sec: Number($("jev_timeout_sec").value) || 20,
    history_rounds: Number($("jev_history_rounds").value),
    route_instructions: $("jev_route_instructions").value.trim(),
    non_shopping_criteria: $("jev_non_shopping_criteria").value.trim(),
    presale_criteria: $("jev_presale_criteria").value.trim(),
    aftersale_criteria: $("jev_aftersale_criteria").value.trim(),
    logistics_criteria: $("jev_logistics_criteria").value.trim(),
    return_exchange_criteria: $("jev_return_exchange_criteria").value.trim(),
  };
}

function collectAgentPatch(cat) {
  return {
    display_name: $(`${cat}_display_name`).value.trim(),
    base_url: $(`${cat}_base_url`).value.trim(),
    model: $(`${cat}_model`).value.trim(),
    api_key: $(`${cat}_api_key`).value.trim() || null,
    clear_api_key: $(`${cat}_clear_key`).checked,
    temperature: Number($(`${cat}_temperature`).value),
    max_tokens: Number($(`${cat}_max_tokens`).value) || 4096,
    timeout_sec: Number($(`${cat}_timeout_sec`).value) || 60,
    system_prompt: $(`${cat}_system_prompt`).value,
  };
}

function syncConnectionToOtherAgents(sourceCat) {
  const baseUrl = $(`${sourceCat}_base_url`).value;
  const model = $(`${sourceCat}_model`).value;
  const apiKey = $(`${sourceCat}_api_key`).value;
  const clearKey = $(`${sourceCat}_clear_key`).checked;

  for (const cat of CATEGORY_ORDER) {
    if (cat === sourceCat) continue;
    $(`${cat}_base_url`).value = baseUrl;
    $(`${cat}_model`).value = model;
    if (apiKey.trim()) $(`${cat}_api_key`).value = apiKey;
    $(`${cat}_clear_key`).checked = clearKey;
  }
  setDirty(true);
  showToast("已将当前连接参数同步到其余 3 个客服（请点击保存全部设置）");
}

async function loadConfig() {
  const res = await fetch("/api/config");
  if (!res.ok) throw new Error("无法加载设置");
  populateConfigForm(await res.json());
}

async function saveConfig(scope = "all") {
  const patch = {};
  if (scope === "all" || scope === "jev") {
    patch.jev = collectJevPatch();
  }
  if (scope === "all") {
    patch.agents = {};
    for (const cat of CATEGORY_ORDER) {
      patch.agents[cat] = collectAgentPatch(cat);
    }
  } else if (CATEGORY_ORDER.includes(scope)) {
    patch.agents = { [scope]: collectAgentPatch(scope) };
  }

  const res = await fetch("/api/config", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(patch),
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.detail || "保存设置失败");
  populateConfigForm(data.config);
  showToast("设置已保存并立即生效");
}

async function resetConfig(scope) {
  const label =
    scope === "all"
      ? "全部设置"
      : scope === "jev"
        ? "智能分流模型设置"
        : `${getConsumerLabel(scope)}设置`;
  if (!window.confirm(`确定将「${label}」恢复为默认配置？`)) return;

  const res = await fetch("/api/config/reset", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ scope }),
  });
  const data = await res.json();
  if (!res.ok) {
    showToast(data.detail || "恢复默认失败");
    return;
  }
  populateConfigForm(data.config);
  showToast(`已恢复「${label}」默认配置`);
}

function setTestStatus(role, kind, text) {
  const el = $(`status_${role}`);
  if (!el) return;
  el.className = `test-status ${kind}`;
  el.textContent = text;
  el.classList.remove("hidden");
}

async function testRoleConnection(role) {
  setTestStatus(role, "loading", "正在测试连接...");
  const body = role === "jev" ? { jev: collectJevPatch() } : { agent: collectAgentPatch(role) };
  try {
    const res = await fetch(`/api/config/test/${role}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const data = await res.json();
    if (!res.ok) {
      setTestStatus(role, "err", `连接失败：${data.detail || res.statusText}`);
      return;
    }
    if (role === "jev") {
      setTestStatus(role, "ok", `连接正常 · 响应耗时 ${data.latency_ms} ms`);
    } else {
      setTestStatus(
        role,
        "ok",
        `连接正常 · 响应耗时 ${data.latency_ms} ms · 返回 "${data.preview}"`
      );
    }
  } catch (err) {
    setTestStatus(role, "err", `请求异常：${err.message}`);
  }
}

async function fetchModelsForRole(cat) {
  setTestStatus(cat, "loading", "正在拉取模型列表...");
  try {
    const res = await fetch("/api/config/models", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        role: cat,
        base_url: $(`${cat}_base_url`).value.trim(),
        api_key: $(`${cat}_api_key`).value.trim() || null,
        clear_api_key: $(`${cat}_clear_key`).checked,
      }),
    });
    const data = await res.json();
    if (!res.ok) {
      setTestStatus(cat, "err", data.detail || "拉取失败");
      return;
    }
    $(`${cat}_models_list`).innerHTML = (data.models || [])
      .map((m) => `<option value="${escapeHtml(m.id)}">${escapeHtml(m.display_name)}</option>`)
      .join("");
    setTestStatus(cat, "ok", `已拉取 ${data.models.length} 个可用模型，可在输入框下拉选择。`);
  } catch (err) {
    setTestStatus(cat, "err", `拉取异常：${err.message}`);
  }
}

/* 消费者对话流与友好等待态反馈 */
function scrollChatToBottom() {
  const sc = $("chatScroll");
  sc.scrollTop = sc.scrollHeight;
}

function appendUserMessage(text) {
  $("emptyState").classList.add("hidden");
  const row = document.createElement("div");
  row.className = "msg-row user";
  const bubble = document.createElement("div");
  bubble.className = "user-bubble";
  bubble.textContent = text;
  row.appendChild(bubble);
  $("messageList").appendChild(row);
  scrollChatToBottom();
}

function buildWaitingPanelHtml(labelText, elapsedText) {
  return `
    <div class="waiting-panel">
      <div class="waiting-status-row">
        <div class="waiting-status-left">
          <span class="pulse-dot" aria-hidden="true"></span>
          <span class="waiting-label">${escapeHtml(labelText)}</span>
        </div>
        <span class="waiting-timer">${escapeHtml(elapsedText)}</span>
      </div>
      <div class="skeleton-lines" aria-hidden="true">
        <div class="skeleton-line w-92"></div>
        <div class="skeleton-line w-76"></div>
        <div class="skeleton-line w-52"></div>
      </div>
    </div>
  `;
}

function createAssistantCard() {
  const row = document.createElement("div");
  row.className = "msg-row assistant";
  row.innerHTML = `
    <article class="assistant-card">
      <div class="decision-strip">
        <div class="decision-left">
          <span class="route-pill pill-pending">购物助手</span>
        </div>
      </div>
      <div class="assistant-body">
        ${buildWaitingPanelHtml("正在理解您的问题...", "0.0s")}
      </div>
    </article>
  `;
  $("messageList").appendChild(row);
  scrollChatToBottom();

  const body = row.querySelector(".assistant-body");
  const startedAt = performance.now();
  let timerId = null;
  let waitingLabel = "正在理解您的问题...";

  const updateWaitingDom = () => {
    const labelEl = body.querySelector(".waiting-label");
    const timerEl = body.querySelector(".waiting-timer");
    if (labelEl) labelEl.textContent = waitingLabel;
    if (timerEl) {
      const sec = ((performance.now() - startedAt) / 1000).toFixed(1);
      timerEl.textContent = `${sec}s`;
    }
  };

  timerId = window.setInterval(updateWaitingDom, 100);

  return {
    card: row.querySelector(".assistant-card"),
    left: row.querySelector(".decision-left"),
    body,
    category: null,
    setWaitingText(text) {
      waitingLabel = text;
      updateWaitingDom();
    },
    stopWaitingTimer() {
      if (timerId !== null) {
        window.clearInterval(timerId);
        timerId = null;
      }
    },
  };
}

function renderAssistantIdentity(ui, isShopping, category) {
  ui.card.className = "assistant-card";
  if (!isShopping) {
    ui.card.classList.add("cat-unknown");
    ui.left.innerHTML = '<span class="route-pill pill-unknown">购物助手</span>';
    return;
  }
  const safeCat = escapeHtml(category || "presale");
  const roleLabel = escapeHtml(getConsumerLabel(category));
  ui.card.classList.add(`cat-${safeCat}`);
  ui.left.innerHTML = `<span class="route-pill pill-${safeCat}">购物助手 · ${roleLabel}</span>`;
}

function setStreamingUI(active) {
  state.streaming = active;
  $("btnSend").disabled = active;
  $("btnStop").classList.toggle("hidden", !active);
}

async function sendMessage(rawText) {
  const text = rawText.trim();
  if (!text || state.streaming) return;

  appendUserMessage(text);
  const ui = createAssistantCard();
  const historySnapshot = state.history.slice(-12);

  state.abortController = new AbortController();
  setStreamingUI(true);

  let fullReply = "";
  let hasFirstToken = false;
  let hadError = false;
  let wasShopping = false;

  try {
    const res = await fetch("/api/chat/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message: text, history: historySnapshot }),
      signal: state.abortController.signal,
    });
    if (!res.ok || !res.body) {
      throw new Error("服务暂时不可用，请稍后重试");
    }

    const reader = res.body.getReader();
    const decoder = new TextDecoder("utf-8");
    let buffer = "";

    const handleBlock = (block) => {
      let eventName = "message";
      const dataLines = [];
      for (const line of block.split(/\r?\n/)) {
        if (line.startsWith("event:")) eventName = line.slice(6).trim();
        else if (line.startsWith("data:")) dataLines.push(line.slice(5).trim());
      }
      if (!dataLines.length) return;
      const data = JSON.parse(dataLines.join("\n"));

      if (eventName === "route_decision") {
        ui.category = data.category;
        wasShopping = Boolean(data.is_shopping);
        renderAssistantIdentity(ui, wasShopping, ui.category);
        if (wasShopping) {
          ui.setWaitingText(`已为您转接${getConsumerLabel(ui.category)}，正在准备回复...`);
        }
      } else if (eventName === "status") {
        if (!hasFirstToken) {
          const roleName = getConsumerLabel(ui.category);
          if (data.phase === "thinking") {
            ui.setWaitingText(`${roleName}正在为您整理详细解答，请稍候...`);
          } else if (data.phase === "connecting") {
            ui.setWaitingText(`正在接通${roleName}...`);
          }
        }
      } else if (eventName === "token") {
        if (!hasFirstToken) {
          hasFirstToken = true;
          ui.stopWaitingTimer();
        }
        fullReply += data.text || "";
        ui.body.innerHTML = renderMarkdown(fullReply) + '<span class="streaming-cursor"></span>';
        scrollChatToBottom();
      } else if (eventName === "done") {
        ui.stopWaitingTimer();
        ui.category = data.category || ui.category;
        wasShopping = Boolean(data.is_shopping);
        fullReply = data.reply || fullReply;
        renderAssistantIdentity(ui, wasShopping, ui.category);
        if (!wasShopping) {
          ui.body.innerHTML = `<div class="reject-reply">${escapeHtml(fullReply)}</div>`;
        } else {
          ui.body.innerHTML = renderMarkdown(fullReply);
        }
        scrollChatToBottom();
      } else if (eventName === "error") {
        hadError = true;
        ui.stopWaitingTimer();
        ui.card.classList.add("cat-error");
        ui.left.innerHTML = '<span class="route-pill pill-error">购物助手</span>';
        ui.body.innerHTML = `<div class="error-text">${escapeHtml(data.message || "服务开小差了，请稍后再试")}</div>`;
      }
    };

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const parts = buffer.split(/\r?\n\r?\n/);
      buffer = parts.pop() || "";
      for (const part of parts) {
        if (part.trim()) handleBlock(part);
      }
    }
    if (buffer.trim()) handleBlock(buffer);

    if (!hadError && fullReply && wasShopping) {
      state.history.push({ role: "user", content: text });
      state.history.push({ role: "assistant", content: fullReply });
    }
  } catch (err) {
    ui.stopWaitingTimer();
    if (err.name === "AbortError") {
      ui.body.innerHTML = fullReply
        ? renderMarkdown(fullReply) + '<p class="meta-mono">（已停止回复）</p>'
        : '<p class="meta-mono">（已停止回复）</p>';
    } else {
      ui.card.classList.add("cat-error");
      ui.left.innerHTML = '<span class="route-pill pill-error">购物助手</span>';
      ui.body.innerHTML = `<div class="error-text">${escapeHtml(err.message)}</div>`;
    }
  } finally {
    ui.stopWaitingTimer();
    setStreamingUI(false);
    state.abortController = null;
  }
}

function clearChat() {
  if (state.streaming && state.abortController) {
    state.abortController.abort();
  }
  state.history = [];
  $("messageList").innerHTML = "";
  $("emptyState").classList.remove("hidden");
  $("chatInput").focus();
}

function bindEvents() {
  $("btnToggleSidebar").addEventListener("click", () => {
    setSidebarCollapsed(!state.sidebarCollapsed);
  });
  $("tabChat").addEventListener("click", () => switchView("chat"));
  $("tabConfig").addEventListener("click", () => switchView("config"));
  $("btnNewChat").addEventListener("click", clearChat);

  $("chatForm").addEventListener("submit", (e) => {
    e.preventDefault();
    const input = $("chatInput");
    const val = input.value;
    input.value = "";
    input.style.height = "auto";
    sendMessage(val);
  });

  $("chatInput").addEventListener("input", (e) => {
    const el = e.target;
    el.style.height = "auto";
    el.style.height = Math.min(el.scrollHeight, 160) + "px";
  });

  $("chatInput").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      $("chatForm").requestSubmit();
    }
  });

  $("btnStop").addEventListener("click", () => {
    if (state.abortController) state.abortController.abort();
  });

  document.querySelectorAll(".sample-btn").forEach((btn) => {
    btn.addEventListener("click", () => sendMessage(btn.getAttribute("data-prompt") || ""));
  });

  $("viewConfig").addEventListener("input", () => setDirty(true));
  $("viewConfig").addEventListener("change", () => setDirty(true));

  $("btnSaveAll").addEventListener("click", async () => {
    try {
      await saveConfig("all");
    } catch (err) {
      showToast(err.message);
    }
  });
  $("btnResetAll").addEventListener("click", () => resetConfig("all"));

  document.querySelectorAll(".cfg-card-jev .btn-save-one").forEach((btn) => {
    btn.addEventListener("click", async () => {
      try {
        await saveConfig("jev");
      } catch (err) {
        showToast(err.message);
      }
    });
  });
  document.querySelectorAll(".cfg-card-jev .btn-reset").forEach((btn) => {
    btn.addEventListener("click", () => resetConfig("jev"));
  });
  document.querySelectorAll(".cfg-card-jev .btn-test").forEach((btn) => {
    btn.addEventListener("click", () => testRoleConnection("jev"));
  });
}

(async function init() {
  setSidebarCollapsed(false);
  bindEvents();
  try {
    await loadConfig();
  } catch (err) {
    showToast(`加载设置失败：${err.message}`);
  }
})();
