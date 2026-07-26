using System.Globalization;
using System.Text.Json;

namespace BgmService.Api.Services;

public static class RowParsing
{
    public static double? Double(this Dictionary<string, string?> row, string column)
    {
        if (!row.TryGetValue(column, out var raw) || raw is null) return null;
        return double.TryParse(raw, NumberStyles.Float, CultureInfo.InvariantCulture, out var value) ? value : null;
    }

    public static string? Str(this Dictionary<string, string?> row, string column)
        => row.TryGetValue(column, out var raw) ? raw : null;

    public static List<string>? Tags(this Dictionary<string, string?> row, string column)
    {
        var raw = row.Str(column);
        if (string.IsNullOrWhiteSpace(raw)) return null;
        try
        {
            return JsonSerializer.Deserialize<List<string>>(raw);
        }
        catch (JsonException)
        {
            return null;
        }
    }
}
