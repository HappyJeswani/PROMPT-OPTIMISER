"use client";

import Link from "next/link";
import { usd, useOwnerQuery } from "../../lib/owner-api";

type Overview = {
  users: { total: number; new_7d: number; suspended: number };
  keys: { active: number; total: number };
  requests: {
    today: number;
    last_7d: number;
    errors_7d: number;
    error_rate_7d: number;
    series: { date: string; requests: number; errors: number }[];
  };
  money: {
    customer_balances_usd: string;
    reserved_usd: string;
    topups_total_usd: string;
    topups_30d_usd: string;
    billable_usage_30d_usd: string;
    pending_topups: number;
  };
  optimizer_budget: { monthly_budget_usd: string | null; spent_usd: string; reserved_usd: string };
  optimizer_bypasses_24h: {
    count: number;
    latest: {
      at: string | null;
      failure_type: string;
      failure_stage: string;
      status_code: number | null;
    } | null;
  };
  feedback_unresolved: number;
  models_30d: { model: string; requests: number; input_tokens: number; output_tokens: number }[];
  top_users_7d: { id: number; email: string; requests: number }[];
  recent_signups: { id: number; email: string; created_at: string | null }[];
};

export default function OwnerOverviewPage() {
  const { data, error, loading, reload } = useOwnerQuery<Overview>("/overview");
  const max = Math.max(1, ...(data?.requests.series.map((day) => day.requests) ?? [1]));

  return (
    <section className="page-section">
      <div className="page-heading"><div className="eyebrow">OWNER CONSOLE</div><h1>Overview</h1><p>Platform health, customers, and money at a glance.</p></div>
      <div className="owner-toolbar"><button className="secondary-button" type="button" onClick={reload} disabled={loading}>{loading ? "Refreshing…" : "Refresh"}</button></div>
      {error && <p className="account-error" role="alert">{error}</p>}
      {data && <>
        <div className="analytics-grid">
          <div className="analytics-card"><span>Users</span><strong>{data.users.total}</strong><small>{data.users.new_7d} new this week · {data.users.suspended} suspended</small></div>
          <div className="analytics-card"><span>Active API keys</span><strong>{data.keys.active}</strong><small>{data.keys.total} total</small></div>
          <div className="analytics-card"><span>Requests (7d)</span><strong>{data.requests.last_7d}</strong><small>{data.requests.today} today</small></div>
          <div className="analytics-card"><span>Error rate (7d)</span><strong>{(data.requests.error_rate_7d * 100).toFixed(1)}%</strong><small>{data.requests.errors_7d} failed</small></div>
          <div className="analytics-card"><span>Customer balances</span><strong>{usd(data.money.customer_balances_usd)}</strong><small>{usd(data.money.reserved_usd)} reserved</small></div>
          <div className="analytics-card"><span>Top-ups (30d)</span><strong>{usd(data.money.topups_30d_usd)}</strong><small>{usd(data.money.topups_total_usd)} all time · {data.money.pending_topups} pending</small></div>
          <div className="analytics-card"><span>Billable usage (30d)</span><strong>{usd(data.money.billable_usage_30d_usd)}</strong></div>
          <div className="analytics-card"><span>Optimizer spend (month)</span><strong>{usd(data.optimizer_budget.spent_usd)}</strong><small>{data.optimizer_budget.monthly_budget_usd ? `budget ${usd(data.optimizer_budget.monthly_budget_usd)}` : "no budget set"}</small></div>
        </div>
        {data.optimizer_bypasses_24h.count > 0 && <p className="account-error" role="alert">
          Prompt optimization was bypassed for {data.optimizer_bypasses_24h.count} request(s) in the last 24 hours. Relay continued with the original prompts and fallback model routing.
          {data.optimizer_bypasses_24h.latest && <> Latest: {data.optimizer_bypasses_24h.latest.failure_stage} ({data.optimizer_bypasses_24h.latest.failure_type}{data.optimizer_bypasses_24h.latest.status_code ? `, HTTP ${data.optimizer_bypasses_24h.latest.status_code}` : ""}) at {data.optimizer_bypasses_24h.latest.at ? new Date(data.optimizer_bypasses_24h.latest.at).toLocaleString() : "unknown time"}.</>}
        </p>}
        <section className="account-panel">
          <div className="account-panel-heading"><h2>Requests, last 14 days</h2></div>
          <div className="owner-chart">{data.requests.series.map((day) => <div key={day.date} className="owner-bar" title={`${day.date}: ${day.requests} requests, ${day.errors} errors`}><i style={{ height: `${Math.max(2, (day.requests / max) * 100)}%` }} /><span>{day.date.slice(5)}</span></div>)}</div>
        </section>
        <div className="owner-two-col">
          <section className="account-panel"><div className="account-panel-heading"><h2>Most active users (7d)</h2></div>
            {data.top_users_7d.length === 0 && <p className="account-muted">No traffic yet.</p>}
            {data.top_users_7d.map((item) => <div className="account-key-row" key={item.id}><div><Link className="owner-link" href={`/owner/users/${item.id}`}>{item.email}</Link></div><span>{item.requests} requests</span></div>)}
          </section>
          <section className="account-panel"><div className="account-panel-heading"><h2>Recent sign-ups</h2></div>
            {data.recent_signups.map((item) => <div className="account-key-row" key={item.id}><div><Link className="owner-link" href={`/owner/users/${item.id}`}>{item.email}</Link></div><span>{item.created_at ? new Date(item.created_at).toLocaleDateString() : "—"}</span></div>)}
          </section>
        </div>
        <section className="account-panel"><div className="account-panel-heading"><h2>Models used (30d)</h2></div>
          {data.models_30d.length === 0 && <p className="account-muted">No traffic yet.</p>}
          {data.models_30d.map((item) => <div className="account-key-row" key={item.model}><div>{item.model}</div><span>{item.requests} requests · {item.input_tokens}/{item.output_tokens} tokens</span></div>)}
        </section>
        {data.feedback_unresolved > 0 && <p className="account-muted"><Link className="owner-link" href="/owner/feedback">{data.feedback_unresolved} unresolved feedback item(s) →</Link></p>}
      </>}
    </section>
  );
}
