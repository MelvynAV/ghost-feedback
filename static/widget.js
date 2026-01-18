(function () {
  const start = Date.now();
  let clickTimes = [];
  let rageClicks = 0;
  let maxScroll = 0;

  function clamp(n, a, b) { return Math.max(a, Math.min(b, n)); }

  window.addEventListener("click", () => {
    const now = Date.now();
    clickTimes = clickTimes.filter(t => now - t < 2000);
    clickTimes.push(now);
    if (clickTimes.length >= 4) rageClicks = 1;
  });

  window.addEventListener("scroll", () => {
    const doc = document.documentElement;
    const total = Math.max(1, doc.scrollHeight - doc.clientHeight);
    const sc = Math.round((doc.scrollTop / total) * 100);
    maxScroll = Math.max(maxScroll, sc);
  });

  function computeFriction() {
    const sessionSeconds = Math.round((Date.now() - start) / 1000);
    let score = 0;
    score += clamp(Math.round(sessionSeconds / 2), 0, 40);
    score += clamp(Math.round((100 - maxScroll) / 4), 0, 25);
    score += rageClicks ? 35 : 0;
    return clamp(score, 0, 100);
  }

  // UI
  const box = document.createElement("div");
  box.style.cssText = `
    position: fixed; right: 16px; bottom: 16px; z-index: 99999;
    font-family: system-ui, Arial; width: 300px;
    border: 1px solid #ddd; border-radius: 14px; background: white;
    box-shadow: 0 10px 25px rgba(0,0,0,0.08); padding: 12px;
  `;
  box.innerHTML = `
    <div style="display:flex; justify-content:space-between; align-items:center;">
      <div style="font-weight:700;">Ghost Feedback</div>
      <div id="xp" style="font-variant-numeric: tabular-nums;">0</div>
    </div>
    <div style="height:8px; background:#f0f0f0; border-radius:999px; margin:10px 0;">
      <div id="bar" style="height:8px; width:0%; background:#111; border-radius:999px;"></div>
    </div>
    <div style="font-size:13px; color:#444; margin-bottom:8px;">
      Invisible friction score → 1-tap mood → auto-sent to SurveyMonkey
    </div>
    <div style="display:flex; gap:8px; margin-bottom:8px;">
      <button data-mood="happy">😄</button>
      <button data-mood="neutral">😐</button>
      <button data-mood="angry">😠</button>
    </div>
    <input id="note" placeholder="Optional: what happened?" style="
      width:100%; box-sizing:border-box; padding:10px; border-radius:10px;
      border:1px solid #ddd; outline:none;
    "/>
    <button id="send" style="
      margin-top:10px; width:100%; padding:10px 12px; border-radius:10px;
      border:1px solid #111; background:#111; color:#fff; cursor:pointer;
      font-weight:700;
    ">Send</button>
    <div id="status" style="margin-top:8px; font-size:12px; color:#555;"></div>
  `;
  document.body.appendChild(box);

  box.querySelectorAll("button[data-mood]").forEach(btn => {
    btn.style.cssText = "flex:1; padding:10px 0; border-radius:10px; border:1px solid #ddd; background:#fff; cursor:pointer; font-size:18px;";
  });

  let selectedMood = null;
  box.querySelectorAll("button[data-mood]").forEach(btn => {
    btn.addEventListener("click", () => {
      selectedMood = btn.getAttribute("data-mood");
      box.querySelectorAll("button[data-mood]").forEach(b => b.style.borderColor = "#ddd");
      btn.style.borderColor = "#111";
    });
  });

  function tick() {
    const f = computeFriction();
    const xp = 100 - f;
    box.querySelector("#xp").textContent = `XP ${xp}`;
    box.querySelector("#bar").style.width = xp + "%";
    requestAnimationFrame(tick);
  }
  tick();

  box.querySelector("#send").addEventListener("click", async () => {
    const status = box.querySelector("#status");
    if (!selectedMood) {
      status.textContent = "Pick a mood first 🙂";
      return;
    }
    status.textContent = "Sending…";

    const friction = computeFriction();
    const sessionSeconds = Math.round((Date.now() - start) / 1000);

    const payload = {
      mood: selectedMood,
      friction_score: friction,
      what_happened: box.querySelector("#note").value || "",
      page_url: location.href,
      session_seconds: sessionSeconds,
      scroll_percent: maxScroll,
      rage_clicks: rageClicks ? 1 : 0
    };

    try {
      const r = await fetch("/api/feedback", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const j = await r.json();
      if (!r.ok) throw new Error(JSON.stringify(j));
      const url = j.response?.analyze_url;
      status.innerHTML = url ? `✅ Sent. <a href="${url}" target="_blank">Open in SurveyMonkey</a>` : "✅ Sent.";
    } catch (e) {
      console.error(e);
      status.textContent = "❌ Failed. Check backend logs.";
    }
  });
})();
