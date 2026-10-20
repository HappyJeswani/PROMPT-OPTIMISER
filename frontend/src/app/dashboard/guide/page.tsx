"use client";

import { useState } from "react";
import Link from "next/link";
import { API_BASE } from "../../../lib/account-session";
import {
  LANGUAGE_LABELS,
  SNIPPET_LANGUAGES,
  SNIPPET_PROVIDERS,
  buildSnippet,
  type SnippetLanguage,
  type SnippetProvider,
} from "../../../lib/snippets";

export default function GuidePage() {
  const [language, setLanguage] = useState<SnippetLanguage>("curl");
  const [provider, setProvider] = useState<SnippetProvider>("anthropic");
  const [notice, setNotice] = useState("");
  const snippet = buildSnippet(language, provider, API_BASE);

  async function copy() {
    try {
      await navigator.clipboard.writeText(snippet);
      setNotice("Copied. Paste it into your terminal after filling in your two keys.");
    } catch {
      setNotice("Clipboard access failed. Select the code and copy it manually.");
    }
  }

  return <section className="page-section">
    <div className="page-heading"><div className="eyebrow">GET STARTED</div><h1>Quick-start guide</h1><p>Go from sign-up to your first optimized request in about five minutes.</p></div>

    <section className="account-panel">
      <div className="account-panel-heading"><div><div className="eyebrow">HOW IT WORKS</div><h2>Relay sits between your app and the AI provider</h2></div></div>
      <p className="account-muted">Your app sends a chat request to Relay. Relay masks recognized secret patterns, cleans up and analyzes the prompt with Groq, selects a model, forwards the refined request to the model provider with <strong>your own provider key</strong>, and returns the answer. You use two keys: a <strong>Relay key</strong> (identifies your account and spends prepaid credit) and a <strong>provider key</strong> (from Anthropic, OpenAI, Gemini, DeepSeek or Groq).</p>
    </section>

    <section className="account-panel">
      <div className="account-panel-heading"><div><div className="eyebrow">DATA &amp; PRIVACY</div><h2>Know where request data goes</h2></div></div>
      <ul className="account-muted" style={{ lineHeight: 1.8, paddingLeft: "1.25rem" }}>
        <li>Prompt text is sent to Groq for analysis/refinement and then the refined request is sent to your selected model provider. Each provider has its own data-handling terms.</li>
        <li>Relay stores account, usage and billing metadata, not request or model-response bodies in its usage tables. Provider keys are used for the request and are not saved in Relay&apos;s application database. Dashboard feedback messages are stored.</li>
        <li>Secret masking catches recognized patterns only; it is not complete data-loss prevention. Do not send confidential or regulated information unless your organization has reviewed and approved the data flow.</li>
        <li>If a successful provider response omits token usage, the related wallet reservation remains pending. Relay does not automatically reconcile that hold yet.</li>
      </ul>
      <p className="account-muted">For a shareable current-state architecture and readiness overview, see <code>ARCHITECTURE.md</code> in the project repository.</p>
    </section>

    <section className="account-panel">
      <div className="account-panel-heading"><div><div className="eyebrow">STEPS</div><h2>Five steps</h2></div></div>
      <ol className="account-muted" style={{ lineHeight: 1.8, paddingLeft: "1.25rem" }}>
        <li><strong>Create a Relay key.</strong> Open <Link href="/dashboard/keys">API keys</Link>, create a key and copy it immediately. It is shown only once.</li>
        <li><strong>Add credit.</strong> Open <Link href="/dashboard/billing">Billing</Link> and buy prepaid credit. Requests are blocked at $0 and there is no overage billing.</li>
        <li><strong>Get a provider key.</strong> Create an API key with Anthropic, Groq, OpenAI, Gemini or DeepSeek.</li>
        <li><strong>Store both keys as environment variables.</strong> Use <code>RELAY_API_KEY</code> and <code>PROVIDER_API_KEY</code>. Never put them in browser code, screenshots or a public repository.</li>
        <li><strong>Send a request</strong> using the generator below, then check <Link href="/dashboard/analytics">Analytics</Link> to see usage and estimated charges.</li>
      </ol>
    </section>

    <section className="account-panel quickstart-panel">
      <div className="account-panel-heading"><div><div className="eyebrow">COPY &amp; PASTE</div><h2>Code generator</h2></div><button className="secondary-button" type="button" onClick={() => void copy()}>Copy code</button></div>
      <div className="billing-form">
        <label>Language<select value={language} onChange={(event) => setLanguage(event.target.value as SnippetLanguage)}>{SNIPPET_LANGUAGES.map((item) => <option key={item} value={item}>{LANGUAGE_LABELS[item]}</option>)}</select></label>
        <label>Provider<select value={provider} onChange={(event) => setProvider(event.target.value as SnippetProvider)}>{SNIPPET_PROVIDERS.map((item) => <option key={item} value={item}>{item}</option>)}</select></label>
      </div>
      <pre className="quickstart-code"><code>{snippet}</code></pre>
      {notice && <p className="account-success" role="status">{notice}</p>}
    </section>

    <section className="account-panel">
      <div className="account-panel-heading"><div><div className="eyebrow">HEADERS</div><h2>Reference</h2></div></div>
      <div className="table-scroll"><table className="data-table"><thead><tr><th>Header</th><th>Value</th></tr></thead><tbody>
        <tr><td><code>x-api-key</code></td><td>Your Relay gateway key</td></tr>
        <tr><td><code>x-provider</code></td><td>anthropic, openai, gemini, deepseek or groq</td></tr>
        <tr><td><code>x-provider-api-key</code></td><td>Your key from that provider</td></tr>
      </tbody></table></div>
      <p className="account-muted"><code>POST {API_BASE}/v1/messages</code> accepts Anthropic Messages requests. <code>POST {API_BASE}/v1/chat/completions</code> accepts OpenAI Chat Completions-format requests for OpenAI, Gemini, DeepSeek and Groq. Gemini&apos;s native <code>generateContent</code> and <code>streamGenerateContent</code> routes are supported for text requests. The requested model is routed by Relay and may be changed. <code>GET {API_BASE}/v1/models?provider=...</code> discovers models for a provider key. There is no <code>/v1/messages/completions</code> endpoint.</p>
    </section>

    <section className="account-panel">
      <div className="account-panel-heading"><div><div className="eyebrow">GOOGLE GEN AI SDK</div><h2>Native Gemini integration (Python)</h2></div></div>
      <p className="account-muted">Google&apos;s <code>google-genai</code> Python SDK documents custom base URLs only with <code>enterprise=True</code>, which requires a Google Cloud project, location and Application Default Credentials. The Gemini API key still goes to Relay as <code>x-provider-api-key</code>. If you only have a Gemini Developer API key and no Google Cloud credentials, use the native HTTP route or select Gemini in the code generator instead. The adapter supports text, temperature, top-P, output limits, stop sequences and streaming; top-K, tools, images/audio/video, safety settings and structured output are not supported.</p>
      <pre className="quickstart-code"><code>{`# pip install google-genai
import os
from google import genai
from google.genai import types

client = genai.Client(
    enterprise=True,
    project=os.environ["GOOGLE_CLOUD_PROJECT"],
    location=os.environ["GOOGLE_CLOUD_LOCATION"],
    http_options=types.HttpOptions(
        base_url="${API_BASE}",
        headers={
            "x-api-key": os.environ["RELAY_API_KEY"],
            "x-provider-api-key": os.environ["GEMINI_API_KEY"],
        },
    ),
)
response = client.models.generate_content(
    model="gemini-2.5-flash",
    contents="Explain what an AI gateway does in two sentences.",
)
print(response.text)`}</code></pre>
      <p className="account-muted">See <a href="https://googleapis.github.io/python-genai/#custom-base-url" target="_blank" rel="noreferrer">Google&apos;s custom base URL documentation</a> for the SDK limitation and setup requirements.</p>
    </section>

    <section className="account-panel">
      <div className="account-panel-heading"><div><div className="eyebrow">TROUBLESHOOTING</div><h2>Common errors</h2></div></div>
      <ul className="account-muted" style={{ lineHeight: 1.8, paddingLeft: "1.25rem" }}>
        <li><strong>401</strong>: the Relay key is missing, mistyped or revoked.</li>
        <li><strong>400</strong>: <code>x-provider</code> or <code>x-provider-api-key</code> is missing, or the JSON body is invalid.</li>
        <li><strong>402</strong>: insufficient prepaid credit. Add credit on the Billing page.</li>
        <li><strong>413</strong>: the request body is larger than 2 MB.</li>
        <li><strong>429</strong>: too many requests. Wait for the <code>Retry-After</code> seconds and retry.</li>
        <li><strong>503</strong>: a provider catalog or other service is unavailable. When prompt optimization is unavailable, Relay instead forwards the original prompt using fallback model routing.</li>
        <li><strong>Optimizer bypass</strong>: inspect <code>X-Gateway-Optimizer-Status</code> and <code>X-Gateway-Notice</code>. Eligible plain-text replies include a notice; tool calls and structured-output replies are left unchanged.</li>
      </ul>
    </section>
  </section>;
}
