"use client";

import { useEffect, useState, type FormEvent } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  GoogleAuthProvider,
  signInWithEmailAndPassword,
  signInWithPopup,
  signOut,
} from "@firebase/auth";
import { getFirebaseAuth } from "../../lib/firebase";
import { useAccountSession } from "../../lib/account-session";
import { ownerFetch } from "../../lib/owner-api";

type Credential = { user: { emailVerified: boolean; getIdToken: () => Promise<string> } };

export default function OwnerLoginPage() {
  const router = useRouter();
  const { user, loading, firebaseConfigured, accountError } = useAccountSession();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (loading || !user) return;
    let active = true;
    ownerFetch(() => user.getIdToken(), "/me")
      .then(() => {
        if (active) router.replace("/owner");
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [loading, router, user]);

  async function finish(signIn: () => Promise<Credential>) {
    setError("");
    setBusy(true);
    try {
      const credential = await signIn();
      if (!credential.user.emailVerified) throw new Error("Verify your email before using owner access.");
      await ownerFetch(() => credential.user.getIdToken(), "/me");
      router.replace("/owner");
    } catch (caught) {
      await signOut(getFirebaseAuth()).catch(() => {});
      setError(caught instanceof Error ? caught.message : "Could not sign in.");
    } finally {
      setBusy(false);
    }
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void finish(() => signInWithEmailAndPassword(getFirebaseAuth(), email.trim(), password));
  }

  return (
    <main className="login-page">
      <Link className="brand" href="/"><span className="brand-mark">r</span><span className="brand-name">relay<span>.</span></span></Link>
      <section className="login-card">
        <div className="eyebrow">OWNER ACCESS</div>
        <h1>Owner sign in</h1>
        <p className="login-intro">Restricted to configured owner accounts. Anyone else is signed out.</p>
        <form className="account-form" onSubmit={submit}>
          <label>Email<input type="email" autoComplete="email" required value={email} onChange={(event) => setEmail(event.target.value)} /></label>
          <label>Password<input type="password" autoComplete="current-password" required value={password} onChange={(event) => setPassword(event.target.value)} /></label>
          <button className="primary-button" type="submit" disabled={!firebaseConfigured || busy}>{busy ? "Checking…" : "Sign in"} <span>→</span></button>
        </form>
        <div className="login-divider"><span>or</span></div>
        <button className="secondary-button google-button" type="button" disabled={!firebaseConfigured || busy} onClick={() => void finish(() => signInWithPopup(getFirebaseAuth(), new GoogleAuthProvider()))}>Continue with Google</button>
        {!firebaseConfigured && <p className="account-error" role="alert">{accountError || "Firebase sign-in is not configured."}</p>}
        {error && <p className="account-error" role="alert">{error}</p>}
      </section>
    </main>
  );
}
