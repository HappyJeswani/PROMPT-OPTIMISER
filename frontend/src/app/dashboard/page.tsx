"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import { API_BASE, useAccountSession } from "../../lib/account-session";

type DailyUsage = {
  date: string;
  requests: number;
  input_tokens: number;
  output_tokens: number;
};

type Analytics = {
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
  daily: DailyUsage[];
  models: { model: string; requests: number }[];
  recent: {
    id: number;
    created_at: string;
    outcome: string;
    model: string | null;
    input_tokens: number | null;
    output_tokens: number | null;
    status_code: number;
  }[];
};

type Wallet = {
  balance_usd: string;
  reserved_usd: string;
  available_usd: string;
  pending_usage_reconciliation: number;
};

const numberFormat = new Intl.NumberFormat();

function formatMoney(value: string) {
  return new Intl.NumberFormat(undefined, {
    style: "currency",
    currency: "USD",
    minimumFractionDigits: 2,
    maximumFractionDigits: 4,
  }).format(Number(value));
}

export default function DashboardPage() {
  const { user, account } = useAccountSession();
  const [days, setDays] = useState<7 | 30 | 90>(7);
  const [analytics, setAnalytics] = useState<Analytics | null>(null);
  const [wallet, setWallet] = useState<Wallet | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const loadDashboard = useCallback(async () => {
    if (!user) return;
    setLoading(true);
    setError("");
    try {
      const token = await user.getIdToken();
      const headers = { Authorization: `Bearer ${token}` };
      const [analyticsResponse, walletResponse] = await Promise.all([
        fetch(`${API_BASE}/account/analytics?days=${days}`, {
          headers,
          cache: "no-store",
        }),
        fetch(`${API_BASE}/account/wallet`, { headers, cache: "no-store" }),
      ]);
      const [analyticsPayload, walletPayload] = await Promise.all([
        analyticsResponse.json(),
        walletResponse.json(),
      ]);
      if (!analyticsResponse.ok || !walletResponse.ok) {
        const failedResponse = !analyticsResponse.ok
          ? analyticsResponse
          : walletResponse;
        const failedPayload = !analyticsResponse.ok
          ? analyticsPayload
          : walletPayload;
        throw new Error(
          typeof failedPayload.detail === "string"
            ? failedPayload.detail
            : `Dashboard could not load (${failedResponse.status}).`,
        );
      }
      setAnalytics(analyticsPayload as Analytics);
      setWallet(walletPayload as Wallet);
    } catch (caught) {
      setError(
        caught instanceof Error
          ? caught.message
          : "Unable to load your account overview.",
      );
    } finally {
      setLoading(false);
    }
  }, [days, user]);

  useEffect(() => {
    const timer = window.setTimeout(() => void loadDashboard(), 0);
    return () => window.clearTimeout(timer);
  }, [loadDashboard]);

  const summary = analytics?.summary;
  const maxRequests = Math.max(
    1,
    ...(analytics?.daily.map((day) => day.requests) ?? [1]),
  );
  const busiestModel = useMemo(
    () =>
      analytics?.models.reduce(
        (best, model) => (model.requests > best.requests ? model : best),
        { model: "—", requests: 0 },
      ),
    [analytics],
  );

  return (
    <section className="page-section">
      <div className="page-heading dashboard-heading">
        <div>
          <div className="eyebrow">YOUR GATEWAY WORKSPACE</div>
          <h1>Overview</h1>
          <p>
            {account?.email
              ? `Usage and wallet activity for ${account.email}.`
              : "Your account activity and wallet at a glance."}
          </p>
        </div>
        <div className="dashboard-controls">
          <div className="period-switch" aria-label="Analytics period">
            {([7, 30, 90] as const).map((period) => (
              <button
                type="button"
                key={period}
                className={days === period ? "period-active" : ""}
                aria-pressed={days === period}
                onClick={() => setDays(period)}
              >
                {period} days
              </button>
            ))}
          </div>
          <button
            className="secondary-button"
            type="button"
            onClick={() => void loadDashboard()}
            disabled={loading}
          >
            {loading ? "Refreshing…" : "Refresh"}
          </button>
        </div>
      </div>

      {error && (
        <div className="error-banner" role="alert">
          <div>
            <strong>Could not load your overview</strong>
            <p>{error}</p>
          </div>
          <button
            className="secondary-button"
            type="button"
            onClick={() => void loadDashboard()}
            disabled={loading}
          >
            Try again
          </button>
        </div>
      )}

      <div className="metric-grid" aria-label="Usage summary">
        <article className="metric-card metric-card-primary">
          <div className="metric-top">
            <span className="metric-label">Requests</span>
            <span className="metric-glyph">↗</span>
          </div>
          <div className="metric-value">
            {summary ? numberFormat.format(summary.requests) : loading ? "…" : error ? "—" : "0"}
          </div>
          <div className="metric-foot">
            {summary
              ? `${numberFormat.format(summary.successful_requests)} successful`
              : "For the selected period"}
          </div>
        </article>
        <article className="metric-card">
          <div className="metric-top">
            <span className="metric-label">Tokens processed</span>
            <span className="metric-glyph">⌗</span>
          </div>
          <div className="metric-value">
            {summary ? numberFormat.format(summary.total_tokens) : loading ? "…" : error ? "—" : "0"}
          </div>
          <div className="metric-foot">
            {summary
              ? `${numberFormat.format(summary.input_tokens)} input · ${numberFormat.format(summary.output_tokens)} output`
              : "Provider-reported usage"}
          </div>
        </article>
        <article className="metric-card">
          <div className="metric-top">
            <span className="metric-label">Available wallet</span>
            <span className="metric-glyph">$</span>
          </div>
          <div className="metric-value">
            {wallet ? formatMoney(wallet.available_usd) : loading ? "…" : error ? "—" : "$0.00"}
          </div>
          <div className="metric-foot">
            {wallet?.pending_usage_reconciliation
              ? `${wallet.pending_usage_reconciliation} request(s) awaiting usage reconciliation`
              : wallet
                ? `${formatMoney(wallet.reserved_usd)} reserved · ${formatMoney(wallet.balance_usd)} total`
                : "Prepaid gateway balance"}
          </div>
        </article>
        <article className="metric-card">
          <div className="metric-top">
            <span className="metric-label">Most-used model</span>
            <span className="metric-glyph">◇</span>
          </div>
          <div className="metric-value model-metric">
            {busiestModel?.model ?? (loading ? "…" : "—")}
          </div>
          <div className="metric-foot">
            {busiestModel?.requests
              ? `${numberFormat.format(busiestModel.requests)} requests`
              : "No model activity in this period"}
          </div>
        </article>
      </div>

      <section className="account-panel">
        <div className="account-panel-heading">
          <div>
            <div className="eyebrow">REQUEST VOLUME</div>
            <h2>Daily activity</h2>
          </div>
          <Link className="text-button" href="/dashboard/analytics">
            Full analytics →
          </Link>
        </div>
        {analytics?.daily.length ? (
          <div
            className="daily-chart overview-chart"
            role="img"
            aria-label={`Daily request counts over ${days} days`}
          >
            {analytics.daily.map((day) => (
              <div
                className="daily-bar-item"
                key={day.date}
                title={`${day.date}: ${day.requests} requests`}
              >
                <div className="daily-bar-track">
                  <i
                    style={{
                      height: `${Math.max(2, (day.requests / maxRequests) * 100)}%`,
                    }}
                  />
                </div>
                <small>
                  {new Date(`${day.date}T00:00:00`).toLocaleDateString(
                    undefined,
                    { month: "numeric", day: "numeric" },
                  )}
                </small>
              </div>
            ))}
          </div>
        ) : (
          <div className="panel-empty">
            {loading
              ? "Loading request activity…"
              : "No requests yet. Create a key and send your first request to see activity here."}
          </div>
        )}
      </section>

      <section className="account-panel">
        <div className="account-panel-heading">
          <div>
            <div className="eyebrow">RECENT REQUESTS</div>
            <h2>Latest activity</h2>
          </div>
          <Link className="text-button" href="/dashboard/analytics">
            View analytics →
          </Link>
        </div>
        {analytics?.recent.length ? (
          <div className="table-scroll">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Result</th>
                  <th>Model</th>
                  <th>Tokens (in/out)</th>
                  <th>Time</th>
                </tr>
              </thead>
              <tbody>
                {analytics.recent.slice(0, 8).map((event) => (
                  <tr key={event.id}>
                    <td>
                      <span
                        className={`status-tag status-${event.outcome}`}
                        title={`HTTP ${event.status_code}`}
                      >
                        {event.outcome}
                      </span>
                    </td>
                    <td>{event.model ?? "—"}</td>
                    <td>
                      {event.input_tokens === null ||
                      event.output_tokens === null
                        ? "Not reported"
                        : `${numberFormat.format(event.input_tokens)} / ${numberFormat.format(event.output_tokens)}`}
                    </td>
                    <td>{new Date(event.created_at).toLocaleString()}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="panel-empty">
            {loading
              ? "Loading recent requests…"
              : "Your recent gateway requests will appear here."}
          </div>
        )}
      </section>

      <section className="account-panel overview-actions">
        <div>
          <div className="eyebrow">GET MORE FROM RELAY</div>
          <h2>Manage your gateway</h2>
          <p className="account-muted">
            Create a key for an app, add wallet credit, or review request details.
          </p>
        </div>
        <div className="overview-action-links">
          <Link className="secondary-button" href="/dashboard/keys">Manage API keys</Link>
          <Link className="secondary-button" href="/dashboard/billing">Billing & wallet</Link>
          <Link className="secondary-button" href="/dashboard/feedback">Send feedback</Link>
        </div>
      </section>
    </section>
  );
}
