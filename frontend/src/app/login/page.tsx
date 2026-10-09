"use client";

import { useEffect, useState, type FormEvent } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense } from "react";
import {
  GoogleAuthProvider,
  createUserWithEmailAndPassword,
  sendEmailVerification,
  sendPasswordResetEmail,
  signInWithEmailAndPassword,
  signInWithPopup,
  signOut,
} from "@firebase/auth";
import { getFirebaseAuth } from "../../lib/firebase";
import { useAccountSession } from "../../lib/account-session";

function LoginForm() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { user, loading, firebaseConfigured, accountError } = useAccountSession();
  const [mode, setMode] = useState<"sign-in" | "sign-up">(
    () => searchParams.get("mode") === "sign-up" ? "sign-up" : "sign-in",
  );
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!loading && user) router.replace("/dashboard");
  }, [loading, router, user]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setMessage("");
    setBusy(true);
    try {
      const auth = getFirebaseAuth();
      if (mode === "sign-up") {
        const credential = await createUserWithEmailAndPassword(auth, email.trim(), password);
        await sendEmailVerification(credential.user);
        await signOut(auth);
        setPassword("");
        setMessage("Account created. Verify your email using the link we sent, then sign in.");
      } else {
        const credential = await signInWithEmailAndPassword(auth, email.trim(), password);
        if (!credential.user.emailVerified) {
          await sendEmailVerification(credential.user);
          await signOut(auth);
          throw new Error("Verify your email first. We sent a fresh verification link.");
        }

        router.replace("/dashboard");
      }
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Could not complete sign-in.");
    } finally {
      setBusy(false);
    }
  }

  async function googleSignIn() {
    setError("");
    setBusy(true);
    try {
      await signInWithPopup(getFirebaseAuth(), new GoogleAuthProvider());
      router.replace("/dashboard");
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Google sign-in could not be completed.");
    } finally {
      setBusy(false);
    }
  }

  async function resetPassword() {
    setError("");
    setMessage("");
    if (!email.trim()) {
      setError("Enter your email address to request a password reset.");
      return;
    }
    try {
      await sendPasswordResetEmail(getFirebaseAuth(), email.trim());
      setMessage("If that account exists, a password-reset email was sent.");
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Could not send a password-reset email.");
    }
  }

  return (
    <main className="login-page">
      <Link className="brand" href="/"><span className="brand-mark">r</span><span className="brand-name">relay<span>.</span></span></Link>
      <section className="login-card">
        <div className="eyebrow">YOUR RELAY WORKSPACE</div>
        <h1>{mode === "sign-up" ? "Create your account" : "Welcome back"}</h1>
        <p className="login-intro">Sign in to manage API keys, usage, and billing.</p>
        <div className="auth-mode-switch" aria-label="Account action">
          <button className={mode === "sign-in" ? "auth-mode-active" : ""} type="button" onClick={() => { setMode("sign-in"); setError(""); setMessage(""); }}>Sign in</button>
          <button className={mode === "sign-up" ? "auth-mode-active" : ""} type="button" onClick={() => { setMode("sign-up"); setError(""); setMessage(""); }}>Create account</button>
        </div>
        <form className="account-form" onSubmit={(event) => void submit(event)}>
          <label>Email<input type="email" autoComplete="email" required value={email} onChange={(event) => setEmail(event.target.value)} /></label>
          <label>Password<input type="password" autoComplete={mode === "sign-up" ? "new-password" : "current-password"} minLength={6} required value={password} onChange={(event) => setPassword(event.target.value)} /></label>
          <button className="primary-button" type="submit" disabled={!firebaseConfigured || busy}>{busy ? "Please wait…" : mode === "sign-up" ? "Create account" : "Sign in"} <span>→</span></button>
        </form>
        {mode === "sign-in" && <button className="text-button reset-button" type="button" disabled={!firebaseConfigured || busy} onClick={() => void resetPassword()}>Forgot password?</button>}
        <div className="login-divider"><span>or</span></div>
        <button className="secondary-button google-button" type="button" disabled={!firebaseConfigured || busy} onClick={() => void googleSignIn()}>Continue with Google</button>
        {!firebaseConfigured && <p className="account-error" role="alert">{accountError || "Firebase sign-in is not configured."}</p>}
        {error && <p className="account-error" role="alert">{error}</p>}
        {message && <p className="account-success" role="status">{message}</p>}
      </section>
      <p className="login-footnote">Service terms, privacy, refund, and support information must be published before paid customer access is enabled.</p>
    </main>
  );
}

export default function LoginPage() {
  return <Suspense fallback={<main className="portal-loading"><span className="brand-mark">r</span><p>Loading sign in…</p></main>}><LoginForm /></Suspense>;
}
