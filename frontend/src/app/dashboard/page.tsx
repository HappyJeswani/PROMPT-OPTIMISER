"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import type { FormEvent } from "react";
import {
  GoogleAuthProvider,
  createUserWithEmailAndPassword,
  onAuthStateChanged,
  sendEmailVerification,
  sendPasswordResetEmail,
  signInWithEmailAndPassword,
  signInWithPopup,
  signOut,
  type User as FirebaseUser,
} from "@firebase/auth";
import { getFirebaseAuth } from "../../lib/firebase";

type DailyUsage = {
  date: string;
  requests: number;
  input_tokens: number;
  output_tokens: number;
  token_usage_reported_requests: number;
  estimated_gateway_fee_usd: string;
  estimated_gateway_fee_requests: number;
  charged_gateway_fee_usd: string;
  charged_gateway_fee_requests: number;
};

type UsageEvent = {
  id: number;
  created_at: string;
  outcome: string;
  model: string | null;
  complexity: string | null;
  input_tokens: number | null;
  output_tokens: number | null;
  status_code: number;
  estimated_gateway_fee_usd: string | null;
  charged_gateway_fee_usd: string | null;
};

type Analytics = {
  period_days: number;
  generated_at: string;
  summary: {
    requests: number;
    successful_requests: number;
    clarifications: number;
    social_messages: number;
    failed_requests: number;
    input_tokens: number;
    output_tokens: number;
    total_tokens: number;
    token_usage_reported_requests: number;
    requests_without_token_usage: number;
    estimated_gateway_fee_usd: string;
    estimated_gateway_fee_requests: number;
    requests_without_fee_estimate: number;
    charged_gateway_fee_usd: string;
    charged_gateway_fee_requests: number;
  };
  daily: DailyUsage[];
  models: { model: string; requests: number }[];
  recent: UsageEvent[];
};

type Wallet = {
  balance_usd: string;
  reserved_usd: string;
  available_usd: string;
  pending_usage_reconciliation: number;
  top_ups_enabled: boolean;
};

type AccountAPIKey = {
  id: number;
  label: string | null;
  is_active: boolean;
  created_at: string;
};

type Account = {
  id: number;
  email: string;
  api_keys: AccountAPIKey[];
};

type NewlyCreatedAPIKey = {
  id: number;
  label: string;
  api_key: string;
  warning: string;
};

const API_BASE =
  process.env.NEXT_PUBLIC_GATEWAY_API_URL?.replace(/\/$/, "") ??
  "http://127.0.0.1:8000";

const numberFormat = new Intl.NumberFormat("en-US");

function formatDate(value: string, options?: Intl.DateTimeFormatOptions) {
  return new Intl.DateTimeFormat(
    undefined,
    options ?? { month: "short", day: "numeric" },
  ).format(new Date(value));
}

function formatTime(value: string) {
  return new Intl.DateTimeFormat(undefined, {
    hour: "numeric",
    minute: "2-digit",
  }).format(new Date(value));
}

function eventLabel(outcome: string) {
  if (outcome === "completed") return "Completed";
  if (outcome === "clarification") return "Clarification";
  if (outcome === "social") return "Filtered";
  return "Failed";
}

function ActivityChart({ days }: { days: DailyUsage[] }) {
  const width = 760;
  const height = 210;
  const inset = { top: 18, right: 8, bottom: 28, left: 8 };
  const plotHeight = height - inset.top - inset.bottom;
  const max = Math.max(1, ...days.map((day) => day.requests));
  const slot = (width - inset.left - inset.right) / Math.max(1, days.length);
  const barWidth = Math.min(24, slot * 0.48);

  return (
    <div className="chart-wrap">
      <svg
        className="activity-chart"
        viewBox={`0 0 ${width} ${height}`}
        role="img"
        aria-label={`Request volume across ${days.length} days`}
      >
        {[0, 1, 2, 3].map((line) => {
          const y = inset.top + (plotHeight / 3) * line;
          return (
            <line
              key={line}
              x1={inset.left}
              x2={width - inset.right}
              y1={y}
              y2={y}
              className="chart-grid"
            />
          );
        })}
        {days.map((day, index) => {
          const barHeight = (day.requests / max) * plotHeight;
          const x = inset.left + index * slot + (slot - barWidth) / 2;
          const y = inset.top + plotHeight - barHeight;
          const labelEvery = days.length <= 7 ? 1 : days.length <= 30 ? 5 : 15;
          const showLabel =
            index === 0 ||
            index === days.length - 1 ||
            index % labelEvery === 0;

          return (
            <g key={day.date}>
              <title>
                {formatDate(day.date)}: {day.requests} requests
              </title>
              <rect
                x={x}
                y={day.requests === 0 ? inset.top + plotHeight - 2 : y}
                width={barWidth}
                height={Math.max(2, barHeight)}
                rx="5"
                className={day.requests ? "chart-bar" : "chart-bar-empty"}
              />
              {showLabel && (
                <text
                  x={x + barWidth / 2}
                  y={height - 7}
                  textAnchor="middle"
                  className="chart-label"
                >
                  {formatDate(day.date, { day: "numeric" })}
                </text>
              )}
            </g>
          );
        })}
      </svg>
    </div>
  );
}

export default function Dashboard() {
  const router = useRouter();
  const [draftKey, setDraftKey] = useState("");
  const [apiKey, setApiKey] = useState("");
  const [showKey, setShowKey] = useState(false);
  const [period, setPeriod] = useState<7 | 30 | 90>(7);
  const [analytics, setAnalytics] = useState<Analytics | null>(null);
  const [wallet, setWallet] = useState<Wallet | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [lastUpdated, setLastUpdated] = useState("");
  const [firebaseUser, setFirebaseUser] = useState<FirebaseUser | null>(null);
  const [firebaseReady, setFirebaseReady] = useState(false);
  const [firebaseConfigured, setFirebaseConfigured] = useState(false);
  const [account, setAccount] = useState<Account | null>(null);
  const [accountError, setAccountError] = useState("");
  const [authMode, setAuthMode] = useState<"sign-in" | "sign-up">("sign-in");
  const [authEmail, setAuthEmail] = useState("");
  const [authPassword, setAuthPassword] = useState("");
  const [authMessage, setAuthMessage] = useState("");
  const [authError, setAuthError] = useState("");
  const [keyLabel, setKeyLabel] = useState("");
  const [keyBusy, setKeyBusy] = useState(false);
  const [newlyCreatedKey, setNewlyCreatedKey] =
    useState<NewlyCreatedAPIKey | null>(null);

  const loadAccount = useCallback(async (user: FirebaseUser) => {
    const token = await user.getIdToken();
    const response = await fetch(`${API_BASE}/account`, {
      headers: { Authorization: `Bearer ${token}` },
      cache: "no-store",
    });
    const payload = await response.json();
    if (!response.ok) {
      throw new Error(
        typeof payload.detail === "string"
          ? payload.detail
          : `Account request failed (${response.status})`,
      );
    }
    return payload as Account;
  }, []);

  useEffect(() => {
    let active = true;
    let unsubscribe = () => {};
    void Promise.resolve()
      .then(() => getFirebaseAuth())
      .then(
        (auth) => {
          if (!active) return;
          unsubscribe = onAuthStateChanged(
            auth,
            (user) => {
              setFirebaseConfigured(true);
              setFirebaseUser(user);
              setFirebaseReady(true);
              setAuthError("");
              setAccountError("");
              if (!user) {
                setAccount(null);
                return;
              }
              void loadAccount(user)
                .then((accountData) => {
                  if (active && auth.currentUser?.uid === user.uid) {
                    setAccount(accountData);
                  }
                })
                .catch((caught: unknown) => {
                  if (active && auth.currentUser?.uid === user.uid) {
                    setAccountError(
                      caught instanceof Error
                        ? caught.message
                        : "Unable to load account.",
                    );
                  }
                });
            },
            (caught) => {
              setFirebaseReady(true);
              setAuthError(caught.message);
            },
          );
        },
        (caught: unknown) => {
          if (!active) return;
          setFirebaseReady(true);
          setAuthError(
            caught instanceof Error
              ? caught.message
              : "Firebase sign-in is not configured.",
          );
        },
      );
    return () => {
      active = false;
      unsubscribe();
    };
  }, [loadAccount]);

  const handleEmailAuth = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setAuthError("");
    setAuthMessage("");
    try {
      const auth = getFirebaseAuth();
      if (authMode === "sign-up") {
        const credential = await createUserWithEmailAndPassword(
          auth,
          authEmail.trim(),
          authPassword,
        );
        await sendEmailVerification(credential.user);
        await signOut(auth);
        setAuthPassword("");
        setAuthMessage(
          "Account created. Verify your email using the link we sent, then sign in.",
        );
        return;
      }
      const credential = await signInWithEmailAndPassword(
        auth,
        authEmail.trim(),
        authPassword,
      );
      if (!credential.user.emailVerified) {
        await sendEmailVerification(credential.user);
        await signOut(auth);
        throw new Error(
          "Verify your email first. We sent a fresh verification link.",
        );
      }
      setAuthPassword("");
      setAuthMessage("");
    } catch (caught) {
      setAuthError(
        caught instanceof Error ? caught.message : "Could not sign in.",
      );
    }
  };

  const handleGoogleSignIn = async () => {
    setAuthError("");
    setAuthMessage("");
    try {
      await signInWithPopup(getFirebaseAuth(), new GoogleAuthProvider());
    } catch (caught) {
      setAuthError(
        caught instanceof Error
          ? caught.message
          : "Google sign-in could not be completed.",
      );
    }
  };

  const handlePasswordReset = async () => {
    setAuthError("");
    setAuthMessage("");
    if (!authEmail.trim()) {
      setAuthError("Enter your email address to request a password reset.");
      return;
    }
    try {
      await sendPasswordResetEmail(getFirebaseAuth(), authEmail.trim());
      setAuthMessage("If that account exists, a password-reset email was sent.");
    } catch (caught) {
      setAuthError(
        caught instanceof Error
          ? caught.message
          : "Could not send a password-reset email.",
      );
    }
  };

  const handleSignOut = async () => {
    try {
      await signOut(getFirebaseAuth());
      disconnect();
      setNewlyCreatedKey(null);
    } catch (caught) {
      setAuthError(
        caught instanceof Error ? caught.message : "Could not sign out.",
      );
    }
  };

  const handleCreateAccountKey = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!firebaseUser) return;
    setKeyBusy(true);
    setAccountError("");
    try {
      const token = await firebaseUser.getIdToken();
      const response = await fetch(`${API_BASE}/account/keys`, {
        method: "POST",
        headers: {
          Authorization: `Bearer ${token}`,
          "Content-Type": "application/json",
        },
        body: JSON.stringify({ label: keyLabel.trim() || "My API key" }),
      });
      const payload = await response.json();
      if (!response.ok) {
        throw new Error(
          typeof payload.detail === "string"
            ? payload.detail
            : `API key creation failed (${response.status})`,
        );
      }
      const created = payload as NewlyCreatedAPIKey;
      setNewlyCreatedKey(created);
      setKeyLabel("");
      setAccount(await loadAccount(firebaseUser));
    } catch (caught) {
      setAccountError(
        caught instanceof Error ? caught.message : "Could not create an API key.",
      );
    } finally {
      setKeyBusy(false);
    }
  };

  const handleCopyNewKey = async () => {
    if (!newlyCreatedKey) return;
    try {
      await navigator.clipboard.writeText(newlyCreatedKey.api_key);
      setAccountError("");
    } catch {
      setAccountError(
        "Clipboard access failed. Select and copy the key directly from the field.",
      );
    }
  };

  const handleRevokeAccountKey = async (key: AccountAPIKey) => {
    if (!firebaseUser) return;
    setAccountError("");
    try {
      const token = await firebaseUser.getIdToken();
      const response = await fetch(`${API_BASE}/account/keys/${key.id}`, {
        method: "DELETE",
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!response.ok) {
        const payload = await response.json();
        throw new Error(
          typeof payload.detail === "string"
            ? payload.detail
            : `API key revocation failed (${response.status})`,
        );
      }
      if (newlyCreatedKey?.id === key.id) {
        disconnect();
        setNewlyCreatedKey(null);
      }
      setAccount(await loadAccount(firebaseUser));
    } catch (caught) {
      setAccountError(
        caught instanceof Error ? caught.message : "Could not revoke API key.",
      );
    }
  };

  const loadAnalytics = useCallback(async () => {
    if (!apiKey && !firebaseUser) {
      setAnalytics(null);
      setWallet(null);
      return;
    }
    setLoading(true);
    setError("");
    try {
      const headers: Record<string, string> = firebaseUser
        ? { Authorization: `Bearer ${await firebaseUser.getIdToken()}` }
        : { "x-api-key": apiKey };
      const analyticsPath = firebaseUser
        ? "/account/analytics"
        : "/analytics";
      const walletPath = firebaseUser ? "/account/wallet" : "/wallet";
      const [response, walletResponse] = await Promise.all([
        fetch(`${API_BASE}${analyticsPath}?days=${period}`, {
          headers,
          cache: "no-store",
        }),
        fetch(`${API_BASE}${walletPath}`, { headers, cache: "no-store" }),
      ]);
      const [payload, walletPayload] = await Promise.all([
        response.json(),
        walletResponse.json(),
      ]);
      if (!response.ok || !walletResponse.ok) {
        const failure = !response.ok ? payload : walletPayload;
        throw new Error(
          typeof failure.detail === "string"
            ? failure.detail
            : `Dashboard request failed (${response.status}/${walletResponse.status})`,
        );
      }
      setAnalytics(payload as Analytics);
      setWallet(walletPayload as Wallet);
      setLastUpdated(new Date().toISOString());
    } catch (caught) {
      setError(
        caught instanceof Error
          ? caught.message
          : "Unable to load gateway analytics.",
      );
      setAnalytics(null);
      setWallet(null);
    } finally {
      setLoading(false);
    }
  }, [apiKey, firebaseUser, period]);

  useEffect(() => {
    if (!apiKey && !firebaseUser) return;
    const initialLoad = window.setTimeout(() => void loadAnalytics(), 0);
    const timer = window.setInterval(() => void loadAnalytics(), 30_000);
    return () => {
      window.clearTimeout(initialLoad);
      window.clearInterval(timer);
    };
  }, [apiKey, firebaseUser, loadAnalytics]);

  useEffect(() => {
    if (firebaseReady && firebaseConfigured && !firebaseUser) {
      router.replace("/login");
    }
  }, [firebaseConfigured, firebaseReady, firebaseUser, router]);

  const handleConnect = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const trimmedKey = draftKey.trim();
    if (!trimmedKey) {
      setError("Paste your gateway key to load its private usage data.");
      return;
    }
    setApiKey(trimmedKey);
  };

  const disconnect = () => {
    setDraftKey("");
    setApiKey("");
    setAnalytics(null);
    setWallet(null);
    setError("");
  };

  const summary = analytics?.summary;
  const busiestDay = useMemo(() => {
    if (!analytics?.daily.length) return null;
    return analytics.daily.reduce((best, day) =>
      day.requests > best.requests ? day : best,
    );
  }, [analytics]);
  const successRate =
    summary && summary.requests
      ? Math.round((summary.successful_requests / summary.requests) * 100)
      : 0;

  return (
    <main className="app-shell dashboard-overview">
      <aside className="sidebar">
        <a className="brand" href="#" aria-label="Relay home">
          <span className="brand-mark">r</span>
          <span className="brand-name">relay<span>.</span></span>
        </a>
        <div className="workspace-label">WORKSPACE</div>
        <nav className="side-nav" aria-label="Main navigation">
          <a className="nav-item nav-item-active" href="#overview">
            <span className="nav-icon">◫</span> Overview
          </a>
          <a className="nav-item" href="#activity">
            <span className="nav-icon">⌁</span> Usage
          </a>
          <a className="nav-item" href="#models">
            <span className="nav-icon">⬡</span> Models
          </a>
          <a className="nav-item" href="#api-key">
            <span className="nav-icon">⌘</span> API keys
          </a>
        </nav>
        <div className="sidebar-spacer" />
        <div className="sidebar-note">
          <span className="status-dot" />
          <div>
            <strong>Gateway API</strong>
            <small>{API_BASE.replace(/^https?:\/\//, "")}</small>
          </div>
        </div>
        <div className="sidebar-footer">RELAY GATEWAY <span>v0.2</span></div>
      </aside>

      <section className="main-area" id="overview">
        <header className="topbar">
          <div className="breadcrumb">Workspace <span>/</span> Overview</div>
          <div className="topbar-right">
            {firebaseUser && (
              <span className="account-email">{firebaseUser.email}</span>
            )}
            <span className={`connection-pill ${analytics ? "is-live" : ""}`}>
              <span className="status-dot" />
              {analytics ? "Connected" : "Not connected"}
            </span>
            <button
              className="icon-button"
              type="button"
              onClick={() => void loadAnalytics()}
              disabled={(!apiKey && !firebaseUser) || loading}
              aria-label="Refresh analytics"
              title="Refresh analytics"
            >
              ↻
            </button>
          </div>
        </header>

        <div className="content">
          <section className="account-panel" aria-labelledby="account-title">
            <div className="account-panel-heading">
              <div>
                <div className="eyebrow">CUSTOMER ACCOUNT</div>
                <h2 id="account-title">
                  {firebaseUser ? "Account and API keys" : "Sign in or create an account"}
                </h2>
              </div>
              {firebaseUser && (
                <button
                  className="secondary-button"
                  type="button"
                  onClick={() => void handleSignOut()}
                >
                  Sign out
                </button>
              )}
            </div>

            {!firebaseReady ? (
              <p className="account-muted">Checking account configuration…</p>
            ) : !firebaseUser ? (
              <div className="account-auth-content">
                {!firebaseConfigured && (
                  <p className="account-error" role="alert">{authError}</p>
                )}
                <div className="auth-mode-switch" aria-label="Account action">
                  <button
                    className={authMode === "sign-in" ? "auth-mode-active" : ""}
                    type="button"
                    onClick={() => {
                      setAuthMode("sign-in");
                      setAuthError("");
                      setAuthMessage("");
                    }}
                  >
                    Sign in
                  </button>
                  <button
                    className={authMode === "sign-up" ? "auth-mode-active" : ""}
                    type="button"
                    onClick={() => {
                      setAuthMode("sign-up");
                      setAuthError("");
                      setAuthMessage("");
                    }}
                  >
                    Create account
                  </button>
                </div>
                <form className="account-form" onSubmit={(event) => void handleEmailAuth(event)}>
                  <label>
                    Email
                    <input
                      type="email"
                      autoComplete="email"
                      required
                      value={authEmail}
                      onChange={(event) => setAuthEmail(event.target.value)}
                    />
                  </label>
                  <label>
                    Password
                    <input
                      type="password"
                      autoComplete={authMode === "sign-up" ? "new-password" : "current-password"}
                      minLength={6}
                      required
                      value={authPassword}
                      onChange={(event) => setAuthPassword(event.target.value)}
                    />
                  </label>
                  <button
                    className="primary-button"
                    type="submit"
                    disabled={!firebaseConfigured}
                  >
                    {authMode === "sign-up" ? "Create account" : "Sign in"} <span>→</span>
                  </button>
                </form>
                <div className="account-actions">
                  {authMode === "sign-in" && (
                    <button
                      className="text-button"
                      type="button"
                      disabled={!firebaseConfigured}
                      onClick={() => void handlePasswordReset()}
                    >
                      Forgot password?
                    </button>
                  )}
                  <button
                    className="secondary-button"
                    type="button"
                    disabled={!firebaseConfigured}
                    onClick={() => void handleGoogleSignIn()}
                  >
                    Continue with Google
                  </button>
                </div>
                {authError && firebaseConfigured && (
                  <p className="account-error" role="alert">{authError}</p>
                )}
                {authMessage && (
                  <p className="account-success" role="status">{authMessage}</p>
                )}
              </div>
            ) : (
              <div className="account-management">
                <form
                  className="account-key-form"
                  onSubmit={(event) => void handleCreateAccountKey(event)}
                >
                  <label>
                    New key label
                    <input
                      maxLength={80}
                      placeholder="e.g. Germany demo"
                      value={keyLabel}
                      onChange={(event) => setKeyLabel(event.target.value)}
                    />
                  </label>
                  <button className="primary-button" type="submit" disabled={keyBusy}>
                    {keyBusy ? "Creating…" : "Create API key"} <span>+</span>
                  </button>
                </form>
                {accountError && (
                  <p className="account-error" role="alert">{accountError}</p>
                )}
                {newlyCreatedKey && (
                  <div className="new-key-notice" role="status">
                    <strong>Copy your new key now. It will only be shown once.</strong>
                    <code>{newlyCreatedKey.api_key}</code>
                    <button
                      className="secondary-button"
                      type="button"
                      onClick={() => void handleCopyNewKey()}
                    >
                      Copy key
                    </button>
                    <span>New keys start with a $0 wallet. Payments and top-ups are not enabled.</span>
                  </div>
                )}
                <div className="account-key-list">
                  {(account?.api_keys ?? []).map((key) => (
                    <div className="account-key-row" key={key.id}>
                      <div>
                        <strong>{key.label || "API key"}</strong>
                        <span>
                          {key.is_active ? "Active" : "Revoked"} · Created {formatDate(key.created_at)}
                        </span>
                      </div>
                      {key.is_active && (
                        <button
                          className="text-button danger-button"
                          type="button"
                          onClick={() => void handleRevokeAccountKey(key)}
                        >
                          Revoke
                        </button>
                      )}
                    </div>
                  ))}
                  {account && account.api_keys.length === 0 && (
                    <p className="account-muted">You haven’t created an API key yet.</p>
                  )}
                </div>
              </div>
            )}
          </section>

          <section className="page-heading">
            <div>
              <div className="eyebrow">GATEWAY CONTROL PLANE</div>
              <h1>Overview</h1>
              <p>Real usage. Clear signals. No made-up savings.</p>
            </div>
            <div className="range-picker" aria-label="Analytics range">
              {([7, 30, 90] as const).map((days) => (
                <button
                  key={days}
                  type="button"
                  className={period === days ? "range-active" : ""}
                  onClick={() => setPeriod(days)}
                  aria-pressed={period === days}
                >
                  {days} days
                </button>
              ))}
            </div>
          </section>

          {!apiKey && (
            <section className="connect-card" id="api-key">
              <div className="connect-copy">
                <div className="connect-icon">⌘</div>
                <div>
                  <h2>Connect your gateway key</h2>
                  <p>
                    Analytics are private to the API key you authenticate with.
                    The key is kept only in this browser tab.
                  </p>
                </div>
              </div>
              <form className="connect-form" onSubmit={handleConnect}>
                <div className="key-input-wrap">
                  <input
                    type={showKey ? "text" : "password"}
                    value={draftKey}
                    onChange={(event) => setDraftKey(event.target.value)}
                    autoComplete="off"
                    placeholder="gw-••••••••••••••••"
                    aria-label="Gateway API key"
                  />
                  <button type="button" onClick={() => setShowKey(!showKey)}>
                    {showKey ? "Hide" : "Show"}
                  </button>
                </div>
                <button className="primary-button" type="submit" disabled={loading}>
                  Connect key <span>→</span>
                </button>
              </form>
            </section>
          )}

          {error && (
            <div className="error-banner" role="alert">
              <span>!</span>
              <div>
                <strong>Could not load analytics</strong>
                <p>{error}</p>
                {error.includes("fetch") && (
                  <small>
                    Start the FastAPI server and allow this frontend origin in
                    FRONTEND_ORIGINS.
                  </small>
                )}
              </div>
              {apiKey && (
                <button type="button" onClick={disconnect} className="text-button">
                  Disconnect
                </button>
              )}
            </div>
          )}

          <section className="metric-grid" aria-label="Usage summary">
            <article className="metric-card metric-card-primary">
              <div className="metric-top">
                <span className="metric-label">Requests</span>
                <span className="metric-glyph">↗</span>
              </div>
              <div className="metric-value">
                {summary ? numberFormat.format(summary.requests) : "—"}
              </div>
              <div className="metric-foot">
                <span className="metric-foot-dot" />
                {summary
                  ? `${numberFormat.format(summary.successful_requests)} successful`
                  : "Connect a key to load"}
              </div>
            </article>
            <article className="metric-card">
              <div className="metric-top">
                <span className="metric-label">Tokens processed</span>
                <span className="metric-glyph">⌗</span>
              </div>
              <div className="metric-value">
                {summary ? numberFormat.format(summary.total_tokens) : "—"}
              </div>
              <div className="metric-foot">
                {summary
                  ? `${numberFormat.format(summary.input_tokens)} in · ${numberFormat.format(summary.output_tokens)} out`
                  : "Provider-reported usage"}
              </div>
            </article>
            <article className="metric-card">
              <div className="metric-top">
                <span className="metric-label">Available wallet balance</span>
                <span className="metric-glyph">$</span>
              </div>
              <div className="metric-value">
                {wallet
                  ? `$${Number(wallet.available_usd).toFixed(4)}`
                  : "—"}
              </div>
              <div className="metric-foot">
                {wallet?.pending_usage_reconciliation
                  ? `${wallet.pending_usage_reconciliation} request(s) awaiting usage reconciliation`
                  : wallet?.top_ups_enabled
                    ? `$${Number(wallet.reserved_usd).toFixed(4)} reserved`
                    : "Prepaid only · top-ups not enabled"}
              </div>
            </article>
            <article className="metric-card">
              <div className="metric-top">
                <span className="metric-label">Success rate</span>
                <span className="metric-glyph">✓</span>
              </div>
              <div className="metric-value">
                {summary ? `${successRate}%` : "—"}
              </div>
              <div className="metric-foot">
                {summary
                  ? `${numberFormat.format(summary.failed_requests)} failed requests`
                  : "Based on recorded responses"}
              </div>
            </article>
            <article className="metric-card">
              <div className="metric-top">
                <span className="metric-label">Guardrail stops</span>
                <span className="metric-glyph">◇</span>
              </div>
              <div className="metric-value">
                {summary
                  ? numberFormat.format(
                      summary.clarifications + summary.social_messages,
                    )
                  : "—"}
              </div>
              <div className="metric-foot">
                {summary
                  ? `${summary.clarifications} clarifications · ${summary.social_messages} social`
                  : "Clarifications and social"}
              </div>
            </article>
          </section>

          <section className="panel activity-panel" id="activity">
            <div className="panel-heading">
              <div>
                <div className="eyebrow">TRAFFIC</div>
                <h2>Request activity</h2>
              </div>
              <div className="chart-legend">
                <span className="legend-mark" /> Requests per day
              </div>
            </div>
            {analytics ? (
              <>
                <ActivityChart days={analytics.daily} />
                <div className="chart-summary">
                  <span>
                    Peak day{" "}
                    <strong>
                      {busiestDay && busiestDay.requests
                        ? formatDate(busiestDay.date)
                        : "—"}
                    </strong>
                  </span>
                  <span>
                    {numberFormat.format(summary?.requests ?? 0)} total requests
                  </span>
                </div>
              </>
            ) : (
              <div className="empty-chart">
                {loading ? "Loading recorded activity…" : "Connect a gateway key to view activity."}
              </div>
            )}
          </section>

          <section className="lower-grid">
            <div className="panel model-panel" id="models">
              <div className="panel-heading">
                <div>
                  <div className="eyebrow">DISTRIBUTION</div>
                  <h2>Models used</h2>
                </div>
                <span className="subtle-count">
                  {analytics ? `${analytics.models.length} models` : "—"}
                </span>
              </div>
              {analytics?.models.length ? (
                <div className="model-list">
                  {analytics.models.map((model) => {
                    const share = summary?.requests
                      ? Math.round((model.requests / summary.requests) * 100)
                      : 0;
                    return (
                      <div className="model-row" key={model.model}>
                        <div className="model-row-top">
                          <span className="model-name">{model.model}</span>
                          <span className="model-requests">
                            {numberFormat.format(model.requests)}
                          </span>
                        </div>
                        <div className="progress-track">
                          <span style={{ width: `${share}%` }} />
                        </div>
                      </div>
                    );
                  })}
                </div>
              ) : (
                <div className="panel-empty">
                  {analytics ? "No model requests in this period." : "No data yet."}
                </div>
              )}
            </div>

            <div className="panel integrity-panel">
              <div className="panel-heading">
                <div>
                  <div className="eyebrow">DATA QUALITY</div>
                  <h2>Usage reporting</h2>
                </div>
                <span className="quality-icon">i</span>
              </div>
              <div className="integrity-number">
                {summary
                  ? numberFormat.format(summary.token_usage_reported_requests)
                  : "—"}
              </div>
              <p className="integrity-copy">
                requests with provider-reported token counts
              </p>
              <div className="integrity-divider" />
              <div className="integrity-line">
                <span>Requests without token counts</span>
                <strong>
                  {summary
                    ? numberFormat.format(summary.requests_without_token_usage)
                    : "—"}
                </strong>
              </div>
              <div className="integrity-line">
                <span>Estimated tokens saved</span>
                <strong className="not-measured">Not measured</strong>
              </div>
              <p className="integrity-note">
                Savings need a measured before/after baseline. This dashboard
                doesn’t invent one.
              </p>
            </div>
          </section>

          <section className="panel recent-panel">
            <div className="panel-heading">
              <div>
                <div className="eyebrow">LATEST EVENTS</div>
                <h2>Recent requests</h2>
              </div>
              <span className="subtle-count">
                {analytics ? `Last ${analytics.recent.length}` : "—"}
              </span>
            </div>
            {analytics?.recent.length ? (
              <div className="table-scroll">
                <table>
                  <thead>
                    <tr>
                      <th>Result</th>
                      <th>Model</th>
                      <th>Complexity</th>
                      <th>Input / output</th>
                      <th>Gateway fee</th>
                      <th>Time</th>
                    </tr>
                  </thead>
                  <tbody>
                    {analytics.recent.map((event) => (
                      <tr key={event.id}>
                        <td>
                          <span className={`event-status status-${event.outcome}`}>
                            <span />
                            {eventLabel(event.outcome)}
                          </span>
                        </td>
                        <td className="table-model">{event.model ?? "—"}</td>
                        <td>
                          {event.complexity ? (
                            <span className={`tier tier-${event.complexity}`}>
                              {event.complexity}
                            </span>
                          ) : (
                            "—"
                          )}
                        </td>
                        <td className="table-number">
                          {event.input_tokens === null ||
                          event.output_tokens === null
                            ? "Not reported"
                            : `${numberFormat.format(event.input_tokens)} / ${numberFormat.format(event.output_tokens)}`}
                        </td>
                        <td className="table-number">
                          {event.charged_gateway_fee_usd !== null
                            ? `$${Number(event.charged_gateway_fee_usd).toFixed(6)}`
                            : event.estimated_gateway_fee_usd === null
                              ? "—"
                              : `est. $${Number(event.estimated_gateway_fee_usd).toFixed(6)}`}
                        </td>
                        <td className="table-time">
                          {formatDate(event.created_at)} · {formatTime(event.created_at)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <div className="panel-empty">
                {analytics ? "No requests recorded in this period." : "Connect a key to load your request history."}
              </div>
            )}
          </section>

          <footer className="page-footer">
            <span>
              {lastUpdated
                ? `Updated ${formatTime(lastUpdated)} · refreshes every 30 sec`
                : "Usage is collected by the gateway after you connect."}
            </span>
            <span>Token totals include analyzer and completion usage when reported.</span>
          </footer>
        </div>
      </section>
    </main>
  );
}
