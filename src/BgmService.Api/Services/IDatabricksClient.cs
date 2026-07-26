namespace BgmService.Api.Services;

public record VectorSearchHit(string TrackId, double Score, Dictionary<string, object?> Columns);

public interface IDatabricksClient
{
    /// <summary>Rows keyed by column name; scalar values as their raw string form (SQL Statement
    /// Execution API returns JSON-array-of-strings), so callers parse numerics/arrays as needed.
    /// Use `parameters` (bound as Databricks named parameters, e.g. `:track_id` in the statement)
    /// for any user-supplied value -- never string-interpolate untrusted input into `statement`.</summary>
    Task<List<Dictionary<string, string?>>> ExecuteSqlAsync(
        string statement, IDictionary<string, string>? parameters = null, CancellationToken ct = default);

    Task UploadFileAsync(string volumePath, Stream content, CancellationToken ct = default);

    Task<long> TriggerJobRunAsync(IDictionary<string, string> jobParameters, CancellationToken ct = default);

    Task<float[]> GetEmbeddingAsync(string text, CancellationToken ct = default);

    Task<List<VectorSearchHit>> QueryVectorSearchAsync(
        float[] queryVector, int numResults, string[] columns, CancellationToken ct = default);

    Task<bool> PingSqlWarehouseAsync(CancellationToken ct = default);

    Task<bool> PingVectorSearchAsync(CancellationToken ct = default);
}
