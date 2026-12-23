# RepoMind AI Development Guide

## Scope

RepoMind AI is an AI-powered, language-agnostic codebase intelligence platform. `PROJECT_CONTEXT.md` is the product and architecture source of truth.

## Repository layout

- `backend/app/`: application source code.
- `backend/requirements.txt`: backend dependency source of truth.
- `backend/venv/`: local Python 3.11.9 virtual environment; never place project source here.
- `frontend/`: reserved for the future frontend implementation.
- `docs/`: development log, architecture decisions, and task tracking.

The legacy copy under `backend/venv/app/` is preserved during the Stage 1 migration and must not be deleted without explicit approval.

## Safety rules

- Do not commit without explicit user approval.
- Do not expose secrets or add them to source control.
- Do not execute repository code during ingestion.
- Preserve existing work; do not use destructive Git commands without approval.
- Keep deferred product features out of foundation work.

## Verification rules

Report only checks that were actually run. Distinguish verified behavior from assumptions. Update `docs/DEVELOPMENT_LOG.md` for meaningful changes and `docs/ARCHITECTURE_DECISIONS.md` for durable design decisions.
