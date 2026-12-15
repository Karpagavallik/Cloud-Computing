variable "project_id" {
  description = "GCP project ID to deploy into"
  type        = string
}

variable "region" {
  description = "Region for functions, Firestore, BigQuery and Scheduler"
  type        = string
  default     = "europe-west2"
}

variable "name_prefix" {
  description = "Prefix for every resource name, so this stack can sit beside the manually created one"
  type        = string
  default     = "tf"
}

variable "pipeline_schedule" {
  description = "Cron schedule for the Firestore -> BigQuery pipeline"
  type        = string
  default     = "0 * * * *"
}

variable "schedule_time_zone" {
  type    = string
  default = "Europe/London"
}

variable "function_memory" {
  description = "Memory for each Cloud Run function"
  type        = string
  default     = "512Mi"
}

variable "analysis_max_instances" {
  description = "Upper limit on parallel instances of the analysis function (cost guard)"
  type        = number
  default     = 20
}
