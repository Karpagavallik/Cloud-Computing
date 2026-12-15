variable "name" { type = string }
variable "region" { type = string }
variable "source_dir" {
  description = "Folder holding main.py and requirements.txt"
  type        = string
}
variable "entry_point" { type = string }
variable "source_bucket" { type = string }
variable "service_account_email" { type = string }
variable "runtime" {
  type    = string
  default = "python312"
}
variable "memory" {
  type    = string
  default = "512Mi"
}
variable "timeout_seconds" {
  type    = number
  default = 60
}
variable "max_instances" {
  type    = number
  default = 10
}
variable "public" {
  description = "true = anyone may call it (allUsers); false = callers need run.invoker"
  type        = bool
  default     = false
}
variable "environment" {
  type    = map(string)
  default = {}
}
