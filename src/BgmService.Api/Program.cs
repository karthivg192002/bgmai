using BgmService.Api.Endpoints;
using BgmService.Api.Options;
using BgmService.Api.Services;
using StackExchange.Redis;

var builder = WebApplication.CreateBuilder(args);

builder.Services.Configure<DatabricksOptions>(builder.Configuration.GetSection(DatabricksOptions.SectionName));

// Auth: prefer OAuth as the app's own Databricks Apps service-principal identity
// (DATABRICKS_CLIENT_ID/SECRET, auto-provisioned by the platform -- no PAT involved). Falls back
// to a Personal Access Token (DATABRICKS_TOKEN) for local/dev runs outside Databricks Apps.
var clientId = Environment.GetEnvironmentVariable("DATABRICKS_CLIENT_ID");
var clientSecret = Environment.GetEnvironmentVariable("DATABRICKS_CLIENT_SECRET");
var patToken = Environment.GetEnvironmentVariable("DATABRICKS_TOKEN");
var databricksHost = builder.Configuration[$"{DatabricksOptions.SectionName}:Host"]
    ?? throw new InvalidOperationException("Databricks:Host must be configured.");

builder.Services.AddHttpClient("databricks-oauth");

if (!string.IsNullOrEmpty(clientId) && !string.IsNullOrEmpty(clientSecret))
{
    builder.Services.AddSingleton<IDatabricksTokenProvider>(sp =>
    {
        var http = sp.GetRequiredService<IHttpClientFactory>().CreateClient("databricks-oauth");
        return new OAuthTokenProvider(http, databricksHost, clientId, clientSecret);
    });
}
else if (!string.IsNullOrEmpty(patToken))
{
    builder.Services.AddSingleton<IDatabricksTokenProvider>(new StaticTokenProvider(patToken));
}
else
{
    throw new InvalidOperationException(
        "Either DATABRICKS_CLIENT_ID + DATABRICKS_CLIENT_SECRET or DATABRICKS_TOKEN must be set.");
}

builder.Services.AddTransient<DatabricksAuthHandler>();

builder.Services.AddHttpClient<IDatabricksClient, DatabricksClient>((sp, http) =>
{
    http.BaseAddress = new Uri(databricksHost);
    http.Timeout = TimeSpan.FromSeconds(60);
}).AddHttpMessageHandler<DatabricksAuthHandler>();

builder.Services.AddMemoryCache();

var redisConnectionString = builder.Configuration["Redis:ConnectionString"];
if (!string.IsNullOrWhiteSpace(redisConnectionString))
{
    builder.Services.AddSingleton<IConnectionMultiplexer>(
        _ => ConnectionMultiplexer.Connect(redisConnectionString));
    builder.Services.AddSingleton<ICacheService, RedisCacheService>();
}
else
{
    builder.Services.AddSingleton<ICacheService, InMemoryCacheService>();
}

builder.Services.AddEndpointsApiExplorer();
builder.Services.AddSwaggerGen(options =>
{
    options.SwaggerDoc("v1", new() { Title = "Infinity Studio BGM Service", Version = "v1" });
});

// Browser-based test/demo UIs (e.g. a static page or Artifact hosted on a different origin) need
// to call this API directly -- fine for local/dev testing, tighten the origin list for production.
builder.Services.AddCors(options =>
{
    options.AddDefaultPolicy(policy => policy.AllowAnyOrigin().AllowAnyHeader().AllowAnyMethod());
});

var app = builder.Build();

app.UseCors();

app.UseSwagger();
app.UseSwaggerUI();

app.MapMusicEndpoints();
app.MapHealthEndpoints();

app.Run();
