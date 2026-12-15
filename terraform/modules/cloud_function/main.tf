# Reusable module: zip a source folder, upload it, deploy a 2nd-gen
# Cloud Run function with an HTTP trigger.

data "archive_file" "source" {
  type        = "zip"
  source_dir  = var.source_dir
  output_path = "${path.root}/.build/${var.name}.zip"
  excludes    = ["__pycache__", ".venv"]
}

# The object name contains the zip's hash, so any code change
# uploads a new object and Terraform redeploys the function.
resource "google_storage_bucket_object" "source" {
  name   = "${var.name}/${data.archive_file.source.output_md5}.zip"
  bucket = var.source_bucket
  source = data.archive_file.source.output_path
}

resource "google_cloudfunctions2_function" "fn" {
  name     = var.name
  location = var.region

  build_config {
    runtime     = var.runtime
    entry_point = var.entry_point
    source {
      storage_source {
        bucket = var.source_bucket
        object = google_storage_bucket_object.source.name
      }
    }
  }

  service_config {
    available_memory      = var.memory
    timeout_seconds       = var.timeout_seconds
    max_instance_count    = var.max_instances
    service_account_email = var.service_account_email
    environment_variables = var.environment
  }
}

resource "google_cloud_run_service_iam_member" "public" {
  count    = var.public ? 1 : 0
  location = var.region
  service  = google_cloudfunctions2_function.fn.name
  role     = "roles/run.invoker"
  member   = "allUsers"
}
