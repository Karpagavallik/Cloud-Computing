output "analyse_function_url" {
  description = "Set this as FUNCTION_URL for the Flask app"
  value       = module.analyse_function.url
}

output "pipeline_function_url" {
  value = module.pipeline_function.url
}

output "firestore_database" {
  value = google_firestore_database.cache.name
}

output "bigquery_dataset" {
  description = "Set this as BQ_DATASET for the Flask app"
  value       = module.bigquery.dataset_id
}

output "scheduler_job" {
  value = module.scheduler.job_name
}
