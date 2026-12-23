variable "project_id" {
  description = "Google Cloud project ID for this environment."
  type        = string
}

variable "region" {
  description = "Google Cloud region for Cloud Run, Cloud SQL, Redis, GCS, and Artifact Registry."
  type        = string
  default     = "asia-south1"
}

variable "environment" {
  description = "Environment label (staging or production)."
  type        = string
  default     = "staging"
}

variable "vpc_name" {
  description = "Custom VPC network name."
  type        = string
  default     = "ekp-vpc"
}

variable "subnet_name" {
  description = "VPC subnet name for Cloud Run Direct VPC egress."
  type        = string
  default     = "ekp-subnet"
}

variable "subnet_cidr" {
  description = "Subnet CIDR block for Direct VPC egress."
  type        = string
  default     = "10.40.0.0/24"
}

variable "db_instance_name" {
  description = "Cloud SQL PostgreSQL 16 instance name."
  type        = string
  default     = "ekp-postgres"
}

variable "db_name" {
  description = "PostgreSQL database name."
  type        = string
  default     = "enterprise_knowledge"
}

variable "db_tier" {
  description = "Cloud SQL machine tier (verify regional availability & pricing)."
  type        = string
  default     = "db-custom-1-3840"
}

variable "db_deletion_protection" {
  description = "Protect Cloud SQL instance against accidental Terraform destroy."
  type        = bool
  default     = true
}

variable "redis_instance_name" {
  description = "Memorystore Redis instance name."
  type        = string
  default     = "ekp-redis"
}

variable "redis_memory_gb" {
  description = "Memorystore Redis memory size in GiB."
  type        = number
  default     = 1
}

variable "bucket_name" {
  description = "Private Cloud Storage bucket name for uploaded documents."
  type        = string
}

variable "artifact_repo_name" {
  description = "Artifact Registry Docker repository name."
  type        = string
  default     = "ekp-images"
}

variable "api_image" {
  description = "Immutable Artifact Registry image URI for initial Cloud Run API creation."
  type        = string
}

variable "api_min_instances" {
  type    = number
  default = 0
}

variable "api_max_instances" {
  type    = number
  default = 3
}
