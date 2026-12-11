# core

The Farocast API, agents and browser worker. How the pieces fit is in [docs/architecture.md](../docs/architecture.md);
install and start with `./install.sh` and `./farocast start` from the repository root.

- `studio_api/`: FastAPI app (API plus the built UI on one port)
- `agent/`: publish runner, model router, activity log
- `worker/`: Node browser worker for the experimental browser mode
- `carousel/`: image carousel maker
- `tests/`: `python -m pytest core/tests`
