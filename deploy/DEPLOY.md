# Deployment

The app is four cooperating processes started by `web.sh`:

| Process | Port (localhost) | Role |
|---|---|---|
| MCP pricing server | 8004 | price / margin / nomenclature tools |
| Agent: analyst | 8001 | reads the input, extracts the project (A2A) |
| Agent: document_factory | 8002 | builds the estimate + client documents (A2A) |
| Agent: profitability | 8003 | margin verdict (A2A) |
| Web app | 8080 (or `$PORT`) | UI + orchestration, itself an A2A client |

Only the web app is exposed publicly; the agents and MCP server stay bound to `127.0.0.1`.

## Run locally

```bash
python3.11 -m venv .venv
.venv/bin/pip install -r requirements.txt

# Keyless run — deterministic mock, spends no tokens, exercises the full pipeline:
CAPSTONE_MOCK=1 ./web.sh            # → http://localhost:8080

# Real run — put your Anthropic key in .env (see .env.example):
./web.sh
```

`run_all.sh` runs the same pipeline once from the CLI (also honours `CAPSTONE_MOCK=1`).

## Server (systemd + Caddy)

```bash
# 1. Copy the code to /opt/chance-electro and build the venv there.
# 2. Put the real key in /opt/chance-electro/.env (chmod 600) — or set
#    CAPSTONE_MOCK=1 in the unit for a keyless public demo.
sudo cp deploy/kaggle-capstone.service /etc/systemd/system/chance-electro.service
sudo systemctl daemon-reload && sudo systemctl enable --now chance-electro.service

# 3. Front it with Caddy (automatic HTTPS). See deploy/Caddyfile.example.
sudo systemctl reload caddy
```

The shipped unit pins `PORT=8095` and the example Caddyfile proxies to that port — if you
pick a different one, change both together (locally `web.sh` defaults to 8080).

## Security note

The live LLM key lives only in `.env` (git-ignored, `chmod 600`) — never in code or in
the systemd unit. If you expose the demo publicly **without** basic auth, set a hard
spend limit on the key in the Anthropic Console, or run with `CAPSTONE_MOCK=1`.
