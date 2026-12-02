"use strict";

const byId = id => document.getElementById(id);
const statusText = message => { byId("feedback").textContent = message; };
let csrf;
let games = [];
let busy = false;

async function api(path, method = "GET", body) {
  const headers = {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (csrf && method !== "GET") headers["X-CSRF-Token"] = csrf;
  const response = await fetch("/admin/api" + path, {
    method, headers, cache: "no-store",
    body: body === undefined ? undefined : JSON.stringify(body)
  });
  const data = await response.json();
  if (response.status === 401 && path !== "/login") {
    window.location.assign("/admin/login");
    throw new Error("Sign-in required.");
  }
  if (!response.ok) throw new Error(data.detail || "Request failed.");
  return data;
}

function dateOrNull(input) {
  return input.value ? new Date(input.value).toISOString() : null;
}

function showRow(parent, values, button) {
  const row = parent.insertRow();
  values.forEach(value => { row.insertCell().textContent = value ?? "—"; });
  if (button) row.insertCell().append(button);
}

function emptyRow(parent, length, message) {
  const cell = parent.insertRow().insertCell();
  cell.colSpan = length;
  cell.textContent = message;
}

function clearCode() {
  byId("issued-code").textContent = "";
  byId("issued").hidden = true;
}

function gamePath() {
  return "/games/" + encodeURIComponent(byId("game-select").value);
}

function renderGame() {
  const game = games.find(item => item.id === byId("game-select").value);
  byId("game-content").hidden = !game;
  byId("empty").hidden = Boolean(game);
  if (!game) return;
  const values = {
    "title": game.title,
    "version": "Version " + game.version,
    "total": game.counts.total,
    "license-count": game.counts.active + " active · " + game.counts.revoked + " revoked",
    "successful": game.activation.SUCCESS + " authorized",
    "activation-count": (game.activation.DENIED + game.activation.ERROR) + " failed",
    "package-status": game.package_ready ? "Files present" : "Files missing",
    "release-status": game.released ? "Released" : (game.release_at ? "Scheduled" : "Locked"),
    "game-id": game.id,
    "release-time": game.release_at ?? "Unscheduled",
    "package-location": game.package_location,
    "package-digest": game.package_digest
  };
  Object.entries(values).forEach(([id, value]) => { byId(id).textContent = value; });
  byId("release-status").dataset.released = game.released;
  const rows = byId("license-list");
  rows.replaceChildren();
  if (!game.licenses.length) emptyRow(rows, 7, "No licenses issued.");
  game.licenses.forEach(license => {
    const revoke = document.createElement("button");
    revoke.type = "button";
    revoke.textContent = license.revoked ? "Revoked" : "Revoke";
    revoke.disabled = Boolean(license.revoked);
    revoke.addEventListener("click", () => {
      if (!window.confirm("Revoke " + license.masked_id + "?")) return;
      perform(async () => {
        await api("/licenses/" + encodeURIComponent(license.id) + "/revoke", "POST");
        await refresh();
      }, "License revoked.");
    });
    showRow(rows, [license.masked_id, license.owner_label, license.status,
      license.created_at, license.expires_at, license.revoked_at], revoke);
  });
}

async function refresh() {
  const data = await api("/overview");
  csrf = data.csrf;
  games = data.games;
  const select = byId("game-select");
  const previous = select.value;
  select.replaceChildren(...games.map(game => new Option(game.title, game.id)));
  if (games.some(game => game.id === previous)) select.value = previous;
  select.disabled = games.length <= 1;
  renderGame();
  const rows = byId("audit-list");
  rows.replaceChildren();
  if (!data.events.length) emptyRow(rows, 6, "No audit events recorded.");
  data.events.forEach(event => showRow(rows, [event.timestamp, event.event_type, event.game_id,
    event.masked_id, event.result, event.description]));
}

async function perform(task, success = "") {
  if (busy) return;
  busy = true;
  statusText("");
  try {
    await task();
    statusText(success);
  } catch (error) {
    statusText(error.message);
  } finally {
    busy = false;
  }
}

function dashboard() {
  const file = byId("game-file");
  const entry = byId("game-entry");
  const feedback = byId("publish-feedback");
  file.addEventListener("change", () => {
    entry.value = /\.py$/i.test(file.files[0]?.name || "") ? file.files[0].name : "";
  });
  byId("publish-form").addEventListener("submit", async event => {
    event.preventDefault();
    if (busy) return;
    busy = true;
    const button = event.submitter;
    if (button) button.disabled = true;
    feedback.textContent = "Encrypting and publishing…";
    try {
      const upload = file.files[0];
      const kind = /\.py$/i.test(upload.name) ? "python" : /\.zip$/i.test(upload.name) ? "zip" : null;
      if (!kind || upload.size > 32 * 1024 * 1024) throw new Error("Choose a .py or .zip file up to 32 MiB.");
      const parameters = new URLSearchParams({
        title: byId("publish-title-input").value, entry: entry.value, kind
      });
      const release = dateOrNull(byId("game-release"));
      if (release) parameters.set("release_at", release);
      const response = await fetch("/admin/api/publish?" + parameters, {
        method: "POST", cache: "no-store",
        headers: {"Content-Type": "application/octet-stream", "X-CSRF-Token": csrf}, body: upload
      });
      if (response.status === 401) {
        window.location.assign("/admin/login");
        return;
      }
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "Publishing failed.");
      event.target.reset();
      clearCode();
      await refresh();
      byId("game-select").value = data.game_id;
      renderGame();
      feedback.textContent = "Encrypted package published.";
    } catch (error) {
      feedback.textContent = error.message;
    } finally {
      if (button) button.disabled = false;
      busy = false;
    }
  });
  byId("refresh").addEventListener("click", () => perform(refresh, "Overview updated."));
  byId("game-select").addEventListener("change", () => { clearCode(); renderGame(); });
  byId("logout").addEventListener("click", () => perform(async () => {
    await api("/logout", "POST");
    clearCode();
    window.location.assign("/admin/login");
  }));
  byId("release-form").addEventListener("submit", event => {
    event.preventDefault();
    perform(async () => {
      await api(gamePath() + "/release", "POST", {release_at: dateOrNull(byId("release-at"))});
      event.target.reset();
      await refresh();
    }, "Release schedule saved.");
  });
  byId("release-now").addEventListener("click", () => {
    if (!window.confirm("Release this game now? Eligible players can obtain its content key.")) return;
    perform(async () => { await api(gamePath() + "/release-now", "POST"); await refresh(); },
      "Game released.");
  });
  byId("license-form").addEventListener("submit", event => {
    event.preventDefault();
    perform(async () => {
      clearCode();
      const license = await api(gamePath() + "/licenses", "POST", {
        owner_label: byId("owner").value, expires_at: dateOrNull(byId("expires"))
      });
      byId("issued-code").textContent = license.code;
      byId("issued").hidden = false;
      event.target.reset();
      await refresh();
    }, "License generated.");
  });
  byId("dismiss").addEventListener("click", clearCode);
  byId("copy").addEventListener("click", () => perform(async () => {
    await navigator.clipboard.writeText(byId("issued-code").textContent);
  }, "Activation code copied."));
  window.addEventListener("pagehide", clearCode);
  perform(refresh);
}

const loginForm = byId("login-form");
if (loginForm) {
  loginForm.addEventListener("submit", event => {
    event.preventDefault();
    perform(async () => {
      const input = byId("password");
      const password = input.value;
      input.value = "";
      await api("/login", "POST", {password});
      window.location.assign("/admin");
    });
  });
} else {
  dashboard();
}
