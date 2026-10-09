"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";
import { useAccountSession } from "../../lib/account-session";
import { ownerFetch } from "../../lib/owner-api";

const links = [
  { href: "/owner", label: "Overview", icon: "◫" },
  { href: "/owner/users", label: "Users", icon: "☺" },
  { href: "/owner/payments", label: "Payments", icon: "$" },
  { href: "/owner/demo-keys", label: "Demo keys", icon: "◇" },
  { href: "/owner/activity", label: "Activity", icon: "≋" },
  { href: "/owner/feedback", label: "Feedback", icon: "✳" },
  { href: "/owner/audit", label: "Audit log", icon: "☰" },
];

export default function OwnerLayout({ children }: { children: ReactNode }) {
  const { user, loading, signOutAccount } = useAccountSession();
  const router = useRouter();
  const pathname = usePathname();
  const [state, setState] = useState<"checking" | "ok" | "denied">("checking");

  useEffect(() => {
    if (loading) return;
    if (!user) {
      router.replace("/owner-login");
      return;
    }
    let active = true;
    ownerFetch(() => user.getIdToken(), "/me")
      .then(() => active && setState("ok"))
      .catch(() => active && setState("denied"));
    return () => {
      active = false;
    };
  }, [loading, router, user]);

  const isActive = (href: string) => pathname === href || (href !== "/owner" && pathname.startsWith(href));

  if (state === "denied") {
    return <main className="portal-loading"><span className="brand-mark">r</span><p>This account does not have owner access.</p><Link className="secondary-button" href="/dashboard">Back to dashboard</Link></main>;
  }
  if (loading || !user || state !== "ok") {
    return <main className="portal-loading"><span className="brand-mark">r</span><p>Checking owner access…</p></main>;
  }

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <Link className="brand" href="/owner" aria-label="Owner home"><span className="brand-mark">r</span><span className="brand-name">relay<span>.</span></span></Link>
        <div className="workspace-label">OWNER CONSOLE</div>
        <nav className="side-nav" aria-label="Owner navigation">
          {links.map((link) => <Link key={link.href} className={`nav-item ${isActive(link.href) ? "nav-item-active" : ""}`} href={link.href}><span className="nav-icon">{link.icon}</span>{link.label}</Link>)}
        </nav>
        <div className="sidebar-spacer" />
        <div className="sidebar-footer">RELAY OWNER <span>admin</span></div>
      </aside>
      <section className="main-area">
        <header className="topbar"><div className="breadcrumb">Owner <span>/</span> {links.find((link) => isActive(link.href))?.label ?? "Overview"}</div><div className="topbar-right"><Link className="secondary-button" href="/dashboard">Customer view</Link><span className="account-email">{user.email}</span><button className="secondary-button" type="button" onClick={() => void signOutAccount().then(() => router.replace("/owner-login"))}>Sign out</button></div></header>
        <div className="content">{children}</div>
      </section>
    </div>
  );
}
