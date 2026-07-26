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

        // Plain 200 with no Databricks dependency -- platform readiness/liveness probes (Databricks
        // Apps, Kubernetes) hit "/" and a redirect or a dependency-backed check here can read as
        // unhealthy even when the process itself is fine.
        app.MapGet("/", () => Results.Text("BGM Service is running. See /swagger for API docs."));
    }
}
