# Terraform infrastructure contract

This directory is the required infrastructure-as-code implementation location for the Google Cloud portfolio deployment. The coding agent must create and test the Terraform configuration; this README is a contract, not a claim that resources have already been provisioned.

## Required files

- `versions.tf` — minimum Terraform/provider constraints, pinned to a tested compatible release range.
- `providers.tf` — Google provider and project/region configuration. Prefer Application Default Credentials; never embed service-account key JSON.
- `variables.tf` — project ID, region, VPC/subnet CIDRs, names, PostgreSQL tier/version, Redis tier/size, bucket names, retention controls, service identities and environment labels.
- `main.tf` — network/private service access, Cloud SQL PostgreSQL with private IP, Memorystore Redis, private GCS bucket with uniform bucket-level access/versioning, Artifact Registry, service accounts/IAM bindings and Cloud Run API/worker/migration resources where the deployment contract supports them.
- `outputs.tf` — resource identifiers and non-secret connection metadata needed by the release scripts. Never output passwords, secret payloads, private keys or sensitive values.
- `terraform.tfvars.example` — placeholders only. No actual project credentials, secrets, passwords or API keys.

The coding agent may split these files into modules (network, database, cache, storage, IAM, runtime) when that improves clarity, but keep the module interfaces documented here.

## Safety requirements

1. Run `terraform fmt -check`, `terraform validate` and `terraform plan` in CI or a documented local workflow.
2. Review the plan and confirm the active GCP project, region, resource names and expected create/update/delete actions before `apply`.
3. Use a restricted remote Terraform state backend for shared environments. Local state is acceptable only for a disposable individual sandbox and must never be committed.
4. Restrict state access; state can contain sensitive infrastructure metadata even when secret values are not deliberately declared.
5. Do not place secret values in variables, outputs, resource labels, startup scripts, `.tfvars`, CI logs or Terraform state. Create Secret Manager secret containers through IaC if useful, but inject secret versions out-of-band.
6. Use separate API, worker, migration and deployer identities with minimum required IAM roles.
7. Keep Cloud SQL and Redis private. Do not create public database/cache ingress.
8. Protect Cloud SQL and the source-document bucket from accidental destruction. Use lifecycle protections or explicit destroy safeguards; do not make `terraform destroy` a routine deploy step.
9. Keep production state and non-production state isolated. Never point a non-production destroy workflow at production state.
10. After apply, record the Terraform/provider versions, state workspace/backend, plan artifact, non-secret outputs and deployed resource IDs in the release record.

## Operator sequence

```bash
terraform init
terraform fmt -check
terraform validate
terraform plan -out=tfplan
# Review tfplan and verify the target project/account before applying.
terraform apply tfplan
terraform output
```

Use `terraform destroy` only for a disposable non-production environment after exporting/retaining any required database and object data, confirming the workspace/backend and receiving explicit operator approval. The safer default is to destroy compute/Redis separately while retaining Cloud SQL and source storage until reviewed.

## Relationship to the runbook

`DEPLOYMENT_RUNBOOK_GCP.md` is the end-to-end operator procedure and includes imperative `gcloud` commands as a manual fallback. This Terraform contract must be implemented and validated by the coding agent before the project is marked cloud-deployable. Do not treat an unimplemented placeholder or a successful local Docker Compose run as proof of cloud provisioning.
