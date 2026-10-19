export const SNIPPET_PROVIDERS = ["anthropic", "groq", "openai", "gemini", "deepseek"] as const;
export type SnippetProvider = (typeof SNIPPET_PROVIDERS)[number];
export const SNIPPET_LANGUAGES = ["curl", "python", "node", "powershell"] as const;
export type SnippetLanguage = (typeof SNIPPET_LANGUAGES)[number];

export const LANGUAGE_LABELS: Record<SnippetLanguage, string> = {
  curl: "curl",
  python: "Python",
  node: "Node.js",
  powershell: "PowerShell",
};

const PROMPT = "Explain what an AI gateway does in two sentences.";

function buildAnthropicSnippet(language: SnippetLanguage, apiBase: string): string {
  const url = `${apiBase}/v1/messages`;
  switch (language) {
    case "curl":
      return `export RELAY_API_KEY="<your Relay gateway key>"
export PROVIDER_API_KEY="<your anthropic API key>"

curl ${url} \\
  -H "x-api-key: $RELAY_API_KEY" \\
  -H "x-provider: anthropic" \\
  -H "x-provider-api-key: $PROVIDER_API_KEY" \\
  -H "Content-Type: application/json" \\
  -d '{"max_tokens":300,"messages":[{"role":"user","content":"${PROMPT}"}]}'`;
    case "python":
      return `# pip install requests
import os
import requests

response = requests.post(
    "${url}",
    headers={
        "x-api-key": os.environ["RELAY_API_KEY"],
        "x-provider": "anthropic",
        "x-provider-api-key": os.environ["PROVIDER_API_KEY"],
    },
    json={"max_tokens": 300, "messages": [{"role": "user", "content": "${PROMPT}"}]},
    timeout=60,
)
response.raise_for_status()
print(response.json()["content"][0]["text"])`;
    case "node":
      return `// Node 18+ (built-in fetch)
const response = await fetch("${url}", {
  method: "POST",
  headers: {
    "x-api-key": process.env.RELAY_API_KEY,
    "x-provider": "anthropic",
    "x-provider-api-key": process.env.PROVIDER_API_KEY,
    "Content-Type": "application/json",
  },
  body: JSON.stringify({
    max_tokens: 300,
    messages: [{ role: "user", content: "${PROMPT}" }],
  }),
});
if (!response.ok) throw new Error(\`Relay error \${response.status}\`);
const data = await response.json();
console.log(data.content[0].text);`;
    case "powershell":
      return `$env:RELAY_API_KEY = "<your Relay gateway key>"
$env:PROVIDER_API_KEY = "<your anthropic API key>"

$headers = @{
    "x-api-key" = $env:RELAY_API_KEY
    "x-provider" = "anthropic"
    "x-provider-api-key" = $env:PROVIDER_API_KEY
}
$body = @{
    max_tokens = 300
    messages = @(@{ role = "user"; content = "${PROMPT}" })
} | ConvertTo-Json -Depth 8

Invoke-RestMethod -Uri "${url}" -Method Post -Headers $headers -ContentType "application/json" -Body $body`;
  }
}

// Keys are always read from environment variables so secrets never get pasted into source files.
export function buildSnippet(language: SnippetLanguage, provider: SnippetProvider, apiBase: string): string {
  if (provider === "anthropic") return buildAnthropicSnippet(language, apiBase);
  const url = `${apiBase}/v1/chat/completions`;
  switch (language) {
    case "curl":
      return `export RELAY_API_KEY="<your Relay gateway key>"
export PROVIDER_API_KEY="<your ${provider} API key>"

curl ${url} \\
  -H "x-api-key: $RELAY_API_KEY" \\
  -H "x-provider: ${provider}" \\
  -H "x-provider-api-key: $PROVIDER_API_KEY" \\
  -H "Content-Type: application/json" \\
  -d '{"messages":[{"role":"user","content":"${PROMPT}"}]}'`;
    case "python":
      return `# pip install requests
import os
import requests

response = requests.post(
    "${url}",
    headers={
        "x-api-key": os.environ["RELAY_API_KEY"],
        "x-provider": "${provider}",
        "x-provider-api-key": os.environ["PROVIDER_API_KEY"],
    },
    json={"messages": [{"role": "user", "content": "${PROMPT}"}]},
    timeout=60,
)
response.raise_for_status()
print(response.json()["choices"][0]["message"]["content"])`;
    case "node":
      return `// Node 18+ (built-in fetch)
const response = await fetch("${url}", {
  method: "POST",
  headers: {
    "x-api-key": process.env.RELAY_API_KEY,
    "x-provider": "${provider}",
    "x-provider-api-key": process.env.PROVIDER_API_KEY,
    "Content-Type": "application/json",
  },
  body: JSON.stringify({
    messages: [{ role: "user", content: "${PROMPT}" }],
  }),
});
if (!response.ok) throw new Error(\`Relay error \${response.status}\`);
const data = await response.json();
console.log(data.choices[0].message.content);`;
    case "powershell":
      return `$env:RELAY_API_KEY = "<your Relay gateway key>"
$env:PROVIDER_API_KEY = "<your ${provider} API key>"

$headers = @{
    "x-api-key" = $env:RELAY_API_KEY
    "x-provider" = "${provider}"
    "x-provider-api-key" = $env:PROVIDER_API_KEY
}
$body = @{
    messages = @(@{ role = "user"; content = "${PROMPT}" })
} | ConvertTo-Json -Depth 8

Invoke-RestMethod -Uri "${url}" -Method Post -Headers $headers -ContentType "application/json" -Body $body`;
  }
}
