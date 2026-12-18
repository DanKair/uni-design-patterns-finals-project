/*
 * Session timer — visualises the access-token lifetime.
 *
 * The JWT itself sits in an HttpOnly cookie, so JavaScript CANNOT read it (that's
 * the point: an XSS bug can't steal it). The server therefore renders the token's
 * `exp` claim into <body data-session-expires>, plus its own clock so we can
 * correct for a user whose computer clock is wrong.
 *
 *   > 2 min left  -> blue chip
 *   <= 2 min      -> orange chip + "Stay signed in?" toast
 *   0             -> redirect to login (server would reject the token anyway)
 */
(function () {
  const body = document.body;
  if (!body.dataset.sessionExpires) return;

  let expiresAt = Number(body.dataset.sessionExpires);
  const clockOffset = Number(body.dataset.serverNow) - Date.now() / 1000; // server - client
  const WARN_AT = 120; // seconds

  const chip = document.getElementById("session-chip");
  const chipText = document.getElementById("session-left");
  const toast = document.getElementById("session-toast");
  const toastText = document.getElementById("toast-left");
  const accountText = document.getElementById("account-left");
  let dismissed = false;

  const now = () => Date.now() / 1000 + clockOffset;
  const fmt = (s) => {
    s = Math.max(0, Math.floor(s));
    return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
  };

  async function extend() {
    try {
      const res = await fetch("/auth/refresh", {
        method: "POST",
        headers: { Accept: "application/json" },
        credentials: "same-origin",
      });
      if (!res.ok) throw new Error((await res.json()).reason || res.status);
      const data = await res.json();
      expiresAt = data.access_expires_at;
      dismissed = false;
      toast.hidden = true;
      tick();
    } catch (err) {
      // Refresh token revoked/expired/reused -> must log in again.
      window.location.href = "/auth/login?reason=expired&next=" + encodeURIComponent(location.pathname + location.search);
    }
  }

  function tick() {
    const left = expiresAt - now();
    const label = fmt(left);
    chipText.textContent = label;
    if (accountText) accountText.textContent = label;
    chip.classList.toggle("warn", left <= WARN_AT && left > 30);
    chip.classList.toggle("danger", left <= 30);

    if (left <= WARN_AT && left > 0 && !dismissed) {
      toast.hidden = false;
      toastText.textContent = label;
    }
    if (left <= 0) {
      window.location.href = "/auth/login?reason=expired&next=" + encodeURIComponent(location.pathname + location.search);
    }
  }

  document.getElementById("session-extend").addEventListener("click", extend);
  const accountBtn = document.getElementById("account-extend");
  if (accountBtn) accountBtn.addEventListener("click", extend);

  tick();
  setInterval(tick, 1000);
})();
