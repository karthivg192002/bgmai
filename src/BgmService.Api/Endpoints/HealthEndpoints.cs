using BgmService.Api.Models;
using BgmService.Api.Services;

namespace BgmService.Api.Endpoints;

public static class HealthEndpoints
{
    public static void MapHealthEndpoints(this WebApplication app)
    {
        app.MapGet("/api/health", async (IDatabricksClient databricks, ICacheService cache, CancellationToken ct) =>
        {
            var sqlOk = await databricks.PingSqlWarehouseAsync(ct);
            var vectorOk = await databricks.PingVectorSearchAsync(ct);
            var status = sqlOk && vectorOk ? "Healthy" : "Degraded";
            return Results.Ok(new HealthStatus(status, sqlOk, vectorOk, cache.BackendName));
        }).WithTags("Health");

        app.MapGet("/", () => Results.Redirect("/swagger"));
    }
}
