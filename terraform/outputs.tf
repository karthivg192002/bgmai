output "job_id" {
  value = databricks_job.bgm_pipeline.id
}

output "vector_search_index_name" {
  value = databricks_vector_search_index.gold_track_catalog.name
}

output "vector_search_endpoint_name" {
  value = databricks_vector_search_endpoint.bgm.name
}
