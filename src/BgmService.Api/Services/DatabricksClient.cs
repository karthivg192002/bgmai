using System.Text;
using System.Text.Json;
using BgmService.Api.Options;
using Microsoft.Extensions.Options;

namespace BgmService.Api.Services;

public class DatabricksClient : IDatabricksClient
{
    private readonly HttpClient _http;
    private readonly DatabricksOptions _options;
    private readonly ILogger<DatabricksClient> _logger;

    public DatabricksClient(HttpClient http, IOptions<DatabricksOptions> options, ILogger<DatabricksClient> logger)
    {
        _http = http;
        _options = options.Value;
        _logger = logger;
    }

    public async Task<List<Dictionary<string, string?>>> ExecuteSqlAsync(
        string statement, IDictionary<string, string>? parameters = null, CancellationToken ct = default)
    {
        var body = new
        {
            statement,
            warehouse_id = _options.WarehouseId,
            wait_timeout = "30s",
            on_wait_timeout = "CONTINUE",
            parameters = parameters?.Select(p => new { name = p.Key, value = p.Value, type = "STRING" }).ToArray(),
        };

        using var response = await _http.PostAsJsonAsync("/api/2.0/sql/statements", body, ct);
        response.EnsureSuccessStatusCode();
        var doc = await response.Content.ReadFromJsonAsync<JsonDocument>(cancellationToken: ct)
                  ?? throw new InvalidOperationException("Empty statement execution response");

        var root = doc.RootElement;
        var statementId = root.GetProperty("statement_id").GetString()!;
        var state = root.GetProperty("status").GetProperty("state").GetString();

        while (state is "PENDING" or "RUNNING")
        {
            await Task.Delay(1000, ct);
            using var poll = await _http.GetAsync($"/api/2.0/sql/statements/{statementId}", ct);
            poll.EnsureSuccessStatusCode();
            doc = await poll.Content.ReadFromJsonAsync<JsonDocument>(cancellationToken: ct)
                  ?? throw new InvalidOperationException("Empty statement poll response");
            root = doc.RootElement;
            state = root.GetProperty("status").GetProperty("state").GetString();
        }

        if (state != "SUCCEEDED")
        {
            var errorText = root.GetProperty("status").TryGetProperty("error", out var err)
                ? err.ToString() : state;
            throw new InvalidOperationException($"SQL statement failed ({state}): {errorText}\nSQL: {statement}");
        }

        var rows = new List<Dictionary<string, string?>>();
        if (!root.TryGetProperty("result", out var result) || !result.TryGetProperty("data_array", out _))
            return rows; // e.g. DDL/DML with no rows

        var columns = root.GetProperty("manifest").GetProperty("schema").GetProperty("columns")
            .EnumerateArray().Select(c => c.GetProperty("name").GetString()!).ToArray();

        foreach (var rowElement in result.GetProperty("data_array").EnumerateArray())
        {
            var row = new Dictionary<string, string?>();
            int i = 0;
            foreach (var cell in rowElement.EnumerateArray())
            {
                row[columns[i]] = cell.ValueKind == JsonValueKind.Null ? null : cell.GetString();
                i++;
            }
            rows.Add(row);
        }
        return rows;
    }

    public async Task UploadFileAsync(string volumePath, Stream content, CancellationToken ct = default)
    {
        var encodedPath = string.Join('/', volumePath.Split('/').Select(Uri.EscapeDataString));
        using var streamContent = new StreamContent(content);
        streamContent.Headers.ContentType = new("application/octet-stream");
        using var response = await _http.PutAsync($"/api/2.0/fs/files{encodedPath}", streamContent, ct);
        if (!response.IsSuccessStatusCode)
        {
            var errorBody = await response.Content.ReadAsStringAsync(ct);
            throw new InvalidOperationException($"Databricks file upload failed ({response.StatusCode}): {errorBody}");
        }
    }

    public async Task<long> TriggerJobRunAsync(IDictionary<string, string> jobParameters, CancellationToken ct = default)
    {
        var body = new { job_id = _options.JobId, job_parameters = jobParameters };
        using var response = await _http.PostAsJsonAsync("/api/2.1/jobs/run-now", body, ct);
        response.EnsureSuccessStatusCode();
        var doc = await response.Content.ReadFromJsonAsync<JsonDocument>(cancellationToken: ct)!;
        return doc!.RootElement.GetProperty("run_id").GetInt64();
    }

    public async Task<float[]> GetEmbeddingAsync(string text, CancellationToken ct = default)
    {
        var body = new { input = new[] { text } };
        using var response = await _http.PostAsJsonAsync(
            $"/serving-endpoints/{_options.EmbeddingEndpoint}/invocations", body, ct);
        response.EnsureSuccessStatusCode();
        var doc = await response.Content.ReadFromJsonAsync<JsonDocument>(cancellationToken: ct)!;
        var embeddingElement = doc!.RootElement.GetProperty("data")[0].GetProperty("embedding");
        return embeddingElement.EnumerateArray().Select(e => e.GetSingle()).ToArray();
    }

    public async Task<List<VectorSearchHit>> QueryVectorSearchAsync(
        float[] queryVector, int numResults, string[] columns, CancellationToken ct = default)
    {
        var body = new
        {
            columns,
            query_vector = queryVector,
            num_results = numResults,
        };
        using var response = await _http.PostAsJsonAsync(
            $"/api/2.0/vector-search/indexes/{_options.VectorSearchIndex}/query", body, ct);
        response.EnsureSuccessStatusCode();
        var doc = await response.Content.ReadFromJsonAsync<JsonDocument>(cancellationToken: ct)!;
        var root = doc!.RootElement;

        var columnNames = root.GetProperty("manifest").GetProperty("columns")
            .EnumerateArray().Select(c => c.GetProperty("name").GetString()!).ToArray();
        var scoreIndex = Array.IndexOf(columnNames, "score");
        var trackIdIndex = Array.IndexOf(columnNames, "track_id");

        var hits = new List<VectorSearchHit>();
        if (!root.GetProperty("result").TryGetProperty("data_array", out var dataArray))
            return hits;

        foreach (var rowElement in dataArray.EnumerateArray())
        {
            var cells = rowElement.EnumerateArray().ToArray();
            var rowDict = new Dictionary<string, object?>();
            for (int i = 0; i < columnNames.Length; i++)
            {
                if (i == scoreIndex) continue;
                rowDict[columnNames[i]] = cells[i].ValueKind switch
                {
                    JsonValueKind.Null => null,
                    JsonValueKind.Number => cells[i].GetDouble(),
                    JsonValueKind.String => cells[i].GetString(),
                    JsonValueKind.Array => cells[i].EnumerateArray().Select(e => e.GetString()).ToArray(),
                    _ => cells[i].ToString(),
                };
            }
            var score = scoreIndex >= 0 ? cells[scoreIndex].GetDouble() : 0.0;
            var trackId = trackIdIndex >= 0 ? cells[trackIdIndex].GetString() ?? "" : "";
            hits.Add(new VectorSearchHit(trackId, score, rowDict));
        }
        return hits;
    }

    public async Task<bool> PingSqlWarehouseAsync(CancellationToken ct = default)
    {
        try
        {
            await ExecuteSqlAsync("SELECT 1", null, ct);
            return true;
        }
        catch (Exception ex)
        {
            _logger.LogWarning(ex, "SQL warehouse ping failed");
            return false;
        }
    }

    public async Task<bool> PingVectorSearchAsync(CancellationToken ct = default)
    {
        try
        {
            using var response = await _http.GetAsync(
                $"/api/2.0/vector-search/endpoints/{_options.VectorSearchEndpoint}", ct);
            if (!response.IsSuccessStatusCode) return false;
            var doc = await response.Content.ReadFromJsonAsync<JsonDocument>(cancellationToken: ct)!;
            var state = doc!.RootElement.GetProperty("endpoint_status").GetProperty("state").GetString();
            return state == "ONLINE";
        }
        catch (Exception ex)
        {
            _logger.LogWarning(ex, "Vector Search ping failed");
            return false;
        }
    }
}
