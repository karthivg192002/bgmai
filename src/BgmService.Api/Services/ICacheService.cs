namespace BgmService.Api.Services;

public interface ICacheService
{
    string BackendName { get; }

    Task<T?> GetAsync<T>(string key, CancellationToken ct = default) where T : class;

    Task SetAsync<T>(string key, T value, TimeSpan ttl, CancellationToken ct = default) where T : class;
}
