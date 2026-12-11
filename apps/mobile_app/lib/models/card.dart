import 'card_source.dart';

class CardOut {
  final String id;
  final String headline;
  final String summary;
  final String category;
  final String verifiedStatus;
  final String? verificationType;
  final int corroborationCount;
  final bool isSingleSource;
  final DateTime? createdAt;
  final DateTime? publishedAt;
  final DateTime? newzzPublishedAt;
  final String? district;
  final String? state;
  final double objectiveScore;
  final int priorityScore;
  final double importanceScore;
  final String importanceLevel;
  final String importanceExplanation;
  final double urgencyScore;
  final double freshnessScore;
  final double verificationScore;
  final double personalRelevanceScore;
  final double finalFeedScore;
  final String priorityReason;
  final Map<String, dynamic>? impactEvidence;
  final String? imageUrl;
  final String? imageAuthor;
  final String? imageAuthorUrl;
  final bool imageIsIllustrative;
  final String? imageCaption;
  final String? imageSourceName;
  final String? imageSourceUrl;
  final String? issuingAuthority;
  final String? applicablePeriod;
  final List<String> summarySupportingSources;
  final List<CardSourceOut> sources;
  final String originalLanguage;
  final String? translationLanguage;
  final String translationStatus;
  final String? translatedHeadline;
  final String? translatedSummary;
  final String? translatedWhy;
  final String? translationProvider;
  final bool rtl;

  CardOut({
    required this.id,
    required this.headline,
    required this.summary,
    required this.category,
    required this.verifiedStatus,
    this.verificationType,
    required this.corroborationCount,
    required this.isSingleSource,
    this.createdAt,
    this.publishedAt,
    this.newzzPublishedAt,
    this.district,
    this.state,
    required this.objectiveScore,
    required this.priorityScore,
    required this.importanceScore,
    this.importanceLevel = 'Low',
    this.importanceExplanation = '',
    required this.urgencyScore,
    required this.freshnessScore,
    required this.verificationScore,
    required this.personalRelevanceScore,
    required this.finalFeedScore,
    required this.priorityReason,
    this.impactEvidence,
    this.imageUrl,
    this.imageAuthor,
    this.imageAuthorUrl,
    this.imageIsIllustrative = false,
    this.imageCaption,
    this.imageSourceName,
    this.imageSourceUrl,
    this.issuingAuthority,
    this.applicablePeriod,
    this.summarySupportingSources = const [],
    required this.sources,
    this.originalLanguage = 'en',
    this.translationLanguage,
    this.translationStatus = 'original',
    this.translatedHeadline,
    this.translatedSummary,
    this.translatedWhy,
    this.translationProvider,
    this.rtl = false,
  });

  bool get hasTranslation =>
      translationStatus == 'translated' &&
      (translatedHeadline?.isNotEmpty ?? false);

  String effectiveHeadline({bool forceOriginal = false}) {
    if (!forceOriginal && hasTranslation) {
      return translatedHeadline!;
    }
    return headline;
  }

  String effectiveSummary({bool forceOriginal = false}) {
    if (!forceOriginal && hasTranslation && (translatedSummary?.isNotEmpty ?? false)) {
      return translatedSummary!;
    }
    return summary;
  }

  String effectiveWhy({bool forceOriginal = false}) {
    if (!forceOriginal && hasTranslation && (translatedWhy?.isNotEmpty ?? false)) {
      return translatedWhy!;
    }
    return priorityReason;
  }

  CardOut applyTranslationPayload(Map<String, dynamic> payload) {
    final status = payload['status']?.toString() ?? 'unavailable';
    final lang = payload['target_language']?.toString() ?? translationLanguage;
    final isTranslated = status == 'translated' &&
        (payload['translated_headline']?.toString().isNotEmpty ?? false);
    return CardOut(
      id: id,
      headline: headline,
      summary: summary,
      category: category,
      verifiedStatus: verifiedStatus,
      verificationType: verificationType,
      corroborationCount: corroborationCount,
      isSingleSource: isSingleSource,
      createdAt: createdAt,
      publishedAt: publishedAt,
      newzzPublishedAt: newzzPublishedAt,
      district: district,
      state: state,
      objectiveScore: objectiveScore,
      priorityScore: priorityScore,
      importanceScore: importanceScore,
      urgencyScore: urgencyScore,
      freshnessScore: freshnessScore,
      verificationScore: verificationScore,
      personalRelevanceScore: personalRelevanceScore,
      finalFeedScore: finalFeedScore,
      priorityReason: priorityReason,
      impactEvidence: impactEvidence,
      imageUrl: imageUrl,
      imageAuthor: imageAuthor,
      imageAuthorUrl: imageAuthorUrl,
      imageIsIllustrative: imageIsIllustrative,
      imageCaption: imageCaption,
      imageSourceName: imageSourceName,
      imageSourceUrl: imageSourceUrl,
      issuingAuthority: issuingAuthority,
      applicablePeriod: applicablePeriod,
      summarySupportingSources: summarySupportingSources,
      sources: sources,
      originalLanguage: originalLanguage,
      translationLanguage: lang,
      translationStatus: isTranslated ? 'translated' : status,
      translatedHeadline: isTranslated ? payload['translated_headline']?.toString() : null,
      translatedSummary: isTranslated ? payload['translated_summary']?.toString() : null,
      translatedWhy: isTranslated ? payload['translated_why']?.toString() : null,
      translationProvider: payload['provider']?.toString() ?? translationProvider,
      rtl: payload['rtl'] as bool? ?? rtl,
    );
  }

  factory CardOut.fromJson(Map<String, dynamic> json) {
    return CardOut(
      id: json['id']?.toString() ?? '',
      headline: json['headline']?.toString() ?? 'No Headline',
      summary: json['summary']?.toString() ?? '',
      category: json['category']?.toString() ?? 'General',
      verifiedStatus: json['verified_status']?.toString() ?? 'draft',
      verificationType: json['verification_type']?.toString(),
      corroborationCount: json['corroboration_count'] as int? ?? 1,
      isSingleSource: json['is_single_source'] as bool? ?? true,
      createdAt: json['created_at'] != null ? DateTime.tryParse(json['created_at'].toString()) : null,
      publishedAt: json['published_at'] != null ? DateTime.tryParse(json['published_at'].toString()) : null,
      newzzPublishedAt: json['newzz_published_at'] != null ? DateTime.tryParse(json['newzz_published_at'].toString()) : null,
      district: json['district']?.toString(),
      state: json['state']?.toString(),
      objectiveScore: (json['objective_score'] as num?)?.toDouble() ?? 0.0,
      priorityScore: json['priority_score'] as int? ?? 5,
      importanceScore: (json['importance_score'] as num?)?.toDouble() ?? 0.0,
      importanceLevel: json['importance_level']?.toString() ?? 'Low',
      importanceExplanation: json['importance_explanation']?.toString() ?? '',
      urgencyScore: (json['urgency_score'] as num?)?.toDouble() ?? 0.0,
      freshnessScore: (json['freshness_score'] as num?)?.toDouble() ?? 0.0,
      verificationScore: (json['verification_score'] as num?)?.toDouble() ?? 0.0,
      personalRelevanceScore: (json['personal_relevance_score'] as num?)?.toDouble() ?? 0.0,
      finalFeedScore: (json['final_feed_score'] as num?)?.toDouble() ?? 0.0,
      priorityReason: json['priority_reason']?.toString() ?? '',
      impactEvidence: json['impact_evidence'] as Map<String, dynamic>?,
      imageUrl: json['image_url']?.toString(),
      imageAuthor: json['image_author']?.toString(),
      imageAuthorUrl: json['image_author_url']?.toString(),
      imageIsIllustrative: json['image_is_illustrative'] as bool? ?? false,
      imageCaption: json['image_caption']?.toString(),
      imageSourceName: json['image_source_name']?.toString(),
      imageSourceUrl: json['image_source_url']?.toString(),
      issuingAuthority: json['issuing_authority']?.toString(),
      applicablePeriod: json['applicable_period']?.toString(),
      summarySupportingSources: (json['summary_supporting_sources'] as List?)
              ?.map((e) => e.toString())
              .toList() ??
          const [],
      sources: (json['sources'] as List?)
              ?.map((i) => CardSourceOut.fromJson(i as Map<String, dynamic>))
              .toList() ??
          [],
      originalLanguage: json['original_language']?.toString() ?? 'en',
      translationLanguage: json['translation_language']?.toString(),
      translationStatus: json['translation_status']?.toString() ?? 'original',
      translatedHeadline: json['translated_headline']?.toString(),
      translatedSummary: json['translated_summary']?.toString(),
      translatedWhy: json['translated_why']?.toString(),
      translationProvider: json['translation_provider']?.toString(),
      rtl: json['rtl'] as bool? ?? false,
    );
  }

  Map<String, dynamic> toJson() {
    return {
      'id': id,
      'headline': headline,
      'summary': summary,
      'category': category,
      'verified_status': verifiedStatus,
      'verification_type': verificationType,
      'corroboration_count': corroborationCount,
      'is_single_source': isSingleSource,
      'created_at': createdAt?.toIso8601String(),
      'published_at': publishedAt?.toIso8601String(),
      'newzz_published_at': newzzPublishedAt?.toIso8601String(),
      'district': district,
      'state': state,
      'objective_score': objectiveScore,
      'priority_score': priorityScore,
      'importance_score': importanceScore,
      'importance_level': importanceLevel,
      'importance_explanation': importanceExplanation,
      'urgency_score': urgencyScore,
      'freshness_score': freshnessScore,
      'verification_score': verificationScore,
      'personal_relevance_score': personalRelevanceScore,
      'final_feed_score': finalFeedScore,
      'priority_reason': priorityReason,
      'impact_evidence': impactEvidence,
      'image_url': imageUrl,
      'image_author': imageAuthor,
      'image_author_url': imageAuthorUrl,
      'image_is_illustrative': imageIsIllustrative,
      'image_caption': imageCaption,
      'image_source_name': imageSourceName,
      'image_source_url': imageSourceUrl,
      'issuing_authority': issuingAuthority,
      'applicable_period': applicablePeriod,
      'summary_supporting_sources': summarySupportingSources,
      'sources': sources
          .map((s) => {
                'source_id': s.sourceId,
                'name': s.name,
                'url': s.url,
                'trust_tier': s.trustTier,
                'url_type': s.urlType,
                'provenance_status': s.provenanceStatus,
              })
          .toList(),
      'original_language': originalLanguage,
      'translation_language': translationLanguage,
      'translation_status': translationStatus,
      'translated_headline': translatedHeadline,
      'translated_summary': translatedSummary,
      'translated_why': translatedWhy,
      'translation_provider': translationProvider,
      'rtl': rtl,
    };
  }
}
