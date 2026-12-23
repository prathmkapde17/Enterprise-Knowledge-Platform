# Google Cloud deployment assets

This directory contains non-secret deployment templates for the Google Cloud reference architecture.

- `api.env.example` - non-secret API settings.
- `worker.env.example` - non-secret worker settings.
- `worker-pool.yaml.example` - worker-pool manifest starter; validate the schema against the current Cloud Run API before using it.
- `terraform/` - required infrastructure-as-code project for repeatable resource provisioning; review plans before apply and protect persistent data from destroy.
- `scripts/` - deployment/migration/teardown helpers; the coding agent must finish, test and document them against the actual project and GCP resources.

Canonical deployment instructions are in the package-root `DEPLOYMENT_RUNBOOK_GCP.md`. That runbook takes precedence over this short README if details differ. Never put actual passwords, API keys or private connection strings in these example files.
