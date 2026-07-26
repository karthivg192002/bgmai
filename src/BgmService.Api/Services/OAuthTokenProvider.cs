using System.Text.Json;

namespace BgmService.Api.Services;

/// <summary>Production auth for Databricks Apps: exchanges the app's own auto-provisioned
/// OAuth service-principal credentials (DATABRICKS_CLIENT_ID / DATABRICKS_CLIENT_SECRET) for a
/// short-lived access token via the client-credentials grant, caching until near expiry. No
/// Personal Access Token is ever involved -- the app authenticates as itself.</summary>
public class OAuthTokenProvider : IDatabricksTokenProvider
{
    private readonly HttpClient _http;
    private readonly string _clientId;
    private readonly string _clientSecret;
    private readonly SemaphoreSlim _lock = new(1, 1);
    private string? _cachedToken;
    private DateTimeOffset _expiresAt = DateTimeOffset.MinValue;

    public OAuthTokenProvider(HttpClient http, string host, string clientId, string clientSecret)
    {
        _http = http;
        _http.BaseAddress = new Uri(host);
        _clientId = clientId;
        _clientSecret = clientSecret;
    }

    public async Task<string> GetTokenAsync(CancellationToken ct = default)
    {
        if (_cachedToken is not null && DateTimeOffset.UtcNow < _expiresAt - TimeSpan.FromSeconds(60))
            return _cachedToken;

        await _lock.WaitAsync(ct);
        try
        {
            if (_cachedToken is not null && DateTimeOffset.UtcNow < _expiresAt - TimeSpan.FromSeconds(60))
                return _cachedToken;

            var form = new Dictionary<string, string>
            {
                ["grant_type"] = "client_credentials",
                ["client_id"] = _clientId,
                ["client_secret"] = _clientSecret,
                ["scope"] = "all-apis",
            };
            using var response = await _http.PostAsync("/oidc/v1/token", new FormUrlEncodedContent(form), ct);
            response.EnsureSuccessStatusCode();
            var doc = await response.Content.ReadFromJsonAsync<JsonDocument>(cancellationToken: ct)
                      ?? throw new InvalidOperationException("Empty OAuth token response");
            var root = doc.RootElement;
            _cachedToken = root.GetProperty("access_token").GetString()!;
            var expiresIn = root.TryGetProperty("expires_in", out var e) ? e.GetInt32() : 3600;
            _expiresAt = DateTimeOffset.UtcNow.AddSeconds(expiresIn);
            return _cachedToken;
        }
        finally
        {
            _lock.Release();
        }
    }
}
