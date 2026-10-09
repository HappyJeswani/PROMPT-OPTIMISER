"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useState, type FormEvent } from "react";
import { formatDate, usd, useOwnerApi, useOwnerQuery } from "../../../../lib/owner-api";

type Detail = {
  id: number;
  email: string;
  created_at: string | null;
  has_login: boolean;
  is_suspended: boolean;
  suspension_reason: string | null;
  owner_notes: string;
  max_active_keys: number;
  rate_limit_override: number | null;
  wallet: { balance_usd: string; reserved_usd: string; available_usd: string };
  keys: { id: number; label: string | null; is_active: boolean; created_at: string | null; total_requests: number; last_used_at: string | null }[];
  usage_30d: { daily: { date: string; requests: number }[]; outcomes: Record<string, number> };
  transactions: { id: number; kind: string; amount_usd: string; balance_after_usd: string; created_at: string | null }[];
  top_ups: { id: number; amount_usd: string; status: string; created_at: string | null }[];
  enterprise_purchases: { transaction_id: string; amount_usd: string; max_active_keys: number; status: string; created_at: string | null; completed_at: string | null }[];
  feedback: { id: number; category: string; message: string; created_at: string | null }[];
  audit: { id: number; created_at: string | null; actor: string; action: string; details: string | null }[];
};

export default function OwnerUserDetailPage() {
  const params = useParams<{ id: string }>();
  const call = useOwnerApi();
  const base = `/users/${params.id}`;
  const { data, error, reload } = useOwnerQuery<Detail>(base);
  const [actionError, setActionError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [reason, setReason] = useState("");
  const [direction, setDirection] = useState<"credit" | "debit">("credit");
  const [amount, setAmount] = useState("");
  const [adjustReason, setAdjustReason] = useState("");
  const [limit, setLimit] = useState("");
  const [rate, setRate] = useState("");
  const [notes, setNotes] = useState<string | null>(null);

  async function run(label: string, path: string, body: unknown, confirmText?: string) {
    if (confirmText && !window.confirm(confirmText)) return false;
    setBusy(true);
    setActionError("");
    setNotice("");
    try {
      await call(`${base}${path}`, body);
      setNotice(label);
      reload();
      return true;
    } catch (caught) {
      setActionError(caught instanceof Error ? caught.message : "Action failed.");
      return false;
    } finally {
      setBusy(false);
    }
  }

  async function adjust(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const ok = await run("Balance updated.", "/balance", { direction, amount_usd: amount, reason: adjustReason.trim() }, `${direction === "credit" ? "Add" : "Remove"} $${amount} ${direction === "credit" ? "to" : "from"} ${data?.email}?`);
    if (ok) {
      setAmount("");
      setAdjustReason("");
    }
  }

  const max = Math.max(1, ...(data?.usage_30d.daily.map((day) => day.requests) ?? [1]));

  return (
    <section className="page-section">
      <div className="page-heading"><div className="eyebrow"><Link className="owner-link" href="/owner/users">← ALL USERS</Link></div><h1>{data?.email ?? "User"}</h1>{data && <p>ID #{data.id} · joined {formatDate(data.created_at)} · {data.has_login ? "has login" : "no login linked"}</p>}</div>
      {error && <p className="account-error" role="alert">{error}</p>}
      {actionError && <p className="account-error" role="alert">{actionError}</p>}
      {notice && <p className="account-success" role="status">{notice}</p>}
      {data && <>
        <div className="analytics-grid">
          <div className="analytics-card"><span>Status</span><strong>{data.is_suspended ? "Suspended" : "Active"}</strong>{data.suspension_reason && <small>{data.suspension_reason}</small>}</div>
          <div className="analytics-card"><span>Available balance</span><strong>{usd(data.wallet.available_usd)}</strong><small>{usd(data.wallet.reserved_usd)} reserved</small></div>
          <div className="analytics-card"><span>Key limit</span><strong>{data.max_active_keys}</strong></div>
          <div className="analytics-card"><span>Requests (30d)</span><strong>{data.usage_30d.daily.reduce((sum, day) => sum + day.requests, 0)}</strong></div>
        </div>

        <section className="account-panel">
          <div className="account-panel-heading"><h2>Account access</h2></div>
          <p className="account-muted">Suspending blocks sign-in features and every API key for this user immediately. Nothing is deleted and it can be reversed.</p>
          <div className="owner-toolbar">
            {!data.is_suspended && <input className="owner-input" placeholder="Reason (optional)" maxLength={500} value={reason} onChange={(event) => setReason(event.target.value)} />}
            <button className={data.is_suspended ? "secondary-button" : "danger-button"} type="button" disabled={busy} onClick={() => void run(data.is_suspended ? "Account restored." : "Account suspended.", "/suspension", { suspended: !data.is_suspended, reason }, data.is_suspended ? `Restore ${data.email}?` : `Suspend ${data.email}? Their API keys will stop working.`)}>{data.is_suspended ? "Restore account" : "Suspend account"}</button>
          </div>
        </section>

        <div className="owner-two-col">
          <section className="account-panel">
            <div className="account-panel-heading"><h2>Adjust balance</h2></div>
            <form className="account-form" onSubmit={(event) => void adjust(event)}>
              <label>Action<select value={direction} onChange={(event) => setDirection(event.target.value as "credit" | "debit")}><option value="credit">Add credit</option><option value="debit">Remove credit</option></select></label>
              <label>Amount (USD)<input type="number" min="0.000001" max="10000" step="any" required value={amount} onChange={(event) => setAmount(event.target.value)} /></label>
              <label>Reason (audited)<input required minLength={3} maxLength={500} value={adjustReason} onChange={(event) => setAdjustReason(event.target.value)} /></label>
              <button className="primary-button" type="submit" disabled={busy}>Apply</button>
            </form>
          </section>
          <section className="account-panel">
            <div className="account-panel-heading"><h2>API key limit</h2></div>
            <form className="account-form" onSubmit={(event) => { event.preventDefault(); void run("Key limit updated.", "/key-limit", { max_active_keys: Number(limit) }).then((ok) => ok && setLimit("")); }}>
              <label>Max active keys<input type="number" min={1} max={10000} required placeholder={String(data.max_active_keys)} value={limit} onChange={(event) => setLimit(event.target.value)} /></label>
              <button className="primary-button" type="submit" disabled={busy || !limit}>Save limit</button>
            </form>
          </section>
          <section className="account-panel">
            <div className="account-panel-heading"><h2>Rate limit</h2></div>
            <p className="account-muted">Requests per minute per key. Currently {data.rate_limit_override ? `${data.rate_limit_override} (custom)` : "the default"}.</p>
            <form className="account-form" onSubmit={(event) => { event.preventDefault(); void run("Rate limit updated.", "/rate-limit", { requests_per_minute: Number(rate) }).then((ok) => ok && setRate("")); }}>
              <label>Requests per minute<input type="number" min={1} max={100000} required value={rate} onChange={(event) => setRate(event.target.value)} /></label>
              <div className="owner-toolbar">
                <button className="primary-button" type="submit" disabled={busy || !rate}>Save</button>
                {data.rate_limit_override && <button className="secondary-button" type="button" disabled={busy} onClick={() => void run("Rate limit reset to default.", "/rate-limit", { requests_per_minute: null })}>Reset to default</button>}
              </div>
            </form>
          </section>
        </div>

        <section className="account-panel owner-table-wrap">
          <div className="account-panel-heading"><h2>Enterprise plan purchases</h2></div>
          <table className="owner-table"><thead><tr><th>Created</th><th>Plan</th><th>Amount</th><th>Status</th><th>Transaction</th><th>Completed</th></tr></thead><tbody>
            {data.enterprise_purchases.map((item) => <tr key={item.transaction_id}><td>{formatDate(item.created_at)}</td><td>{item.max_active_keys} active keys</td><td>{usd(item.amount_usd)}</td><td>{item.status}</td><td>{item.transaction_id}</td><td>{formatDate(item.completed_at)}</td></tr>)}
            {data.enterprise_purchases.length === 0 && <tr><td colSpan={6} className="account-muted">No enterprise plan purchases.</td></tr>}
          </tbody></table>
        </section>

        <section className="account-panel">
          <div className="account-panel-heading"><h2>API keys</h2></div>
          {data.keys.length === 0 && <p className="account-muted">No keys.</p>}
          {data.keys.map((key) => <div className="account-key-row" key={key.id}>
            <div><strong>{key.label ?? `Key #${key.id}`}</strong><small> {key.is_active ? "active" : "revoked"} · {key.total_requests} requests · last used {formatDate(key.last_used_at)}</small></div>
            <button className={key.is_active ? "danger-button" : "secondary-button"} type="button" disabled={busy} onClick={() => void run(key.is_active ? "Key revoked." : "Key restored.", `/keys/${key.id}`, { is_active: !key.is_active }, key.is_active ? "Revoke this key? Clients using it will fail immediately." : undefined)}>{key.is_active ? "Revoke" : "Restore"}</button>
          </div>)}
        </section>

        <section className="account-panel">
          <div className="account-panel-heading"><h2>Requests, last 30 days</h2></div>
          <div className="owner-chart">{data.usage_30d.daily.map((day) => <div key={day.date} className="owner-bar" title={`${day.date}: ${day.requests}`}><i style={{ height: `${Math.max(2, (day.requests / max) * 100)}%` }} /></div>)}</div>
          <p className="account-muted">{Object.entries(data.usage_30d.outcomes).map(([name, count]) => `${name}: ${count}`).join(" · ") || "No usage."}</p>
        </section>

        <div className="owner-two-col">
          <section className="account-panel owner-table-wrap"><div className="account-panel-heading"><h2>Wallet ledger</h2></div>
            <table className="owner-table"><thead><tr><th>When</th><th>Type</th><th>Amount</th><th>Balance</th></tr></thead><tbody>
              {data.transactions.map((tx) => <tr key={tx.id}><td>{formatDate(tx.created_at)}</td><td>{tx.kind}</td><td>{usd(tx.amount_usd)}</td><td>{usd(tx.balance_after_usd)}</td></tr>)}
              {data.transactions.length === 0 && <tr><td colSpan={4} className="account-muted">No transactions.</td></tr>}
            </tbody></table>
          </section>
          <section className="account-panel owner-table-wrap"><div className="account-panel-heading"><h2>Top-ups</h2></div>
            <table className="owner-table"><thead><tr><th>When</th><th>Amount</th><th>Status</th></tr></thead><tbody>
              {data.top_ups.map((item) => <tr key={item.id}><td>{formatDate(item.created_at)}</td><td>{usd(item.amount_usd)}</td><td>{item.status}</td></tr>)}
              {data.top_ups.length === 0 && <tr><td colSpan={3} className="account-muted">No top-ups.</td></tr>}
            </tbody></table>
          </section>
        </div>

        <section className="account-panel">
          <div className="account-panel-heading"><h2>Private notes</h2></div>
          <p className="account-muted">Only visible to owners.</p>
          <textarea className="owner-input owner-textarea" rows={4} maxLength={4000} value={notes ?? data.owner_notes ?? ""} onChange={(event) => setNotes(event.target.value)} />
          <div className="owner-toolbar"><button className="secondary-button" type="button" disabled={busy || notes === null} onClick={() => void run("Notes saved.", "/notes", { notes: notes ?? "" }).then((ok) => ok && setNotes(null))}>Save notes</button></div>
        </section>

        <section className="account-panel">
          <div className="account-panel-heading"><h2>Feedback from this user</h2></div>
          {data.feedback.length === 0 && <p className="account-muted">None.</p>}
          {data.feedback.map((item) => <div className="owner-feedback" key={item.id}><small>{item.category} · {formatDate(item.created_at)}</small><p>{item.message}</p></div>)}
        </section>

        <section className="account-panel owner-table-wrap">
          <div className="account-panel-heading"><h2>Owner actions on this user</h2></div>
          <table className="owner-table"><thead><tr><th>When</th><th>Owner</th><th>Action</th><th>Details</th></tr></thead><tbody>
            {data.audit.map((item) => <tr key={item.id}><td>{formatDate(item.created_at)}</td><td>{item.actor}</td><td>{item.action}</td><td>{item.details}</td></tr>)}
            {data.audit.length === 0 && <tr><td colSpan={4} className="account-muted">No actions yet.</td></tr>}
          </tbody></table>
        </section>
      </>}
    </section>
  );
}
