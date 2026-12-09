# wfp

**A YAML-first orchestration engine for data pipelines: ingestion, 21 cleaning and transform operators, and LLM or agent nodes inside the same DAG.**
Definitions are validated, diffable and portable; execution supports parallel fan-out with checkpoint resume; the engine can be embedded into someone else's product.

**English** | [简体中文](README.zh-CN.md)

[![License](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.10%2B-blue.svg)](pyproject.toml)
[![Spec](https://img.shields.io/badge/spec_version-1.0%20%7C%201.1-brightgreen.svg)](docs/yaml-spec.md)

Most workflow tools make you choose: data pipelines (Airflow, Dagster, Bruin) or agent frameworks (LangGraph, CrewAI). Pipelines that need both end up gluing two systems together, and the workflow definition ends up locked inside whichever product owns it.

wfp takes the other position. One YAML document describes both sides — `data_source` → 21 transform operators → `agent` / `llm` / `supervisor` nodes → `output_display` — and that document is a contract, not a config file. Validate it in CI, diff it across versions, run it on two different runtimes, or embed the engine behind your own UI.

## Design choices

| Choice | What it means in practice |
| --- | --- |
| **The definition outlives the product** | `wfp validate / diff / graph / run` as a CLI, with semantic diff wired into CI. `spec_version` 1.x follows a [published compatibility promise](docs/spec-versioning.md) (additive only). |
| **Data and agents share one DAG** | 14 node types, 21 data-transform operators (structure / cleaning / compute / escape hatch), 10+ source connectors, plus `agent`, `supervisor`, `llm` and `dynamic_injector` as first-class nodes. |
| **Execution is resumable, not just retryable** | Single-cursor deterministic scheduler with parallel fan-out regions (`wait_all / wait_any / n_of_m`), per-branch checkpoints, resume after failure, rollback and replay. |
| **Embeddable by design** | Python SDK plus a minimal TypeScript client, tenant-scoped row-level security, quota metering, SSE/Webhook event egress, white-label build. Apache-2.0, so embedding it in a commercial multi-tenant product is permitted. |
| **Runs on one machine** | `local_file` storage plus a single process is a complete deployment. PostgreSQL / Redis are optional upgrades, not prerequisites. |

## Embed SDK

Synchronous client, `httpx` only, zero dependency on platform internals — validate / submit / start / subscribe / cancel / fetch:

```bash
# From PyPI (published 2026-11-24; verification: docs/release-sdk.md §7)
pip install wfp-sdk

# Or build from source
cd sdk
python -m build --wheel --outdir dist
python -m pip install dist/wfp_sdk-0.4.0-py3-none-any.whl
```

```python
from wfp_sdk import WorkflowClient

YAML = "..."  # workflow definition (spec_version 1.0 / 1.1)

with WorkflowClient("http://127.0.0.1:8310") as client:
    report = client.validate_definition(YAML)      # 1 validate (always returns a report)
    client.submit_definition(YAML)                 # 2 register definition
    info = client.start_instance("wf_demo", YAML, inputs={"query": 1})   # 3 trigger
    for event in client.stream_events(info.instance_id):                 # 4 SSE subscribe
        print(event.event_type)
    client.wait_for_completion(info.instance_id)   # 5 await terminal state
    print(client.get_results(info.instance_id).outputs)                  # 6 read results
```

The 9-method surface (plus `close`), the isomorphic error family and the tenant auth contract are in [sdk/README.md](sdk/README.md); the frozen contract is [docs/sdk-contract.md](docs/sdk-contract.md). A no-LLM end-to-end demo lives at `sdk/demo/demo.py`.

For TypeScript hosts: a minimal 3-method client (`sdk-ts/` — submit / trigger / subscribe, mirroring the same frozen contract; npm publication deferred) is documented in [docs/sdk-ts.md](docs/sdk-ts.md), together with the multi-replica subscription consistency verification (c-series C6).

## Capability layers

| Layer | What it covers | Where |
| --- | --- | --- |
| **Orchestration** | YAML definition (v1.0/1.1 parsing + topology validation), two-way canvas editing, 14 node types, natural-language authoring, example library (12 sets / 16 YAMLs) | `web/src/canvas/`, `src/orchestration_platform/workflow/`, `examples/` |
| **Execution** | Graph state machine: deterministic single-cursor scheduling + parallel fan-out regions, checkpoint resume, rollback and replay, SSE live execution view, human-in-the-loop approval, scheduled and manual triggers | `src/orchestration_platform/engine/`, `web/src/execution-visualization/` |
| **Governance** | RBAC + ABAC, multi-tenancy, audit, [metering / billing and usage reconciliation](docs/metering-quota-guide.md), governance console, evaluation, tombstone markers, sandbox policy, enterprise SSO (SAML 2.0 / OIDC) | `src/orchestration_platform/api/routers/governance/`, `web/src/governance/` |
| **Ecosystem** | Agent and tool marketplace, plugin node SDK, enterprise connectors, agent discovery, vector knowledge base | `src/orchestration_platform/api/routers/`, `web/src/market/` |

## Quick start

```bash
# 1. Environment (sample values are placeholders — replace them)
cp .env.example .env

# 2. Backend (Python 3.10+)
pip install -e ".[test]"
uvicorn orchestration_platform.api.application_factory:create_app --factory --host 0.0.0.0 --port 8000
curl http://localhost:8000/healthz

# 3. Frontend
cd web
npm install
npm run dev   # http://localhost:5173, API proxied to :8000
```

One-command form (`api` + `postgres`) via Docker Compose: see [docs/deploy.md](docs/deploy.md) and `docker-compose.yml`.

Key environment variables (full switch matrix in [docs/config.md](docs/config.md)):

| Variable | Purpose | Default |
| --- | --- | --- |
| `API_HOST` / `API_PORT` | Listen address / port | `0.0.0.0` / `8000` |
| `API_ACCESS_TOKEN` | API access token | placeholder — **must** be changed before deployment |
| `STORAGE_BACKEND` | Storage backend | `local_file` |
| `LLM_PRIMARY_BASE_URL` / `_API_KEY` / `_MODEL` | Primary model access | placeholders — required |

## Dual runtime, and where it stops

Stated explicitly rather than implied:

- The built-in graph state machine is the primary runtime. LangGraph is a **strict subset** adapter (single-source node semantics, `langgraph_runtime_enabled` defaults to off). The 13-case equivalence matrix and the five out-of-subset scenarios are in [docs/langgraph-equivalence-matrix.md](docs/langgraph-equivalence-matrix.md).
- Reproduce it yourself: `wfp equivalence --suite` (13 checks, one command) or single-YAML comparison — [docs/equivalence-repro.md](docs/equivalence-repro.md) (c-series C3).
- Method-level declarations for `resume` / `rollback` / `replay` and other out-of-subset behaviour: [docs/dual-runtime-boundaries.md](docs/dual-runtime-boundaries.md).
- Without PostgreSQL or Redis the platform degrades to `local_file` / in-memory. The `postgres` profile fails loudly instead of degrading silently.
- `spec_version` governance — the three additive-only commitments of 1.x — is in [docs/spec-versioning.md](docs/spec-versioning.md).

## Frontend layout

- **Node configuration panel**: `web/src/canvas/NodeConfigurationPanel.tsx` (shell) + `web/src/canvas/panels/` — one sub-form per node type and shared primitives in `panels/shared/`.
- **API client layer**: 15 domain clients over a single `web/src/api/httpClient.ts` primitive (token injection, error mapping, timeout, idempotent retry off by default); one `ApiError` family split into transport / auth / tenant / business / validation.
- **Admin console**: 18 panels in 4 groups (canvas and orchestration, security and compliance, ecosystem and extensions, evaluation and discovery).

## Testing

```bash
# Backend — unit + integration; a fully passing run is the gate
PYTHONPATH=src python -m pytest        # 3908 collected (B15 gate, 2026-11-25)

# Frontend
cd web && npx vitest run <test-file>
npx tsc --noEmit                        # zero-error gate (13-error legacy baseline cleared 2026-11-25)
```

See [docs/testing.md](docs/testing.md).

## Documentation

Design documents are currently written in Chinese; the YAML spec, API reference and SDK contract are structural and readable without it.

| Document | Contents |
| --- | --- |
| [docs/yaml-spec.md](docs/yaml-spec.md) | Workflow definition spec (the declarative contract) |
| [docs/spec-versioning.md](docs/spec-versioning.md) | Version governance: 1.x additive-only commitments |
| [docs/sdk-contract.md](docs/sdk-contract.md) | Embed SDK contract (frozen) |
| [docs/sdk-ts.md](docs/sdk-ts.md) | TypeScript embed SDK: quick start, contract mirror, e2e smoke, multi-replica verification (C6) |
| [docs/api-reference.md](docs/api-reference.md) | Endpoint inventory: prefixes, auth requirements, error codes |
| [docs/config.md](docs/config.md) | Configuration switch matrix and env-var mapping |
| [docs/deploy.md](docs/deploy.md) | Deployment guide (source / Docker Compose) |
| [docs/benchmark.md](docs/benchmark.md) | Performance baselines, two-pass methodology, reproduction commands |
| [docs/langgraph-equivalence-matrix.md](docs/langgraph-equivalence-matrix.md) | Dual-runtime equivalence matrix and boundaries |
| [docs/dual-runtime-boundaries.md](docs/dual-runtime-boundaries.md) | Capability declarations outside the LangGraph subset |
| [docs/equivalence-repro.md](docs/equivalence-repro.md) | Reproduce the equivalence yourself: `wfp equivalence` (13-check suite + single-YAML) |
| [docs/metering-quota-guide.md](docs/metering-quota-guide.md) | Metering and quota loop: per-run accounting, 429 contract, reconciliation |
| [docs/architecture-review-2026-11.md](docs/architecture-review-2026-11.md) | Architecture review baseline (2026-11) |
| [docs/differentiation-strategy-2026-11.md](docs/differentiation-strategy-2026-11.md) | Differentiation and competitive positioning |
| [docs/project-status-and-roadmap-2026-11.md](docs/project-status-and-roadmap-2026-11.md) | Status and batch roadmap |
| [docs/roadmap-c-series-2026-11.md](docs/roadmap-c-series-2026-11.md) | Current execution plan: from capability to evidence (C-series) |
| [examples/README.md](examples/README.md) | 12 worked examples |

## License

[Apache-2.0](LICENSE).
