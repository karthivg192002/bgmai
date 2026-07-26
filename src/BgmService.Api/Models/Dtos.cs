namespace BgmService.Api.Models;

public record UploadResponse(string TrackId, string Status, long JobRunId, string Message);

public record TrackStatusEntry(string Stage, string Status, string? ErrorMessage, DateTime UpdatedTime);

public record TrackStatusResponse(string TrackId, string OverallStatus, IReadOnlyList<TrackStatusEntry> Stages);

public record AudioFeaturesDto(
    double? Bpm,
    double? Tempo,
    string? MusicalKey,
    string? Mode,
    double? LoudnessDb,
    double? DurationSec,
    double? Energy,
    double? Danceability,
    double? Acousticness,
    double? Instrumentalness,
    double? Valence);

public record EmotionDto(
    string? PrimaryEmotion,
    string? SecondaryEmotion,
    string? Intensity,
    string? Mood,
    double? Confidence,
    IReadOnlyList<string>? Tags);

public record TrackDto(
    string TrackId,
    string? FileName,
    AudioFeaturesDto Features,
    EmotionDto Emotion);

public record RecommendRequest(
    string? Emotion,
    string? Scene,
    string? Intensity,
    int TopK = 10);

public record RecommendedTrackDto(
    string TrackId,
    string? FileName,
    string? PrimaryEmotion,
    string? SecondaryEmotion,
    string? Mood,
    string? Intensity,
    double? Bpm,
    double? Energy,
    double? Valence,
    double Score);

public record RecommendResponse(
    string QueryText,
    bool CacheHit,
    IReadOnlyList<RecommendedTrackDto> Tracks);

public record HealthStatus(
    string Status,
    bool SqlWarehouseReachable,
    bool VectorSearchReachable,
    string CacheBackend);
