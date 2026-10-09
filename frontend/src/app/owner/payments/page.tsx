"use client";

import Link from "next/link";
import { useState } from "react";
import { formatDate, usd, useOwnerQuery } from "../../../lib/owner-api";

type Payment = { id: string; user_id: number; email: string; type_label: string; amount_usd: string; status: string; transaction_id: string | null; created_at: string | null; completed_at: string | null };

const PAGE = 50;

export default function OwnerPaymentsPage() {
  const [status, setStatus] = useState("all");
  const [offset, setOffset] = useState(0);
  const { data, error } = useOwnerQuery<{ total: number; items: Payment[] }>(`/payments?status=${status}&limit=${PAGE}&offset=${offset}`);

  return (
    <section className="page-section">
      <div className="page-heading"><div className="eyebrow">MONEY</div><h1>Payments</h1><p>Wallet top-ups and enterprise plan purchases across all customers.</p></div>
      {error && <p className="account-error" role="alert">{error}</p>}
      <div className="owner-toolbar">
        <select className="owner-input" value={status} onChange={(event) => { setStatus(event.target.value); setOffset(0); }}>
          <option value="all">All</option><option value="pending">Pending</option><option value="completed">Completed</option>
        </select>
      </div>
      <section className="account-panel owner-table-wrap">
        <table className="owner-table"><thead><tr><th>Created</th><th>User</th><th>Type</th><th>Amount</th><th>Status</th><th>Transaction</th><th>Completed</th></tr></thead><tbody>
          {data?.items.map((item) => <tr key={item.id}><td>{formatDate(item.created_at)}</td><td><Link className="owner-link" href={`/owner/users/${item.user_id}`}>{item.email}</Link></td><td>{item.type_label}</td><td>{usd(item.amount_usd)}</td><td>{item.status}</td><td>{item.transaction_id ?? "—"}</td><td>{formatDate(item.completed_at)}</td></tr>)}
          {data && data.items.length === 0 && <tr><td colSpan={7} className="account-muted">No payments.</td></tr>}
        </tbody></table>
      </section>
      {data && <div className="owner-toolbar">
        <button className="secondary-button" type="button" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}>← Newer</button>
        <button className="secondary-button" type="button" disabled={offset + PAGE >= data.total} onClick={() => setOffset(offset + PAGE)}>Older →</button>
      </div>}
    </section>
  );
}
