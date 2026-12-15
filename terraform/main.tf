# =============================================================================
# COMM034 - A6: the whole Task A system as code
#   APIs -> service accounts + IAM -> Firestore -> BigQuery
#        -> analysis function (A2-A4) -> pipeline function (A5) -> Scheduler (A5)
# =============================================================================

locals {
  apis = [
    "cloudfunctions.googleapis.com",
    "run.googleapis.com",
    "cloudbuild.googleapis.com",
    "artifactregistry.googleapis.com",
    "firestore.googleapis.com",
    "bigquery.googleapis.com",
    "cloudscheduler.googleapis.com",
    "storage.googleapis.com",
    "iam.googleapis.com",
  ]
  firestore_db = "${var.name_prefix}-text-cache"
  bq_dataset   = "${var.name_prefix}_text_analysis"
}

# ---------------------------------------------------------------- APIs
resource "google_project_service" "apis" {
  for_each           = toset(local.apis)
  service            = each.value
  disable_on_destroy = false # never switch APIs off for other things in the project
}

# ---------------------------------------------------------------- service accounts (least privilege)
resource "google_service_account" "analyse" {
  account_id   = "${var.name_prefix}-analyse-fn"
  display_name = "Text analysis function"
  depends_on   = [google_project_service.apis]
}

resource "google_service_account" "pipeline" {
  account_id   = "${var.name_prefix}-pipeline-fn"
  display_name = "Firestore to BigQuery pipeline function"
  depends_on   = [google_project_service.apis]
}

resource "google_service_account" "scheduler" {
  account_id   = "${var.name_prefix}-scheduler"
  display_name = "Cloud Scheduler caller for the pipeline"
  depends_on   = [google_project_service.apis]
}

# analysis function: read + write the cache
resource "google_project_iam_member" "analyse_firestore" {
  project = var.project_id
  role    = "roles/datastore.user"
  member  = "serviceAccount:${google_service_account.analyse.email}"
}

# pipeline: read Firestore, run BigQuery jobs, write only its own dataset
resource "google_project_iam_member" "pipeline_firestore" {
  project = var.project_id
  role    = "roles/datastore.viewer"
  member  = "serviceAccount:${google_service_account.pipeline.email}"
}

resource "google_project_iam_member" "pipeline_bq_jobs" {
  project = var.project_id
  role    = "roles/bigquery.jobUser"
  member  = "serviceAccount:${google_service_account.pipeline.email}"
}

resource "google_bigquery_dataset_iam_member" "pipeline_bq_data" {
  dataset_id = module.bigquery.dataset_id
  role       = "roles/bigquery.dataEditor"
  member     = "serviceAccount:${google_service_account.pipeline.email}"
}

# ---------------------------------------------------------------- Firestore (A4 cache)
resource "google_firestore_database" "cache" {
  name                    = local.firestore_db
  location_id             = var.region
  type                    = "FIRESTORE_NATIVE"
  deletion_policy         = "DELETE" # so `terraform destroy` really removes it
  delete_protection_state = "DELETE_PROTECTION_DISABLED"
  depends_on              = [google_project_service.apis]
}

# ---------------------------------------------------------------- BigQuery (A5 warehouse)
module "bigquery" {
  source     = "./modules/bigquery"
  dataset_id = local.bq_dataset
  location   = var.region
  depends_on = [google_project_service.apis]
}

# ---------------------------------------------------------------- bucket for function source code
resource "google_storage_bucket" "source" {
  name                        = "${var.project_id}-${var.name_prefix}-fn-source"
  location                    = var.region
  uniform_bucket_level_access = true
  force_destroy               = true
  depends_on                  = [google_project_service.apis]
}

# ---------------------------------------------------------------- functions (same module used twice)
module "analyse_function" {
  source                = "./modules/cloud_function"
  name                  = "${var.name_prefix}-analyse-text"
  region                = var.region
  source_dir            = "${path.root}/../a2"
  entry_point           = "analyse_text"
  source_bucket         = google_storage_bucket.source.name
  service_account_email = google_service_account.analyse.email
  memory                = var.function_memory
  timeout_seconds       = 60
  max_instances         = var.analysis_max_instances
  public                = true # the Flask app and curl call it without a token
  environment = {
    FIRESTORE_DATABASE = google_firestore_database.cache.name
  }
  depends_on = [google_project_iam_member.analyse_firestore]
}

module "pipeline_function" {
  source                = "./modules/cloud_function"
  name                  = "${var.name_prefix}-text-pipeline"
  region                = var.region
  source_dir            = "${path.root}/../a5"
  entry_point           = "run_etl"
  source_bucket         = google_storage_bucket.source.name
  service_account_email = google_service_account.pipeline.email
  memory                = var.function_memory
  timeout_seconds       = 300
  max_instances         = 1 # runs must not overlap
  public                = false
  environment = {
    FIRESTORE_DATABASE = google_firestore_database.cache.name
    BQ_DATASET         = module.bigquery.dataset_id
    BQ_LOCATION        = var.region
  }
  depends_on = [
    google_project_iam_member.pipeline_firestore,
    google_project_iam_member.pipeline_bq_jobs,
    google_bigquery_dataset_iam_member.pipeline_bq_data,
  ]
}

# ---------------------------------------------------------------- Scheduler (A5)
module "scheduler" {
  source                = "./modules/scheduler"
  name                  = "${var.name_prefix}-text-pipeline-hourly"
  region                = var.region
  schedule              = var.pipeline_schedule
  time_zone             = var.schedule_time_zone
  target_url            = module.pipeline_function.url
  target_service        = module.pipeline_function.name
  service_account_email = google_service_account.scheduler.email
  depends_on            = [google_project_service.apis]
}
