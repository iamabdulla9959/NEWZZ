class UserPreferencesOut {
  final String deviceId;
  final List<String> categoryOrder;
  final String preferredLanguage;
  final String? preferredState;
  final DateTime? createdAt;
  final DateTime? updatedAt;

  UserPreferencesOut({
    required this.deviceId,
    required this.categoryOrder,
    this.preferredLanguage = 'en',
    this.preferredState,
    this.createdAt,
    this.updatedAt,
  });

  factory UserPreferencesOut.fromJson(Map<String, dynamic> json) {
    return UserPreferencesOut(
      deviceId: json['device_id']?.toString() ?? '',
      categoryOrder: (json['category_order'] as List?)?.map((e) => e.toString()).toList() ?? [],
      preferredLanguage: json['preferred_language']?.toString() ?? 'en',
      preferredState: json['preferred_state']?.toString(),
      createdAt: json['created_at'] != null ? DateTime.tryParse(json['created_at'].toString()) : null,
      updatedAt: json['updated_at'] != null ? DateTime.tryParse(json['updated_at'].toString()) : null,
    );
  }
}
