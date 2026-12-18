<div align="center">

# 🔍 Aparece

### See your product page the way AI shopping assistants see it, then fix what they can't read.

[![CI](https://github.com/1n1t6Sh3ll/Aparece/actions/workflows/ci.yml/badge.svg)](https://github.com/1n1t6Sh3ll/Aparece/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue)
![Node 22](https://img.shields.io/badge/node-22-339933)
[![Docker](https://img.shields.io/badge/docker-ghcr.io%2F1n1t6sh3ll%2Faparece-2496ED)](https://github.com/1n1t6Sh3ll/Aparece/pkgs/container/aparece)
[![Built by AI agents](https://img.shields.io/badge/built%20by-an%20army%20of%20AI%20agents-8A2BE2)](#-built-by-an-army-of-agents)

**[Try it live →](https://aparece.fly.dev/)** · [Watch the demo](#-demo) · [Run it in 1 command](#-quick-start) · [How it works](docs/HOW_IT_WORKS.md) · [Security](#-security)

</div>

---

> **Shoppers now ask AI what to buy, and small shops aren't in the answers.**
> We asked 4 AI models **768 real shopping questions**. Uniqlo, Patagonia and Everlane were named again and again.
> **None of the 103 small shirt shops we tested was named. Not once.**

Paste a product link and Aparece will:

1. **Show what machines can actually read** on your page. Every fact comes with the exact text it was read from.
2. **Rank you** against up to 24 comparable products, using a transparent formula with no AI involved.
3. **List the 3 fixes that matter most**, based on what your competitors state and you don't.
4. **Write a better title and description** that is fact-checked sentence by sentence and never invents anything.
5. **Ask GPT and Claude** whether they recommend your product (optional, with spend caps).

You approve everything. Nothing is published for you.

## 🎬 Demo

https://github.com/user-attachments/assets/ff4492f9-08dd-4be1-bd3e-df25adf25a27

## ⚡ Quick start

**Docker (fastest):**

```sh
docker run -p 8000:8000 ghcr.io/1n1t6sh3ll/aparece:latest
```

**From source** (Python 3.12+, Node 22):

```sh
git clone https://github.com/1n1t6Sh3ll/Aparece.git && cd Aparece
./run.sh --skip-tests          # Windows: .\run.ps1 -SkipTests
```

Then open **http://127.0.0.1:8000**. The API docs are at `/docs` and the health check is at `/v1/health`.

<details>
<summary><b>Optional: peer data (needed for ranking and fixes)</b></summary>

Without peer data an audit still works, but it ranks "1 of 1" and lists no fixes. To add it, download the peer file (11,964 shirts, 4.5 MB gzipped, research use):

```sh
gh release download peers-v1 -R 1n1t6Sh3ll/Aparece --pattern peers.jsonl.gz && gunzip peers.jsonl.gz
export PRODUCTLENS_DATA=peers.jsonl
```

The default path is `dataset/output/final/train.jsonl`. The format is in the [dataset spec](docs/DATASET_SPEC.md).
</details>

<details>
<summary><b>Optional: AI features (GPT / Claude)</b></summary>

Copy `.env.example` to `.env` and add `OPENAI_API_KEY` and/or `ANTHROPIC_API_KEY`. Without keys, the free writers run and the paid features are skipped.

Spend is always capped:

| Feature | Per request | Per day | Other |
|---|---|---|---|
| *Compare with AI* | `SHOOTOUT_LIVE_MAX_USD=0.05` | `SHOOTOUT_LIVE_DAILY_USD=1` | |
| *Check now* | `VISIBILITY_LIVE_MAX_USD=0.05` | `VISIBILITY_LIVE_DAILY_USD=1` | 3/min, cached 24 h |

A product costs about one cent. Batch runs require `--max-usd`.
</details>

Every other setting (`MODEL_BACKEND`, `OPTIMIZER_BACKEND`, `MONITOR_ENABLED`, `GOVERNANCE_TOKEN`, `CHAT_TOKEN`, …) is listed in [docs/REFERENCE.md](docs/REFERENCE.md).

> Formerly *ProductLens / powerlens*. Some settings (`PRODUCTLENS_*`) keep the old name.

## ✨ Features

| | |
|---|---|
| 🧾 **Evidence-backed audit** | Every extracted fact links to its source text. Missing facts are marked missing, never guessed. |
| 📊 **Rank + top 3 fixes** | A deterministic formula ranks you among comparable products. |
| ✍️ **Generate Fix** | Writes a title and description from verified facts only. Each sentence is fact-checked. |
| 🥊 **AI comparison** | Your copy vs Aparece vs GPT vs Claude, side by side, on any link. |
| 📡 **Check now** | Asks real AI assistants shopping questions and reports whether you were named. |
| 🔁 **And more** | Monitoring, grounded chat, approvals, webhooks, an EN/ES UI and a Chrome extension. |

## 🧠 How it works

```mermaid
flowchart LR
    U["Link or draft"] --> F["Fetch and read facts<br/>safe_fetch.py, normalize.py"]
    Q["Qwen fills gaps (optional)<br/>model_backend.py"] -.-> V
    F --> V["Verified facts + evidence"]
    P[("Peer dataset<br/>PRODUCTLENS_DATA")] --> M["Match comparable shirts<br/>analysis/peers.py"]
    V --> M --> S["Rank + top 3 fixes (rules)<br/>api/audit_api.py"]
    V --> G["Generate Fix + fact-check<br/>optimizer/"]
    V --> K["Keyword boost, grounded only<br/>benchmark/shootout/boost.py"]
    G --> C["AI comparison, live<br/>benchmark/shootout/live.py"]
    K --> C
    V --> L["Check now: does AI recommend it?<br/>api/visibility_live_api.py"]
    S --> N["Monitor, chat, governance"]
```

**Rules first, AI second.** Rules do the recommendations. Anything an AI writes is checked by rules before you see it.

**The rank formula** (`api/audit_api.py`, no AI):

```
score = 60 × (facts stated / 22) + 20 × (shopper questions answered / 9) + 20 × (schema.org Product + Offer / 2)
```

A page is ranked among up to 24 shirts of the same type, language, audience and sleeve, with a price within 30%. If structured data is unknown for any of them, the weights become 75 / 25. The rank measures how complete a listing is, not AI visibility itself.

<details>
<summary><b>Where the AI lives (and where it doesn't)</b></summary>

| What | Files | AI or rules |
|---|---|---|
| Reading facts | `dataset/collect/normalize.py` | Rules, with evidence |
| Filling empty fields | `api/model_backend.py`, `train/` (QLoRA on Qwen) | **AI**, optional (`MODEL_BACKEND=qwen`) |
| Rank and top 3 fixes | `api/audit_api.py`, `analysis/gaps.py`, `analysis/peers.py` | Rules |
| Title and description writer | `optimizer/fix.py`, `optimizer/llm.py` | **AI** (`OPTIMIZER_BACKEND`, `stub` by default) |
| Fact-check of every sentence | `optimizer/guard.py` | Rules |
| Keyword boost | `benchmark/shootout/boost.py` | Rules, only facts the page proves |
| AI comparison, visibility, Check now | `benchmark/`, `api/visibility_live_api.py` | Calls GPT and Claude, scored with rules |
| Model ranking vs ground truth | `train/api_eval.py`, `train/eval.py` | Every model scored on the same 200 labelled products |
| Chat | `chat/engine.py` | LLM (`CHAT_LLM`, `stub` by default), stored records only |

More detail: [How it works](docs/HOW_IT_WORKS.md) · [Architecture](docs/ARCHITECTURE.md)
</details>

## 📈 Results

**Reading product pages** (200 products from 63 stores; share of filled fields that exactly match the label):

| # | System | Accuracy |
|---|---|---|
| 🥇 | **Aparece Qwen2.5-0.5B, fine-tuned** | **85.8%** |
| 🥈 | Aparece Qwen2.5-1.5B, fine-tuned | 81.2% |
| 🥉 | GPT-4.1 | 27.2% |
| 4 | Claude Sonnet 5.5 (87 of 200 only) | 8.1% |
| 5 | GPT-4o-mini | 6.2% |
| 6 | Qwen2.5-0.5B, no fine-tuning | 4.7% |
| 7 | Claude Haiku 4.5 | 3.7% |

**Copy written for 22 real pages** ([report](benchmark/results/live-real-2026-09-30/report.md), total cost $0.04). Pages that passed the fact-check:

| Aparece | Aparece + GPT-4o-mini | Shop's original | GPT-4o-mini alone | Claude Haiku alone |
|---|---|---|---|---|
| **22/22** | **22/22** | 1/22 | 0/22 | 0/21 |

Aparece's copy won on the description for all 22 pages, on the title for 19 and on the tags for 18.

**Which shops AI names** (4 models, 768 answers): **0 of 103 small shops.** The shops named instead were Uniqlo (174), Patagonia (133), Everlane (131), Nike (109) and H&M (93).

> **Honest caveats:** the reading test uses our own label format, which favours the fine-tuned models, and its run file (`train/runs/comparison.json`) is not committed. The copy-test judges are AI models, and the shopping context is simulated. The samples are small. These numbers check facts and listing quality, not how a real assistant will rank your page.

## 🤖 Built by an army of agents

Aparece was built by **one human directing a swarm of AI coding agents** (Claude Opus 5.5 and Claude Sonnet 5.5 in Claude Code), working in parallel on separate branches.

| | |
|---|---|
| ⏱️ **Time to build** | **2 days** (29–30 Sep 2026) |
| 📦 **Commits** | **353** |
| 🔀 **Merged pull requests** | **104** |
| 🤝 **Commits co-authored by AI agents** | **209** |

### The agent architecture

```mermaid
flowchart TB
    H(["👤 Human lead<br/>sets goals, reviews, merges"])
    H -->|"splits the work into<br/>independent areas"| O["🧭 Orchestrating agent<br/>plans, briefs, checks results"]

    subgraph SWARM["🤖 Parallel agents, one area each, on separate branches"]
        direction LR
        A1["🌐 Fetch + extract<br/>api/safe_fetch.py<br/>dataset/collect/"]
        A2["⚙️ API + rank<br/>api/, analysis/"]
        A3["✍️ Writer + fact-check<br/>optimizer/"]
        A4["🧠 Fine-tuning<br/>train/ (Qwen QLoRA)"]
        A5["📊 Benchmarks<br/>benchmark/"]
        A6["🖥️ Web app + extension<br/>web/, extension/"]
    end

    O --> A1 & A2 & A3 & A4 & A5 & A6
    A1 & A2 & A3 & A4 & A5 & A6 --> PR["🔀 One pull request per change"]
    PR --> CI{"✅ CI referee<br/>offline tests + web build<br/>no paid API calls"}
    CI -->|"fails"| FIX["🔁 Agent fixes and pushes again"]
    FIX --> CI
    CI -->|"passes"| REV["👤 Human review"]
    REV -->|"approved"| MAIN[("🌳 main")]

    subgraph SEC["🔒 Security review swarm, run in parallel"]
        direction LR
        S1["SSRF + fetching"]
        S2["API auth + storage"]
        S3["Web, extension, deploy"]
    end

    MAIN --> SEC
    SEC -->|"fixes + regression tests"| PR
    MAIN --> SHIP["🚀 Docker image → Fly.io"]
```

**Why it works:** each agent owns a disjoint set of files, so parallel work never collides. CI is the referee that never gets tired. The human only decides what to build and what to merge.

How the swarm worked:

- **Split by area.** Agents worked side by side, each on its own part of the code (the fetcher, the API, the web app, the training code, the benchmarks), each on its own branch and pull request.
- **Tests as the referee.** Every change had to pass the offline test suites in CI before it was merged. No paid API calls ran in tests.
- **A human in the loop.** One person set the goals, reviewed the pull requests and merged them.
- **Security review, also by agents.** Parallel agents audited outbound fetching (SSRF), API auth and storage, and the web, extension and deploy settings. Every fix landed with a regression test that fails without it. See [Security](#-security).

The commit history is public. Every agent-written commit says so with a `Co-Authored-By` line.

## 🔒 Security

Aparece fetches pages that anyone pastes in and runs on a public server, so it is built to be safe by default:

| Area | What protects it |
|---|---|
| 🌐 **Fetching any URL (SSRF)** | Only http(s) URLs are fetched. Private, loopback, link-local and cloud-metadata addresses are blocked, including IPv4 hidden inside IPv6. The IP the socket actually connects to is checked too, so DNS rebinding can't reach internal hosts. Every redirect is re-checked, and size and time are capped. Webhooks and the link checker use the same guard. |
| 🔑 **Sign-in** | Access keys are random 256-bit values and only their SHA-256 is stored. The web app keeps them in an **HttpOnly, SameSite=Strict cookie**, which page scripts can't read. Token checks are constant-time. |
| 🧾 **Ownership** | Experiments, approvals, publishing and prediction confirmations need the owner's token, or the admin token. Anonymous callers can't read them or write to the audit log. |
| 🛡️ **HTTP hardening** | `nosniff`, `X-Frame-Options: DENY`, `frame-ancestors 'none'`, a referrer policy, a ~12 MB request body cap, and per-client rate limits on every route that can spend money. |
| 💸 **Spend** | Every paid AI call is capped per request and per day. |
| 📦 **Deploy** | The container runs as non-root. `.env*` files never reach git or the image. docker-compose binds to `127.0.0.1`. CI runs with least privilege. |
| 🧩 **Extension** | It inserts text with `textContent` only. It sends your key only over https, or to localhost. |

Known limits and how to report a vulnerability privately: [SECURITY.md](SECURITY.md).

## 🚀 Deploy (Fly.io)

```sh
fly auth login
fly launch --copy-config --no-deploy                    # uses fly.toml
fly volumes create data --size 3 --region iad           # once, before the first deploy
fly secrets set OPENAI_API_KEY=... ANTHROPIC_API_KEY=... # optional, enables the paid features
fly deploy --ha=false                                   # one machine: a volume attaches to one machine
fly ssh sftp put peers.jsonl /data/peers.jsonl          # optional, peer data
```

<details>
<summary><b>Deployment notes (read before going public)</b></summary>

- **Keys** live only in your host's secrets. Never put them in git or in a public build variable such as `VITE_*`. Use dedicated keys with a monthly spend limit.
- **The paid routes have no login.** Anyone who can reach the site can spend up to the caps, and they are rate-limited per visitor. Put the site behind password protection or a proxy if you need to restrict it.
- **Set `GOVERNANCE_ADMIN_TOKEN`** if you need the full audit log, or want to publish or confirm products that aren't monitored. Owners otherwise use their own manage token.
- **State lives on the `/data` volume.** That includes the SQLite databases for profiles, monitoring, governance, webhooks and experiments, plus `peers.jsonl`. Take snapshots if the data matters (`fly volumes snapshots list`).
- **Run one machine only.** The in-memory spend caps and SQLite assume a single instance.
- **Rate limits are per visitor.** `fly.toml` sets `PROFILE_TRUST_PROXY=1` so limits use the client IP that Fly forwards. Don't set it when the app isn't behind a trusted proxy.
- **The container runs as a non-root user** (`app`). It starts as root only to `chown /data`.
- **Vercel** can host the web app (`web/`) with `/v1/*` rewritten to the API. The API itself needs a long-running host.
- **Fly's free trial** stops machines after 5 minutes. Add a card for an always-on app.
</details>

## 🧪 Tests

```sh
for s in api/tests "analysis/tests -t ." "benchmark/tests -t ." "signals/tests -t ." dataset/tests "tools/linkcheck/tests -t ." train/tests; do
  python -m unittest discover -s $s
done
cd web && npm ci && npm test && npm run build
```

The tests run fully offline and make no paid calls. CI runs on every pull request.

## 🗂️ Project layout

```
api/          FastAPI backend (audit, fetch, rank, live AI checks)
web/          React 19 + Vite + Tailwind 4 frontend
extension/    Chrome MV3 extension
dataset/      collection + normalization (rules, with evidence)
analysis/     peer matching and gap analysis
optimizer/    title/description writer + fact-check guard
train/        Qwen2.5 QLoRA fine-tuning and evaluation
benchmark/    AI visibility and copy comparison
monitor/ chat/ governance/ webhooks/ experiments/   features that track pages over time
docs/         architecture, reference, dataset spec
```

📚 [Architecture](docs/ARCHITECTURE.md) · [How it works](docs/HOW_IT_WORKS.md) · [Reference](docs/REFERENCE.md) · [Vision](docs/VISION.md) · [Dataset spec](docs/DATASET_SPEC.md) · [Governance](docs/GOVERNANCE.md) · [Webhooks](docs/WEBHOOKS.md) · [User stories](docs/USER_STORIES.md) · [Model weights](https://github.com/1n1t6Sh3ll/Aparece/releases/tag/weights-v1)

**Stack:** Python 3.12 · FastAPI · SQLite · APScheduler · React 19 · TypeScript · Vite · Tailwind 4 · Qwen2.5 + QLoRA (PEFT, TRL, bitsandbytes) · Docker · Fly.io · GitHub Actions

## 🤝 Contributing

Issues and pull requests are welcome. Keep changes small, add a test for any new logic, and make sure the offline suites pass. Report security issues privately, as described in [SECURITY.md](SECURITY.md).

## ⭐ Like it?

If Aparece helped you see your store the way AI sees it, **[give it a star](https://github.com/1n1t6Sh3ll/Aparece)**. It helps other small shops find it.

---

<div align="center">

MIT licensed ([LICENSE](LICENSE)). Data and model weights are for research use.

</div>
