using System.Text.RegularExpressions;
using BgmService.Api.Models;
using BgmService.Api.Options;
using BgmService.Api.Services;
using Microsoft.Extensions.Options;

namespace BgmService.Api.Endpoints;

public static class MusicEndpoints
{
    private static readonly Regex UnsafeFileNameChars = new(@"[^a-zA-Z0-9._-]", RegexOptions.Compiled);

    public static void MapMusicEndpoints(this WebApplication app)
    {
        var group = app.MapGroup("/api/music").WithTags("Music");

        group.MapPost("/upload", UploadTrack).DisableAntiforgery();
        group.MapGet("/{trackId}/status", GetTrackStatus);
        group.MapGet("/{trackId}", GetTrack);
        group.MapGet("/", ListTracks);
        group.MapPost("/recommend", Recommend);
    }

    private static async Task<IResult> UploadTrack(
        IFormFile file,
        IDatabricksClient databricks,
        IOptions<DatabricksOptions> options,
        CancellationToken ct)
    {
        if (file.Length == 0)
            return Results.BadRequest(new { error = "Empty file" });

        var trackId = "trk_" + Guid.NewGuid().ToString("N");
        var safeName = UnsafeFileNameChars.Replace(Path.GetFileName(file.FileName), "_");
        var opts = options.Value;
        var volumePath = $"/Volumes/{opts.Catalog}/{opts.Schema}/audio_raw/{trackId}__{safeName}";

        await using (var stream = file.OpenReadStream())
        {
            await databricks.UploadFileAsync(volumePath, stream, ct);
        }

        await databricks.ExecuteSqlAsync(
            $"""
             MERGE INTO {opts.FullyQualifiedSchema}.track_processing_status AS target
             USING (SELECT :track_id AS track_id, 'upload' AS stage, 'completed' AS status,
                            CAST(NULL AS BIGINT) AS job_run_id, CAST(NULL AS STRING) AS error_message,
                            current_timestamp() AS updated_time) AS source
             ON target.track_id = source.track_id AND target.stage = source.stage
             WHEN MATCHED THEN UPDATE SET *
             WHEN NOT MATCHED THEN INSERT *
             """,
            new Dictionary<string, string> { ["track_id"] = trackId }, ct);

        var runId = await databricks.TriggerJobRunAsync(
            new Dictionary<string, string> { ["track_id"] = trackId, ["batch_limit"] = "1" }, ct);

        await databricks.ExecuteSqlAsync(
            $"""
             UPDATE {opts.FullyQualifiedSchema}.track_processing_status
             SET job_run_id = :job_run_id
             WHERE track_id = :track_id AND stage = 'upload'
             """,
            new Dictionary<string, string> { ["track_id"] = trackId, ["job_run_id"] = runId.ToString() }, ct);

        return Results.Accepted($"/api/music/{trackId}/status",
            new UploadResponse(trackId, "Processing", runId,
                "File uploaded; pipeline run triggered. Poll the status URL for progress."));
    }

    private static async Task<IResult> GetTrackStatus(
        string trackId, IDatabricksClient databricks, IOptions<DatabricksOptions> options, CancellationToken ct)
    {
        var schema = options.Value.FullyQualifiedSchema;
        var rows = await databricks.ExecuteSqlAsync(
            $"""
             SELECT stage, status, error_message, updated_time
             FROM {schema}.track_processing_status
             WHERE track_id = :track_id
             ORDER BY updated_time
             """,
            new Dictionary<string, string> { ["track_id"] = trackId }, ct);

        if (rows.Count == 0)
            return Results.NotFound(new { error = $"Unknown track_id '{trackId}'" });

        var stages = rows.Select(r => new TrackStatusEntry(
            r.Str("stage") ?? "", r.Str("status") ?? "", r.Str("error_message"),
            DateTime.TryParse(r.Str("updated_time"), out var t) ? t : DateTime.MinValue)).ToList();

        var overall = stages.Any(s => s.Status == "failed") ? "Failed"
            : stages.Any(s => s.Stage == "pipeline" && s.Status == "completed") ? "Completed"
            : "Processing";

        return Results.Ok(new TrackStatusResponse(trackId, overall, stages));
    }

    private static async Task<IResult> GetTrack(
        string trackId, IDatabricksClient databricks, IOptions<DatabricksOptions> options, CancellationToken ct)
    {
        var schema = options.Value.FullyQualifiedSchema;
        var rows = await databricks.ExecuteSqlAsync(
            $"SELECT * FROM {schema}.gold_track_catalog WHERE track_id = :track_id",
            new Dictionary<string, string> { ["track_id"] = trackId }, ct);

        if (rows.Count == 0)
            return Results.NotFound(new { error = $"Track '{trackId}' not found in gold catalog (still processing?)" });

        return Results.Ok(ToTrackDto(rows[0]));
    }

    private static async Task<IResult> ListTracks(
        IDatabricksClient databricks, IOptions<DatabricksOptions> options,
        string? emotion, int limit, CancellationToken ct)
    {
        var schema = options.Value.FullyQualifiedSchema;
        var take = limit is > 0 and <= 500 ? limit : 50;
        var where = string.IsNullOrWhiteSpace(emotion) ? "" : "WHERE lower(primary_emotion) = lower(:emotion)";
        var parameters = string.IsNullOrWhiteSpace(emotion)
            ? null : new Dictionary<string, string> { ["emotion"] = emotion };

        var rows = await databricks.ExecuteSqlAsync(
            $"SELECT * FROM {schema}.gold_track_catalog {where} LIMIT {take}", parameters, ct);

        return Results.Ok(rows.Select(ToTrackDto).ToList());
    }

    private static async Task<IResult> Recommend(
        RecommendRequest request,
        IDatabricksClient databricks,
        ICacheService cache,
        CancellationToken ct)
    {
        var topK = request.TopK is > 0 and <= 100 ? request.TopK : 10;
        var queryText = string.Join(". ", new[]
        {
            request.Emotion is not null ? $"Emotion: {request.Emotion}" : null,
            request.Scene is not null ? $"Scene: {request.Scene}" : null,
            request.Intensity is not null ? $"Intensity: {request.Intensity}" : null,
        }.Where(s => s is not null));

        if (string.IsNullOrWhiteSpace(queryText))
            return Results.BadRequest(new { error = "Provide at least one of emotion, scene, intensity" });

        var cacheKey = $"recommend:{queryText.ToLowerInvariant()}:{topK}";
        var cached = await cache.GetAsync<List<RecommendedTrackDto>>(cacheKey, ct);
        if (cached is not null)
            return Results.Ok(new RecommendResponse(queryText, true, cached));

        var vector = await databricks.GetEmbeddingAsync(queryText, ct);
        var hits = await databricks.QueryVectorSearchAsync(
            vector, topK,
            new[]
            {
                "track_id", "file_name", "primary_emotion", "secondary_emotion",
                "mood", "intensity", "bpm", "energy", "valence",
            }, ct);

        var tracks = hits.Select(h => new RecommendedTrackDto(
            h.TrackId,
            h.Columns.GetValueOrDefault("file_name") as string,
            h.Columns.GetValueOrDefault("primary_emotion") as string,
            h.Columns.GetValueOrDefault("secondary_emotion") as string,
            h.Columns.GetValueOrDefault("mood") as string,
            h.Columns.GetValueOrDefault("intensity") as string,
            h.Columns.GetValueOrDefault("bpm") as double?,
            h.Columns.GetValueOrDefault("energy") as double?,
            h.Columns.GetValueOrDefault("valence") as double?,
            h.Score)).ToList();

        await cache.SetAsync(cacheKey, tracks, TimeSpan.FromMinutes(5), ct);
        return Results.Ok(new RecommendResponse(queryText, false, tracks));
    }

    private static TrackDto ToTrackDto(Dictionary<string, string?> row) => new(
        row.Str("track_id") ?? "",
        row.Str("file_name"),
        new AudioFeaturesDto(
            row.Double("bpm"), row.Double("tempo"), row.Str("musical_key"), row.Str("mode"),
            row.Double("loudness_db"), row.Double("duration_sec"), row.Double("energy"),
            row.Double("danceability"), row.Double("acousticness"), row.Double("instrumentalness"),
            row.Double("valence")),
        new EmotionDto(
            row.Str("primary_emotion"), row.Str("secondary_emotion"), row.Str("intensity"),
            row.Str("mood"), row.Double("confidence"), row.Tags("tags")));
}
