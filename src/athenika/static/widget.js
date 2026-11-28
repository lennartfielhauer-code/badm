/*
 * Athenika chat widget.
 * Embed: <script src="https://YOUR-SERVER/widget.js" data-site="SITE_ID" defer></script>
 * Optional overrides: data-primary="#ff0066" data-lang="en" data-position="left" data-bottom="80" (px from the bottom edge)
 *   data-privacy="https://…/datenschutz" (link in the privacy notice; by default the page's own privacy link is used)
 *   data-open="1" (opens the chat right away)
 */
(function () {
  const script = document.currentScript;
  const siteId = script.dataset.site;
  const apiBase = new URL(script.src).origin;
  if (!siteId) return console.warn("[athenika] data-site attribute missing");

  const I18N = {
    de: {
      greeting: "Hallo! 👋 Wie kann ich dir helfen? Frag mich alles zu dieser Website.",
      placeholder: "Deine Frage …",
      send: "Senden",
      open: "Chat öffnen",
      close: "Chat schließen",
      error: "Da ist etwas schiefgelaufen. Bitte versuche es nochmal.",
      rateLimited: "Du hast gerade sehr viele Fragen gestellt. Bitte warte kurz und versuch es dann nochmal.",
      powered: "KI-Assistent von Athenika · Antworten können Fehler enthalten",
      privacy: (provider) => `Deine Fragen werden zur Beantwortung an ${provider} übermittelt. Bitte gib keine persönlichen Daten ein.`,
      privacyLink: "Datenschutz",
      helpful: "Hilfreich",
      notHelpful: "Nicht hilfreich",
      leadText: (name) => `Hinterlass deine E-Mail-Adresse, dann meldet sich ${name} bei dir.`,
      leadEmail: "deine@email.de",
      leadConsent: "Ich bin einverstanden, dass meine E-Mail-Adresse und dieser Chatverlauf gespeichert und für die Kontaktaufnahme genutzt werden.",
      leadSubmit: "Absenden",
      leadThanks: (name, email) => `Danke! ${name} meldet sich bei dir unter ${email}.`,
      leadInvalid: "Bitte gib eine gültige E-Mail-Adresse ein und bestätige die Einwilligung.",
      leadDetails: "Optional, damit sich das Team besser vorbereiten kann:",
      leadZip: "Postleitzahl",
      leadPhone: "Telefon (für einen Rückruf)",
      leadOwner: ["Bist du Eigentümer:in?", "Ja, Eigentum", "Nein, zur Miete"],
      leadBill: ["Stromkosten pro Monat", "Unter 75 €", "75–150 €", "150–250 €", "Über 250 €"],
    },
    en: {
      greeting: "Hi! 👋 How can I help? Ask me anything about this website.",
      placeholder: "Your question …",
      send: "Send",
      open: "Open chat",
      close: "Close chat",
      error: "Something went wrong. Please try again.",
      rateLimited: "You've sent a lot of questions just now. Please wait a moment and try again.",
      powered: "AI assistant by Athenika · answers may contain mistakes",
      privacy: (provider) => `Your questions are sent to ${provider} to generate answers. Please don't enter personal data.`,
      privacyLink: "Privacy policy",
      helpful: "Helpful",
      notHelpful: "Not helpful",
      leadText: (name) => `Leave your e-mail address and ${name} will get back to you.`,
      leadEmail: "you@example.com",
      leadConsent: "I agree that my e-mail address and this chat are stored and used to contact me.",
      leadSubmit: "Send",
      leadThanks: (name, email) => `Thank you! ${name} will contact you at ${email}.`,
      leadInvalid: "Please enter a valid e-mail address and confirm your consent.",
      leadDetails: "Optional, helps the team prepare:",
      leadZip: "ZIP code",
      leadPhone: "Phone (for a call back)",
      leadOwner: ["Do you own the home?", "Yes, I own it", "No, I rent"],
      leadBill: ["Monthly electric bill", "Under $100", "$100–200", "$200–300", "Over $300"],
    },
  };

  function pickLang(themeLang) {
    const candidates = [script.dataset.lang, document.documentElement.lang, navigator.language, themeLang];
    for (const c of candidates) {
      const code = (c || "").slice(0, 2).toLowerCase();
      if (I18N[code]) return code;
    }
    return "de";
  }

  // The site's own privacy policy: explicit data-privacy, else the first matching link on the page.
  function findPrivacyUrl() {
    if (script.dataset.privacy) return script.dataset.privacy;
    const link = Array.from(document.querySelectorAll("a[href]")).find((a) =>
      /datenschutz|privacy|privatsph/i.test(a.getAttribute("href") + " " + a.textContent)
    );
    return link ? link.href : "";
  }

  // The model ends a message with [[LEAD]] when a contact offer fits and [[GAP]] when the site has no answer;
  // never show the markers (or a half-streamed one).
  const LEAD = "[[LEAD]]";
  function stripLead(text) {
    return text.replace(/\[\[(LEAD|GAP)\]\]/g, "").replace(/\[(\[[A-Z]{0,4}\]?)?$/, "").trimEnd();
  }

  function escapeHtml(s) {
    return s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  }

  // Minimal, safe Markdown: links, bold, bullet lists, line breaks.
  function renderMarkdown(md) {
    let html = escapeHtml(md)
      .replace(/\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>')
      .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
      .replace(/(^|[^*\w])\*([^*\n]+)\*(?!\*)/g, "$1<em>$2</em>");
    const lines = html.split("\n");
    let out = "", inList = false;
    for (const line of lines) {
      const m = line.match(/^\s*[-*•]\s+(.*)/);
      if (m) {
        if (!inList) { out += "<ul>"; inList = true; }
        out += `<li>${m[1]}</li>`;
      } else {
        if (inList) { out += "</ul>"; inList = false; }
        out += line ? `<p>${line}</p>` : "";
      }
    }
    return out + (inList ? "</ul>" : "");
  }

  function styles(t, position, bottom) {
    const side = position === "left" ? "left" : "right";
    return `
      :host { all: initial; }
      * { box-sizing: border-box; }
      .wrap { position: fixed; ${side}: 20px; bottom: ${bottom}px; z-index: 2147483000; font-family: ${t.font}; font-size: 15px; line-height: 1.45; color: #1f2328; }
      .bubble { width: 60px; height: 60px; border-radius: 50%; border: 0; cursor: pointer; background: ${t.primary}; color: ${t.text_on_primary};
        box-shadow: 0 6px 24px rgba(0,0,0,.2); transition: transform .15s; margin-${side}: auto; display: flex; align-items: center; justify-content: center; }
      .bubble:hover { transform: scale(1.06); }
      .bubble svg { width: 28px; height: 28px; }
      .panel { position: absolute; ${side}: 0; bottom: 76px; width: min(380px, calc(100vw - 40px)); height: min(600px, calc(100vh - ${bottom + 100}px));
        background: #fff; border-radius: ${t.radius}; box-shadow: 0 12px 48px rgba(0,0,0,.22); display: flex; flex-direction: column; overflow: hidden; }
      .panel[hidden] { display: none; }
      .head { background: ${t.primary}; color: ${t.text_on_primary}; padding: 14px 16px; display: flex; align-items: center; gap: 10px; }
      .head img { width: 32px; height: 32px; object-fit: contain; background: #fff; border-radius: 8px; padding: 3px; }
      .head .title { font-weight: 600; flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
      .head button { background: none; border: 0; color: inherit; font-size: 22px; cursor: pointer; line-height: 1; padding: 4px; }
      .msgs { flex: 1; overflow-y: auto; overflow-anchor: none; padding: 16px; display: flex; flex-direction: column; gap: 10px; background: #f7f7f8; }
      .msg { max-width: 85%; padding: 10px 13px; border-radius: 14px; word-wrap: break-word; }
      .msg p { margin: 0 0 6px; } .msg p:last-child { margin: 0; }
      .msg ul { margin: 4px 0; padding-left: 18px; }
      .msg a { color: ${t.primary}; }
      .bot { background: #fff; align-self: flex-start; border-bottom-left-radius: 4px; box-shadow: 0 1px 2px rgba(0,0,0,.06); }
      .user { background: ${t.primary}; color: ${t.text_on_primary}; align-self: flex-end; border-bottom-right-radius: 4px; }
      .user a { color: inherit; }
      .chips { display: flex; flex-wrap: wrap; gap: 6px; justify-content: flex-end; }
      .chips button { border: 1px solid ${t.primary}; background: #fff; color: #1f2328; border-radius: 999px; padding: 7px 12px;
        font: inherit; font-size: 13.5px; line-height: 1.3; cursor: pointer; text-align: left; }
      .chips button:hover { background: ${t.primary}; color: ${t.text_on_primary}; }
      .typing { display: inline-flex; gap: 4px; } .typing span { width: 6px; height: 6px; border-radius: 50%; background: #999; animation: b 1s infinite; }
      .typing span:nth-child(2) { animation-delay: .15s; } .typing span:nth-child(3) { animation-delay: .3s; }
      @keyframes b { 0%,80%,100% { opacity: .3 } 40% { opacity: 1 } }
      form { display: flex; gap: 8px; padding: 10px; border-top: 1px solid #eee; background: #fff; }
      input { flex: 1; border: 1px solid #ddd; border-radius: 999px; padding: 10px 14px; font: inherit; outline: none; color: #1f2328; background: #fff; }
      input:focus { border-color: ${t.primary}; }
      form button { border: 0; border-radius: 999px; padding: 0 16px; background: ${t.primary}; color: ${t.text_on_primary}; font: inherit; font-weight: 600; cursor: pointer; }
      form button:disabled { opacity: .5; cursor: default; }
      .lead { background: #fff; border: 1px solid ${t.primary}; border-radius: 14px; padding: 12px 13px; align-self: stretch;
        display: flex; flex-direction: column; gap: 8px; font-size: 14px; }
      .lead p { margin: 0; }
      .lead input[type=email], .lead input[name=zip], .lead input[name=phone] { border-radius: 10px; }
      .lead .details { display: flex; flex-direction: column; gap: 6px; font-size: 12px; color: #555; }
      .lead .details div { display: flex; flex-direction: column; gap: 6px; }
      .lead select { flex: 1; min-width: 0; border: 1px solid #ddd; border-radius: 10px; padding: 8px 10px; font: inherit; font-size: 13px;
        color: #1f2328; background: #fff; }
      .lead label { display: flex; gap: 8px; align-items: flex-start; font-size: 12px; color: #555; line-height: 1.35; }
      .lead label input { flex: none; width: auto; margin: 2px 0 0; padding: 0; accent-color: ${t.primary}; }
      .lead button { align-self: flex-start; border: 0; border-radius: 999px; padding: 9px 16px; background: ${t.primary};
        color: ${t.text_on_primary}; font: inherit; font-weight: 600; cursor: pointer; }
      .lead button:disabled { opacity: .5; cursor: default; }
      .lead a { color: inherit; }
      .lead .err { color: #b42318; font-size: 12px; }
      .rate { display: flex; gap: 2px; margin-top: -6px; align-self: flex-start; }
      .rate button { border: 0; background: none; padding: 4px; border-radius: 6px; color: #9a9a9a; cursor: pointer; line-height: 0; }
      .rate button:hover { color: #555; background: #ececee; }
      .rate button[aria-pressed=true] { color: ${t.primary}; }
      .rate svg { width: 15px; height: 15px; }
      .foot { font-size: 11px; line-height: 1.35; color: #888; text-align: center; padding: 0 12px 8px; background: #fff; }
      .foot p { margin: 0; } .foot p + p { margin-top: 2px; }
      .foot a { color: inherit; }
      @media (max-width: 480px) {
        .wrap { right: 16px; left: auto; bottom: 16px; }
        .panel { position: fixed; inset: 0; width: 100vw; height: 100dvh; border-radius: 0; }
        .panel:not([hidden]) ~ .bubble { display: none; }
        input { font-size: 16px; } /* prevents iOS zoom on focus */
      }
    `;
  }

  async function init() {
    let site;
    try {
      site = await fetch(`${apiBase}/api/sites/${siteId}`).then((r) => r.json());
    } catch (e) {
      return console.warn("[athenika] could not load site config", e);
    }
    if (!site.theme) return console.warn("[athenika] site not ready:", siteId);
    const theme = Object.assign({}, site.theme || {});
    if (script.dataset.primary) theme.primary = script.dataset.primary;
    const lang = pickLang(theme.lang);
    const t = I18N[lang];
    const privacyUrl = findPrivacyUrl();
    const privacyNotice =
      escapeHtml(t.privacy(site.llm_provider || (lang === "de" ? "einen KI-Anbieter" : "an AI provider"))) +
      (/^https?:/.test(privacyUrl)
        ? ` <a href="${escapeHtml(privacyUrl)}" target="_blank" rel="noopener">${t.privacyLink}</a>`
        : "");

    const host = document.createElement("div");
    host.setAttribute("data-athenika", siteId); // lets a page swap one assistant for another (landing page demos)
    document.body.appendChild(host);
    const root = host.attachShadow({ mode: "open" });
    root.innerHTML = `
      <style>${styles(theme, script.dataset.position, parseInt(script.dataset.bottom, 10) || 20)}</style>
      <div class="wrap">
        <div class="panel" hidden role="dialog" aria-label="${escapeHtml(theme.name || "Chat")}">
          <div class="head">
            ${theme.logo ? `<img src="${escapeHtml(theme.logo)}" alt="" onerror="this.remove()">` : ""}
            <div class="title">${escapeHtml(theme.name || "Assistant")}</div>
            <button class="close" aria-label="${t.close}">×</button>
          </div>
          <div class="msgs" aria-live="polite"></div>
          <form><input placeholder="${t.placeholder}" maxlength="1000" aria-label="${t.placeholder}"><button type="submit">${t.send}</button></form>
          <div class="foot"><p>${t.powered}</p><p>${privacyNotice}</p></div>
        </div>
        <button class="bubble" aria-label="${t.open}">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg>
        </button>
      </div>`;

    const panel = root.querySelector(".panel");
    const msgs = root.querySelector(".msgs");
    const form = root.querySelector("form");
    const input = root.querySelector("input");
    const sendBtn = form.querySelector("button");
    const history = [];
    const siteName = theme.name || "das Team";
    let leadShown = false;

    function showLeadForm() {
      leadShown = true;
      const card = document.createElement("form");
      card.className = "lead";
      card.innerHTML = `
        <p>${escapeHtml(t.leadText(siteName))}</p>
        <input type="email" required maxlength="254" placeholder="${t.leadEmail}" aria-label="E-Mail" autocomplete="email">
        ${site.lead_form === "energy" ? `<div class="details">${escapeHtml(t.leadDetails)}
          <input name="zip" maxlength="10" inputmode="numeric" autocomplete="postal-code" placeholder="${t.leadZip}" aria-label="${t.leadZip}">
          <input name="phone" type="tel" maxlength="25" autocomplete="tel" placeholder="${t.leadPhone}" aria-label="${t.leadPhone}">
          <div>${[["owner", t.leadOwner], ["bill", t.leadBill]].map(([name, [label, ...options]]) =>
            `<select name="${name}" aria-label="${escapeHtml(label)}"><option value="">${escapeHtml(label)}</option>${
              options.map((o) => `<option>${escapeHtml(o)}</option>`).join("")}</select>`).join("")}</div>
        </div>` : ""}
        <label><input type="checkbox" required><span>${escapeHtml(t.leadConsent)}${
          /^https?:/.test(privacyUrl) ? ` <a href="${escapeHtml(privacyUrl)}" target="_blank" rel="noopener">${t.privacyLink}</a>` : ""
        }</span></label>
        <div class="err" hidden></div>
        <button type="submit">${t.leadSubmit}</button>`;
      const email = card.querySelector("input[type=email]");
      const consent = card.querySelector("input[type=checkbox]");
      const err = card.querySelector(".err");
      const btn = card.querySelector("button");
      card.onsubmit = async (e) => {
        e.preventDefault();
        if (!email.value.trim() || !consent.checked) {
          err.textContent = t.leadInvalid;
          err.hidden = false;
          return;
        }
        btn.disabled = true;
        const details = {};
        for (const el of card.querySelectorAll(".details [name]")) if (el.value.trim()) details[el.name] = el.value.trim();
        try {
          const resp = await fetch(`${apiBase}/api/leads/${siteId}`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ email: email.value.trim(), consent: true, page: location.href, messages: history.slice(-20), details }),
          });
          if (resp.status === 422) throw new Error("invalid");
          if (resp.status === 429) throw new Error("rate");
          if (!resp.ok) throw new Error(resp.status);
          card.replaceWith(addMessage("assistant", t.leadThanks(siteName, email.value.trim())));
        } catch (ex) {
          err.textContent = ex.message === "invalid" ? t.leadInvalid : ex.message === "rate" ? t.rateLimited : t.error;
          err.hidden = false;
          btn.disabled = false;
        }
      };
      msgs.appendChild(card);
      msgs.scrollTop = Math.min(msgs.scrollHeight, card.offsetTop - msgs.offsetTop - 12);
    }

    const THUMB = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M7 10v11H4a1 1 0 0 1-1-1v-9a1 1 0 0 1 1-1h3zm0 0 4-8a3 3 0 0 1 3 3v4h5.5a2 2 0 0 1 2 2.3l-1.4 8A2 2 0 0 1 18.1 21H7"/></svg>';
    // Thumbs up/down under a finished answer; clicking the other thumb changes the rating.
    function addRating(question, answer) {
      const row = document.createElement("div");
      row.className = "rate";
      for (const helpful of [true, false]) {
        const b = document.createElement("button");
        b.type = "button";
        b.setAttribute("aria-label", helpful ? t.helpful : t.notHelpful);
        b.setAttribute("aria-pressed", "false");
        b.innerHTML = THUMB;
        if (!helpful) b.firstChild.style.transform = "rotate(180deg)";
        b.onclick = () => {
          if (b.getAttribute("aria-pressed") === "true") return;
          for (const other of row.children) other.setAttribute("aria-pressed", String(other === b));
          fetch(`${apiBase}/api/feedback/${siteId}`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ question, answer: stripLead(answer).slice(0, 4000), helpful }),
          }).catch(() => {});
        };
        row.appendChild(b);
      }
      msgs.appendChild(row);
    }

    function addMessage(role, text) {
      const el = document.createElement("div");
      el.className = `msg ${role === "user" ? "user" : "bot"}`;
      el.innerHTML = renderMarkdown(text);
      msgs.appendChild(el);
      msgs.scrollTop = msgs.scrollHeight;
      return el;
    }

    addMessage("assistant", t.greeting);
    // Example questions generated from the site's content; they disappear once the visitor asks something.
    let chips = null;
    const suggestions = (site.suggestions && site.suggestions[lang]) || [];
    if (suggestions.length) {
      chips = document.createElement("div");
      chips.className = "chips";
      for (const q of suggestions) {
        const b = document.createElement("button");
        b.type = "button";
        b.textContent = q;
        b.onclick = () => {
          input.value = q;
          form.requestSubmit();
        };
        chips.appendChild(b);
      }
      msgs.appendChild(chips);
    }
    const toggle = (open) => {
      panel.hidden = !open;
      if (open) input.focus();
    };
    root.querySelector(".bubble").onclick = () => toggle(panel.hidden);
    if (script.dataset.open) toggle(true);
    root.querySelector(".close").onclick = () => toggle(false);

    form.onsubmit = async (e) => {
      e.preventDefault();
      const question = input.value.trim();
      if (!question) return;
      input.value = "";
      sendBtn.disabled = true;
      if (chips) {
        chips.remove();
        chips = null;
      }
      addMessage("user", question);
      history.push({ role: "user", content: question });

      const bot = addMessage("assistant", "");
      bot.innerHTML = '<span class="typing"><span></span><span></span><span></span></span>';
      let answer = "";
      try {
        const resp = await fetch(`${apiBase}/api/chat/${siteId}`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ messages: history.slice(-20) }),
        });
        if (resp.status === 429) throw new Error("rate");
        if (!resp.ok) throw new Error(resp.status);
        const reader = resp.body.getReader();
        const decoder = new TextDecoder();
        while (true) {
          const { done, value } = await reader.read();
          if (done) break;
          answer += decoder.decode(value, { stream: true });
          // "\x1e" = server discarded the partial answer (retry with another model, or an error notice).
          const reset = answer.lastIndexOf("\x1e");
          if (reset !== -1) answer = answer.slice(reset + 1);
          bot.innerHTML = stripLead(answer) ? renderMarkdown(stripLead(answer)) : '<span class="typing"><span></span><span></span><span></span></span>';
          // Follow the answer, but stop once its start would scroll out of view.
          msgs.scrollTop = Math.min(msgs.scrollHeight, bot.offsetTop - msgs.offsetTop - 12);
        }
        // Keep the marker in the history so the model knows it already made the offer.
        history.push({ role: "assistant", content: answer });
        // No rating for the server's "assistant unavailable" notice.
        if (!answer.startsWith("\u26a0\ufe0f")) addRating(question, answer);
        if (answer.includes(LEAD) && !leadShown) showLeadForm();
      } catch (err) {
        bot.innerHTML = renderMarkdown(err.message === "rate" ? t.rateLimited : t.error);
        history.pop();
      } finally {
        sendBtn.disabled = false;
        input.focus();
      }
    };
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
