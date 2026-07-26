namespace BgmService.Api.Options;

public class DatabricksOptions
{
    public const string SectionName = "Databricks";

    public string Host { get; set; } = string.Empty;

    /// <summary>Read from the DATABRICKS_TOKEN env var in Program.cs, never from appsettings.</summary>
    public string Token { get; set; } = string.Empty;

    public string WarehouseId { get; set; } = string.Empty;
    public string Catalog { get; set; } = "workspace";
    public string Schema { get; set; } = "bgm";
    public long JobId { get; set; }
    public string VectorSearchEndpoint { get; set; } = "bgm-vector-search-endpoint";
    public string VectorSearchIndex { get; set; } = "workspace.bgm.gold_track_catalog_index";
    public string EmbeddingEndpoint { get; set; } = "databricks-bge-large-en";
    public string ClassificationEndpoint { get; set; } = "databricks-meta-llama-3-3-70b-instruct";

    public string FullyQualifiedSchema => $"{Catalog}.{Schema}";
}
