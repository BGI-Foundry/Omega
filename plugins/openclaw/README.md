# OpenClaw plugin

Adds the `delegate-task-to-openclaw-agent` tool, which hands a self-contained
task to an agent running on an external [OpenClaw](https://docs.openclaw.ai)
Gateway and reports its reply.

Each delegation runs in its own OpenClaw session: the
[OpenResponses HTTP API](https://docs.openclaw.ai/gateway/openresponses-http-api)
is stateless per request and generates a fresh session key for every call, so
delegated tasks never inherit context from each other.

Delegation is **asynchronous**. A Gateway turn can take minutes while the agent
loop is single-threaded, so the tool hands the task to a worker thread and
returns straight away; the agent keeps answering messages and running other
tools meanwhile. The reply is appended to the agent's history on a later
iteration - see [Tool result](#tool-result).

## Configure the OpenClaw side

### 1. Enable the OpenResponses endpoint

The endpoint is **disabled by default** and must be turned on:

```bash
# Docker install, from the OpenClaw repository root
docker compose run --rm openclaw-cli config set --batch-json \
  '[{"path":"gateway.http.endpoints.responses.enabled","value":true}]'
docker compose restart openclaw-gateway

# Native install
openclaw config set --batch-json \
  '[{"path":"gateway.http.endpoints.responses.enabled","value":true}]'
```

It is served on the Gateway's own port (`18789` by default), alongside the
WebSocket surface.

> **Why HTTP and not the Gateway WebSocket protocol?**
> On the WebSocket path a client that presents only a shared token, without a
> paired device identity, has its requested scopes cleared to an empty set, and
> every call then fails with `missing scope: operator.write (MISSING_SCOPE)`.
> Shared-secret bearer auth on the HTTP surfaces keeps the full default
> operator scope set, so no device keypair or pairing approval is needed.

### 2. Have an agent to delegate to

The target agent must exist in `openclaw.json` under `agents.entries`. The
default install provides `main`. The run uses whatever model that agent is
configured with - the plugin never overrides it.

### 3. Get the Gateway token

Token auth is the default (`gateway.auth.mode: "token"`). The value lives in
the Gateway's `.env` as `OPENCLAW_GATEWAY_TOKEN`.

## Configure the Omega side

`config/config.yaml`:

```yaml
openClawEnabled: enabled
openClawURL: "http://127.0.0.1:18789"
openClawAgent: "main"
```

`config/plugins.yaml`:

```yaml
- name: openclaw
  loader: metta
  location: "{REPO}/plugins/openclaw"
```

### The token never reaches the agent process

Unlike a bare Python deployment, the Docker image never lets the agent
process hold the Gateway token. `OMEGA_OPENCLAW_TOKEN` must still be
passed through the environment, never through config files:

```bash
docker run ... -e OMEGA_OPENCLAW_TOKEN="<token>" openclaw_url="<gateway URL>" ...
```

(with `scripts/omega`: `OMEGA_OPENCLAW_TOKEN=<token> ./scripts/omega start -g "<gateway URL>" ...`)

but the local Nginx proxy (`proxy/nginx.conf.template`, `location /openclaw/`)
reads it *before* the agent's environment is scrubbed (see `entrypoint.sh`)
and injects the `Authorization` header itself. The plugin then always talks
to `http://localhost:8080/openclaw/...` - it never sees the raw token, the
same way the built-in LLM providers never see `ANTHROPIC_API_KEY` /
`OPENAI_API_KEY` / etc. The real Gateway address you pass to `openclaw_url=`
(or `-g`) is what Nginx forwards to; `openClawURL` in `config.yaml` becomes a
plain fallback, used only when `GATEWAY_URL` isn't set (i.e. running the
Python code directly, outside this Docker image) - keep it pointed at the
same Gateway for that case to keep working.

### Choosing the Gateway URL

Use the final HTTPS base URL, for example `https://openclaw.example.com`.
Leave credentials, query parameters and fragments out of the URL.
Both the direct client and the Docker proxy verify the gateway certificate.
Nginx uses the container's system CA bundle. A failed TLS check stops the
request. The plugin does not follow redirects.

By default, HTTP is allowed only for `localhost` and loopback IP addresses
such as `127.0.0.1` and `[::1]`. In Docker, loopback refers to the container.
The host bridge, `host.docker.internal` and other containers require HTTPS
by default. For a gateway outside loopback, also check `gateway.bind`.

For a trusted test network that requires HTTP, set
`OMEGA_OPENCLAW_ALLOW_INSECURE_HTTP=1` for that launch only. This exposes the
bearer token and task in plaintext on that network. HTTPS verification stays
enabled. With `docker run`, pass the setting via `-e`. The following example
uses the launcher with a gateway on the Docker host.

```bash
# Set OMEGA_OPENCLAW_TOKEN in the environment first.
OMEGA_OPENCLAW_ALLOW_INSECURE_HTTP=1 ./scripts/omega start -g http://host.docker.internal:18789
```

The direct client also accepts legacy `wss://` and `ws://` URLs as HTTPS and
HTTP respectively. The same policy applies to these URLs and to a custom
`GATEWAY_URL` proxy. Use HTTP or HTTPS for `openclaw_url=` and `-g`.

## Verify

```bash
# Gateway is up
curl -fsS http://127.0.0.1:18789/healthz

# Endpoint is enabled and the token is accepted (404 = still disabled)
curl -sS http://127.0.0.1:18789/v1/responses \
  -H "Authorization: Bearer $OPENCLAW_GATEWAY_TOKEN" \
  -H 'Content-Type: application/json' \
  -H 'x-openclaw-agent-id: main' \
  -d '{"model":"openclaw","input":"Reply with exactly: PONG"}'
```

On Omega startup the `openclaw-plugin` logger should print
`OpenClaw integration is enabled`, and the agent should offer the
`delegate-task-to-openclaw-agent` tool.

## Tool result

The result arrives in two stages.

**1. Immediately** the tool returns an acceptance envelope, which the agent
sees on its next iteration:

```json
{"status": "accepted", "id": "oc-1", "task": "first 80 characters of the task"}
```

Two cases are rejected up front instead, without contacting the Gateway -
`invalid_input` for an empty message, `busy` when `MAX_IN_FLIGHT` delegations
are already running:

```json
{"status": "error", "type": "invalid_input", "message": "message is empty"}
```

**2. Once the Gateway answers**, the worker's record is picked up on the next
loop iteration and appended to the agent's history as a single line:

```
OPENCLAW_RESULT id=oc-1 status=ok responseId=resp_... task=<echo> reply=<reply>
```

Failures land the same way, carrying the reason instead of a reply:

```
OPENCLAW_RESULT id=oc-1 status=error task=<echo> reply=HTTP 401: Unauthorized (unauthorized)
```

The `id` and `task` echo let the agent match a record to the task it asked for,
so out-of-order arrivals are unambiguous. History is used rather than a prompt
extension because it also holds results that arrive while the agent is idle,
and it survives a restart.

Two consequences worth knowing:

- Results are **not** delivered instantly. A record that lands while the agent
  is idle waits for the next wake-up (`wakeupInterval`) or the next user
  message.
- Delegations still in flight are **lost if the container restarts** - the
  worker threads die with the process and no record is ever produced.

`reply` is truncated to `MAX_REPLY_CHARS` so that one large answer cannot evict
the rest of the history window (`maxHistory`).

## Troubleshooting

| Error | Cause |
| --- | --- |
| `HTTP 404` | `gateway.http.endpoints.responses.enabled` is not set, or the Gateway was not restarted after setting it |
| `HTTP 401: Unauthorized` | `OMEGA_OPENCLAW_TOKEN` is empty or does not match `OPENCLAW_GATEWAY_TOKEN` |
| `HTTP 400: Unknown agent '<id>'` | `openClawAgent` does not exist in `agents.entries` |
| `Cannot reach OpenClaw Gateway` | Wrong `openClawURL`, or the Gateway is bound to loopback only |
| `HTTP 502` through Nginx | Check gateway connectivity and the proxy logs for certificate trust or hostname errors |
| `missing scope ... (MISSING_SCOPE)` | The request went to the WebSocket surface instead of `/v1/responses` |
| `HTTP 504` | The Gateway took longer than the proxy's `proxy_read_timeout` to answer |
| `busy` and no delegation starts | `MAX_IN_FLIGHT` tasks are still running; they clear as the Gateway answers |
| No `OPENCLAW_RESULT` ever appears | The container restarted mid-flight, or the plugin's heartbeat listener was not registered - check that the `openclaw-plugin` logger printed `OpenClaw integration is enabled` on startup |

These errors surface in the `OPENCLAW_RESULT` history line, since the tool
returns before the Gateway answers.

A Gateway that is still booting answers `503`; the worker retries such a
response up to `STARTUP_RETRY_ATTEMPTS` times before giving up. The retry runs
on the worker thread, so it does not stall the agent.
