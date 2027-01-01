# FORMA Studio

Local-first AI Creative Production Studio (macOS Apple Silicon baseline).

## Quick Start (Local Development)

```bash
./scripts/dev/start
```

Open `http://127.0.0.1:17860` in your browser. All processing runs locally on loopback (`127.0.0.1`) with zero cloud fallback.

## Verification Commands

```bash
./scripts/verify/lint
./scripts/verify/unit
./scripts/verify/security
./scripts/verify/integration
```

## Documentation & Source of Truth

- `AGENTS.md` — engineering rules, security, and quality gates
- `PRD.md` — product requirements and acceptance criteria
- `spec.md` — technical contracts, API, and state machines
- `FORMA_STUDIO_IMPLEMENTATION_PLAN_v1.1.md` — architecture rationale and roadmap
- `docs/adr/ADR-000-phase0-spikes.md` — Phase 0 hardware spike evidence & ADR decisions


See [Experimental v2 testing and limitations](docs/adr/ADR-009-v2-reconstruction.md) when working on the `upgrade/forma-v2` branch.
