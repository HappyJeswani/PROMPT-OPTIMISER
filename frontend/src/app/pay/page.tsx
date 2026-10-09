"use client";

import Script from "next/script";
import Link from "next/link";
import { Suspense, useCallback, useRef, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";

declare global {
  interface Window {
    Paddle?: {
      Environment: {
        set: (environment: "sandbox") => void;
      };
      Initialize: (options: {
        token: string;
        eventCallback: (event: { name: string }) => void;
      }) => void;
      Checkout: {
        open: (options: { transactionId: string }) => void;
      };
    };
  }
}

function PaddlePaymentLink() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const initialized = useRef(false);
  const [error, setError] = useState("");
  const transactionId = searchParams.get("_ptxn");
  const clientToken = process.env.NEXT_PUBLIC_PADDLE_CLIENT_TOKEN?.trim();
  const environment = process.env.NEXT_PUBLIC_PADDLE_ENVIRONMENT?.trim() || "sandbox";

  const initializePaddle = useCallback(() => {
    if (initialized.current || !window.Paddle) return;
    if (!transactionId) {
      setError("This checkout link is missing its transaction reference. Return to Billing and try again.");
      return;
    }
    if (!clientToken) {
      setError("Checkout is not configured yet. Please return to Billing and contact support.");
      return;
    }
    if (environment !== "sandbox" && environment !== "live") {
      setError("Checkout environment is invalid. Please contact support.");
      return;
    }

    try {
      if (environment === "sandbox") window.Paddle.Environment.set("sandbox");
      window.Paddle.Initialize({
        token: clientToken,
        eventCallback: (event) => {
          if (event.name === "checkout.completed") {
            router.replace("/dashboard/billing?payment=complete");
          } else if (event.name === "checkout.closed") {
            router.replace("/dashboard/billing?payment=closed");
          }
        },
      });
      window.Paddle.Checkout.open({ transactionId });
      initialized.current = true;
    } catch {
      setError("Paddle Checkout could not be initialized. Please try again from Billing.");
    }
  }, [clientToken, environment, router, transactionId]);

  return (
    <main className="login-page">
      <Script
        src="https://cdn.paddle.com/paddle/v2/paddle.js"
        strategy="afterInteractive"
        onReady={initializePaddle}
        onError={() => setError("Paddle Checkout could not be loaded. Check your connection and try again.")}
      />
      <Link className="brand" href="/"><span className="brand-mark">r</span><span className="brand-name">relay<span>.</span></span></Link>
      <section className="login-card">
        <div className="eyebrow">SECURE CHECKOUT</div>
        <h1>Opening Paddle Checkout</h1>
        <p className="login-intro">Your payment is processed securely by Paddle. This page does not receive or store card details.</p>
        {error ? (
          <p className="account-error" role="alert">{error}</p>
        ) : (
          <p className="account-muted" role="status">
            {transactionId
              ? "Paddle Checkout is linked to this page. After closing Checkout, return to Billing to confirm your wallet balance."
              : "This checkout link is missing its transaction reference."}
          </p>
        )}
        <Link className="secondary-button payment-return-link" href="/dashboard/billing">
          Return to Billing
        </Link>
      </section>
    </main>
  );
}

export default function PaymentLinkPage() {
  return (
    <Suspense fallback={<main className="portal-loading"><span className="brand-mark">r</span><p>Preparing secure checkout…</p></main>}>
      <PaddlePaymentLink />
    </Suspense>
  );
}
