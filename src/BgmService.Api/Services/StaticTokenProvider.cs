namespace BgmService.Api.Services;

/// <summary>Local/dev auth: a Personal Access Token supplied via the DATABRICKS_TOKEN env var.</summary>
public class StaticTokenProvider : IDatabricksTokenProvider
{
    private readonly string _token;

    public StaticTokenProvider(string token)
    {
        _token = token;
    }

    public Task<string> GetTokenAsync(CancellationToken ct = default) => Task.FromResult(_token);
}
