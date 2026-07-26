namespace BgmService.Api.Services;

public interface IDatabricksTokenProvider
{
    Task<string> GetTokenAsync(CancellationToken ct = default);
}
