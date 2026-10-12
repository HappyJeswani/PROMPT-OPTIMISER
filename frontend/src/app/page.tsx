"use client";

import Link from "next/link";
import { useEffect, useRef, useState, type ReactNode } from "react";
import "./landing.css";

const MODELS = ["OpenAI model", "Anthropic model", "Gemini model", "DeepSeek model", "Groq model"];
type Row = { id: number; model: string; ms: number; cost: string };

const TABS = [
  { id: "routing", title: "Automatic model routing", text: "Match model to task" },
  { id: "optimize", title: "Prompt optimization", text: "Refine, keep intent" },
  { id: "masking", title: "PII & secret masking", text: "Redact before forwarding" },
  { id: "fluff", title: "Fluff removal", text: "Trim courtesy phrases" },
  { id: "ambiguity", title: "Ambiguity guardrail", text: "Ask for a clear target" },
] as const;

function Reveal({ children }: { children: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);
  const [seen, setSeen] = useState(false);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const io = new IntersectionObserver(([entry]) => {
      if (entry.isIntersecting) {
        setSeen(true);
        io.disconnect();
      }
    }, { threshold: 0.15 });
    io.observe(el);
    return () => io.disconnect();
  }, []);
  return <div ref={ref} className={`lp-reveal ${seen ? "seen" : ""}`}>{children}</div>;
}

function Counter({ to, suffix = "" }: { to: number; suffix?: string }) {
  const ref = useRef<HTMLElement>(null);
  const [value, setValue] = useState(0);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    let frame = 0;
    const io = new IntersectionObserver(([entry]) => {
      if (!entry.isIntersecting) return;
      io.disconnect();
      const start = performance.now();
      const tick = (now: number) => {
        const t = Math.min((now - start) / 1200, 1);
        setValue(Math.round(to * (1 - (1 - t) ** 3)));
        if (t < 1) frame = requestAnimationFrame(tick);
      };
      frame = requestAnimationFrame(tick);
    });
    io.observe(el);
    return () => {
      io.disconnect();
      cancelAnimationFrame(frame);
    };
  }, [to]);
  return <strong ref={ref}>{value}{suffix}</strong>;
}

export default function LandingPage() {
  const page = useRef<HTMLElement>(null);
  const [rows, setRows] = useState<Row[]>([]);
  const [total, setTotal] = useState(0);
  const [tab, setTab] = useState<(typeof TABS)[number]["id"]>("routing");

  useEffect(() => {
    let id = 0;
    const push = () => {
      id += 1;
      const row: Row = {
        id,
        model: MODELS[Math.floor(Math.random() * MODELS.length)],
        ms: 120 + Math.floor(Math.random() * 700),
        cost: `$${(Math.random() * 0.02 + 0.001).toFixed(4)}`,
      };
      setRows((prev) => [row, ...prev].slice(0, 4));
      setTotal((n) => n + 1);
    };
    push();
    const timer = setInterval(push, 1600);
    return () => clearInterval(timer);
  }, []);

  const onMove = (event: React.MouseEvent<HTMLElement>) => {
    const el = page.current;
    if (!el) return;
    el.style.setProperty("--mx", `${event.clientX}px`);
    el.style.setProperty("--my", `${event.clientY}px`);
  };

  return (
    <main className="lp" ref={page} onMouseMove={onMove}>
      <div className="lp-wrap">
        <header className="lp-nav">
          <Link className="brand" href="/" aria-label="Relay home">
            <span className="brand-mark">r</span>
            <span className="brand-name">relay<span>.</span></span>
          </Link>
          <nav aria-label="Public navigation">
            <a href="#how">How it works</a>
            <a href="#features">Features</a>
            <Link className="secondary-button" href="/login">Sign in</Link>
            <Link className="primary-button" href="/login?mode=sign-up">Get started</Link>
          </nav>
        </header>

        <section className="lp-hero">
          <div>
            <span className="lp-pill"><i /> Supported models · one dashboard</span>
            <h1>Every AI request, <em>clear as day.</em></h1>
            <p className="lp-sub">Route supported model requests through Relay. Manage gateway keys and track Relay usage in one dashboard.</p>
            <div className="lp-cta">
              <Link className="primary-button lp-big" href="/login?mode=sign-up">Create free account →</Link>
              <a className="secondary-button lp-big" href="#features">See what&apos;s inside</a>
            </div>
            <div className="lp-trust"><span>Supported API formats</span><span>Usage estimates</span><span>Revocable keys</span></div>
          </div>

          <div className="lp-term" aria-label="Simulated request feed preview">
            <div className="lp-term-bar"><b /><b /><b /><span>simulated preview · sample data</span></div>
            <div className="lp-feed">
              {rows.map((row) => (
                <div className="lp-row" key={row.id}>
                  <span className="ok">200</span>
                  <span>{row.model}</span>
                  <span className="ms">{row.ms}ms</span>
                  <span className="cost">{row.cost}</span>
                </div>
              ))}
            </div>
            <div className="lp-term-foot">
              <div><small>Requests</small><strong>{total}</strong></div>
              <div><small>Preview status</small><strong>Sample</strong></div>
              <div><small>Model families</small><strong>{MODELS.length}</strong></div>
            </div>
            <p className="lp-preview-note">Illustrative animation only; these are not live requests, measured latency, or actual charges.</p>
          </div>
        </section>

        <section className="lp-section" id="how">
          <Reveal>
            <div className="lp-head">
              <div className="eyebrow">HOW IT WORKS</div>
              <h2>Up and running in three steps</h2>
              <p>No setup maze. Just a key and a request.</p>
            </div>
            <div className="lp-steps">
              <div className="lp-step"><div className="n">1</div><h3>Create a key</h3><p>Sign up and generate a gateway key in one click.</p><div className="lp-code">gw_••••••••</div></div>
              <div className="lp-step"><div className="n">2</div><h3>Send requests</h3><p>Use a supported endpoint and provide your provider API key.</p><div className="lp-code">POST /v1/messages</div></div>
              <div className="lp-step"><div className="n">3</div><h3>Review usage</h3><p>See request activity and Relay-metered usage in your dashboard.</p><div className="lp-code">dashboard → analytics</div></div>
            </div>
          </Reveal>
        </section>

        <section className="lp-section" id="features">
          <Reveal>
            <div className="lp-head">
              <div className="eyebrow">THE GATEWAY</div>
              <h2>What Relay does for every request</h2>
              <p>One endpoint in front of your models, so every request is routed and cleaned up automatically.</p>
            </div>
            <div className="lp-tabs">
              <div className="lp-tablist" role="tablist">
                {TABS.map((item) => (
                  <button key={item.id} role="tab" aria-selected={tab === item.id} className={`lp-tab ${tab === item.id ? "on" : ""}`} onClick={() => setTab(item.id)}>
                    <strong>{item.title}</strong><small>{item.text}</small>
                  </button>
                ))}
              </div>
              <div className="lp-panel" key={tab} role="tabpanel">
                {tab === "routing" && (
                  <>
                    <strong>Automatic model routing · illustrative</strong>
                    <div className="lp-list">
                      <div className="lp-item"><span>Simple request</span><span>→ lighter model tier</span></div>
                      <div className="lp-item"><span>Complex request</span><span>→ more capable tier</span></div>
                    </div>
                    <small style={{ color: "var(--muted)" }}>Classifies request complexity and selects an available model tier, avoiding an unnecessarily powerful model for the task.</small>
                  </>
                )}
                {tab === "optimize" && (
                  <>
                    <strong>Prompt optimization · illustrative</strong>
                    <div className="lp-list">
                      <div className="lp-item"><span>Before</span><span>Rambling, loosely worded request</span></div>
                      <div className="lp-item"><span>After</span><span>Clear, refined request</span></div>
                    </div>
                    <small style={{ color: "var(--muted)" }}>Cleans up and refines the request while aiming to preserve its intent and constraints.</small>
                  </>
                )}
                {tab === "masking" && (
                  <>
                    <strong>PII &amp; secret masking · illustrative</strong>
                    <div className="lp-list">
                      <div className="lp-item"><span>Email</span><code>[REDACTED]</code><span className="lp-tag">Masked</span></div>
                      <div className="lp-item"><span>Phone number</span><code>[REDACTED]</code><span className="lp-tag">Masked</span></div>
                      <div className="lp-item"><span>API token</span><code>[REDACTED]</code><span className="lp-tag">Masked</span></div>
                    </div>
                    <small style={{ color: "var(--muted)" }}>Redacts detected emails, phone numbers and common API tokens before forwarding. Pattern-based, not comprehensive protection for every kind of personal data.</small>
                  </>
                )}
                {tab === "fluff" && (
                  <>
                    <strong>Conversational fluff removal · illustrative</strong>
                    <div className="lp-list">
                      <div className="lp-item"><span>Before</span><span>&quot;Please summarize this, thanks!&quot;</span></div>
                      <div className="lp-item"><span>After</span><span>&quot;Summarize this&quot;</span></div>
                    </div>
                    <small style={{ color: "var(--muted)" }}>Trims certain courtesy phrases, such as &ldquo;please&rdquo; or &ldquo;thanks&rdquo;, from prompt boundaries.</small>
                  </>
                )}
                {tab === "ambiguity" && (
                  <>
                    <strong>Ambiguity guardrail · illustrative</strong>
                    <div className="lp-list">
                      <div className="lp-item"><span>Request</span><span>&quot;Fix this&quot;</span></div>
                      <div className="lp-item"><span>Relay</span><span>Which file should I fix?</span></div>
                    </div>
                    <small style={{ color: "var(--muted)" }}>Catches certain vague coding requests, like &ldquo;fix this&rdquo; with no filename, and asks for a clearer target.</small>
                  </>
                )}
              </div>
            </div>
          </Reveal>
        </section>

        <section className="lp-section">
          <Reveal>
            <div className="lp-stats">
              <div className="lp-stat"><Counter to={2} /><small>supported API formats</small></div>
              <div className="lp-stat"><Counter to={5} /><small>provider integrations</small></div>
              <div className="lp-stat"><Counter to={10} /><small>active keys on a new account</small></div>
              <div className="lp-stat"><Counter to={30} /><small>default requests per minute per key</small></div>
            </div>
          </Reveal>
        </section>

        <Reveal>
          <section className="lp-final">
            <h2>Ready to see your requests?</h2>
            <p>Create an account and send your first request today.</p>
            <div className="lp-cta">
              <Link className="primary-button lp-big" href="/login?mode=sign-up">Get started →</Link>
              <Link className="secondary-button lp-big" href="/login">Sign in</Link>
            </div>
          </section>
        </Reveal>

        <footer className="lp-footer">
          <Link className="brand" href="/"><span className="brand-mark">r</span><span className="brand-name">relay<span>.</span></span></Link>
          <span>AI gateway analytics and account tools.</span>
        </footer>
      </div>
    </main>
  );
}
