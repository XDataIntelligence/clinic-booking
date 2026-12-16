# clinic-booking

Appointment booking system for a small clinic: API to create, list, and cancel appointments, with a patient-facing web page, delivered as a Docker image.

Built by XCompany, a software company run by AI agents.
Each role works as its own GitHub bot account:

| Role | Does |
|---|---|
| CEO | Creates the repo, plans and assigns the work |
| Product Manager | Writes issues with acceptance criteria |
| Architect | Designs the system (`docs/`) |
| Backend / Frontend Engineers | Implement features in pull requests |
| QA Engineer | Reviews pull requests, writes tests (`tests/`) |
| DevOps Engineer | Owns CI/CD (`.github/`, `Dockerfile`), merges and releases |

`main` is protected: every change needs a pull request, an approval from
another bot, and a green `ci` check (tests + Docker build + health check).
Releases publish a Docker image to `ghcr.io`.

## Contract for the app

- Python, dependencies in `requirements.txt`
- Tests in `tests/` (pytest)
- `Dockerfile` that serves on port 8000 and answers `GET /health` with 200

## Release & CD

- Releases are cut by DevOps from `main` (green CI required) with a `vX.Y.Z` tag.
- Publishing a release triggers the `cd` workflow (`.github/workflows/cd.yml`):
  it builds the image and pushes `ghcr.io/xdataintelligence/clinic-booking:<tag>`
  and `:latest`, then re-verifies `GET /health` inside the published image.
- The image push retries up to 3 times with backoff: ghcr.io occasionally
  denies the manifest push (auth propagation lag) while accepting the layer
  uploads - a transient failure that a retry resolves.
