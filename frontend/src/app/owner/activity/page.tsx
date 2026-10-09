"use client";

import Link from "next/link";
import { useState } from "react";
import { formatDate, useOwnerQuery } from "../../../lib/owner-api";

type Item = { id: number; created_at: string | null; user_id: number | null; email: string | null; key_label: string | null; outcome: string; status_code: number | null; model: string | null; complexity: string | null; input_tokens: number | null; output_tokens: number | null };

const PAGE = 100;

export default function OwnerActivityPage() {
  const [errorsOnly, setErrorsOnly] = useState(false);
  const [offset, setOffset] = useState(0);
  const { data, error } = useOwnerQuery<{ total: number; items: Item[] }>(`/activity?errors_only=${errorsOnly}&limit=${PAGE}&offset=${offset}`);

  return (
    <section className="page-section">
      <div className="page-heading"><div className="eyebrow">TRAFFIC</div><h1>Activity</h1><p>Gateway requests across all customers.</p></div>
      {error && <p className="account-error" role="alert">{error}</p>}
      <div className="owner-toolbar">
        <label><input type="checkbox" checked={errorsOnly} onChange={(event) => { setErrorsOnly(event.target.checked); setOffset(0); }} /> Errors only</label>
      </div>
      <section className="account-panel owner-table-wrap">
        <table className="owner-table"><thead><tr><th>When</th><th>User</th><th>Key</th><th>Outcome</th><th>Status</th><th>Model</th><th>Tokens in/out</th></tr></thead><tbody>
          {data?.items.map((item) => <tr key={item.id}><td>{formatDate(item.created_at)}</td><td>{item.user_id ? <Link className="owner-link" href={`/owner/users/${item.user_id}`}>{item.email}</Link> : "—"}</td><td>{item.key_label ?? "—"}</td><td>{item.outcome}</td><td>{item.status_code ?? "—"}</td><td>{item.model ?? "—"}</td><td>{item.input_tokens ?? 0} / {item.output_tokens ?? 0}</td></tr>)}
          {data && data.items.length === 0 && <tr><td colSpan={7} className="account-muted">No activity.</td></tr>}
        </tbody></table>
      </section>
      {data && <div className="owner-toolbar">
        <button className="secondary-button" type="button" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}>← Newer</button>
        <button className="secondary-button" type="button" disabled={offset + PAGE >= data.total} onClick={() => setOffset(offset + PAGE)}>Older →</button>
      </div>}
    </section>
  );
}
