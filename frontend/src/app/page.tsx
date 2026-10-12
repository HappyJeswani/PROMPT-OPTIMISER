"use client";

import Link from "next/link";
import { useEffect, useRef, useState, type ReactNode } from "react";
import "./landing.css";

const MODELS = ["OpenAI model", "Anthropic model", "Gemini model", "DeepSeek model", "Groq model"];
type Row = { id: number; model: string; ms: number; cost: string };

type Seg = { t: string; k?: "red" | "gone" | "new" };
type Step = { segs: Seg[]; status: string };
type Scenario = { label: string; steps: Step[]; result: { tone: "ok" | "stop"; text: string } };

const STAGES = [
  { name: "Mask", title: "PII & secret masking", note: "Redacts detected emails, phone numbers and common API tokens before forwarding. Pattern-based, not comprehensive protection for every kind of personal data." },
  { name: "Trim", title: "Fluff removal", note: "Trims certain courtesy phrases, such as \u201cplease\u201d or \u201cthanks\u201d, from prompt boundaries." },
  { name: "Guard", title: "Ambiguity guardrail", note: "Catches certain vague coding requests, like \u201cfix this\u201d with no filename, and asks for a clearer target." },
  { name: "Refine", title: "Prompt optimization", note: "Cleans up and refines the request while aiming to preserve its intent and constraints." },
  { name: "Route", title: "Automatic model routing", note: "Classifies request complexity and selects an available model tier, avoiding an unnecessarily powerful model for the task." },
];

const BODY = "write a Python function to sort a list of dicts by a nested key.";
const KEY_LINE = " My key is ";

const SCENARIOS: Scenario[] = [
  {
    label: "Chatty coding prompt",
    result: { tone: "ok", text: "Forwarded \u2192 lighter model tier" },
    steps: [
      { status: "Incoming prompt", segs: [{ t: `Hi! Can you please ${BODY}${KEY_LINE}sk-ant-api03-abc123xyz. Thanks!` }] },
      { status: "Found 1 API token \u2192 masked", segs: [{ t: `Hi! Can you please ${BODY}${KEY_LINE}` }, { t: "[REDACTED]", k: "red" }, { t: ". Thanks!" }] },
      { status: "Removed the greeting, \u201ccan you please\u201d and \u201cthanks\u201d", segs: [{ t: "Hi! Can you please ", k: "gone" }, { t: `${BODY}${KEY_LINE}` }, { t: "[REDACTED]", k: "red" }, { t: ".", }, { t: " Thanks!", k: "gone" }] },
      { status: "Specific enough \u2014 passes the guardrail", segs: [{ t: `${BODY}${KEY_LINE}` }, { t: "[REDACTED]", k: "red" }, { t: "." }] },
      { status: "Request tightened, intent preserved", segs: [{ t: "Write a Python function that sorts a list of dicts by a nested key.", k: "new" }, { t: `${KEY_LINE}` }, { t: "[REDACTED]", k: "red" }, { t: "." }] },
      { status: "Simple coding task \u2192 routed to a lighter tier", segs: [{ t: "Write a Python function that sorts a list of dicts by a nested key." }, { t: `${KEY_LINE}` }, { t: "[REDACTED]", k: "red" }, { t: "." }] },
    ],
  },
  {
    label: "Vague request",
    result: { tone: "stop", text: "Gateway Clarification Required \u2014 which file or snippet should be changed? Nothing was sent upstream." },
    steps: [
      { status: "Incoming prompt", segs: [{ t: "Please fix this." }] },
      { status: "Nothing sensitive found", segs: [{ t: "Please fix this." }] },
      { status: "Removed the leading \u201cplease\u201d", segs: [{ t: "Please ", k: "gone" }, { t: "fix this." }] },
      { status: "Vague command with no target file \u2192 stopped here", segs: [{ t: "fix this." }] },
    ],
  },
];

function Pipeline() {
  const [si, setSi] = useState(0);
  const [step, setStep] = useState(0);
  const [paused, setPaused] = useState(false);
  const scenario = SCENARIOS[si];
  const last = scenario.steps.length - 1;

  useEffect(() => {
    if (paused) return;
    const timer = setTimeout(() => {
      if (step < last) setStep(step + 1);
      else {
        setSi((si + 1) % SCENARIOS.length);
        setStep(0);
      }
    }, step === last ? 4200 : step === 0 ? 1800 : 2000);
    return () => clearTimeout(timer);
  }, [step, si, last, paused]);

  const active = step - 1;
  const stage = STAGES[Math.max(active, 0)];
  const current = scenario.steps[step];

  return (
    <div className="lp-pipe" onMouseEnter={() => setPaused(true)} onMouseLeave={() => setPaused(false)}>
      <div className="lp-scn" role="tablist" aria-label="Example prompts">
        {SCENARIOS.map((s, i) => (
          <button key={s.label} role="tab" aria-selected={i === si} className={i === si ? "on" : ""} onClick={() => { setSi(i); setStep(0); }}>{s.label}</button>
        ))}
      </div>

      <div className="lp-rail">
        {STAGES.map((s, i) => {
          const skipped = i > last - 1;
          const state = skipped ? "skip" : i < active ? "done" : i === active ? "now" : "";
          return (
            <button key={s.name} className={`lp-node ${state}`} disabled={skipped} onClick={() => setStep(i + 1)} aria-label={s.title}>
              <i>{i + 1}</i><span>{s.name}</span>
            </button>
          );
        })}
        <div className="lp-rail-fill" style={{ width: `${Math.min(Math.max(active, 0), STAGES.length - 1) / (STAGES.length - 1) * 100}%`, opacity: active < 0 ? 0 : 1 }} />
      </div>

      <div className="lp-prompt">
        <div className="lp-prompt-bar"><b /><b /><b /><span>live demo · sample prompt · not a real request</span></div>
        <p key={`${si}-${step}`} className="lp-prompt-text">
          {current.segs.map((seg, i) => <span key={i} className={seg.k ? `s-${seg.k}` : undefined}>{seg.t}</span>)}
        </p>
        <div className="lp-prompt-status"><i className={step === last ? scenario.result.tone : ""} />{current.status}</div>
        <div className={`lp-result ${step === last ? `on ${scenario.result.tone}` : ""}`}>{scenario.result.text}</div>
      </div>

      <div className="lp-note" key={`n-${stage.name}-${active}`}>
        <strong>{active < 0 ? "Every request passes through five stages" : stage.title}</strong>
        <span>{active < 0 ? "Watch a prompt travel through Relay, or hover to pause and click a stage." : stage.note}</span>
      </div>
    </div>
  );
}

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
            <Pipeline />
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
