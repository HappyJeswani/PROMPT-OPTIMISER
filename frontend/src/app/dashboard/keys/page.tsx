"use client";

import { useState, type FormEvent } from "react";
import Link from "next/link";
import { API_BASE, useAccountSession, type AccountAPIKey } from "../../../lib/account-session";

type CreatedKey = { id: number; label: string; api_key: string; warning: string };

export default function KeysPage() {
  const { user, account, refreshAccount } = useAccountSession();
  const [label, setLabel] = useState("");
  const [createdKey, setCreatedKey] = useState<CreatedKey | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const quickstart = `$env:RELAY_API_KEY = "<your Relay gateway key>"
$env:PROVIDER_API_KEY = "<your provider API key>"

$headers = @{
    "x-api-key" = $env:RELAY_API_KEY
    "x-provider" = "groq"
    "x-provider-api-key" = $env:PROVIDER_API_KEY
}
$body = @{
    messages = @(@{ role = "user"; content = "Explain what an AI gateway does." })
} | ConvertTo-Json -Depth 8

Invoke-RestMethod -Uri "${API_BASE}/v1/chat/completions" -Method Post -Headers $headers -ContentType "application/json" -Body $body`;

  async function createKey(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!user) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const token = await user.getIdToken();
      const response = await fetch(`${API_BASE}/account/keys`, {
        method: "POST",
        headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
        body: JSON.stringify({ label: label.trim() || "My API key" }),
      });
      const payload = await response.json();
      if (!response.ok) throw new Error(payload.detail || `Key creation failed (${response.status})`);
      setCreatedKey(payload as CreatedKey);
      setLabel("");
      await refreshAccount();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Could not create an API key.");
    } finally {
      setBusy(false);
    }
  }

  async function revokeKey(key: AccountAPIKey) {
    if (!user || !window.confirm(`Revoke "${key.label || "API key"}"? This cannot be undone.`)) return;
    setError("");
    setNotice("");
    try {
      const token = await user.getIdToken();
      const response = await fetch(`${API_BASE}/account/keys/${key.id}`, { method: "DELETE", headers: { Authorization: `Bearer ${token}` } });
      const payload = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(payload.detail || `Key revocation failed (${response.status})`);
      if (createdKey?.id === key.id) setCreatedKey(null);
      await refreshAccount();
      setNotice("API key revoked.");
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Could not revoke this API key.");
    }
  }

  return <section className="page-section">
    <div className="page-heading"><div className="eyebrow">ACCESS CONTROL</div><h1>API keys</h1><p>Create separate keys for your apps and revoke them whenever you need.</p></div>
    <div className="account-panel key-billing-note"><strong>Keys are free to create; API usage is not free.</strong><p>New accounts can create up to 10 keys without paying, but those keys start with $0 credit. Usage is blocked until you purchase prepaid credit. Credit is shared across all keys on the account.</p><span>{account ? `${account.api_keys.filter((key) => key.is_active).length} of ${account.max_active_keys} active keys used on this account.` : "Loading this account’s active-key limit…"}</span><Link href="/dashboard/billing">View prepaid plans and billing →</Link></div>
    <section className="account-panel">
      <div className="account-panel-heading"><div><div className="eyebrow">NEW CREDENTIAL</div><h2>Create an API key</h2></div></div>
      <form className="account-key-form" onSubmit={(event) => void createKey(event)}><label>Key label<input maxLength={80} placeholder="e.g. Germany demo" value={label} onChange={(event) => setLabel(event.target.value)} /></label><button className="primary-button" type="submit" disabled={busy}>{busy ? "Creating…" : "Create key"} <span>+</span></button></form>
      {createdKey && <div className="new-key-notice"><strong>Copy this key now. It will not be shown again.</strong><code>{createdKey.api_key}</code><span>{createdKey.warning}</span><button className="secondary-button" type="button" onClick={() => void navigator.clipboard.writeText(createdKey.api_key).then(() => setNotice("API key copied.")).catch(() => setError("Clipboard access failed. Select and copy the key directly."))}>Copy key</button></div>}
      {error && <p className="account-error" role="alert">{error}</p>}{notice && <p className="account-success" role="status">{notice}</p>}
    </section>
    <section className="account-panel"><div className="account-panel-heading"><div><div className="eyebrow">YOUR CREDENTIALS</div><h2>{account?.api_keys.length ?? 0} keys</h2></div></div>
      {account?.api_keys.length ? <div className="account-key-list">{account.api_keys.map((key) => <div className="account-key-row" key={key.id}><div><strong>{key.label || "API key"}</strong><span>Created {new Date(key.created_at).toLocaleDateString()} · {key.is_active ? "Active" : "Revoked"}</span></div>{key.is_active && <button className="text-button danger-button" type="button" onClick={() => void revokeKey(key)}>Revoke</button>}</div>)}</div> : <p className="account-muted">You have not created an API key yet.</p>}
    </section>
    <section className="account-panel quickstart-panel">
      <div className="account-panel-heading"><div><div className="eyebrow">FIRST REQUEST</div><h2>Try Relay from PowerShell</h2></div><button className="secondary-button" type="button" onClick={() => void navigator.clipboard.writeText(quickstart).then(() => setNotice("Quick-start example copied.")).catch(() => setError("Could not access the clipboard; select and copy the example instead."))}>Copy example</button></div>
      <p className="account-muted">New here? Follow the <Link href="/dashboard/guide">step-by-step guide</Link> for curl, Python and Node.js snippets. Use your Relay key and your own provider key in a trusted terminal or server environment. Supported providers for this endpoint: OpenAI, Gemini, DeepSeek, and Groq. Never put either secret in browser code or a public repository.</p>
      <pre className="quickstart-code"><code>{quickstart}</code></pre>
    </section>
  </section>;
}
