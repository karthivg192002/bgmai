variable "catalog_name" {
  description = "Unity Catalog catalog to hold the bgm schema. Reuses an existing catalog with managed storage so no external storage credential has to be configured."
  type        = string
  default     = "workspace"
}

variable "schema_name" {
  type    = string
  default = "bgm"
}

variable "warehouse_id" {
  description = "Existing SQL Warehouse ID used for DDL/DML and API metadata queries."
  type        = string
}

variable "sql_warehouse_size" {
  type    = string
  default = "2X-Small"
}

variable "vector_search_endpoint_name" {
  type    = string
  default = "bgm-vector-search-endpoint"
}

variable "embedding_dimension" {
  description = "Must match the embedding model's output size (1024 for databricks-bge-large-en)."
  type        = number
  default     = 1024
}

variable "classification_endpoint" {
  type    = string
  default = "databricks-meta-llama-3-3-70b-instruct"
}

variable "embedding_endpoint" {
  type    = string
  default = "databricks-bge-large-en"
}

variable "job_schedule_cron" {
  type    = string
  default = "0 0/15 * * * ?"
}

variable "job_schedule_paused" {
  description = "Keep PAUSED by default; the API triggers per-upload runs on demand, so a 15-min schedule is only a catch-up safety net."
  type        = bool
  default     = true
}

variable "notebook_workspace_root" {
  type    = string
  default = "/Shared/bgm_service"
}
