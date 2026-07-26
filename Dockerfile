FROM mcr.microsoft.com/dotnet/sdk:9.0 AS build
WORKDIR /src

COPY src/BgmService.Api/BgmService.Api.csproj src/BgmService.Api/
RUN dotnet restore src/BgmService.Api/BgmService.Api.csproj

COPY src/BgmService.Api/ src/BgmService.Api/
RUN dotnet publish src/BgmService.Api/BgmService.Api.csproj -c Release -o /app --no-restore

FROM mcr.microsoft.com/dotnet/aspnet:9.0 AS runtime
WORKDIR /app

RUN useradd --uid 5678 --user-group appuser
USER appuser

COPY --from=build /app .

ENV ASPNETCORE_URLS=http://+:8080
EXPOSE 8080

ENTRYPOINT ["dotnet", "BgmService.Api.dll"]
