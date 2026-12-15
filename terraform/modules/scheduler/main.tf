# Allow only the scheduler's service account to call the private pipeline
resource "google_cloud_run_service_iam_member" "invoker" {
  location = var.region
  service  = var.target_service
  role     = "roles/run.invoker"
  member   = "serviceAccount:${var.service_account_email}"
}

resource "google_cloud_scheduler_job" "pipeline" {
  name      = var.name
  region    = var.region
  schedule  = var.schedule
  time_zone = var.time_zone

  http_target {
    http_method = "POST"
    uri         = "${var.target_url}?trigger=scheduled"
    oidc_token {
      service_account_email = var.service_account_email
      audience              = var.target_url
    }
  }

  depends_on = [google_cloud_run_service_iam_member.invoker]
}
