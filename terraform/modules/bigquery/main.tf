# Dataset + one table per JSON schema file in ./schemas

locals {
  tables = {
    for f in fileset("${path.module}/schemas", "*.json") :
    trimsuffix(f, ".json") => file("${path.module}/schemas/${f}")
  }
}

resource "google_bigquery_dataset" "warehouse" {
  dataset_id                 = var.dataset_id
  location                   = var.location
  description                = "Text analysis metadata copied from Firestore by the pipeline"
  delete_contents_on_destroy = true # also removes the pipeline's staging tables
}

resource "google_bigquery_table" "tables" {
  for_each            = local.tables
  dataset_id          = google_bigquery_dataset.warehouse.dataset_id
  table_id            = each.key
  schema              = each.value
  deletion_protection = false
}
