class ApiConfig {
  /// Base URL of the API.
  /// Defaults to the Railway production deployment endpoint.
  static const String baseUrl = String.fromEnvironment(
    'NEWZZ_API_BASE_URL',
    defaultValue: 'https://newzz-api-production-5e6d9396.up.railway.app',
  );
}
