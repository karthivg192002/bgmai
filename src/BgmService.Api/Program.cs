using BgmService.Api.Endpoints;
using BgmService.Api.Options;
using BgmService.Api.Services;
using StackExchange.Redis;

var builder = WebApplication.CreateBuilder(args);

builder.Services.Configure<DatabricksOptions>(builder.Configuration.GetSection(DatabricksOptions.SectionName));
builder.Services.PostConfigure<DatabricksOptions>(opts =>
{
    // Token is a live credential -- only ever taken from the environment, never from appsettings*.json.
    var token = builder.Configuration["DATABRICKS_TOKEN"] ?? Environment.GetEnvironmentVariable("DATABRICKS_TOKEN");
    opts.Token = token ?? throw new InvalidOperationException(
        "DATABRICKS_TOKEN environment variable is required and was not set.");
});

builder.Services.AddHttpClient<IDatabricksClient, DatabricksClient>((sp, http) =>
{
    var opts = builder.Configuration.GetSection(DatabricksOptions.SectionName).Get<DatabricksOptions>()
               ?? new DatabricksOptions();
    var token = Environment.GetEnvironmentVariable("DATABRICKS_TOKEN")
                ?? throw new InvalidOperationException("DATABRICKS_TOKEN environment variable is required.");
    http.BaseAddress = new Uri(opts.Host);
    http.DefaultRequestHeaders.Authorization = new("Bearer", token);
    http.Timeout = TimeSpan.FromSeconds(60);
});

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

var app = builder.Build();

app.UseSwagger();
app.UseSwaggerUI();

app.MapMusicEndpoints();
app.MapHealthEndpoints();

app.Run();
