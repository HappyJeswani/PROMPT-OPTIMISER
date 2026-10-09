"use client";

import Link from "next/link";
import { useState } from "react";
import { formatDate, useOwnerApi, useOwnerQuery } from "../../../lib/owner-api";

type Item = { id: number; user_id: number; email: string; category: string; message: string; created_at: string | null; is_resolved: boolean };

export default function OwnerFeedbackPage() {
  const call = useOwnerApi();
  const [state, setState] = useState("open");
  const { data, error, reload } = useOwnerQuery<{ total: number; items: Item[] }>(`/feedback?state=${state}`);
  const [actionError, setActionError] = useState("");

  async function toggle(item: Item) {
    setActionError("");
    try {
      await call(`/feedback/${item.id}`, { is_resolved: !item.is_resolved });
      reload();
    } catch (caught) {
      setActionError(caught instanceof Error ? caught.message : "Action failed.");
    }
  }

  return (
    <section className="page-section">
      <div className="page-heading"><div className="eyebrow">INBOX</div><h1>Feedback</h1><p>Everything customers have sent you.</p></div>
      <div className="owner-toolbar">
        <select className="owner-input" value={state} onChange={(event) => setState(event.target.value)}><option value="open">Open</option><option value="resolved">Resolved</option><option value="all">All</option></select>
        {data && <span className="account-muted">{data.total} item(s)</span>}
      </div>
      {(error || actionError) && <p className="account-error" role="alert">{error || actionError}</p>}
      {data?.items.map((item) => <section className="account-panel owner-feedback" key={item.id}>
        <small>{item.category} · {formatDate(item.created_at)} · <Link className="owner-link" href={`/owner/users/${item.user_id}`}>{item.email}</Link></small>
        <p>{item.message}</p>
        <button className="secondary-button" type="button" onClick={() => void toggle(item)}>{item.is_resolved ? "Reopen" : "Mark resolved"}</button>
      </section>)}
      {data && data.items.length === 0 && <p className="account-muted">Nothing here.</p>}
    </section>
  );
}
