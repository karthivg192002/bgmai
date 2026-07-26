using System.Net.Http.Headers;

namespace BgmService.Api.Services;

public class DatabricksAuthHandler : DelegatingHandler
{
    private readonly IDatabricksTokenProvider _tokenProvider;

    public DatabricksAuthHandler(IDatabricksTokenProvider tokenProvider)
    {
        _tokenProvider = tokenProvider;
    }

    protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken ct)
    {
        var token = await _tokenProvider.GetTokenAsync(ct);
        request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", token);
        return await base.SendAsync(request, ct);
    }
}
