"use client";

import { useCallback, useEffect, useState } from "react";
import { API_BASE, useAccountSession } from "../../../lib/account-session";

type AnalyticsData = {
  period_days: number;
  generated_at: string;
  summary: {
    requests: number;
    successful_requests: number;
    failed_requests: number;
    total_tokens: number;
    input_tokens: number;
    output_tokens: number;
    estimated_gateway_fee_usd: string;
    charged_gateway_fee_usd: string;
    requests_without_fee_estimate: number;
  };
  daily: { date: string; requests: number; input_tokens: number; output_tokens: number }[];
  models: { model: string; requests: number }[];
};

const numberFormat = new Intl.NumberFormat();

export default function AnalyticsPage() {
  const { user } = useAccountSession();
  const [days, setDays] = useState<7 | 30 | 90>(7);
  const [data, setData] = useState<AnalyticsData | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    if (!user) return;
    setLoading(true);
    setError("");
    try {
      const token = await user.getIdToken();
      const response = await fetch(`${API_BASE}/account/analytics?days=${days}`, { headers: { Authorization: `Bearer ${token}` }, cache: "no-store" });
      const payload = await response.json();
      if (!response.ok) throw new Error(payload.detail || `Analytics request failed (${response.status})`);
      setData(payload as AnalyticsData);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Could not load analytics.");
    } finally {
      setLoading(false);
    }
  }, [days, user]);

  useEffect(() => { void Promise.resolve().then(load); }, [load]);
  const maxRequests = Math.max(1, ...(data?.daily.map((day) => day.requests) ?? [1]));

  return <section className="page-section">
    <div className="page-heading"><div className="eyebrow">ACCOUNT INSIGHTS</div><h1>Analytics</h1><p>Track gateway requests, token usage, model mix, and recorded fee totals.</p></div>
    <div className="period-switch" aria-label="Analytics period">{([7, 30, 90] as const).map((period) => <button type="button" key={period} className={days === period ? "period-active" : ""} onClick={() => setDays(period)}>{period} days</button>)}</div>
    {error && <div className="error-banner" role="alert">{error}</div>}
    {loading && !data ? <p className="account-muted">Loading analytics…</p> : data && <>
      <div className="analytics-grid">
        <div className="analytics-card"><span>Total requests</span><strong>{numberFormat.format(data.summary.requests)}</strong></div>
        <div className="analytics-card"><span>Successful</span><strong>{numberFormat.format(data.summary.successful_requests)}</strong></div>
        <div className="analytics-card"><span>Failed</span><strong>{numberFormat.format(data.summary.failed_requests)}</strong></div>
        <div className="analytics-card"><span>Total tokens</span><strong>{numberFormat.format(data.summary.total_tokens)}</strong></div>
        <div className="analytics-card"><span>Estimated fees</span><strong>${data.summary.estimated_gateway_fee_usd}</strong></div>
        <div className="analytics-card"><span>Charged fees</span><strong>${data.summary.charged_gateway_fee_usd}</strong></div>
      </div>
      <section className="account-panel"><div className="account-panel-heading"><div><div className="eyebrow">REQUEST VOLUME</div><h2>Daily activity</h2></div><span className="account-muted">Last {days} days</span></div>
        <div className="daily-chart" role="img" aria-label={`Daily request counts for the last ${days} days`}>{data.daily.map((day) => <div className="daily-bar-item" key={day.date} title={`${day.date}: ${day.requests} requests`}><div className="daily-bar-track"><i style={{ height: `${Math.max(2, day.requests / maxRequests * 100)}%` }} /></div><small>{new Date(`${day.date}T00:00:00`).toLocaleDateString(undefined, { month: "numeric", day: "numeric" })}</small></div>)}</div>
        <p className="account-muted">Tokens — input: {numberFormat.format(data.summary.input_tokens)} · output: {numberFormat.format(data.summary.output_tokens)} · requests without fee estimate: {numberFormat.format(data.summary.requests_without_fee_estimate)}</p>
      </section>
      <section className="account-panel"><div className="account-panel-heading"><div><div className="eyebrow">MODEL MIX</div><h2>Requests by model</h2></div></div>{data.models.length ? <div className="table-scroll"><table className="data-table"><thead><tr><th>Model</th><th>Requests</th></tr></thead><tbody>{data.models.map((model) => <tr key={model.model}><td>{model.model}</td><td>{numberFormat.format(model.requests)}</td></tr>)}</tbody></table></div> : <p className="account-muted">No model activity during this period.</p>}</section>
    </>}
  </section>;
}
