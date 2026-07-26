using Microsoft.Extensions.Caching.Memory;

namespace BgmService.Api.Services;

/// <summary>Fallback cache used when no Redis connection string is configured -- keeps the
/// API runnable on a single instance without any external dependency for local/dev/demo use.</summary>
public class InMemoryCacheService : ICacheService
{
    private readonly IMemoryCache _cache;

    public string BackendName => "in-memory";

    public InMemoryCacheService(IMemoryCache cache)
    {
        _cache = cache;
    }

    public Task<T?> GetAsync<T>(string key, CancellationToken ct = default) where T : class
    {
        _cache.TryGetValue(key, out T? value);
        return Task.FromResult(value);
    }

    public Task SetAsync<T>(string key, T value, TimeSpan ttl, CancellationToken ct = default) where T : class
    {
        _cache.Set(key, value, ttl);
        return Task.CompletedTask;
    }
}
