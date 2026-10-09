"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { API_BASE, useAccountSession } from "../../../lib/account-session";
import { formatDate, usd, useOwnerQuery } from "../../../lib/owner-api";

type UserRow = {
  id: number;
  email: string;
  created_at: string | null;
  is_suspended: boolean;
  total_keys: number;
  active_keys: number;
  available_balance_usd: string;
  requests_30d: number;
  last_request_at: string | null;
};

const PAGE = 25;

export default function OwnerUsersPage() {
  const [search, setSearch] = useState("");
  const [debounced, setDebounced] = useState("");
  const [status, setStatus] = useState("all");
  const [sort, setSort] = useState("newest");
  const [offset, setOffset] = useState(0);

  const { user } = useAccountSession();
  const [exportError, setExportError] = useState("");

  async function exportCsv() {
    if (!user) return;
    setExportError("");
    try {
      const token = await user.getIdToken();
      const response = await fetch(`${API_BASE}/owner/users.csv`, { headers: { Authorization: `Bearer ${token}` }, cache: "no-store" });
      if (!response.ok) throw new Error(`Export failed (${response.status})`);
      const url = URL.createObjectURL(await response.blob());
      const link = document.createElement("a");
      link.href = url;
      link.download = "relay-users.csv";
      link.click();
      URL.revokeObjectURL(url);
    } catch (caught) {
      setExportError(caught instanceof Error ? caught.message : "Export failed.");
    }
  }

  useEffect(() => {
    const timer = setTimeout(() => {
      setDebounced(search);
      setOffset(0);
    }, 300);
    return () => clearTimeout(timer);
  }, [search]);

  const query = new URLSearchParams({ q: debounced, status, sort, limit: String(PAGE), offset: String(offset) });
  const { data, error, loading } = useOwnerQuery<{ total: number; users: UserRow[] }>(`/users?${query}`);

  return (
    <section className="page-section">
      <div className="page-heading"><div className="eyebrow">CUSTOMERS</div><h1>Users</h1><p>Search every account, then open one to manage it.</p></div>
      <div className="owner-toolbar">
        <input className="owner-input" placeholder="Search email or ID…" value={search} onChange={(event) => setSearch(event.target.value)} />
        <select className="owner-input" value={status} onChange={(event) => { setStatus(event.target.value); setOffset(0); }}><option value="all">All</option><option value="active">Active</option><option value="suspended">Suspended</option></select>
        <select className="owner-input" value={sort} onChange={(event) => { setSort(event.target.value); setOffset(0); }}><option value="newest">Newest</option><option value="oldest">Oldest</option><option value="email">Email A–Z</option></select>
                <button className="secondary-button" type="button" onClick={() => void exportCsv()}>Export CSV</button>
              </div>
              {exportError && <p className="account-error" role="alert">{exportError}</p>}
      {error && <p className="account-error" role="alert">{error}</p>}
      <section className="account-panel owner-table-wrap">
        <table className="owner-table">
          <thead><tr><th>User</th><th>Status</th><th>Keys</th><th>Balance</th><th>Requests 30d</th><th>Last request</th><th>Joined</th></tr></thead>
          <tbody>
            {data?.users.map((row) => <tr key={row.id}>
              <td><Link className="owner-link" href={`/owner/users/${row.id}`}>{row.email}</Link><small> #{row.id}</small></td>
              <td><span className={`status-tag ${row.is_suspended ? "owner-tag-bad" : ""}`}>{row.is_suspended ? "Suspended" : "Active"}</span></td>
              <td>{row.active_keys}/{row.total_keys}</td>
              <td>{usd(row.available_balance_usd)}</td>
              <td>{row.requests_30d}</td>
              <td>{formatDate(row.last_request_at)}</td>
              <td>{formatDate(row.created_at)}</td>
            </tr>)}
            {data && data.users.length === 0 && <tr><td colSpan={7} className="account-muted">No users match.</td></tr>}
          </tbody>
        </table>
        {loading && !data && <p className="account-muted">Loading…</p>}
      </section>
      {data && <div className="owner-toolbar">
        <button className="secondary-button" type="button" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}>← Previous</button>
        <span className="account-muted">{data.total === 0 ? 0 : offset + 1}–{Math.min(offset + PAGE, data.total)} of {data.total}</span>
        <button className="secondary-button" type="button" disabled={offset + PAGE >= data.total} onClick={() => setOffset(offset + PAGE)}>Next →</button>
      </div>}
    </section>
  );
}
