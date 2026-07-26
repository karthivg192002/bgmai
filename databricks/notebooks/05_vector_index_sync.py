# Databricks notebook source
# BGM Pipeline - Stage 5: trigger Vector Search index sync
# The index runs in TRIGGERED pipeline mode (not CONTINUOUS) to avoid paying for
# an always-on sync pipeline; this notebook kicks off a sync after the gold
# table has new/updated rows.

dbutils.widgets.text("index_name", "workspace.bgm.gold_track_catalog_index")

INDEX_NAME = dbutils.widgets.get("index_name")

# COMMAND ----------

from databricks.sdk import WorkspaceClient

w = WorkspaceClient()
w.vector_search_indexes.sync_index(index_name=INDEX_NAME)
print(f"Sync triggered for {INDEX_NAME}")
