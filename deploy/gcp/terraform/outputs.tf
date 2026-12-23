output "api_service_url" {
  description = "Cloud Run HTTPS URL for the API and React SPA."
  value       = google_cloud_run_v2_service.api.uri
}

output "cloud_sql_private_ip" {
  description = "Private IPv4 address of the Cloud SQL PostgreSQL instance."
  value       = google_sql_database_instance.postgres.private_ip_address
}

output "redis_host" {
  description = "Private Memorystore Redis host."
  value       = google_redis_instance.queue.host
}

output "redis_port" {
  description = "Private Memorystore Redis port."
  value       = google_redis_instance.queue.port
}

output "documents_bucket" {
  description = "Private Cloud Storage bucket name."
  value       = google_storage_bucket.documents.name
}

output "artifact_registry_repository" {
  description = "Artifact Registry repository path."
  value       = "${var.region}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.images.repository_id}"
}

output "service_accounts" {
  description = "Least-privilege service account emails."
  value = {
    api       = google_service_account.api.email
    worker    = google_service_account.worker.email
    migration = google_service_account.migration.email
    deployer  = google_service_account.deployer.email
  }
}
