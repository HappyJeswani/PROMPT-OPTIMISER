import Link from "next/link";

export default function LandingPage() {
  return (
    <main className="landing-page">
      <header className="landing-nav">
        <Link className="brand" href="/" aria-label="Relay home">
          <span className="brand-mark">r</span>
          <span className="brand-name">relay<span>.</span></span>
        </Link>
        <nav aria-label="Public navigation">
          <a href="#features">Features</a>
          <Link className="secondary-button" href="/login">Sign in</Link>
          <Link className="primary-button" href="/login?mode=sign-up">Create account <span>→</span></Link>
        </nav>
      </header>
      <section className="landing-hero">
        <div className="eyebrow">THE AI GATEWAY BUILT FOR CLARITY</div>
        <h1>One gateway.<br /><span>Every request accounted for.</span></h1>
        <p>
          Route AI requests through a simple API, manage your keys, and see
          usage, wallet activity, and request analytics in one place.
        </p>
        <div className="landing-actions">
          <Link className="primary-button" href="/login?mode=sign-up">Get started <span>→</span></Link>
          <a className="secondary-button" href="#features">Explore the dashboard</a>
        </div>
        <div className="landing-preview" aria-label="Relay dashboard preview">
          <div className="preview-top"><span className="brand-mark">r</span><b>relay<span>.</span></b><span className="connection-pill is-live"><i className="status-dot" /> Usage overview</span></div>
          <div className="preview-stats">
            <div><small>REQUESTS</small><strong>Usage, in focus</strong></div>
            <div><small>API KEYS</small><strong>Your keys, your control</strong></div>
            <div><small>BILLING</small><strong>Wallet transparency</strong></div>
          </div>
          <div className="preview-chart" aria-hidden="true">{[24, 37, 29, 58, 42, 72, 48, 86, 64, 100, 74, 92, 55, 78, 43, 66, 86, 62, 98, 70, 52, 82, 46, 68].map((height, index) => <i key={index} style={{ height: `${height}%` }} />)}</div>
          <div className="preview-caption">A clear view of your gateway activity</div>
        </div>
      </section>
      <section className="landing-features" id="features">
        <div className="eyebrow">A BETTER WAY TO OPERATE</div>
        <h2>Everything you need to get started.</h2>
        <div className="feature-grid">
          <article><span>⌘</span><h3>API key management</h3><p>Create, label, and revoke gateway keys from your private workspace.</p></article>
          <article><span>⌁</span><h3>Useful analytics</h3><p>Understand request volume, model usage, outcomes, and token reporting.</p></article>
          <article><span>◉</span><h3>Transparent billing</h3><p>Review wallet activity and available balance. Top-ups appear when enabled.</p></article>
        </div>
      </section>
      <footer className="landing-footer"><Link className="brand" href="/"><span className="brand-mark">r</span><span className="brand-name">relay<span>.</span></span></Link><span>AI gateway analytics and account tools.</span><Link href="/login">Customer sign in</Link></footer>
    </main>
  );
}
