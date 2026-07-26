terraform {
  required_version = ">= 1.5"
  required_providers {
    databricks = {
      source  = "databricks/databricks"
      version = "~> 1.55"
    }
  }
}

# Auth via env vars DATABRICKS_HOST / DATABRICKS_TOKEN (or DATABRICKS_CONFIG_PROFILE) --
# never put credentials in this file or in a checked-in .tfvars.
provider "databricks" {}
