"use strict";
// Chat bubble. Answers come from /api/chat; text goes in through textContent only.
(() => {
  const history = [];
  const log = el("div", { class: "chat-log", "aria-live": "polite" });
  const input = el("input", { placeholder: "Ask about stock or trolleys", maxlength: 500,
    "aria-label": "Your question" });
  const send = el("button", { class: "primary" }, "Send");

  const say = (text, kind) => {
    const line = el("p", { class: kind || "" }, text);
    log.append(line);
    log.scrollTop = log.scrollHeight;
    return line;
  };

  async function ask(event) {
    event.preventDefault();
    const question = input.value.trim();
    if (!question || send.disabled) return;
    input.value = "";
    send.disabled = true;
    say(question, "mine");
    const reply = say("Thinking…");
    try {
      const { answer } = await post("/api/chat", { question, history: history.slice(-6) });
      reply.textContent = answer;
      history.push({ role: "user", text: question }, { role: "assistant", text: answer.slice(0, 2000) });
    } catch (error) {
      reply.textContent = error.message;
      reply.className = "error";
    }
    send.disabled = false;
    log.scrollTop = log.scrollHeight;
  }

  const box = el("section", { class: "chat", "aria-label": "Assistant", hidden: true },
    el("h2", {}, "Ask WorkBuddy"),
    el("p", { class: "muted" }, "AI answers can be wrong: check the page. Sent to Tencent, so no patient or staff details."),
    log, el("form", { onsubmit: ask }, input, send));
  const bubble = el("button", { class: "primary chat-open", "aria-expanded": "false",
    onclick: () => {
      box.hidden = !box.hidden;
      bubble.setAttribute("aria-expanded", String(!box.hidden));
      if (!box.hidden) input.focus();
    } }, "Ask");
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !box.hidden) bubble.click(); });
  document.body.append(box, bubble);
  api("/api/chat").then(({ configured }) => {
    if (!configured) say("Chat is not set up yet: the server has no WorkBuddy API key.", "error");
  }).catch(() => {});
})();
