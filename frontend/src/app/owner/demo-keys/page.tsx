"use client";

import { useState, type FormEvent } from "react";
import { formatDate, usd, useOwnerApi, useOwnerQuery } from "../../../lib/owner-api";

type DemoKey = {
  api_key_id: number;
  label: string | null;
  is_active: boolean;
  created_at: string | null;
  expires_at: string | null;
  max_usage_usd: string;
  spent_usage_usd: string;
  reserved_usage_usd: string;
  remaining_usage_usd: string;
};

type CreatedDemoKey = {
  api_key_id: number;
  label: string;
  api_key: string;
  created_at: string;
  expires_at: string;
  max_usage_usd: string;
  requests_per_minute: number;
  warning: string;
};

export default function OwnerDemoKeysPage() {
  const call = useOwnerApi();
  const { data, error, loading, reload } = useOwnerQuery<DemoKey[]>("/demo-keys");
  const [label, setLabel] = useState("Pitch demo");
  const [created, setCreated] = useState<CreatedDemoKey | null>(null);
  const [actionError, setActionError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);

  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setActionError("");
    setNotice("");
    try {
      const result = await call<CreatedDemoKey>("/demo-keys", { label: label.trim() });
      setCreated(result);
      setNotice("Demo key created. Copy it now; it will not be shown again.");
      reload();
    } catch (caught) {
      setActionError(caught instanceof Error ? caught.message : "Could not create demo key.");
    } finally {
      setBusy(false);
    }
  }

  async function revoke(key: DemoKey) {
    if (!window.confirm(`Revoke ${key.label ?? `demo key #${key.api_key_id}`} immediately?`)) return;
    setBusy(true);
    setActionError("");
    setNotice("");
    try {
      await call(`/demo-keys/${key.api_key_id}/revoke`, {});
      setNotice("Demo key revoked.");
      reload();
    } catch (caught) {
      setActionError(caught instanceof Error ? caught.message : "Could not revoke demo key.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="page-section">
      <div className="page-heading">
        <div className="eyebrow">OWNER CONSOLE</div>
        <h1>Pitch demo keys</h1>
        <p>Create a limited key you can share for a Relay walkthrough.</p>
      </div>
      {error && <p className="account-error" role="alert">{error}</p>}
      {actionError && <p className="account-error" role="alert">{actionError}</p>}
      {notice && <p className="account-success" role="status">{notice}</p>}

      <section className="account-panel">
        <div className="account-panel-heading"><h2>Create a demo key</h2></div>
        <p className="account-muted">
          Each key expires in 30 days, allows up to $5 of waived Relay-metered usage,
          and is limited to 20 requests per minute. Callers must supply their own
          Anthropic or Gemini API key and pay that provider directly. Demo keys
          support Anthropic Messages and Gemini; other provider routes are disabled.
          Relay wallet credit is not charged. Up to 10 unexpired demo keys may be
          active at once. Requests still use the deployment&apos;s shared
          prompt-optimizer budget.
        </p>
        <form className="account-form" onSubmit={(event) => void create(event)}>
          <label>Label<input required minLength={1} maxLength={60} value={label} onChange={(event) => setLabel(event.target.value)} /></label>
          <button className="primary-button" type="submit" disabled={busy || !label.trim()}>
            {busy ? "Working…" : "Create demo key"}
          </button>
        </form>
      </section>

      {created && <section className="account-panel">
        <div className="account-panel-heading"><h2>Copy this key now</h2></div>
        <p className="account-muted">{created.warning}</p>
        <p className="owner-demo-secret"><code>{created.api_key}</code></p>
        <div className="owner-toolbar">
          <button className="secondary-button" type="button" onClick={() => void navigator.clipboard.writeText(created.api_key).then(() => setNotice("Demo key copied."), () => setActionError("Clipboard access was denied; select and copy the key manually."))}>Copy key</button>
          <span className="account-muted">Expires {formatDate(created.expires_at)} · allowance {usd(created.max_usage_usd)}</span>
        </div>
        <p className="account-muted">Share the key securely. It will not be recoverable after leaving this page.</p>
      </section>}

      <section className="account-panel owner-table-wrap">
        <div className="account-panel-heading"><h2>Issued demo keys</h2></div>
        <table className="owner-table">
          <thead><tr><th>Label</th><th>Status</th><th>Expires</th><th>Allowance used</th><th>Remaining</th><th /></tr></thead>
          <tbody>
            {data?.map((key) => <tr key={key.api_key_id}>
              <td>{key.label ?? `Demo key #${key.api_key_id}`}</td>
              <td>{key.is_active ? "Active" : "Expired or revoked"}</td>
              <td>{formatDate(key.expires_at)}</td>
              <td>{usd(key.spent_usage_usd)}{Number(key.reserved_usage_usd) > 0 ? ` · ${usd(key.reserved_usage_usd)} in flight` : ""}</td>
              <td>{usd(key.remaining_usage_usd)}</td>
              <td>{key.is_active && <button className="danger-button" type="button" disabled={busy} onClick={() => void revoke(key)}>Revoke</button>}</td>
            </tr>)}
            {data && data.length === 0 && <tr><td colSpan={6} className="account-muted">No demo keys yet.</td></tr>}
            {loading && !data && <tr><td colSpan={6} className="account-muted">Loading…</td></tr>}
          </tbody>
        </table>
      </section>
      <section className="account-panel">
        <div className="account-panel-heading"><h2>Caller setup</h2></div>
        <p className="account-muted">For Anthropic, use <code>POST /v1/messages</code> with the demo key in <code>x-api-key</code>, <code>x-provider: anthropic</code>, and the caller’s key in <code>x-provider-api-key</code>. For Gemini, use Google’s native <code>generateContent</code> route or <code>POST /v1/chat/completions</code> with <code>x-provider: gemini</code>; pass the caller’s Gemini key in <code>x-provider-api-key</code> (or <code>x-goog-api-key</code> on native Google routes).</p>
        <p className="account-muted">The $5 allowance is a Relay-rate usage ceiling, not an estimate or payment of the caller’s provider bill. Relay usage charges are waived for demo keys. Prompt optimization still counts against the service&apos;s shared monthly optimizer budget.</p>
      </section>
    </section>
  );
}
