locals {
  common_labels = {
    app         = "enterprise-knowledge-platform"
    environment = var.environment
    managed_by  = "terraform"
  }
}

# --- Enable Required APIs ---
resource "google_project_service" "required" {
  for_each = toset([
    "run.googleapis.com",
    "sqladmin.googleapis.com",
    "redis.googleapis.com",
    "storage.googleapis.com",
    "artifactregistry.googleapis.com",
    "secretmanager.googleapis.com",
    "compute.googleapis.com",
    "iam.googleapis.com",
    "iamcredentials.googleapis.com",
    "sts.googleapis.com",
    "servicenetworking.googleapis.com",
  ])
  service            = each.value
  disable_on_destroy = false
}

# --- Private VPC & Service Networking ---
resource "google_compute_network" "vpc" {
  name                    = var.vpc_name
  auto_create_subnetworks = false
  depends_on              = [google_project_service.required]
}

resource "google_compute_subnetwork" "subnet" {
  name                     = var.subnet_name
  ip_cidr_range            = var.subnet_cidr
  region                   = var.region
  network                  = google_compute_network.vpc.id
  private_ip_google_access = true
}

resource "google_compute_global_address" "private_services_range" {
  name          = "ekp-google-managed-services"
  purpose       = "VPC_PEERING"
  address_type  = "INTERNAL"
  prefix_length = 16
  network       = google_compute_network.vpc.id
}

resource "google_service_networking_connection" "private_vpc_connection" {
  network                 = google_compute_network.vpc.id
  service                 = "servicenetworking.googleapis.com"
  reserved_peering_ranges = [google_compute_global_address.private_services_range.name]
}

# --- Private Cloud SQL PostgreSQL 16 (Private IP only) ---
resource "google_sql_database_instance" "postgres" {
  name                = var.db_instance_name
  database_version    = "POSTGRES_16"
  region              = var.region
  deletion_protection = var.db_deletion_protection

  settings {
    tier              = var.db_tier
    availability_type = "ZONAL"
    user_labels       = local.common_labels

    ip_configuration {
      ipv4_enabled                                  = false
      private_network                               = google_compute_network.vpc.id
      enable_private_path_for_google_cloud_services = true
    }

    backup_configuration {
      enabled                        = true
      point_in_time_recovery_enabled = true
      transaction_log_retention_days = 7
      backup_retention_settings {
        retained_backups = 14
      }
    }
  }

  depends_on = [google_service_networking_connection.private_vpc_connection]
}

resource "google_sql_database" "app_db" {
  name     = var.db_name
  instance = google_sql_database_instance.postgres.name
}

# --- Private Memorystore Redis ---
resource "google_redis_instance" "queue" {
  name               = var.redis_instance_name
  tier               = "BASIC"
  memory_size_gb     = var.redis_memory_gb
  region             = var.region
  authorized_network = google_compute_network.vpc.id
  connect_mode       = "DIRECT_PEERING"
  redis_version      = "REDIS_7_0"
  labels             = local.common_labels

  depends_on = [google_project_service.required]
}

# --- Private GCS Document Bucket (Uniform Access + Versioning) ---
resource "google_storage_bucket" "documents" {
  name                        = var.bucket_name
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  force_destroy               = false
  labels                      = local.common_labels

  versioning {
    enabled = true
  }

  lifecycle {
    prevent_destroy = true
  }
}

# --- Artifact Registry ---
resource "google_artifact_registry_repository" "images" {
  location      = var.region
  repository_id = var.artifact_repo_name
  format        = "DOCKER"
  description   = "Enterprise Knowledge RAG container images"
  labels        = local.common_labels

  depends_on = [google_project_service.required]
}

# --- Least-Privilege Service Identities ---
resource "google_service_account" "api" {
  account_id   = "ekp-api"
  display_name = "EKP API Runtime"
}

resource "google_service_account" "worker" {
  account_id   = "ekp-worker"
  display_name = "EKP Ingestion Worker"
}

resource "google_service_account" "migration" {
  account_id   = "ekp-migration"
  display_name = "EKP Migration Job"
}

resource "google_service_account" "deployer" {
  account_id   = "ekp-deployer"
  display_name = "EKP CI/CD Deployer"
}

# Bucket-scoped object access for API and worker only
resource "google_storage_bucket_iam_member" "api_objects" {
  bucket = google_storage_bucket.documents.name
  role   = "roles/storage.objectUser"
  member = "serviceAccount:${google_service_account.api.email}"
}

resource "google_storage_bucket_iam_member" "worker_objects" {
  bucket = google_storage_bucket.documents.name
  role   = "roles/storage.objectUser"
  member = "serviceAccount:${google_service_account.worker.email}"
}

# --- Secret Manager Containers (populate secret versions out-of-band!) ---
resource "google_secret_manager_secret" "database_url" {
  secret_id = "ekp-database-url"
  replication {
    auto {}
  }
}

resource "google_secret_manager_secret" "migration_database_url" {
  secret_id = "ekp-migration-database-url"
  replication {
    auto {}
  }
}

resource "google_secret_manager_secret" "jwt_secret" {
  secret_id = "ekp-jwt-secret"
  replication {
    auto {}
  }
}

resource "google_secret_manager_secret" "llm_api_key" {
  secret_id = "ekp-llm-api-key"
  replication {
    auto {}
  }
}

resource "google_secret_manager_secret_iam_member" "api_db" {
  secret_id = google_secret_manager_secret.database_url.secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.api.email}"
}

resource "google_secret_manager_secret_iam_member" "api_jwt" {
  secret_id = google_secret_manager_secret.jwt_secret.secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.api.email}"
}

resource "google_secret_manager_secret_iam_member" "worker_db" {
  secret_id = google_secret_manager_secret.database_url.secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.worker.email}"
}

resource "google_secret_manager_secret_iam_member" "migration_db" {
  secret_id = google_secret_manager_secret.migration_database_url.secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.migration.email}"
}

# --- Cloud Run v2 API Service & Migration Job ---
resource "google_cloud_run_v2_job" "migrate" {
  name     = "ekp-migrate"
  location = var.region

  template {
    template {
      service_account = google_service_account.migration.email
      vpc_access {
        network_interfaces {
          network    = google_compute_network.vpc.name
          subnetwork = google_compute_subnetwork.subnet.name
        }
        egress = "PRIVATE_RANGES_ONLY"
      }
      containers {
        image = var.api_image
        env {
          name  = "APP_ENV"
          value = var.environment
        }
        env {
          name  = "APP_ROLE"
          value = "migration"
        }
        env {
          name = "DATABASE_MIGRATION_URL"
          value_source {
            secret_key_ref {
              secret  = google_secret_manager_secret.migration_database_url.secret_id
              version = "latest"
            }
          }
        }
      }
    }
  }
}

resource "google_cloud_run_v2_service" "api" {
  name     = "ekp-api"
  location = var.region
  ingress  = "INGRESS_TRAFFIC_ALL"

  template {
    service_account = google_service_account.api.email
    scaling {
      min_instance_count = var.api_min_instances
      max_instance_count = var.api_max_instances
    }
    vpc_access {
      network_interfaces {
        network    = google_compute_network.vpc.name
        subnetwork = google_compute_subnetwork.subnet.name
      }
      egress = "PRIVATE_RANGES_ONLY"
    }
    containers {
      image = var.api_image
      ports {
        container_port = 8080
      }
      env {
        name  = "APP_ENV"
        value = var.environment
      }
      env {
        name  = "APP_ROLE"
        value = "api"
      }
      env {
        name  = "OBJECT_STORE_KIND"
        value = "gcs"
      }
      env {
        name  = "GCS_BUCKET"
        value = google_storage_bucket.documents.name
      }
      env {
        name  = "REDIS_URL"
        value = "redis://${google_redis_instance.queue.host}:${google_redis_instance.queue.port}/0"
      }
      env {
        name  = "TRACE_CONTENT_ENABLED"
        value = "false"
      }
      env {
        name = "DATABASE_URL"
        value_source {
          secret_key_ref {
            secret  = google_secret_manager_secret.database_url.secret_id
            version = "latest"
          }
        }
      }
      env {
        name = "JWT_SECRET_KEY"
        value_source {
          secret_key_ref {
            secret  = google_secret_manager_secret.jwt_secret.secret_id
            version = "latest"
          }
        }
      }
    }
  }
}
