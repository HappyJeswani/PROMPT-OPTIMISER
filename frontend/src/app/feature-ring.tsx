"use client";

import { useEffect, useRef, useState, type CSSProperties, type KeyboardEvent, type MouseEvent } from "react";
import "./feature-ring.css";

type Part = { t: string; k?: "hit" | "red" | "new" | "warn" };
type Feature = {
  name: string;
  title: string;
  note: string;
  before: Part[];
  after: Part[];
  verdict: string;
};

const FEATURES: Feature[] = [
  {
    name: "Mask",
    title: "PII & secret masking",
    note: "Redacts detected emails, phone numbers and common API tokens before forwarding. Pattern-based, not comprehensive protection for every kind of personal data.",
    before: [
      { t: "Debug my login. Email me at " },
      { t: "jo@acme.com", k: "hit" },
      { t: " or call " },
      { t: "+91 98765 43210", k: "hit" },
      { t: ". Key: " },
      { t: "sk-ant-api03-abc123xyz", k: "hit" },
    ],
    after: [
      { t: "Debug my login. Email me at " },
      { t: "[REDACTED]", k: "red" },
      { t: " or call " },
      { t: "[REDACTED]", k: "red" },
      { t: ". Key: " },
      { t: "[REDACTED]", k: "red" },
    ],
    verdict: "3 items redacted before forwarding",
  },
  {
    name: "Trim",
    title: "Fluff removal",
    note: "Trims certain courtesy phrases, such as \u201cplease\u201d or \u201cthanks\u201d, from prompt boundaries.",
    before: [
      { t: "Hi there!", k: "hit" },
      { t: " " },
      { t: "Could you please", k: "hit" },
      { t: " summarize this article? " },
      { t: "Thanks!", k: "hit" },
    ],
    after: [{ t: "summarize this article?", k: "new" }],
    verdict: "3 filler phrases trimmed",
  },
  {
    name: "Guard",
    title: "Ambiguity guardrail",
    note: "Catches certain vague coding requests, like \u201cfix this\u201d with no filename, and asks for a clearer target.",
    before: [{ t: "fix this", k: "hit" }],
    after: [
      { t: "Gateway Clarification Required", k: "warn" },
      { t: "\nYour request contains a vague command without a target file or function. Please specify which file or snippet to modify." },
    ],
    verdict: "Stopped early \u00b7 nothing sent upstream",
  },
  {
    name: "Refine",
    title: "Prompt optimization",
    note: "Cleans up and refines the request while aiming to preserve its intent and constraints.",
    before: [{ t: "i have a python script thats super slow reading big csv files how do i make it faster??", k: "hit" }],
    after: [{ t: "How can I speed up a Python script that reads large CSV files?", k: "new" }],
    verdict: "Wording tightened \u00b7 intent kept (example output)",
  },
  {
    name: "Route",
    title: "Automatic model routing",
    note: "Classifies request complexity and selects an available model tier, avoiding an unnecessarily powerful model for the task.",
    before: [
      { t: "\u201cWhat\u2019s the capital of France?\u201d" },
      { t: "\n\n" },
      { t: "\u201cDesign a fault-tolerant, multi-region database architecture.\u201d" },
    ],
    after: [
      { t: "Simple  \u2192 " },
      { t: "lighter tier", k: "new" },
      { t: "\n\n" },
      { t: "Complex \u2192 " },
      { t: "more capable tier", k: "new" },
    ],
    verdict: "Model sized to the task",
  },
];

const N = FEATURES.length;
const mod = (v: number) => ((v % N) + N) % N;

function Parts({ parts }: { parts: Part[] }) {
  return (
    <p className="fr-text">
      {parts.map((p, i) => <span key={i} className={p.k ? `k-${p.k}` : undefined}>{p.t}</span>)}
    </p>
  );
}

export default function FeatureRing() {
  const [rot, setRot] = useState(0);
  const [flipped, setFlipped] = useState(false);
  const [paused, setPaused] = useState(false);
  const [tilt, setTilt] = useState({ x: 0, y: 0 });
  const swipeX = useRef(0);
  const idx = mod(rot);

  useEffect(() => {
    const timer = setTimeout(() => setFlipped(true), 1900);
    return () => clearTimeout(timer);
  }, [rot]);

  useEffect(() => {
    if (paused || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const timer = setTimeout(() => {
      setFlipped(false);
      setRot((v) => v + 1);
    }, 7500);
    return () => clearTimeout(timer);
  }, [rot, paused]);

  const go = (target: number) => {
    let d = mod(target - idx);
    if (d > N / 2) d -= N;
    setFlipped(false);
    setRot((v) => v + d);
  };

  const onMove = (e: MouseEvent<HTMLDivElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    setTilt({
      x: ((e.clientX - r.left) / r.width - 0.5) * 10,
      y: ((e.clientY - r.top) / r.height - 0.5) * -6,
    });
  };

  const onKey = (e: KeyboardEvent<HTMLDivElement>) => {
    if (e.key === "ArrowRight") {
      setFlipped(false);
      setRot((v) => v + 1);
    }
    if (e.key === "ArrowLeft") {
      setFlipped(false);
      setRot((v) => v - 1);
    }
  };

  const active = FEATURES[idx];

  return (
    <div className="fr">
      <div
        className="fr-stage"
        tabIndex={0}
        aria-label="Relay features, use left and right arrow keys to browse"
        onMouseEnter={() => setPaused(true)}
        onMouseLeave={() => { setPaused(false); setTilt({ x: 0, y: 0 }); }}
        onMouseMove={onMove}
        onTouchStart={(e) => { swipeX.current = e.touches[0].clientX; }}
        onTouchEnd={(e) => {
          const dx = e.changedTouches[0].clientX - swipeX.current;
          if (Math.abs(dx) > 40) setRot((v) => v + (dx < 0 ? 1 : -1));
        }}
        onKeyDown={onKey}
      >
        <div className="fr-floor" />
        <div className="fr-tilt" style={{ transform: `rotateX(${tilt.y}deg) rotateY(${tilt.x}deg)` }}>
          {FEATURES.map((f, k) => {
            const m = mod(k - idx);
            const d = m > N / 2 ? m - N : m;
            const front = d === 0;
            const style: CSSProperties = {
              transform: `translateX(calc(var(--dx) * ${d})) translateZ(${-Math.abs(d) * 150}px) rotateY(${-d * 32}deg)`,
            };
            return (
              <div
                key={f.name}
                className={`fr-card pos-${Math.abs(d)}`}
                style={style}
                aria-hidden={!front}
                onClick={() => (front ? setFlipped((v) => !v) : go(k))}
              >
                <div className={`fr-flip ${front && flipped ? "on" : ""}`}>
                  <div className="fr-face">
                    <div className="fr-head"><span className="fr-n">0{k + 1}</span><span>{f.name}</span><b>BEFORE</b></div>
                    <h4>{f.title}</h4>
                    <Parts parts={f.before} />
                    <small>click to flip &rarr;</small>
                  </div>
                  <div className="fr-face back">
                    <div className="fr-head"><span className="fr-n">0{k + 1}</span><span>{f.name}</span><b>AFTER</b></div>
                    <h4>{f.title}</h4>
                    <Parts parts={f.after} />
                    <small>&#10003; {f.verdict}</small>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
        <button className="fr-arrow fr-prev" aria-label="Previous feature" onClick={() => setRot((v) => v - 1)}>&lsaquo;</button>
        <button className="fr-arrow fr-next" aria-label="Next feature" onClick={() => setRot((v) => v + 1)}>&rsaquo;</button>
      </div>

      <div className="fr-nav">
        <div className="fr-pills">
          {FEATURES.map((f, k) => (
            <button key={f.name} className={k === idx ? "on" : ""} onClick={() => go(k)}>
              <i>0{k + 1}</i>{f.name}
            </button>
          ))}
        </div>
      </div>

      <div className="fr-note" key={idx}>
        <strong>{active.title}</strong>
        <span>{active.note}</span>
        <small>Sample prompts for illustration, not real requests.</small>
      </div>
    </div>
  );
}
