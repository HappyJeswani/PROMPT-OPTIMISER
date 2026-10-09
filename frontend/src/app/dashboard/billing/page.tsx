"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import { useSearchParams } from "next/navigation";
import { API_BASE, useAccountSession } from "../../../lib/account-session";

type BillingData = {
  checkout_enabled: boolean;
  environment: string | null;
  minimum_top_up_usd: number;
  maximum_top_up_usd: number;
  unit_price_model: string;
  enterprise_key_limit: number;
  keys: { id: number; label: string | null; is_active: boolean }[];
  top_ups: { id: number; key_id: number; key_label: string | null; amount_usd: string; status: string; created_at: string; completed_at: string | null }[];
};
type WalletData = { balance_usd: string; reserved_usd: string; available_usd: string };

export default function BillingPage() {
  const searchParams = useSearchParams();
  const { user } = useAccountSession();
  const [billing, setBilling] = useState<BillingData | null>(null);
  const [wallet, setWallet] = useState<WalletData | null>(null);
  const [keyId, setKeyId] = useState("");
  const [amount, setAmount] = useState("10");
  const [enterpriseKeyLimit, setEnterpriseKeyLimit] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    if (!user) return;
    setLoading(true);
    setError("");
    try {
      const token = await user.getIdToken();
      const headers = { Authorization: `Bearer ${token}` };
      const [billingResponse, walletResponse] = await Promise.all([
        fetch(`${API_BASE}/account/billing`, { headers, cache: "no-store" }),
        fetch(`${API_BASE}/account/wallet`, { headers, cache: "no-store" }),
      ]);
      const [billingPayload, walletPayload] = await Promise.all([billingResponse.json(), walletResponse.json()]);
      if (!billingResponse.ok || !walletResponse.ok) throw new Error((!billingResponse.ok ? billingPayload : walletPayload).detail || "Could not load billing information.");
      setBilling(billingPayload as BillingData);
      setWallet(walletPayload as WalletData);
      setKeyId((current) => current || String((billingPayload as BillingData).keys.find((key) => key.is_active)?.id ?? ""));
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Could not load billing information.");
    } finally {
      setLoading(false);
    }
  }, [user]);

  useEffect(() => { void Promise.resolve().then(load);   }, [load]);
  const paymentStatus = searchParams.get("payment");
  const paymentNotice =
    paymentStatus === "complete"
      ? "Payment submitted. Wallet credit appears after Paddle confirms it; refresh shortly if needed."
      : paymentStatus === "closed"
        ? "Checkout closed. Check your balance or try checkout again if you did not complete payment."
        : "";

  async function checkout(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!user || !billing) return;
    const dollars = Number(amount);
    if (!Number.isInteger(dollars) || dollars < billing.minimum_top_up_usd || dollars > billing.maximum_top_up_usd) {
      setError(`Enter a whole-dollar amount from $${billing.minimum_top_up_usd} to $${billing.maximum_top_up_usd}.`);
      return;
    }
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const token = await user.getIdToken();
      const response = await fetch(`${API_BASE}/account/billing/checkout`, {
        method: "POST",
        headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
        body: JSON.stringify({
          api_key_id: Number(keyId),
          amount_usd: dollars,
          ...(enterpriseKeyLimit
            ? { enterprise_key_limit: Number(enterpriseKeyLimit) }
            : {}),
        }),
      });
      const payload = await response.json();
      if (!response.ok) throw new Error(payload.detail || `Checkout could not be created (${response.status})`);
      if (typeof payload.checkout_url !== "string" || !payload.checkout_url.startsWith("https://")) throw new Error("Paddle returned an invalid checkout URL.");
      window.location.assign(payload.checkout_url);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Could not start checkout.");
    } finally {
      setBusy(false);
    }
  }

  return <section className="page-section">
    <div className="page-heading"><div className="eyebrow">PREPAID CREDIT & PLANS</div><h1>Billing</h1><p>Prepaid credit is shared across every API key on your account. Requests stop when available credit reaches $0; there is no automatic overage billing.</p></div>
    {error && <div className="error-banner" role="alert">{error}</div>}{(notice || paymentNotice) && <p className="account-success" role="status">{notice || paymentNotice}</p>}
    <div className="billing-balance-grid"><div className="balance-card"><span>Shared account balance</span><strong>${wallet?.balance_usd ?? "0.00"}</strong></div><div className="balance-card"><span>Available</span><strong>${wallet?.available_usd ?? "0.00"}</strong></div><div className="balance-card"><span>Reserved</span><strong>${wallet?.reserved_usd ?? "0.00"}</strong></div></div>
    <section className="account-panel"><div className="account-panel-heading"><div><div className="eyebrow">ADD WALLET CREDIT</div><h2>Top up your account</h2></div>{billing?.environment && <span className="environment-badge">{billing.environment}</span>}</div>
      {loading ? <p className="account-muted">Loading billing…</p> : billing?.checkout_enabled ? billing.keys.some((key) => key.is_active) ? <><p className="account-muted">Current active-key limit: {billing.enterprise_key_limit}. A paid enterprise limit stays unlocked for this account. Enterprise prices below are one-time purchases that add the same amount as shared prepaid credit.</p><form className="billing-form" onSubmit={(event) => void checkout(event)}><label>Purchase type<select value={enterpriseKeyLimit} onChange={(event) => { const value = event.target.value; setEnterpriseKeyLimit(value); if (value) setAmount(value === "200" ? "100" : "500"); }}><option value="">Custom prepaid credit</option><option value="200">$100 enterprise credit · up to 200 active keys</option><option value="1000">$500 enterprise credit · up to 1,000 active keys</option></select></label><label>Checkout reference key<select required value={keyId} onChange={(event) => setKeyId(event.target.value)}>{billing.keys.filter((key) => key.is_active).map((key) => <option key={key.id} value={key.id}>{key.label || `API key #${key.id}`}</option>)}</select></label><label>Amount (USD)<input type="number" min={billing.minimum_top_up_usd} max={billing.maximum_top_up_usd} step="1" required readOnly={Boolean(enterpriseKeyLimit)} value={amount} onChange={(event) => setAmount(event.target.value)} /></label><button className="primary-button" type="submit" disabled={busy}>{busy ? "Opening checkout…" : "Continue to checkout"} <span>→</span></button></form><p className="account-muted">Credit is shared across all account keys; the reference key does not limit which keys may spend it. {billing.unit_price_model} Paddle confirms each purchase before adding credit or unlocking a higher key limit.</p></> : <p className="account-muted">Create an active API key before starting a purchase. The account-wide wallet will be shared by every key.</p> : <p className="account-muted">Checkout is not configured yet. Wallet balances and top-up history remain available.</p>}
    </section>
    <section className="account-panel"><div className="account-panel-heading"><div><div className="eyebrow">PAYMENT HISTORY</div><h2>Recent top-ups</h2></div><button className="secondary-button" type="button" onClick={() => void load()} disabled={loading}>Refresh</button></div>
      {billing?.top_ups.length ? <div className="table-scroll"><table className="data-table"><thead><tr><th>Date</th><th>Checkout reference</th><th>Amount</th><th>Status</th></tr></thead><tbody>{billing.top_ups.map((topup) => <tr key={topup.id}><td>{new Date(topup.created_at).toLocaleString()}</td><td>{topup.key_label || `Key #${topup.key_id}`} · account-wide credit</td><td>${topup.amount_usd}</td><td><span className={`status-tag status-${topup.status}`}>{topup.status}</span></td></tr>)}</tbody></table></div> : <p className="account-muted">No top-ups yet.</p>}
    </section>
  </section>;
}
