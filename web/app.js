(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const LEVEL_LABELS = { ALL: "全部", INFO: "信息", NODE: "节点", WARN: "警告", ERROR: "错误" };
  const LEVEL_CLASS = { OK: "OK", TASK: "TASK", NODE: "NODE", WARN: "WARN", ERROR: "ERROR" };
  const STATUS_LABEL = {
    queued: "排队中",
    running: "运行中",
    done: "已完成",
    failed: "失败",
    stopped: "已停止",
    skipped: "跳过",
  };

  const S = {
    tasks: [],
    taskById: new Map(),
    profiles: { version: 1, active: "", profiles: [] },
    devices: [],
    state: {},
    selectedTaskId: null,
    logs: [],
    logSeq: 0,
    logFilter: "ALL",
    fps: 5,
    locked: false,
    pollTimer: null,
    previewTimer: null,
    previewStreamTimer: null,
    previewStreamWatch: null,
    previewMode: "stream",
    previewStreamActive: false,
    previewStreamFails: 0,
    pollBusy: false,
    previewBusy: false,
    pollSig: "",
    uiSig: "",
    editVersion: 0,
    saveChain: Promise.resolve(true),
    saveTimer: null,
    savingCount: 0,
    draggingId: null,
    previewUrl: null,
    connectionWas: false,
  };

  // ------------------------------------------------------------------ helpers

  function activeProfile() {
    const profiles = S.profiles.profiles || [];
    return profiles.find((p) => p.id === S.profiles.active) || profiles[0] || null;
  }

  function selectedTask() {
    return activeProfile()?.tasks.find((task) => task.task_id === S.selectedTaskId) || null;
  }

  function taskSpec(taskId) {
    return S.taskById.get(taskId) || null;
  }

  function storageGet(key, fallback = "") {
    try {
      const value = window.localStorage.getItem(key);
      return value === null ? fallback : value;
    } catch (_e) {
      return fallback;
    }
  }

  function storageSet(key, value) {
    try {
      window.localStorage.setItem(key, String(value));
    } catch (_e) {
      // 本地存储不可用时保持默认设置
    }
  }

  function fmtTime(ts) {
    if (!ts) return "--:--:--";
    const date = new Date(Number(ts) * 1000);
    return date.toLocaleTimeString("zh-CN", { hour12: false });
  }

  function elapsedText(startedAt) {
    if (!startedAt) return "";
    const seconds = Math.max(0, Math.floor(Date.now() / 1000 - startedAt));
    if (seconds < 60) return `${seconds}s`;
    return `${Math.floor(seconds / 60)}m ${seconds % 60}s`;
  }

  function truncate(text, limit) {
    const value = String(text || "");
    return value.length > limit ? `${value.slice(0, limit - 1)}…` : value;
  }

  function showToast(message, kind = "") {
    const box = document.createElement("div");
    box.className = `toast ${kind}`.trim();
    box.textContent = message;
    $("toasts").appendChild(box);
    window.setTimeout(() => {
      box.style.opacity = "0";
      box.style.transition = "opacity 0.2s";
      window.setTimeout(() => box.remove(), 220);
    }, 3400);
  }

  async function api(path, options = {}) {
    const init = { method: options.method || "GET", headers: {} };
    if (options.body !== undefined) {
      init.method = options.method || "POST";
      init.headers["Content-Type"] = "application/json";
      init.body = JSON.stringify(options.body);
    }
    const response = await fetch(path, init);
    const text = await response.text();
    let data = {};
    if (text) {
      try {
        data = JSON.parse(text);
      } catch (_e) {
        data = { error: text.slice(0, 300) };
      }
    }
    if (!response.ok) {
      let message = data.error || `请求失败（${response.status}）`;
      if (Array.isArray(data.errors) && data.errors.length) message = data.errors.join("；");
      const error = new Error(message);
      error.payload = data;
      error.status = response.status;
      throw error;
    }
    return data;
  }

  function setSaveState(text, mode = "") {
    const node = $("saveState");
    node.textContent = text;
    node.className = `save-state ${mode}`.trim();
  }

  // ------------------------------------------------------------------ saving

  function markDirty() {
    S.editVersion += 1;
    setSaveState("保存中…", "saving");
    window.clearTimeout(S.saveTimer);
    S.saveTimer = window.setTimeout(() => {
      S.saveChain = S.saveChain.then(() => saveOnce());
    }, 320);
    refreshRunButton();
  }

  async function saveOnce() {
    const profile = activeProfile();
    if (!profile) return true;
    const version = S.editVersion;
    S.savingCount += 1;
    setSaveState("保存中…", "saving");
    try {
      await api("/api/profile/save", { body: { profile } });
      if (version === S.editVersion) setSaveState("已保存");
      return true;
    } catch (error) {
      setSaveState("保存失败", "error");
      showToast(error.message, "error");
      return false;
    } finally {
      S.savingCount = Math.max(0, S.savingCount - 1);
      if (S.savingCount === 0 && S.editVersion !== version) {
        setSaveState("保存中…", "saving");
      }
    }
  }

  async function ensureSaved() {
    window.clearTimeout(S.saveTimer);
    S.saveTimer = null;
    S.saveChain = S.saveChain.then(() => saveOnce());
    return S.saveChain;
  }

  // ------------------------------------------------------------------ profiles

  function profileById(id) {
    return (S.profiles.profiles || []).find((p) => p.id === id) || null;
  }

  async function reloadProfiles(selectId = null) {
    if (selectId) {
      await api("/api/profile/select", { body: { id: selectId } });
    }
    const data = await api("/api/bootstrap");
    S.profiles = data.profiles;
    S.tasks = data.tasks;
    S.taskById = new Map(S.tasks.map((task) => [task.id, task]));
  }

  async function selectProfile(profileId) {
    if (S.locked) return;
    try {
      const profile = profileById(profileId);
      if (!profile) return;
      await ensureSaved();
      const data = await api("/api/profile/select", { body: { id: profileId } });
      S.profiles = data.profiles;
      const active = activeProfile();
      if (!active.tasks.some((task) => task.task_id === S.selectedTaskId)) {
        S.selectedTaskId = active.tasks[0]?.task_id || null;
      }
      renderAll();
      refreshProfileOptions();
    } catch (error) {
      showToast(error.message, "error");
      refreshProfileOptions();
    }
  }

  async function createProfile() {
    if (S.locked) return;
    const name = window.prompt("新方案名称", "新方案");
    if (!name) return;
    try {
      await ensureSaved();
      const data = await api("/api/profile/create", { body: { name } });
      S.profiles = data.profiles;
      S.selectedTaskId = activeProfile().tasks[0]?.task_id || null;
      renderAll();
      refreshProfileOptions();
      showToast("已新建方案", "ok");
    } catch (error) {
      showToast(error.message, "error");
    }
  }

  async function renameProfile() {
    if (S.locked) return;
    const profile = activeProfile();
    if (!profile) return;
    const name = window.prompt("修改方案名称", profile.name);
    if (!name || name === profile.name) return;
    try {
      await ensureSaved();
      const data = await api("/api/profile/rename", { body: { id: profile.id, name } });
      S.profiles = data.profiles;
      renderAll();
      refreshProfileOptions();
    } catch (error) {
      showToast(error.message, "error");
    }
  }

  async function deleteProfile() {
    if (S.locked) return;
    const profile = activeProfile();
    if (!profile) return;
    if (!window.confirm(`删除方案「${profile.name}」？`)) return;
    try {
      await ensureSaved();
      const data = await api("/api/profile/delete", { body: { id: profile.id } });
      S.profiles = data.profiles;
      S.selectedTaskId = activeProfile().tasks[0]?.task_id || null;
      renderAll();
      refreshProfileOptions();
      showToast("已删除方案", "ok");
    } catch (error) {
      showToast(error.message, "error");
    }
  }

  function refreshProfileOptions() {
    const select = $("profileSelect");
    select.replaceChildren();
    for (const profile of S.profiles.profiles) {
      const option = document.createElement("option");
      option.value = profile.id;
      option.textContent = profile.name;
      if (profile.id === S.profiles.active) option.selected = true;
      select.appendChild(option);
    }
    select.disabled = S.locked;
    $("newProfileBtn").disabled = S.locked;
    $("renameProfileBtn").disabled = S.locked;
    $("deleteProfileBtn").disabled = S.locked;
  }

  // ------------------------------------------------------------------ rendering

  function queueStatusMap() {
    const map = new Map();
    for (const item of S.state.queue || []) map.set(item.task_id, item);
    return map;
  }

  function renderAll() {
    refreshProfileOptions();
    renderTaskList();
    renderTaskDetail();
    applyState();
    refreshRunButton();
  }

  function renderTaskList() {
    const profile = activeProfile();
    const list = $("taskList");
    if (!profile) return;
    const statuses = queueStatusMap();
    const enabledCount = profile.tasks.filter((task) => task.enabled && taskSpec(task.task_id)?.ready).length;
    $("queueCount").textContent = `${enabledCount} / ${profile.tasks.length}`;
    list.replaceChildren();

    profile.tasks.forEach((entry, index) => {
      const spec = taskSpec(entry.task_id);
      if (!spec) return;
      const status = statuses.get(entry.task_id);
      const card = document.createElement("div");
      card.className = "task-card";
      if (entry.task_id === S.selectedTaskId) card.classList.add("active");
      if (!spec.ready) card.classList.add("disabled");
      card.draggable = !S.locked;
      card.dataset.taskId = entry.task_id;

      const checkbox = document.createElement("input");
      checkbox.type = "checkbox";
      checkbox.className = "task-check";
      checkbox.checked = Boolean(entry.enabled && spec.ready);
      checkbox.disabled = S.locked || !spec.ready;
      checkbox.title = spec.ready ? "加入/移出运行队列" : "任务还在接入中";
      checkbox.addEventListener("click", (event) => event.stopPropagation());
      checkbox.addEventListener("change", () => {
        entry.enabled = checkbox.checked;
        markDirty();
        renderTaskList();
        refreshRunButton();
      });

      const idx = document.createElement("div");
      idx.className = "task-index";
      idx.textContent = String(index + 1).padStart(2, "0");

      const main = document.createElement("div");
      main.className = "task-main";
      const name = document.createElement("div");
      name.className = "task-name";
      name.textContent = spec.name;
      const sub = document.createElement("div");
      sub.className = "task-sub";
      sub.textContent = status?.error || truncate(spec.description, 34);
      main.append(name, sub);

      const side = document.createElement("div");
      side.className = "task-side";
      const badge = document.createElement("span");
      badge.className = `task-badge ${spec.ready ? "ready" : "wip"}`;
      badge.textContent = spec.ready ? "可用" : "接入中";
      side.appendChild(badge);
      if (status) {
        const statusNode = document.createElement("span");
        statusNode.className = `task-status ${status.state}`;
        statusNode.textContent = STATUS_LABEL[status.state] || status.state;
        side.appendChild(statusNode);
      }
      const actions = document.createElement("div");
      actions.className = "task-actions";
      const up = document.createElement("button");
      up.className = "mini-btn";
      up.type = "button";
      up.textContent = "↑";
      up.title = "上移";
      up.disabled = S.locked || index === 0;
      up.addEventListener("click", (event) => {
        event.stopPropagation();
        moveTask(index, -1);
      });
      const down = document.createElement("button");
      down.className = "mini-btn";
      down.type = "button";
      down.textContent = "↓";
      down.title = "下移";
      down.disabled = S.locked || index === profile.tasks.length - 1;
      down.addEventListener("click", (event) => {
        event.stopPropagation();
        moveTask(index, 1);
      });
      actions.append(up, down);
      side.appendChild(actions);

      card.append(checkbox, idx, main, side);
      card.addEventListener("click", () => {
        S.selectedTaskId = entry.task_id;
        storageSet("mjsace.selectedTask", entry.task_id);
        renderTaskList();
        renderTaskDetail();
      });
      card.addEventListener("dragstart", (event) => {
        if (S.locked) {
          event.preventDefault();
          return;
        }
        S.draggingId = entry.task_id;
        card.classList.add("dragging");
        event.dataTransfer.effectAllowed = "move";
        event.dataTransfer.setData("text/plain", entry.task_id);
      });
      card.addEventListener("dragend", () => {
        S.draggingId = null;
        card.classList.remove("dragging");
        list.querySelectorAll(".drag-over").forEach((node) => node.classList.remove("drag-over"));
      });
      card.addEventListener("dragover", (event) => {
        if (!S.draggingId || S.draggingId === entry.task_id) return;
        event.preventDefault();
        card.classList.add("drag-over");
      });
      card.addEventListener("dragleave", () => card.classList.remove("drag-over"));
      card.addEventListener("drop", (event) => {
        event.preventDefault();
        const sourceId = S.draggingId || event.dataTransfer.getData("text/plain");
        if (!sourceId || sourceId === entry.task_id) return;
        const sourceIndex = profile.tasks.findIndex((task) => task.task_id === sourceId);
        const targetIndex = profile.tasks.findIndex((task) => task.task_id === entry.task_id);
        if (sourceIndex < 0 || targetIndex < 0) return;
        const [moved] = profile.tasks.splice(sourceIndex, 1);
        profile.tasks.splice(targetIndex, 0, moved);
        S.draggingId = null;
        markDirty();
        renderTaskList();
        refreshRunButton();
      });
      list.appendChild(card);
    });
  }

  function moveTask(index, delta) {
    const profile = activeProfile();
    const target = index + delta;
    if (!profile || target < 0 || target >= profile.tasks.length) return;
    const [moved] = profile.tasks.splice(index, 1);
    profile.tasks.splice(target, 0, moved);
    markDirty();
    renderTaskList();
  }

  function renderTaskDetail() {
    const entry = selectedTask();
    const spec = entry ? taskSpec(entry.task_id) : null;
    const form = $("taskForm");
    if (!spec || !entry) {
      $("taskIndex").textContent = "TASK";
      $("taskTitle").textContent = "选择左侧任务";
      $("taskDescription").textContent = "从左侧选择任务查看参数和说明。";
      $("taskReady").textContent = "未选择";
      $("taskReady").className = "ready-badge";
      $("resetTaskBtn").disabled = true;
      form.replaceChildren(Object.assign(document.createElement("div"), {
        className: "form-empty",
        textContent: "左侧还没有可显示的任务。",
      }));
      return;
    }
    const index = activeProfile().tasks.findIndex((task) => task.task_id === entry.task_id);
    $("taskIndex").textContent = `TASK ${String(index + 1).padStart(2, "0")}`;
    $("taskTitle").textContent = spec.name;
    $("taskDescription").textContent = spec.description;
    $("taskReady").textContent = spec.ready ? "可以使用" : "接入中";
    $("taskReady").className = `ready-badge ${spec.ready ? "ready" : "wip"}`;
    $("resetTaskBtn").disabled = S.locked || !spec.options.length;
    form.replaceChildren();

    if (!spec.options.length) {
      form.appendChild(Object.assign(document.createElement("div"), {
        className: "form-empty",
        innerHTML: "这个任务没有运行参数。",
      }));
      return;
    }

    for (const option of spec.options) {
      form.appendChild(renderField(option, entry));
    }
  }

  function renderField(option, entry) {
    const field = document.createElement("div");
    field.className = "field";
    const head = document.createElement("div");
    head.className = "field-head";
    const label = document.createElement("label");
    label.className = "field-label";
    label.textContent = option.label;
    label.htmlFor = `field-${entry.task_id}-${option.key}`;
    const key = document.createElement("span");
    key.className = "field-key";
    key.textContent = option.key;
    head.append(label, key);
    field.appendChild(head);

    const value = entry.values[option.key];
    let control;

    if (option.type === "switch") {
      const wrap = document.createElement("label");
      wrap.className = "inline-switch";
      const input = document.createElement("input");
      input.type = "checkbox";
      input.id = label.htmlFor;
      input.checked = Boolean(value);
      input.addEventListener("change", () => {
        entry.values[option.key] = input.checked;
        stateNode.textContent = input.checked ? "开启" : "关闭";
        markDirty();
      });
      const switchUi = document.createElement("span");
      switchUi.className = "switch-ui";
      const stateNode = document.createElement("span");
      stateNode.className = "inline-switch-state";
      stateNode.textContent = input.checked ? "开启" : "关闭";
      wrap.append(input, switchUi, stateNode);
      control = wrap;
    } else if (option.type === "select") {
      const select = document.createElement("select");
      select.className = "select-input";
      select.id = label.htmlFor;
      for (const choice of option.choices || []) {
        const item = document.createElement("option");
        item.value = choice.value;
        item.textContent = choice.label;
        if (String(choice.value) === String(value)) item.selected = true;
        select.appendChild(item);
      }
      select.addEventListener("change", () => {
        entry.values[option.key] = select.value;
        markDirty();
      });
      control = select;
    } else if (option.type === "multiselect") {
      const grid = document.createElement("div");
      grid.className = "chip-grid";
      const selected = new Set(Array.isArray(value) ? value : []);
      for (const choice of option.choices || []) {
        const chip = document.createElement("label");
        chip.className = "chip";
        const input = document.createElement("input");
        input.type = "checkbox";
        input.value = choice.value;
        input.checked = selected.has(choice.value);
        const mark = document.createElement("span");
        mark.className = "chip-mark";
        mark.textContent = "✓";
        const text = document.createElement("span");
        text.textContent = choice.label;
        input.addEventListener("change", () => {
          entry.values[option.key] = Array.from(grid.querySelectorAll("input:checked")).map((node) => node.value);
          markDirty();
        });
        chip.append(input, mark, text);
        grid.appendChild(chip);
      }
      control = grid;
    } else if (option.type === "number") {
      const wrap = document.createElement("div");
      wrap.className = "number-wrap";
      const input = document.createElement("input");
      input.type = "number";
      input.className = "number-input";
      input.id = label.htmlFor;
      input.value = value ?? "";
      if (option.minimum !== null && option.minimum !== undefined) input.min = option.minimum;
      if (option.maximum !== null && option.maximum !== undefined) input.max = option.maximum;
      input.addEventListener("input", () => {
        const parsed = Number.parseInt(input.value, 10);
        entry.values[option.key] = Number.isFinite(parsed) ? parsed : (option.default ?? 0);
        markDirty();
      });
      wrap.appendChild(input);
      if (option.minimum !== null || option.maximum !== null) {
        const unit = document.createElement("span");
        unit.className = "number-unit";
        unit.textContent = `${option.minimum ?? "—"} – ${option.maximum ?? "—"}`;
        wrap.appendChild(unit);
      }
      control = wrap;
    } else {
      let input;
      if (option.multiline) {
        input = document.createElement("textarea");
        input.className = "textarea-input";
        input.rows = 3;
      } else {
        input = document.createElement("input");
        input.className = "text-input";
        input.type = option.secret ? "password" : "text";
      }
      input.id = label.htmlFor;
      input.value = value ?? "";
      if (option.placeholder) input.placeholder = option.placeholder;
      input.addEventListener("input", () => {
        entry.values[option.key] = input.value;
        markDirty();
      });
      control = input;
    }
    field.appendChild(control);
    if (option.help) {
      const help = document.createElement("p");
      help.className = "field-help";
      help.textContent = option.help;
      field.appendChild(help);
    }
    return field;
  }

  // ------------------------------------------------------------------ state UI

  function queueSignature() {
    const parts = [S.locked ? "1" : "0"];
    for (const item of S.state.queue || []) {
      parts.push(`${item.task_id}:${item.state}:${item.error || ""}`);
    }
    return parts.join("|");
  }

  function applyState() {
    const state = S.state || {};
    const connected = Boolean(state.connected);
    const connecting = Boolean(state.connecting);
    const running = Boolean(state.running || state.stopping);
    const dot = $("connDot");
    dot.className = "status-dot";
    if (connecting) dot.classList.add("connecting");
    else if (connected) dot.classList.add("connected");
    else if (state.last_error) dot.classList.add("error");

    const deviceMeta = $("deviceMeta");
    if (connecting) deviceMeta.textContent = "正在连接…";
    else if (connected) deviceMeta.textContent = `${state.device?.name || "设备"} · ${state.resolution || "画面待测"}`;
    else if (state.last_error) deviceMeta.textContent = `连接失败：${truncate(state.last_error, 60)}`;
    else deviceMeta.textContent = "未连接";

    $("connectBtn").textContent = connecting ? "连接中…" : "连接";
    $("connectBtn").disabled = connecting || connected || !S.devices.length;
    $("connectBtn").classList.toggle("hidden", connected);
    $("disconnectBtn").classList.toggle("hidden", !connected || running);
    $("disconnectBtn").disabled = running;
    $("refreshDevices").disabled = connecting || connected;
    $("deviceSelect").disabled = connecting || connected || running;

    $("stopBtn").classList.toggle("hidden", !running);
    $("runBtn").classList.toggle("hidden", running);
    $("stopBtn").disabled = !running || Boolean(state.stopping);
    $("stopBtn").innerHTML = `<span class="btn-dot"></span> ${state.stopping ? "停止中…" : "停止"}`;

    const locked = running;
    if (locked !== S.locked) {
      S.locked = locked;
      renderTaskList();
      renderTaskDetail();
      refreshProfileOptions();
    }

    const sig = queueSignature();
    if (sig !== S.pollSig) {
      S.pollSig = sig;
      renderTaskList();
      refreshRunButton();
    }

    $("statusConnection").textContent = connecting ? "连接中…" : connected ? "设备已连接" : "未连接";
    $("statusTask").textContent = state.task_name
      ? `${state.task_name}${state.node_label ? " · " + state.node_label : ""}`
      : running ? "正在收尾…" : "空闲";
    $("statusDevice").textContent = connected
      ? `${state.device?.name || "设备"} · ${state.resolution || "—"}`
      : "等待设备";

    const previewResolution = $("previewResolution");
    previewResolution.textContent = connected ? state.resolution || "画面" : "—";
    $("previewHint").textContent = running ? "运行中，画面仅供查看" : "点击画面可操作设备";

    const noFrame = $("noFrame");
    if (!connected) {
      $("noFrameTitle").textContent = connecting ? "正在连接设备" : "还没有画面";
      $("noFrameText").textContent = connecting
        ? "等待模拟器返回第一帧…"
        : "连接模拟器后，这里显示实时画面";
    } else {
      $("noFrameTitle").textContent = "正在获取画面";
      $("noFrameText").textContent = "设备已连接，等待最新一帧";
    }

    $("continueOnError").disabled = locked;
    $("configHint").textContent = locked
      ? "任务运行中：参数修改会保存，下次运行生效"
      : "参数会随方案自动保存";
    refreshRunButton();
  }

  function refreshRunButton() {
    const profile = activeProfile();
    const enabled = profile ? profile.tasks.filter((task) => task.enabled && taskSpec(task.task_id)?.ready) : [];
    const state = S.state || {};
    const connecting = Boolean(state.connecting);
    const running = Boolean(state.running || state.stopping);
    const button = $("runBtn");
    $("runLabel").textContent = running ? "运行中" : `开始运行 (${enabled.length})`;
    button.disabled = !state.connected || connecting || running || enabled.length === 0;
    if (!state.connected) button.title = "请先连接设备";
    else if (connecting) button.title = "请等待设备连接完成";
    else if (enabled.length === 0) button.title = "至少启用一个可用任务";
    else button.title = "";
  }

  // ------------------------------------------------------------------ logs

  function levelMatches(level) {
    if (S.logFilter === "ALL") return true;
    if (S.logFilter === "INFO") return ["INFO", "OK", "TASK"].includes(level);
    return level === S.logFilter;
  }

  function appendLogNodes(lines) {
    const list = $("logList");
    const empty = list.querySelector(".log-empty");
    if (empty) empty.remove();
    const nearBottom = list.scrollHeight - list.scrollTop - list.clientHeight < 80;
    for (const line of lines) {
      if (!levelMatches(line.level)) continue;
      const row = document.createElement("div");
      row.className = "log-line";
      row.dataset.level = line.level;
      const time = document.createElement("span");
      time.className = "log-time";
      time.textContent = fmtTime(line.ts);
      const level = document.createElement("span");
      level.className = `log-level ${LEVEL_CLASS[line.level] || line.level}`;
      level.textContent = line.level;
      const text = document.createElement("span");
      text.className = "log-text";
      text.textContent = line.text;
      row.append(time, level, text);
      list.appendChild(row);
    }
    while (list.children.length > 1500) list.removeChild(list.firstChild);
    if (nearBottom) list.scrollTop = list.scrollHeight;
  }

  function renderLogs() {
    const list = $("logList");
    list.replaceChildren();
    if (!S.logs.length) {
      list.appendChild(Object.assign(document.createElement("div"), {
        className: "log-empty",
        textContent: "还没有日志。连接设备并运行任务后，过程会显示在这里。",
      }));
      return;
    }
    appendLogNodes(S.logs);
    list.scrollTop = list.scrollHeight;
  }

  function appendLogs(lines) {
    if (!lines || !lines.length) return;
    const fresh = lines.filter((line) => line.seq > S.logSeq);
    if (!fresh.length) return;
    S.logSeq = Math.max(...fresh.map((line) => line.seq));
    S.logs.push(...fresh);
    if (S.logs.length > 1500) S.logs = S.logs.slice(-1500);
    appendLogNodes(fresh);
  }

  function exportLogs() {
    if (!S.logs.length) {
      showToast("还没有可导出的日志", "warn");
      return;
    }
    const text = S.logs
      .map((line) => `[${fmtTime(line.ts)}] [${line.level}] ${line.text}`)
      .join("\n");
    const blob = new Blob(["\ufeff" + text], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `mjsace-${new Date().toISOString().replace(/[:T]/g, "-").slice(0, 19)}.log`;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  // ------------------------------------------------------------------ preview

  function updatePreviewPlaceholder(show) {
    $("noFrame").classList.toggle("hidden", !show);
    $("previewImg").hidden = show;
    if (show) $("previewImg").removeAttribute("src");
  }

  function stopPreviewStream(showPlaceholder) {
    window.clearTimeout(S.previewStreamTimer);
    window.clearTimeout(S.previewStreamWatch);
    S.previewStreamActive = false;
    const image = $("previewImg");
    image.onload = null;
    image.onerror = null;
    if ((image.getAttribute("src") || "").includes("/api/stream.mjpg")) {
      image.removeAttribute("src");
    }
    if (showPlaceholder) updatePreviewPlaceholder(true);
  }

  function handlePreviewStreamError() {
    const image = $("previewImg");
    S.previewStreamActive = false;
    image.onload = null;
    image.onerror = null;
    updatePreviewPlaceholder(true);
    if (document.hidden || !S.state.connected || S.previewMode !== "stream") return;
    S.previewStreamFails += 1;
    if (S.previewStreamFails >= 3) {
      S.previewMode = "poll";
      schedulePreview(0);
      return;
    }
    window.clearTimeout(S.previewStreamTimer);
    S.previewStreamTimer = window.setTimeout(() => {
      if (S.previewMode === "stream") startPreviewStream();
    }, 800);
  }

  function startPreviewStream() {
    if (
      S.previewMode !== "stream" ||
      S.previewStreamActive ||
      document.hidden ||
      !S.state.connected
    ) {
      return;
    }
    window.clearTimeout(S.previewStreamTimer);
    window.clearTimeout(S.previewStreamWatch);
    const image = $("previewImg");
    image.onload = () => {
      S.previewStreamFails = 0;
      updatePreviewPlaceholder(false);
    };
    image.onerror = handlePreviewStreamError;
    S.previewStreamActive = true;
    image.src = `/api/stream.mjpg?fps=${S.fps}&t=${Date.now()}`;
    updatePreviewPlaceholder(false);
    // 有的 Chromium 对 MJPEG 不触发 load，用 naturalWidth 确认首帧到达。
    S.previewStreamWatch = window.setTimeout(() => {
      if (S.previewStreamActive && image.naturalWidth > 0) {
        S.previewStreamFails = 0;
        updatePreviewPlaceholder(false);
      }
    }, 1500);
  }

  async function fetchPreview() {
    if (S.previewBusy || document.hidden) return;
    S.previewBusy = true;
    try {
      const response = await fetch(`/api/frame.png?fps=${S.fps}&t=${Date.now()}`, { cache: "no-store" });
      if (response.status === 204) {
        updatePreviewPlaceholder(true);
        return;
      }
      if (!response.ok) {
        updatePreviewPlaceholder(true);
        return;
      }
      const blob = await response.blob();
      if (!blob.size) {
        updatePreviewPlaceholder(true);
        return;
      }
      const nextUrl = URL.createObjectURL(blob);
      const image = $("previewImg");
      const previous = S.previewUrl;
      image.onload = () => {
        if (previous) URL.revokeObjectURL(previous);
        S.previewUrl = nextUrl;
      };
      image.src = nextUrl;
      updatePreviewPlaceholder(false);
      $("noFrameTitle").textContent = "正在获取画面";
      $("noFrameText").textContent = "设备已连接，等待最新一帧";
    } catch (_error) {
      updatePreviewPlaceholder(true);
    } finally {
      S.previewBusy = false;
    }
  }

  function schedulePreview(delayMs) {
    window.clearTimeout(S.previewTimer);
    const interval = Math.max(40, Math.round(1000 / S.fps));
    const delay = Number.isFinite(delayMs) ? Math.max(0, delayMs) : interval;
    S.previewTimer = window.setTimeout(async () => {
      const started = performance.now();
      await fetchPreview();
      const elapsed = performance.now() - started;
      schedulePreview(interval - elapsed);
    }, delay);
  }

  function clickPreview(event) {
    if (!S.state.connected || S.state.running || S.state.stopping) return;
    const img = $("previewImg");
    if (img.hidden || !img.naturalWidth) return;
    const rect = img.getBoundingClientRect();
    const naturalRatio = img.naturalWidth / img.naturalHeight;
    const boxRatio = rect.width / rect.height;
    let drawWidth = rect.width;
    let drawHeight = rect.height;
    let offsetX = 0;
    let offsetY = 0;
    if (boxRatio > naturalRatio) {
      drawWidth = rect.height * naturalRatio;
      offsetX = (rect.width - drawWidth) / 2;
    } else {
      drawHeight = rect.width / naturalRatio;
      offsetY = (rect.height - drawHeight) / 2;
    }
    const xRatio = (event.clientX - rect.left - offsetX) / drawWidth;
    const yRatio = (event.clientY - rect.top - offsetY) / drawHeight;
    if (xRatio < 0 || xRatio > 1 || yRatio < 0 || yRatio > 1) return;
    const x = Math.round(xRatio * 1279);
    const y = Math.round(yRatio * 719);
    fetch("/api/click", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ x, y }),
    }).catch(() => {});
  }

  async function measureScreencap() {
    if (!S.state.connected) {
      showToast("请先连接设备", "warn");
      return;
    }
    const started = performance.now();
    let count = 0;
    for (let i = 0; i < 6; i += 1) {
      try {
        const response = await fetch(`/api/frame.png?fps=${S.fps}&t=${Date.now()}-${i}`, { cache: "no-store" });
        if (response.ok) count += 1;
      } catch (_error) {
        // 单次失败不影响其余采样
      }
    }
    const elapsed = performance.now() - started;
    if (!count) {
      showToast("测速失败：没有读到画面", "error");
      return;
    }
    const ms = elapsed / count;
    showToast(`平均 ${ms.toFixed(0)} ms/帧（约 ${Math.round(1000 / ms)} fps，含取图与编码）`, "ok");
  }

  // ------------------------------------------------------------------ devices

  function selectedDeviceAddress() {
    const select = $("deviceSelect");
    if (select.value) return select.value;
    return storageGet("mjsace.device", "");
  }

  function renderDevices() {
    const select = $("deviceSelect");
    const previous = select.value || storageGet("mjsace.device", "");
    select.replaceChildren();
    if (!S.devices.length) {
      const option = document.createElement("option");
      option.value = "";
      option.textContent = "未发现运行中的模拟器";
      select.appendChild(option);
      $("connectBtn").disabled = true;
      return;
    }
    for (const device of S.devices) {
      const option = document.createElement("option");
      option.value = device.address;
      option.textContent = `${device.name} · ${device.address}`;
      if (device.address === previous) option.selected = true;
      select.appendChild(option);
    }
    if (!select.value) select.selectedIndex = 0;
    select.disabled = Boolean(S.state.connected || S.state.connecting);
    $("connectBtn").disabled = Boolean(S.state.connected || S.state.connecting);
  }

  async function refreshDevices() {
    try {
      const data = await api("/api/devices/refresh", { body: {} });
      S.devices = data.devices || [];
      renderDevices();
      if (!S.devices.length) showToast("没有发现运行中的模拟器，请确认模拟器和 ADB 已启动", "warn");
    } catch (error) {
      showToast(error.message, "error");
    }
  }

  async function connectDevice() {
    const address = selectedDeviceAddress();
    if (!address) {
      showToast("没有可连接的设备", "warn");
      return;
    }
    storageSet("mjsace.device", address);
    try {
      await api("/api/connect", { body: { address } });
      renderDevices();
      showToast("正在连接设备…");
    } catch (error) {
      showToast(error.message, "error");
    }
  }

  async function disconnectDevice() {
    try {
      await api("/api/disconnect", { body: {} });
      showToast("已断开设备");
    } catch (error) {
      showToast(error.message, "error");
    }
  }

  // ------------------------------------------------------------------ running

  function collectEnabledItems() {
    const profile = activeProfile();
    if (!profile) return [];
    return profile.tasks
      .filter((task) => task.enabled && taskSpec(task.task_id)?.ready)
      .map((task) => ({ task_id: task.task_id, values: task.values }));
  }

  async function startRun() {
    if (!S.state.connected) {
      showToast("请先连接设备", "warn");
      return;
    }
    const items = collectEnabledItems();
    if (!items.length) {
      showToast("请先勾选至少一个可用任务", "warn");
      return;
    }
    const saved = await ensureSaved();
    if (!saved) return;
    const freshItems = collectEnabledItems();
    try {
      await api("/api/run", {
        body: { items: freshItems, continue_on_error: S.continueOnError },
      });
      showToast("任务队列已开始", "ok");
    } catch (error) {
      showToast(error.message, "error");
    }
  }

  async function stopRun() {
    try {
      await api("/api/stop", { body: {} });
    } catch (error) {
      showToast(error.message, "error");
    }
  }

  // ------------------------------------------------------------------ polling

  async function poll() {
    if (S.pollBusy) return;
    S.pollBusy = true;
    try {
      const data = await api(`/api/poll?since=${S.logSeq}`);
      S.state = data.state || {};
      appendLogs(data.logs || []);
      if (Number.isFinite(data.log_seq)) S.logSeq = Math.max(S.logSeq, data.log_seq);
      applyState();
      if (S.state.connected && !S.connectionWas) {
        S.connectionWas = true;
        renderDevices();
        if (S.previewMode === "stream") startPreviewStream();
      } else if (!S.state.connected && S.connectionWas) {
        S.connectionWas = false;
        renderDevices();
        S.previewMode = "stream";
        stopPreviewStream(true);
      }
    } catch (_error) {
      // 短暂断连不打断界面，下一轮继续
    } finally {
      S.pollBusy = false;
    }
  }

  function schedulePoll() {
    window.clearTimeout(S.pollTimer);
    S.pollTimer = window.setTimeout(async () => {
      await poll();
      schedulePoll();
    }, 650);
  }

  // ------------------------------------------------------------------ events

  function bindEvents() {
    $("runBtn").addEventListener("click", startRun);
    $("stopBtn").addEventListener("click", stopRun);
    $("connectBtn").addEventListener("click", connectDevice);
    $("disconnectBtn").addEventListener("click", disconnectDevice);
    $("refreshDevices").addEventListener("click", refreshDevices);
    $("deviceSelect").addEventListener("change", () => storageSet("mjsace.device", selectedDeviceAddress()));
    $("profileSelect").addEventListener("change", (event) => selectProfile(event.target.value));
    $("newProfileBtn").addEventListener("click", createProfile);
    $("renameProfileBtn").addEventListener("click", renameProfile);
    $("deleteProfileBtn").addEventListener("click", deleteProfile);
    $("selectAllBtn").addEventListener("click", () => {
      if (S.locked) return;
      for (const task of activeProfile().tasks) {
        if (taskSpec(task.task_id)?.ready) task.enabled = true;
      }
      markDirty();
      renderTaskList();
      refreshRunButton();
    });
    $("clearAllBtn").addEventListener("click", () => {
      if (S.locked) return;
      for (const task of activeProfile().tasks) task.enabled = false;
      markDirty();
      renderTaskList();
      refreshRunButton();
    });
    $("continueOnError").checked = storageGet("mjsace.continueOnError", "1") !== "0";
    S.continueOnError = $("continueOnError").checked;
    $("continueOnError").addEventListener("change", (event) => {
      S.continueOnError = event.target.checked;
      storageSet("mjsace.continueOnError", S.continueOnError ? "1" : "0");
    });
    $("resetTaskBtn").addEventListener("click", () => {
      if (S.locked) return;
      const entry = selectedTask();
      const spec = entry ? taskSpec(entry.task_id) : null;
      if (!entry || !spec) return;
      entry.values = Object.fromEntries(spec.options.map((option) => [option.key, Array.isArray(option.default) ? [...option.default] : option.default]));
      markDirty();
      renderTaskDetail();
    });
    $("previewImg").addEventListener("click", clickPreview);
    $("measureBtn").addEventListener("click", measureScreencap);
    $("fpsGroup").addEventListener("click", (event) => {
      const button = event.target.closest("button[data-fps]");
      if (!button) return;
      S.fps = Number(button.dataset.fps) || 30;
      storageSet("mjsace.fps", String(S.fps));
      $("fpsGroup").querySelectorAll("button").forEach((node) => node.classList.toggle("active", node === button));
      if (S.previewMode === "stream") {
        stopPreviewStream(false);
        if (S.state.connected) startPreviewStream();
      } else {
        schedulePreview(0);
      }
    });
    $("logFilters").addEventListener("click", (event) => {
      const button = event.target.closest("button[data-filter]");
      if (!button) return;
      S.logFilter = button.dataset.filter;
      $("logFilters").querySelectorAll("button").forEach((node) => node.classList.toggle("active", node === button));
      renderLogs();
    });
    $("clearLogBtn").addEventListener("click", () => {
      S.logs = [];
      S.logSeq = Number(S.state.log_seq || 0);
      renderLogs();
    });
    $("exportLogBtn").addEventListener("click", exportLogs);
    document.addEventListener("visibilitychange", () => {
      if (document.hidden) {
        if (S.previewMode === "stream") stopPreviewStream(true);
        return;
      }
      if (S.previewMode === "stream") {
        if (S.state.connected) startPreviewStream();
      } else {
        schedulePreview(0);
      }
    });
  }

  // ------------------------------------------------------------------ boot

  async function boot() {
    bindEvents();
    try {
      const data = await api("/api/bootstrap");
      S.tasks = data.tasks || [];
      S.taskById = new Map(S.tasks.map((task) => [task.id, task]));
      S.profiles = data.profiles;
      S.devices = data.devices || [];
      S.state = data.state || {};
      $("versionTag").textContent = `v${data.version || "0.1"}`;
      S.fps = Number(storageGet("mjsace.fps", "30")) || 30;
      $("fpsGroup").querySelectorAll("button").forEach((node) => {
        node.classList.toggle("active", Number(node.dataset.fps) === S.fps);
      });
      const savedTask = storageGet("mjsace.selectedTask", "");
      const active = activeProfile();
      S.selectedTaskId = active?.tasks.some((task) => task.task_id === savedTask)
        ? savedTask
        : active?.tasks[0]?.task_id || null;
      renderDevices();
      renderAll();
      renderLogs();
      $("loadingCover").classList.add("done");
      schedulePoll();
      poll();
      if (S.state.connected) startPreviewStream();
    } catch (error) {
      $("loadingCover").querySelector(".loading-card").innerHTML = `
        <div class="no-frame-icon">!</div>
        <strong>控制台启动失败</strong>
        <span style="max-width:460px;text-align:center;line-height:1.7">${escapeHtml(error.message)}</span>
      `;
      showToast(error.message, "error");
    }
  }

  function escapeHtml(value) {
    return String(value || "").replace(/[&<>"']/g, (char) => ({
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#039;",
    })[char]);
  }

  window.addEventListener("DOMContentLoaded", boot);
})();
