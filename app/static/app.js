const userId = localStorage.getItem("fridgechef_user") || "demo-user";
let sessionId = localStorage.getItem("fridgechef_session") || null;
let selectedFiles = [];
let latestResult = null;
let activeCookingSession = null;
let currentTab = "sessions";

const $ = (selector) => document.querySelector(selector);
const messages = $("#messages");
const input = $("#messageInput");
marked.setOptions({ breaks: true, gfm: true });

function escapeHtml(value) {
  const node = document.createElement("div");
  node.textContent = value ?? "";
  return node.innerHTML;
}

function addMessage(role, content, result = null) {
  $(".welcome")?.remove();
  const row = document.createElement("article");
  row.className = `message ${role}`;
  const avatar = role === "user" ? "Bạn" : "AI";
  const body = role === "assistant" ? marked.parse(content || "") : escapeHtml(content);
  row.innerHTML = `<div class="avatar">${avatar}</div><div class="bubble">${body}</div>`;
  if (result?.recipes?.length) {
    const cards = document.createElement("div");
    cards.className = "recipe-cards";
    result.recipes.slice(0, 3).forEach((recipe) => {
      const card = document.createElement("article");
      card.className = "recipe-mini";
      card.innerHTML = `
        <span>CÔNG THỨC ĐỀ XUẤT</span>
        <h4>${escapeHtml(recipe.title || "Món ăn")}</h4>
        <p>Độ phù hợp: ${Math.min(100, Math.round((recipe.score || 0) * 100))}%</p>
        <div class="recipe-actions">
          <button class="cook-button">Nấu món này</button>
          <button class="save-button">Lưu</button>
        </div>`;
      card.querySelector(".cook-button").onclick = () => startCooking(recipe);
      const saveButton = card.querySelector(".save-button");
      saveButton.onclick = () => saveRecipe(recipe, saveButton);
      cards.appendChild(card);
    });
    row.querySelector(".bubble").appendChild(cards);
  }
  messages.appendChild(row);
  scrollMessages();
  return row;
}

function scrollMessages() {
  requestAnimationFrame(() => {
    messages.scrollTop = messages.scrollHeight;
  });
}

function addThinking() {
  const row = addMessage("assistant", '<div class="thinking"><i></i><i></i><i></i><span>Planner đang phân tích mục tiêu...</span></div>');
  row.dataset.thinking = "true";
  return row;
}

async function sendMessage(textOverride = "") {
  const text = (textOverride || input.value).trim();
  if (!text && !selectedFiles.length) return;
  addMessage("user", text || `Đã gửi ${selectedFiles.length} ảnh`);
  input.value = "";
  autoResize();
  const files = [...selectedFiles];
  clearAttachments();
  const thinking = addThinking();
  setBusy(true);
  try {
    const result = files.length ? await sendWithImages(text, files) : await sendStream(text);
    latestResult = result;
    sessionId = result.session_id;
    localStorage.setItem("fridgechef_session", sessionId);
    const debugEl = $("#sessionDebugId");
    if (debugEl) debugEl.textContent = `(Session: ${sessionId})`;
    thinking.remove();
    addMessage("assistant", result.answer, result);
    renderTrace(result.trace || []);
    await Promise.all([loadMemory(), loadSidebar()]);
  } catch (error) {
    thinking.remove();
    addMessage("assistant", `**Không thể xử lý yêu cầu:** ${error.message}`);
  } finally {
    setBusy(false);
  }
}

async function sendWithImages(text, files) {
  const form = new FormData();
  form.append("message", text || "Nhận diện nguyên liệu trong các ảnh và gợi ý món phù hợp.");
  form.append("user_id", userId);
  if (sessionId) form.append("session_id", sessionId);
  files.forEach((file) => form.append("files", file));
  const response = await fetch("/api/agent/run", { method: "POST", body: form });
  if (!response.ok) throw new Error(await readError(response));
  return response.json();
}

async function sendStream(text) {
  const response = await fetch("/api/agent/stream", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ message: text, user_id: userId, session_id: sessionId }),
  });
  if (!response.ok || !response.body) throw new Error(await readError(response));
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let finalResult = null;
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const blocks = buffer.split("\n\n");
    buffer = blocks.pop() || "";
    blocks.forEach((block) => {
      const event = block.match(/^event:\s*(.+)$/m)?.[1];
      const data = block.match(/^data:\s*(.+)$/m)?.[1];
      if (!data) return;
      const payload = JSON.parse(data);
      if (event === "trace") appendTrace(payload);
      if (event === "final") finalResult = payload;
    });
  }
  if (!finalResult) throw new Error("Luồng phản hồi kết thúc không hợp lệ.");
  return finalResult;
}

async function readError(response) {
  try {
    const body = await response.json();
    return typeof body.detail === "string" ? body.detail : "Máy chủ không phản hồi.";
  } catch {
    return "Máy chủ không phản hồi.";
  }
}

async function startCooking(recipe) {
  const response = await fetch("/api/cooking/sessions", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      user_id: userId,
      chat_session_id: sessionId,
      recipe_title: recipe.title,
      recipe,
    }),
  });
  if (!response.ok) {
    addMessage("assistant", `**Không thể bắt đầu nấu:** ${await readError(response)}`);
    return;
  }
  activeCookingSession = (await response.json()).cooking_session;
  renderCookingPanel(activeCookingSession);
  addMessage(
    "assistant",
    `### Bắt đầu Cooking Mode\nMình đã tạo phiên nấu **${activeCookingSession.recipe_title}**. Hãy làm từng bước trong bảng **Tiến độ & bộ nhớ**; trạng thái sẽ được lưu tự động.`
  );
  openPanel("memory");
  await loadMemory();
}

async function loadActiveCooking(showResume = false) {
  const params = new URLSearchParams({ user_id: userId });
  if (sessionId) params.set("session_id", sessionId);
  const response = await fetch(`/api/cooking/sessions/active?${params}`);
  if (!response.ok) return;
  const loaded = (await response.json()).cooking_session;
  activeCookingSession = loaded?.id ? loaded : null;
  renderCookingPanel(activeCookingSession);
  if (showResume && activeCookingSession?.id && activeCookingSession.status !== "completed") {
    renderResumeCard(activeCookingSession);
  }
}

function renderResumeCard(cookingSession) {
  if ($("#resumeCookingCard")) return;
  const card = document.createElement("section");
  card.id = "resumeCookingCard";
  card.className = "resume-card";
  const completed = cookingSession.completed_steps || 0;
  card.innerHTML = `
    <strong>Tiếp tục món ${escapeHtml(cookingSession.recipe_title)}?</strong>
    <p>Lần trước bạn đã hoàn thành ${completed}/${cookingSession.total_steps} bước. Có thể tiếp tục từ bước ${cookingSession.current_step} hoặc bắt đầu lại.</p>
    <div><button data-action="continue">Tiếp tục</button><button class="secondary" data-action="restart">Bắt đầu lại</button></div>`;
  card.querySelectorAll("button").forEach((button) => {
    button.onclick = async () => {
      await resumeCooking(button.dataset.action);
      card.remove();
      openPanel("memory");
    };
  });
  messages.prepend(card);
}

function renderCookingPanel(cookingSession) {
  const panel = $("#cookingPanel");
  if (!cookingSession) {
    panel.innerHTML = `
      <div class="cooking-empty">
        <span class="cooking-icon">01</span>
        <strong>Chưa có món đang nấu</strong>
        <p>Chọn “Nấu món này” trong một công thức để bắt đầu hướng dẫn từng bước.</p>
      </div>`;
    return;
  }
  const recipe = cookingSession.recipe || {};
  const statusLabel = {
    active: "Đang nấu",
    paused: "Đã tạm dừng",
    completed: "Đã hoàn thành",
  }[cookingSession.status] || cookingSession.status;
  const ingredients = (recipe.ingredients || []).map((item) => `
    <div><span><b>✓</b> ${escapeHtml(item.name)}</span><span>${escapeHtml(item.quantity)}</span></div>`).join("");
  const steps = (cookingSession.steps || []).map((step) => {
    const current = step.step_number === cookingSession.current_step && cookingSession.status !== "completed";
    const completed = step.status === "completed";
    const action = current
      ? `<button data-step="${step.step_number}">Hoàn thành bước</button>`
      : completed ? "<em>Đã hoàn thành</em>" : "";
    return `
      <div class="cooking-step ${current ? "current" : ""} ${completed ? "completed" : ""}">
        <span class="step-number">${completed ? "✓" : step.step_number}</span>
        <div class="step-body"><p>${escapeHtml(step.instruction)}</p>${action}</div>
      </div>`;
  }).join("");
  panel.innerHTML = `
    <article class="cooking-card">
      <div class="cooking-summary">
        <span class="eyebrow">${escapeHtml(statusLabel)}</span>
        <h4>${escapeHtml(cookingSession.recipe_title)}</h4>
        <div class="cooking-meta">
          <span>${recipe.duration_minutes || 15} phút</span>
          <span>${escapeHtml(recipe.difficulty || "Dễ")}</span>
          <span>${recipe.servings || 2} người</span>
        </div>
        <div class="progress-track"><i style="width:${cookingSession.progress_percent || 0}%"></i></div>
        <div class="progress-caption"><span>${cookingSession.completed_steps}/${cookingSession.total_steps} bước</span><span>${cookingSession.progress_percent || 0}%</span></div>
      </div>
      <div class="ingredient-checklist"><strong>Nguyên liệu</strong>${ingredients}</div>
      <div class="cooking-steps"><strong class="steps-title">Các bước thực hiện</strong>${steps}</div>
      ${cookingSession.status === "completed"
        ? '<div class="cooking-complete">Món ăn đã hoàn thành và được lưu vào lịch sử.</div>'
        : `<div class="cooking-controls">
            <button class="secondary" data-control="pause">Tạm dừng</button>
            <button class="secondary" data-control="restart">Bắt đầu lại</button>
          </div>`}
    </article>`;
  panel.querySelectorAll("[data-step]").forEach((button) => {
    button.onclick = () => completeCookingStep(Number(button.dataset.step));
  });
  panel.querySelector('[data-control="pause"]')?.addEventListener("click", pauseCooking);
  panel.querySelector('[data-control="restart"]')?.addEventListener("click", () => resumeCooking("restart"));
}

async function completeCookingStep(stepNumber) {
  if (!activeCookingSession) return;
  const response = await fetch(
    `/api/cooking/sessions/${encodeURIComponent(activeCookingSession.id)}/steps/${stepNumber}/complete`,
    { method: "POST" }
  );
  if (!response.ok) {
    addMessage("assistant", `**Không thể cập nhật bước:** ${await readError(response)}`);
    return;
  }
  const payload = await response.json();
  activeCookingSession = payload.cooking_session;
  renderCookingPanel(activeCookingSession);
  if (activeCookingSession.status === "completed") {
    const used = (payload.ingredient_usage_log || []).map((item) => {
      const amount = Number(item.quantity_used).toLocaleString("vi-VN");
      return `${item.ingredient} x${amount}${item.unit ? ` ${item.unit}` : ""}`;
    });
    const usageText = used.length
      ? ` Nguyên liệu đã trừ: **${used.join(", ")}**.`
      : "";
    addMessage("assistant", `Bạn đã hoàn thành **${activeCookingSession.recipe_title}**. Mình đã cập nhật tồn kho và lưu món vào lịch sử.${usageText}`);
  }
  await Promise.all([loadMemory(), loadSidebar()]);
}

async function pauseCooking() {
  if (!activeCookingSession) return;
  const response = await fetch(`/api/cooking/sessions/${encodeURIComponent(activeCookingSession.id)}/pause`, { method: "POST" });
  if (!response.ok) return;
  activeCookingSession = (await response.json()).cooking_session;
  renderCookingPanel(activeCookingSession);
}

async function resumeCooking(action) {
  if (!activeCookingSession) return;
  const response = await fetch(`/api/cooking/sessions/${encodeURIComponent(activeCookingSession.id)}/resume`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ action }),
  });
  if (!response.ok) return;
  activeCookingSession = (await response.json()).cooking_session;
  renderCookingPanel(activeCookingSession);
}

function renderTrace(trace) {
  $("#traceList").innerHTML = "";
  trace.forEach(appendTrace);
}

function appendTrace(item) {
  const row = document.createElement("div");
  row.className = "trace-item";
  const detail = item.tool || item.reason || item.content?.rationale || item.summary || "";
  row.innerHTML = `<b>${escapeHtml(String(item.phase || "step").toUpperCase())}</b><span>${escapeHtml(typeof detail === "string" ? detail : JSON.stringify(detail))}</span>`;
  $("#traceList").appendChild(row);
}

async function loadMemory() {
  const params = new URLSearchParams();
  if (sessionId) params.set("session_id", sessionId);
  const response = await fetch(`/api/memory/${encodeURIComponent(userId)}?${params}`);
  if (!response.ok) return;
  const memory = await response.json();
  
  if (!sessionId && memory.session_id) {
    sessionId = memory.session_id;
    localStorage.setItem("fridgechef_session", sessionId);
  }
  if (sessionId) {
    const debugEl = $("#sessionDebugId");
    if (debugEl) debugEl.textContent = `(Session: ${sessionId})`;
  }
  
  const inventory = memory.inventory || [];
  $("#inventoryCount").textContent = inventory.length;
  $("#inventoryList").innerHTML = inventory.length
    ? inventory.map((item) => `<span class="chip">${escapeHtml(item.ingredient)} <b>x${escapeHtml(item.display_quantity || item.quantity || 1)}</b></span>`).join("")
    : '<span class="empty">Chưa có dữ liệu</span>';
  $("#sidebarInventory").innerHTML = inventory.length
    ? inventory.map((item) => `<div><span>${ingredientIcon(item.ingredient)} ${escapeHtml(item.ingredient)}</span><b>x${escapeHtml(item.display_quantity || item.quantity || 1)}</b></div>`).join("")
    : "<small>Chưa có nguyên liệu</small>";
  $("#historyList").innerHTML = (memory.recent_recipes || []).length
    ? memory.recent_recipes.map((item) => `<div><strong>${escapeHtml(item.dish_name)}</strong><small>${escapeHtml(item.cooked_at || "")}</small></div>`).join("")
    : '<span class="empty">Chưa có lịch sử</span>';
  const prefs = Object.entries(memory.preferences || {});
  $("#preferenceList").innerHTML = prefs.length
    ? prefs.map(([key, value]) => `<div><strong>${escapeHtml(key)}</strong><small>${escapeHtml(value)}</small></div>`).join("")
    : '<span class="empty">Chưa thiết lập</span>';
  if (memory.active_cooking_session?.id) {
    activeCookingSession = memory.active_cooking_session;
    renderCookingPanel(activeCookingSession);
  }
}

async function loadSidebar() {
  if (currentTab === "sessions") {
    const response = await fetch(`/api/sessions?user_id=${encodeURIComponent(userId)}`);
    const data = await response.json();
    $("#sideList").innerHTML = (data.sessions || []).map((session) =>
      `<button class="session-item ${session.id === sessionId ? "active" : ""}" data-id="${session.id}">
        <strong>${escapeHtml(session.title)}</strong><small>${escapeHtml(session.updated_at || "")}</small>
      </button>`).join("") || '<span class="empty side-empty">Chưa có hội thoại</span>';
    document.querySelectorAll(".session-item").forEach((button) => {
      button.onclick = () => openSession(button.dataset.id);
    });
    return;
  }
  const params = new URLSearchParams();
  if (sessionId) params.set("session_id", sessionId);
  const response = await fetch(`/api/memory/${encodeURIComponent(userId)}?${params}`);
  const memory = await response.json();
  const items = currentTab === "history" ? memory.recent_recipes : memory.saved_recipes;
  $("#sideList").innerHTML = (items || []).map((item) =>
    `<div class="side-record"><strong>${escapeHtml(item.dish_name || item.recipe_title)}</strong>
    <small>${escapeHtml(item.cooked_at || item.created_at || "")}</small></div>`).join("")
    || '<span class="empty side-empty">Chưa có dữ liệu</span>';
}

async function openSession(id) {
  const response = await fetch(`/api/sessions/${encodeURIComponent(id)}`);
  if (!response.ok) return;
  const data = await response.json();
  sessionId = id;
  localStorage.setItem("fridgechef_session", id);
  const debugEl = $("#sessionDebugId");
  if (debugEl) debugEl.textContent = `(Session: ${sessionId})`;
  messages.innerHTML = "";
  (data.conversation || []).forEach((message) => addMessage(message.role, message.content));
  closePanels();
  await Promise.all([loadSidebar(), loadMemory(), loadActiveCooking()]);
}

function ingredientIcon(name) {
  const value = String(name || "").toLocaleLowerCase("vi");
  if (value.includes("trứng")) return "🥚";
  if (value.includes("xúc xích")) return "🌭";
  if (value.includes("cà chua")) return "🍅";
  if (value.includes("thịt")) return "🥩";
  if (value.includes("hành")) return "🧅";
  return "•";
}

function showSessionDialog() {
  $("#sessionDialog").classList.add("open");
  $("#sessionDialog").setAttribute("aria-hidden", "false");
}

function hideSessionDialog() {
  $("#sessionDialog").classList.remove("open");
  $("#sessionDialog").setAttribute("aria-hidden", "true");
}

async function startNewSession() {
  const response = await fetch("/api/sessions/new", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ user_id: userId }),
  });
  if (!response.ok) {
    addMessage("assistant", `**Không thể tạo phiên mới:** ${await readError(response)}`);
    return;
  }
  const payload = await response.json();
  sessionId = payload.session_id;
  localStorage.setItem("fridgechef_session", sessionId);
  const debugEl = $("#sessionDebugId");
  if (debugEl) debugEl.textContent = `(Session: ${sessionId})`;
  activeCookingSession = null;
  latestResult = null;
  messages.innerHTML = '<div class="welcome"><span class="eyebrow">PHIÊN NẤU MỚI</span><h2>Hãy gửi ảnh nguyên liệu mới</h2><p>Inventory và hội thoại phiên trước đã được tách khỏi phiên này. Sở thích, lịch sử món và công thức đã lưu vẫn được giữ.</p></div>';
  renderCookingPanel(null);
  closePanels();
  await Promise.all([loadSidebar(), loadMemory()]);
}

async function saveRecipe(recipe, button) {
  const response = await fetch("/api/recipes/save", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ user_id: userId, title: recipe.title, recipe }),
  });
  if (response.ok) button.textContent = "Đã lưu";
}

function renderAttachments() {
  $("#attachments").innerHTML = selectedFiles.map((file, index) =>
    `<span>${escapeHtml(file.name)}<button data-index="${index}">×</button></span>`).join("");
  document.querySelectorAll("#attachments button").forEach((button) => {
    button.onclick = () => {
      selectedFiles.splice(Number(button.dataset.index), 1);
      renderAttachments();
    };
  });
}

function clearAttachments() {
  selectedFiles = [];
  $("#fileInput").value = "";
  renderAttachments();
}

function setBusy(busy) {
  $("#sendButton").disabled = busy;
  $("#sendButton").textContent = busy ? "Đang chạy" : "Gửi";
}

function autoResize() {
  input.style.height = "auto";
  input.style.height = `${Math.min(input.scrollHeight, 120)}px`;
}

function openPanel(panel) {
  closePanels();
  if (panel === "sidebar") $(".sidebar").classList.add("open");
  if (panel === "memory") $("#memoryPanel").classList.add("open");
  $("#panelBackdrop").classList.add("open");
}

function closePanels() {
  $(".sidebar").classList.remove("open");
  $("#memoryPanel").classList.remove("open");
  $("#panelBackdrop").classList.remove("open");
}

$("#sendButton").onclick = () => sendMessage();
input.addEventListener("input", autoResize);
input.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey) {
    event.preventDefault();
    sendMessage();
  }
});
$("#attachButton").onclick = () => $("#fileInput").click();
$("#fileInput").onchange = (event) => {
  selectedFiles = [...selectedFiles, ...event.target.files].slice(0, 6);
  renderAttachments();
};
$("#newChat").onclick = showSessionDialog;
$("#cancelSessionDialog").onclick = hideSessionDialog;
$("#confirmSessionChoice").onclick = async () => {
  const choice = document.querySelector('input[name="sessionChoice"]:checked')?.value;
  hideSessionDialog();
  if (choice === "new") await startNewSession();
};
document.querySelectorAll(".suggestions button").forEach((button) => {
  button.onclick = () => sendMessage(button.textContent);
});
document.querySelectorAll(".tab").forEach((button) => {
  button.onclick = () => {
    document.querySelectorAll(".tab").forEach((item) => item.classList.remove("active"));
    button.classList.add("active");
    currentTab = button.dataset.tab;
    loadSidebar();
  };
});
$("#toggleTrace").onclick = () => $("#traceDrawer").classList.add("open");
$("#closeTrace").onclick = () => $("#traceDrawer").classList.remove("open");
$("#refreshMemory").onclick = () => Promise.all([loadMemory(), loadActiveCooking()]);
$("#openSidebar").onclick = () => openPanel("sidebar");
$("#openMemory").onclick = () => openPanel("memory");
$("#closeMemory").onclick = closePanels;
$("#panelBackdrop").onclick = closePanels;

$("#voiceButton").onclick = () => {
  const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!Recognition) {
    addMessage("assistant", "Trình duyệt này chưa hỗ trợ nhập giọng nói.");
    return;
  }
  const recognition = new Recognition();
  recognition.lang = "vi-VN";
  recognition.onresult = (event) => {
    input.value = event.results[0][0].transcript;
    autoResize();
  };
  recognition.start();
};

Promise.all([loadMemory(), loadSidebar(), loadActiveCooking(true)]);
