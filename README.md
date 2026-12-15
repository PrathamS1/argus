# Argus — Graph-Augmented Agreement Review on HydraDB & SelfGraph

**Live Demo:** [https://argus-wwwa.onrender.com/](https://argus-wwwa.onrender.com/) · **Playground:** [/playground/](https://argus-wwwa.onrender.com/playground/) · **Benchmark:** [/benchmark/](https://argus-wwwa.onrender.com/benchmark/) · **Go-to-Market:** [docs/GO_TO_MARKET.md](docs/GO_TO_MARKET.md)

**Argus** turns a contract into a graph of sections, clauses, defined terms, cross-references, and dated amendments. Each answer shows the graph path and the exact source clauses behind it.

## What the graph does

1. **Answers as of a date.** Each section points to one version in force (`Section -IN_FORCE-> SectionVersion`, at most one at a time). Adding an amendment inserts the new version; SelfGraph retires the old one and keeps its dates, so `as_of` returns the contract as it stood on any day.
2. **Shows what a change affects.** When an amendment redefines a term or edits a section, a reverse HydraDB walk over `USES_TERM` and `REFERS_TO` finds every clause that depends on it, including clauses the amendment never mentions.
3. **Adds linked clauses to search.** Hybrid search (BM25 + local embeddings) picks starting clauses, and a one-hop walk adds the definitions and sections they rely on.

Try it: open the [playground](https://argus-wwwa.onrender.com/playground/), choose **Amendments**, then **Open a worked example**.

All writes go through SelfGraph's `insert.facts` with a strict contract schema ([core/graph/schema.py](core/graph/schema.py)) and the source clause attached as evidence. The structure is extracted by rules, not by a language model, so building a graph costs nothing per contract.

## What the benchmark shows

On single NDAs, following links **does not measurably improve accuracy over a strong hybrid search**. We report that plainly:

- **Held-out test, 50 questions:** Argus 76%, hybrid 76%, same-length control 76%, vector search 58%. Argus and hybrid were each right on 2 questions the other missed (p = 1.0). Argus beat vector search by 18 points (95% CI +6 to +32, p = 0.02).
- **Development, 50 questions:** Argus 88%, hybrid 86% (a one-question difference, p = 1.0), vector search 68%.
- **Evidence found:** Argus finds more of the gold evidence than hybrid on both sets (89% vs 87%, and 85% vs 80%), but it also reads more text. On the training split, with text length held equal, no graph ranking we tried beat hybrid by more than about 0.3 points.

Most NDAs are short and have few cross-references, so there is little for links to add. The versioning and impact features above answer questions that this benchmark does not ask; they are covered by functional tests, not by an accuracy score.

## Verified Benchmark Results (`ContractNLI`)

All metrics below are generated from `benchmark/results/cnli_*_summary.json` by `python -m benchmark.verify --sync-readme` (paired 10,000-resample bootstrap 95% confidence intervals and exact two-sided McNemar p-values). `graph_off` is `hybrid` by construction: it is Argus with the walk disabled.

Primary 5-system evaluation on the held-out `test50` slice (stratified from the official ContractNLI test split, run once under `benchmark/test_lock.json`; model `openai/gpt-oss-120b`, `LLM_REASONING_EFFORT=low`, `top_k=2`, `alpha=0.5`, `hops=1`, `passages_per_hop=2`, `token_budget=4000`):

<!-- ARGUS_RESULTS_START -->
| System | N | Accuracy | Macro-F1 | Evid. Recall | Tokens | Cost/Q ($) | Ours vs Base (95% CI) | McNemar p |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | ---: |
| `vector` | 50 | 58.00% | 0.5233 | 0.6445 | 333.5 | $0.000093 | +18.00 pp [+6.00, +32.00] | 0.0225 |
| `hybrid` | 50 | 76.00% | 0.7395 | 0.7975 | 355.8 | $0.000097 | +0.00 pp [-8.00, +8.00] | 1.0000 |
| `graph_off` | 50 | 76.00% | 0.7395 | 0.7975 | 355.8 | $0.000097 | +0.00 pp [-8.00, +8.00] | 1.0000 |
| `same_budget` | 50 | 76.00% | 0.7395 | 0.8354 | 627.8 | $0.000124 | +0.00 pp [-10.00, +10.00] | 1.0000 |
| `ours` | 50 | 76.00% | 0.7685 | 0.8502 | 529.0 | $0.000117 | baseline target | - |
<!-- ARGUS_RESULTS_END -->

Development `dev50` slice, same settings (used for tuning, so it is not the headline; `python -m benchmark.verify --split dev50 --readme ""` checks it):

| System | N | Accuracy | Macro-F1 | Evid. Recall | Tokens | Cost/Q ($) | Ours vs Base (95% CI) | McNemar p |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | ---: |
| `vector` | 50 | 68.00% | 0.5967 | 0.6943 | 351.0 | $0.000097 | +20.00 pp [+8.00, +32.00] | 0.0063 |
| `hybrid` | 50 | 86.00% | 0.7775 | 0.8683 | 376.9 | $0.000099 | +2.00 pp [+0.00, +6.00] | 1.0000 |
| `graph_off` | 50 | 86.00% | 0.7775 | 0.8683 | 376.9 | $0.000099 | +2.00 pp [+0.00, +6.00] | 1.0000 |
| `same_budget` | 50 | 86.00% | 0.7762 | 0.9528 | 682.3 | $0.000132 | +2.00 pp [-6.00, +10.00] | 1.0000 |
| `ours` | 50 | 88.00% | 0.7924 | 0.8932 | 597.6 | $0.000124 | baseline target | - |

See [benchmark/README.md](benchmark/README.md) for reproduction from a fresh clone (`$0` cache replay or `LIVE=1`), and [benchmark/PREREGISTRATION.md](benchmark/PREREGISTRATION.md) for the pre-registered rules and Hour-12 amendment.

Latency is not in the table because it varies by machine and cached answers have none. Measured search plus graph time was about 21 ms per question (median, local). `python -m benchmark.latency` measures full live latency, including the model.

## Architecture

```text
Agreement (.pdf / .txt / EDGAR HTML)
   └─► core/parser/      Generic section, clause, "Term" means, & Section cross-ref parser ($0 LLM cost)
         ├─► core/graph/     SelfGraph schema, evidence, versions + HydraDB 0.5.0 walks
         ├─► core/temporal.py  Amendments, section versions, contract as of a date
         ├─► core/retrieve/  Hybrid (BM25 + minishlab/potion-base-8M ONNX) + anchored HydraDB 1-hop walks
         ├─► core/answer/    Unified prompt template + OpenAI-compatible CachedLLMClient (JSONL audit log)
         ├─► benchmark/      ContractNLI (and legacy MAUD) harness, stats, leak guard, test_lock, verify
         └─► app/ + frontend/ FastAPI API + 3-page Next.js workspace (/, /playground/, /benchmark/)
```

## Course Changes & Pre-registration Transparency

- **Hour-12 Kill Check (`MAUD` → `ContractNLI`)**: Under the pre-registered Hour-12 gate (`benchmark/PREREGISTRATION.md`), `ours` needed at least a `+5.0` percentage point accuracy lead over `hybrid` on MAUD `dev`. On `MAUD` `dev200_n50` (`openai/gpt-oss-20b`), `ours` scored `40.0%` vs `hybrid` `46.0%` (`-6.0 pp`), even though graph expansion improved evidence recall (`0.6364` vs `0.5317`). Per the pre-registered fallback rule, we switched to **ContractNLI** reusing the same `core/` parser, HydraDB graph builder, and retrieval engine, after adding a generic single-level NDA header fallback to `core/parser/agreement_parser.py`.
- **LLM Provider Switch**: Started with DeepSeek/Mistral config in `.env`, tested Groq `openai/gpt-oss-20b` (`dev200_n30`, `+10.00 pp` over `hybrid`), and aligned all 5 systems on Groq `openai/gpt-oss-120b` (`dev50`, `LLM_REASONING_EFFORT=low`, `temperature=0.0`, `seed=42`, same prompt and 4,000-token context budget) after hitting the 200k TPD cap on `20b`.
- Full engineering log: [docs/CHALLENGES.md](docs/CHALLENGES.md).

## Product & 512 MB Container Deployment

The 3-page Next.js product (`/`, `/playground/`, `/benchmark/`) and FastAPI server (`app/main.py`) run in a single multi-stage container (`deploy/Dockerfile`) alongside HydraDB `0.5.0` (`graph-node`), pre-seeded with public ContractNLI dev NDAs (`app/bundled_samples.json`):

1. **Clause Report**: 17-point NDA checklist with `Entailment` / `Contradiction` / `NotMentioned` verdicts, progressive live scoring, expandable HydraDB walk paths (`Clause -> USES_TERM -> Term -> DEFINED_BY -> Clause`), and `$0` cache replay or live evaluation.
2. **Ask a Question & Vector vs. Argus Compare**: Free-text questions over any loaded or uploaded agreement, citing `[source_id]` passages (`$0` extractive fallback when `live=false` or no `LLM_API_KEY` is configured), plus a side-by-side **Vector RAG vs. Argus** view. Only clauses reached by a graph walk are credited to the graph.
3. **Upload Agreement**: Upload text-layer `.pdf` (via `pypdf`, up to `2 MB`), `.txt`, or EDGAR `.html` (up to `512 KB`), or paste raw text. An upload is visible only to the browser session that made it, can be deleted, and is removed after two hours without use.
4. **Amendments**: Paste an amendment to see each change, the clauses it affects, and any instruction Argus could not apply, then ask questions as of any date.
5. **Full Contract Reader, Definition Explorer & Live Parity**: Click any citation to read it in the full contract view, browse extracted `DefinedTerm` usages across clauses, inspect committed benchmark results, and run `GET /api/verify` to verify live HydraDB retrieval parity.

### Getting Started (4 Paths)

**Prerequisites:** `Python 3.12+` and [`uv`](https://docs.astral.sh/uv/) (for tests/benchmark), `Docker` (only for `make demo` or HydraDB benchmark ingestion), `Node 22+` (only if editing `frontend/`).

#### 1. Try it live (zero setup)
Open **[https://argus-wwwa.onrender.com/playground/](https://argus-wwwa.onrender.com/playground/)** — explore the 5 pre-loaded NDAs, run the 17-point checklist, compare Vector vs. Argus side-by-side, or upload a redacted PDF/TXT/HTML agreement. *(Cold start on Render's free tier may take ~45–60s if sleeping.)*

#### 2. Run locally in Docker (1 command, no API key required)
```bash
git clone https://github.com/PrathamS1/argus.git && cd argus
make demo
```
Open **`http://127.0.0.1:8080`** (HydraDB + FastAPI + Next.js static UI pre-loaded with 5 agreements in extractive/cached `$0` mode). To enable live LLM calls inside the demo container, copy `.env.example` to `.env`, set `LLM_API_KEY`, and pass `--env-file .env` to `docker run`. Stop anytime with `make stop-demo`.

Measured with `docker stats` under `--memory=512m --cpus=1`: **about 210 MiB** idle with 5 agreements loaded, and 455-500 MiB during a soak test of 37 uploads (half of them 95-section contracts), each followed by an amendment. No out-of-memory kills.

#### 3. Run unit & API tests + verify committed numbers (no Docker, no dataset, no API key)
```bash
uv sync --extra dev
make test                            # Runs full pytest unit & FastAPI suite
make verify                          # Verifies zero drift between benchmark JSON and README.md
```

#### 4. Reproduce the full benchmark (`$0` cache replay or `LIVE=1`)
1. Download the [ContractNLI dataset](https://stanfordnlp.github.io/contract-nli) (`dev.json` & `test.json`).
2. Configure `.env`: `cp .env.example .env` and set `CONTRACTNLI_DATA_DIR` to your extracted dataset directory (add `LLM_API_KEY` only if passing `LIVE=1`).
3. Start HydraDB and run all 5 systems from the committed cache:
   ```bash
   make -C benchmark setup-db
   make eval                          # Loads the graph, then replays all 5 systems from benchmark/cache/llm/ at $0 API cost
   make verify                        # Checks prediction JSONs, summary stats, and README.md parity
   ```

#### Local development without Docker
With HydraDB running (`make -C benchmark setup-db`), run `uv run uvicorn app.main:app --reload` on `:8000` and `cd frontend && npm install && npm run dev` on `:3000`.

### Render Blueprint Deployment

- **Live Deployment:** [https://argus-wwwa.onrender.com/](https://argus-wwwa.onrender.com/)
- [render.yaml](render.yaml) configures a free Docker web service (`healthCheckPath: /healthz`, `ARGUS_NAMESPACE=argus-cnli`, `ARGUS_DAILY_SPEND_CAP_USD=2.0`). Set `LLM_API_KEY` in the Render dashboard when creating the Blueprint.
- First load on Render's free tier may take ~45–60 seconds while HydraDB initializes if the service has slept. Setting GitHub repository variable `RENDER_DEMO_URL` activates [.github/workflows/keep-awake.yml](.github/workflows/keep-awake.yml) (`*/10 * * * *`).

## Go-to-Market & Business Case

Full commercial plan, pricing anchors, competitive positioning, and 30-day pilot roadmap: **[docs/GO_TO_MARKET.md](docs/GO_TO_MARKET.md)**.

Argus enters through **third-party NDA triage** (17-point checklist + custom Q&A with clickable clause paths) and expands on the exact same `core/` graph pipeline to **M&A deal-point review** and **Firm Knowledge Management**:

| Segment | Current Workflow | Argus Value Proposition |
| --- | --- | --- |
| In-House Legal & Corp Dev | Triage counterparty NDAs manually before commercial or M&A talks | 17-point check with the source clause behind each answer |
| M&A Associates (Law Firms) | Manual first-pass read of new NDAs and merger drafts (`$400–$800+/hr`) | See which wording is in force and which clauses an amendment affects |
| Firm Knowledge Management | Manual curation of internal precedent databases | `$0`-LLM-cost structural indexing into a queryable HydraDB graph |
| CLM & Deal-Terms Data Providers | Analyst coding of market agreements | Automated, cited first pass for human review |

- **Measured unit economics:** `$0.00` graph construction & local ONNX embeddings; **`$0.000124 / question`** (`~$0.0021` per 17-point NDA review on `openai/gpt-oss-120b`); **about 210 MiB RAM idle** (fits a 512 MB server) with zero GPU required. Keeping contract text in-house also requires pointing Argus at a privately hosted model.
- **Pricing hypotheses to validate post-hackathon** (not yet tested with paying customers): `$149–$299/seat/mo` SaaS for legal teams, annual private VPC licenses for law firms, and metered per-agreement API pricing (`$0.50–$2.00/agreement`) for CLM/data providers.

## Limitations

- **Small samples**: Both evaluations use 50 questions, so differences of a few points are noise. The full 2,091-question test needs a paid API tier; Groq's free tier allows 200k tokens per day.
- **Four contradictions**: `dev50` holds only 4 contradiction cases, so it says little about that class.
- **`dev200` slice**: The committed `dev200` list was made by an earlier version of the slicing code and does not regenerate from the current one. `dev50` and `test50` do.
- **Prompt wording**: The frozen prompt calls the text a merger agreement, left over from MAUD. All systems share it.
- **Live model**: The hosted demo may run a smaller model than the benchmark. The playground shows which one.
- **Amendments**: Argus applies explicit instructions (replace, delete, add, change wording) to a section or a lettered paragraph. Anything else is listed for a person to check. Add amendments in date order.
- **Document formats**: Supports text-layer `.pdf` (`pypdf`), plain `.txt`, and EDGAR `.html`; scanned image-only PDFs requiring OCR are out of scope. If an upload has little recognisable structure, Argus says so.
- **Public demo confidentiality**: Do **not** upload confidential agreements to the hosted demo; third-party free-tier inference providers may log API requests under their terms.
- **Render free-tier disk**: Container restarts wipe `/tmp/hydradb/store`, so uploaded agreements are ephemeral while the bundled library reloads on boot.

## Dataset Attribution & License

- **Code License**: [Apache-2.0](LICENSE)
- **ContractNLI**: Stanford NLP ([paper](https://arxiv.org/abs/2110.01799), CC-BY-4.0)
- **MAUD**: The Atticus Project ([paper](https://arxiv.org/abs/2301.00876), CC-BY-4.0)
- **Graph Stack**: [HydraDB](https://github.com/hydra-db/hydradb) (`0.5.0`) & [SelfGraph](https://github.com/hydra-db/selfgraph) (`0.3.0`)
