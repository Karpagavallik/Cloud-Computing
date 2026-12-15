variable "name" { type = string }
variable "region" { type = string }
variable "schedule" { type = string }
variable "time_zone" { type = string }
variable "target_url" { type = string }
variable "target_service" {
  description = "Name of the private function the scheduler may invoke"
  type        = string
}
variable "service_account_email" { type = string }
