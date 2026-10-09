"use client";

import Link from "next/link";
import { useState } from "react";
import { formatDate, useOwnerQuery } from "../../../lib/owner-api";

type Entry = { id: number; created_at: string | null; actor: string; action: string; target_user_id: number | null; details: string | null };

const PAGE = 100;

export default function OwnerAuditPage() {
  const [offset, setOffset] = useState(0);
  const { data, error } = useOwnerQuery<{ total: number; items: Entry[] }>(`/audit?limit=${PAGE}&offset=${offset}`);

  return (
    <section className="page-section">
      <div className="page-heading"><div className="eyebrow">ACCOUNTABILITY</div><h1>Audit log</h1><p>Every change made from the owner console, newest first.</p></div>
      {error && <p className="account-error" role="alert">{error}</p>}
      <section className="account-panel owner-table-wrap">
        <table className="owner-table"><thead><tr><th>When</th><th>Owner</th><th>Action</th><th>User</th><th>Details</th></tr></thead><tbody>
          {data?.items.map((item) => <tr key={item.id}><td>{formatDate(item.created_at)}</td><td>{item.actor}</td><td>{item.action}</td><td>{item.target_user_id ? <Link className="owner-link" href={`/owner/users/${item.target_user_id}`}>#{item.target_user_id}</Link> : "—"}</td><td>{item.details}</td></tr>)}
          {data && data.items.length === 0 && <tr><td colSpan={5} className="account-muted">No actions recorded.</td></tr>}
        </tbody></table>
      </section>
      {data && <div className="owner-toolbar">
        <button className="secondary-button" type="button" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}>← Newer</button>
        <button className="secondary-button" type="button" disabled={offset + PAGE >= data.total} onClick={() => setOffset(offset + PAGE)}>Older →</button>
      </div>}
    </section>
  );
}
