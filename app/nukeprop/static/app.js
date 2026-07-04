const state = {
  data: null,
  loading: false,
};

const activateBtn = document.getElementById("activateBtn");
const deactivateBtn = document.getElementById("deactivateBtn");
const safeModeBtn = document.getElementById("safeModeBtn");
const topStatus = document.getElementById("topStatus");
const eventTitle = document.getElementById("eventTitle");
const scoreValue = document.getElementById("scoreValue");
const credentialsValue = document.getElementById("credentialsValue");
const rulesValue = document.getElementById("rulesValue");
const safetyValue = document.getElementById("safetyValue");
const eventUrl = document.getElementById("eventUrl");
const watchSubtitle = document.getElementById("watchSubtitle");
const watchBody = document.getElementById("watchBody");
const logList = document.getElementById("logList");

function setButtonLoading(loading, button = activateBtn, loadingText = "Working...") {
  state.loading = loading;
  button.disabled = loading;
  button.dataset.originalText = button.dataset.originalText || button.textContent;
  button.textContent = loading ? loadingText : button.dataset.originalText;
}

function badgeClass(data) {
  if (!data) return "badge muted";
  if (data.safe_mode) return "badge warn";
  if (data.armed) return "badge ok";
  return "badge muted";
}

function badgeText(data) {
  if (!data) return "Loading state...";
  if (data.safe_mode) return "Safe Mode ON after buy";
  if (data.armed) return "Armed and watching for new scorer events";
  return data.status_message || "Idle";
}

function scoreText(score) {
  if (!score) return "No live score yet";
  if (score.available) {
    const teams = [score.home_team || "Home", score.away_team || "Away"].join(" vs ");
    const line = `${score.home_score ?? "?"}-${score.away_score ?? "?"}`;
    const clock = score.clock_minute ? ` · ${score.clock_minute}` : "";
    const status = score.match_status ? ` · ${score.match_status}` : "";
    return `${teams} · ${line}${clock}${status}`;
  }
  return score.message || "No live score yet";
}

function renderWatchEntries(entries) {
  if (!entries || !entries.length) {
    watchBody.innerHTML = `
      <tr>
        <td colspan="4" class="muted">No markets loaded yet.</td>
      </tr>
    `;
    return;
  }

  watchBody.innerHTML = entries
    .map((entry) => {
      const ask = entry.last_yes_ask_cents ? `${entry.last_yes_ask_cents}¢` : "—";
      return `
        <tr>
          <td>
            <strong>${entry.player_name}</strong>
            <div class="muted mono">${entry.ticker}</div>
          </td>
          <td>${entry.status}</td>
          <td>${entry.detail || "—"}</td>
          <td>${ask}</td>
        </tr>
      `;
    })
    .join("");
}

function renderLogs(logs) {
  if (!logs || !logs.length) {
    logList.innerHTML = `<div class="log-item muted">No activity yet.</div>`;
    return;
  }

  logList.innerHTML = [...logs]
    .reverse()
    .map(
      (log) => `
        <div class="log-item">
          <div class="log-time">${log.timestamp}</div>
          <div>${log.message}</div>
        </div>
      `
    )
    .join("");
}

function render(data) {
  state.data = data;
  topStatus.className = badgeClass(data);
  topStatus.textContent = badgeText(data);

  eventTitle.textContent = data.event_title || "Not activated";
  scoreValue.textContent = scoreText(data.score);
  credentialsValue.textContent = data.credentials?.loaded
    ? `Loaded (${data.credentials.mask})`
    : "Missing live credentials";
  rulesValue.textContent =
    `Messi ${data.messi_buy_limit_cents}¢ · others ${data.buy_limit_cents}¢ · ` +
    `$${data.max_spend_dollars} max`;
  safetyValue.textContent = data.safe_mode ? "Safe mode ON" : "Safe mode OFF";
  eventUrl.href = data.event_url;
  eventUrl.textContent = data.event_url;
  watchSubtitle.textContent = data.status_message || "Waiting.";
  deactivateBtn.disabled = !data.armed || state.loading;
  safeModeBtn.disabled = !data.safe_mode || state.loading;

  renderWatchEntries(data.watch_entries || []);
  renderLogs(data.logs || []);
}

async function refreshState() {
  try {
    const response = await fetch("/api/state");
    const data = await response.json();
    render(data);
  } catch (error) {
    topStatus.className = "badge bad";
    topStatus.textContent = `Failed to load state: ${error}`;
  }
}

async function activate() {
  setButtonLoading(true, activateBtn, "Activating...");
  try {
    const response = await fetch("/api/activate", { method: "POST" });
    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.detail || "Activation failed");
    }
    render(data);
  } catch (error) {
    topStatus.className = "badge bad";
    topStatus.textContent = error.message || String(error);
  } finally {
    setButtonLoading(false, activateBtn);
  }
}

async function deactivate() {
  setButtonLoading(true, deactivateBtn, "Deactivating...");
  try {
    const response = await fetch("/api/deactivate", { method: "POST" });
    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.detail || "Deactivate failed");
    }
    render(data);
  } catch (error) {
    topStatus.className = "badge bad";
    topStatus.textContent = error.message || String(error);
  } finally {
    setButtonLoading(false, deactivateBtn);
  }
}

async function turnSafeModeOff() {
  setButtonLoading(true, safeModeBtn, "Turning Off...");
  try {
    const response = await fetch("/api/safe-mode/off", { method: "POST" });
    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.detail || "Safe mode update failed");
    }
    render(data);
  } catch (error) {
    topStatus.className = "badge bad";
    topStatus.textContent = error.message || String(error);
  } finally {
    setButtonLoading(false, safeModeBtn);
  }
}

activateBtn.addEventListener("click", activate);
deactivateBtn.addEventListener("click", deactivate);
safeModeBtn.addEventListener("click", turnSafeModeOff);

refreshState();
setInterval(refreshState, 1000);
