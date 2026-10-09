"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, type ReactNode } from "react";
import { API_BASE, useAccountSession } from "../../lib/account-session";

const links = [
  { href: "/dashboard", label: "Overview", icon: "◫" },
  { href: "/dashboard/keys", label: "API keys", icon: "⌘" },
  { href: "/dashboard/billing", label: "Billing", icon: "◉" },
  { href: "/dashboard/analytics", label: "Analytics", icon: "⌁" },
  { href: "/dashboard/guide", label: "Guide", icon: "?" },
  { href: "/dashboard/feedback", label: "Feedback", icon: "✳" },
];

export default function DashboardLayout({ children }: { children: ReactNode }) {
  const { user, loading, account, accountError, firebaseConfigured, signOutAccount } = useAccountSession();
  const router = useRouter();
  const pathname = usePathname();

  useEffect(() => {
    if (!loading && !user) router.replace("/login");
  }, [loading, router, user]);

  if (loading || !user) {
    return <main className="portal-loading"><span className="brand-mark">r</span><p>{loading ? "Loading your workspace…" : "Taking you to sign in…"}</p></main>;
  }

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <Link className="brand" href="/" aria-label="Relay home"><span className="brand-mark">r</span><span className="brand-name">relay<span>.</span></span></Link>
        <div className="workspace-label">WORKSPACE</div>
        <nav className="side-nav" aria-label="Main navigation">
          {links.map((link) => <Link key={link.href} className={`nav-item ${pathname === link.href ? "nav-item-active" : ""}`} href={link.href}><span className="nav-icon">{link.icon}</span>{link.label}</Link>)}
        </nav>
        <div className="sidebar-spacer" />
        <div className="sidebar-note"><span className="status-dot" /><div><strong>Gateway API</strong><small>{API_BASE.replace(/^https?:\/\//, "")}</small></div></div>
        <div className="sidebar-footer">RELAY GATEWAY <span>v0.2</span></div>
      </aside>
      <section className="main-area">
        <header className="topbar"><div className="breadcrumb">Workspace <span>/</span> {links.find((link) => link.href === pathname)?.label ?? "Overview"}</div><div className="topbar-right"><span className="account-email">{account?.email ?? user.email}</span><button className="secondary-button" type="button" onClick={() => void signOutAccount().then(() => router.replace("/login"))}>Sign out</button></div></header>
        <div className="content">
          {!firebaseConfigured && <div className="error-banner" role="alert">{accountError || "Firebase sign-in is not configured."}</div>}
          {accountError && firebaseConfigured && <div className="error-banner" role="alert">{accountError}</div>}
          {children}
        </div>
      </section>
    </div>
  );
}
