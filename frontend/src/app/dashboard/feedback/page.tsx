"use client";

import { useState, type FormEvent } from "react";
import { API_BASE, useAccountSession } from "../../../lib/account-session";

export default function FeedbackPage() {
  const { user } = useAccountSession();
  const [category, setCategory] = useState("idea");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setNotice("");
    if (!user) return;
    setBusy(true);
    try {
      const token = await user.getIdToken();
      const response = await fetch(`${API_BASE}/account/feedback`, {
        method: "POST",
        headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
        body: JSON.stringify({ category, message: message.trim() }),
      });
      const payload = await response.json();
      if (!response.ok) throw new Error(payload.detail || `Feedback submission failed (${response.status})`);
      setMessage("");
      setNotice("Thanks — your feedback has been sent.");
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Could not send feedback.");
    } finally {
      setBusy(false);
    }
  }

  return <section className="page-section">
    <div className="page-heading"><div className="eyebrow">HELP US IMPROVE</div><h1>Feedback</h1><p>Report a problem, suggest an improvement, or ask about billing.</p></div>
    <section className="account-panel feedback-panel"><form className="account-form" onSubmit={(event) => void submit(event)}>
      <label>What is this about?<select value={category} onChange={(event) => setCategory(event.target.value)}><option value="idea">Feature idea</option><option value="bug">Bug report</option><option value="billing">Billing</option><option value="other">Other</option></select></label>
      <label>Your message<textarea minLength={10} maxLength={4000} required rows={8} value={message} onChange={(event) => setMessage(event.target.value)} placeholder="Tell us what happened or what would make Relay more useful." /></label>
      <div className="feedback-submit"><span className="account-muted">{message.length}/4000 characters · Please do not include passwords or API keys.</span><button className="primary-button" type="submit" disabled={busy || message.trim().length < 10}>{busy ? "Sending…" : "Send feedback"} <span>→</span></button></div>
    </form>{error && <p className="account-error" role="alert">{error}</p>}{notice && <p className="account-success" role="status">{notice}</p>}</section>
  </section>;
}
