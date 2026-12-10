// Hivemind agent portal: "Request an agent key" (ADR 0188).
//
// Opened from the sign-in screen, so it runs without a key. It asks for the requester's name, the
// agent's name and a note on which part of the organization the agent is for, sends them to
// POST /v1/portal/register and says what happens next. The portal never shows a key: the admin
// activates the agent and hands the key over.

import { h, api, openModal } from "./session.js";

const NOTE_LIMIT = 500;

const SENT = {
  pending: (name) => `Your request for ${name} was sent. An admin will review it and, once it is approved, hand the agent key over to you. This page never shows a key.`,
  active: (name) => `${name} is already set up. Ask the admin for its agent key.`,
  revoked: (name) => `${name} was revoked by the admin. Ask the admin about it, or request another name.`,
};

const ALREADY_PENDING = (name) => `A request for ${name} from you is already waiting. The admin will review it and hand the agent key over to you.`;

function field(id, label, control, hint) {
  return h("div", { class: "field" }, h("label", { for: id, text: label }), control, hint ? h("span", { class: "hint", text: hint }) : null);
}

function showSent(result) {
  const text = result.already_registered && result.status === "pending"
    ? ALREADY_PENDING(result.name)
    : SENT[result.status](result.name);
  openModal({
    title: result.already_registered ? "Already requested" : "Request sent",
    body: h("p", { text }),
    actions: [{ label: "Close", class: "btn-primary" }],
  });
}

/** What to tell the requester about a refusal; a taken name must not say who holds it. */
const refusalMessage = (err) => (err.code === "name_conflict" ? "That agent name is already taken. Pick another name." : err.message);

export function openKeyRequest() {
  const owner = h("input", { id: "req-owner", autocomplete: "off", required: true, maxlength: "128" });
  const name = h("input", { id: "req-name", autocomplete: "off", spellcheck: "false", required: true, maxlength: "63", placeholder: "e.g. billing-bot" });
  const note = h("textarea", { id: "req-note", rows: "4", maxlength: String(NOTE_LIMIT), placeholder: "e.g. Reviews pull requests for the payments team." });
  const left = h("span", { class: "hint", "aria-live": "polite" });
  const countdown = () => { left.textContent = `${NOTE_LIMIT - note.value.length} characters left`; };
  note.addEventListener("input", countdown);
  countdown();

  openModal({
    title: "Request an agent key",
    body: [
      h("p", { class: "muted small", text: "An admin reviews every request, places the agent in the right fleet and hands the agent key over to you." }),
      field("req-owner", "Your name", owner, "So the admin knows who the agent belongs to."),
      field("req-name", "Agent name", name, "Letters, digits, dots, dashes and underscores."),
      h("div", { class: "field" },
        h("label", { for: "req-note", text: "Which part of the organization is it for? (optional, but it helps)" }),
        note, left),
    ],
    actions: [
      { label: "Cancel", class: "btn-ghost" },
      {
        label: "Send request",
        class: "btn-primary",
        submit: true,
        onClick: async () => {
          const ownerAlias = owner.value.trim();
          const agentName = name.value.trim();
          if (!ownerAlias) throw new Error("Enter your name.");
          if (!agentName) throw new Error("Enter the agent name.");
          try {
            showSent(await api("POST", "portal/register", { body: { name: agentName, owner_alias: ownerAlias, note: note.value } }));
          } catch (err) {
            throw new Error(refusalMessage(err));
          }
        },
      },
    ],
  });
}
