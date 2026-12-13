import 'package:flutter/material.dart';
import 'package:url_launcher/url_launcher.dart';
import '../core/l10n/app_strings.dart';
import '../core/utils/text_sanitizer.dart';
import '../models/card.dart';
import 'editorial_components.dart';

class NewsCard extends StatelessWidget {
  final CardOut card;
  final VoidCallback onTap;
  final bool isBookmarked;
  final VoidCallback? onToggleBookmark;
  final bool showOriginal;
  final VoidCallback? onToggleOriginal;
  final int? storyIndex;
  final int? storyTotal;
  final String? activeLanguageCode;

  const NewsCard({
    super.key,
    required this.card,
    required this.onTap,
    this.isBookmarked = false,
    this.onToggleBookmark,
    this.showOriginal = false,
    this.onToggleOriginal,
    this.storyIndex,
    this.storyTotal,
    this.activeLanguageCode,
  });

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final isDark = theme.brightness == Brightness.dark;
    final hasPermittedImage = card.imageUrl != null &&
        card.imageUrl!.isNotEmpty &&
        card.imageAuthor != null &&
        card.imageAuthorUrl != null;

    final effectiveHeadline = card.effectiveHeadline(forceOriginal: showOriginal);
    final effectiveSummary = TextSanitizer.cleanCardSnippet(
      effectiveHeadline,
      card.effectiveSummary(forceOriginal: showOriginal),
    );

    final isRtl = !showOriginal && card.hasTranslation && card.rtl;
    final effectiveLang = card.translationLanguage ?? activeLanguageCode ?? 'en';
    final showUnavailableNotice =
        card.translationStatus == 'unavailable' && effectiveLang != 'en';

    return Card(
      margin: const EdgeInsets.symmetric(horizontal: 14, vertical: 7),
      elevation: 0,
      color: theme.cardColor,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(16),
        side: BorderSide(color: theme.colorScheme.outline, width: 1),
      ),
      clipBehavior: Clip.antiAlias,
      child: InkWell(
        onTap: onTap,
        child: Padding(
          padding: const EdgeInsets.all(14),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              // 1. Category pill + optional state badge & readable timestamp
              Row(
                crossAxisAlignment: CrossAxisAlignment.center,
                children: [
                  Expanded(
                    child: Wrap(
                      spacing: 6,
                      runSpacing: 4,
                      crossAxisAlignment: WrapCrossAlignment.center,
                      children: [
                        CategoryPill(
                          label: AppStrings.categoryLabel(card.category, lang: activeLanguageCode),
                          greenTint: card.category.toLowerCase() == 'national' ||
                              card.category.toLowerCase() == 'india',
                        ),
                        if (card.state != null && card.state!.trim().isNotEmpty)
                          Container(
                            padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
                            decoration: BoxDecoration(
                              color: isDark
                                  ? const Color(0xFF232733)
                                  : const Color(0xFFF3F4F6),
                              borderRadius: BorderRadius.circular(999),
                            ),
                            child: Text(
                              card.state!.trim(),
                              style: TextStyle(
                                fontSize: 10.5,
                                fontWeight: FontWeight.w600,
                                color: isDark
                                    ? const Color(0xFFD1D5DB)
                                    : const Color(0xFF374151),
                              ),
                            ),
                          ),
                      ],
                    ),
                  ),
                  const SizedBox(width: 8),
                  Flexible(
                    child: Text(
                      TextSanitizer.formatDateAndAge(card.publishedAt),
                      textAlign: TextAlign.right,
                      maxLines: 2,
                      overflow: TextOverflow.ellipsis,
                      style: theme.textTheme.bodySmall?.copyWith(
                        fontSize: 11.5,
                        color: isDark
                            ? const Color(0xFF9CA3AF)
                            : const Color(0xFF4B5563),
                      ),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 10),

              // 2. Headline + scannable snippet (+ permitted attributed thumbnail if present)
              Directionality(
                textDirection: isRtl ? TextDirection.rtl : TextDirection.ltr,
                child: Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            effectiveHeadline,
                            maxLines: 3,
                            overflow: TextOverflow.ellipsis,
                            style: theme.textTheme.titleMedium?.copyWith(
                              fontSize: 17.5,
                              fontWeight: FontWeight.w800,
                              height: 1.28,
                              color: isDark
                                  ? Colors.white
                                  : const Color(0xFF111827),
                            ),
                          ),
                          const SizedBox(height: 6),
                          Text(
                            effectiveSummary,
                            maxLines: 3,
                            overflow: TextOverflow.ellipsis,
                            style: theme.textTheme.bodyMedium?.copyWith(
                              fontSize: 13.5,
                              height: 1.42,
                              color: isDark
                                  ? const Color(0xFFCBD5E1)
                                  : const Color(0xFF4B5563),
                            ),
                          ),
                        ],
                      ),
                    ),
                    if (hasPermittedImage) ...[
                      const SizedBox(width: 12),
                      SizedBox(
                        width: 104,
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Stack(
                              children: [
                                ClipRRect(
                                  borderRadius: BorderRadius.circular(10),
                                  child: Image.network(
                                    card.imageUrl!,
                                    width: 104,
                                    height: 86,
                                    fit: BoxFit.cover,
                                    errorBuilder: (context, error, stackTrace) =>
                                        const SizedBox.shrink(),
                                  ),
                                ),
                                Positioned(
                                  left: 4,
                                  right: 4,
                                  bottom: 4,
                                  child: Container(
                                    padding: const EdgeInsets.symmetric(
                                      horizontal: 5,
                                      vertical: 2,
                                    ),
                                    decoration: BoxDecoration(
                                      color: Colors.black.withValues(alpha: 0.72),
                                      borderRadius: BorderRadius.circular(4),
                                    ),
                                    child: Text(
                                      card.imageCaption ?? 'Illustrative image',
                                      maxLines: 1,
                                      overflow: TextOverflow.ellipsis,
                                      textAlign: TextAlign.center,
                                      style: const TextStyle(
                                        color: Colors.white,
                                        fontSize: 9.5,
                                        fontWeight: FontWeight.w600,
                                      ),
                                    ),
                                  ),
                                ),
                              ],
                            ),
                            const SizedBox(height: 4),
                            InkWell(
                              onTap: () => launchUrl(
                                Uri.parse(card.imageAuthorUrl!),
                                mode: LaunchMode.externalApplication,
                              ),
                              child: Text(
                                'Photo by ${card.imageAuthor}',
                                maxLines: 1,
                                overflow: TextOverflow.ellipsis,
                                style: theme.textTheme.labelSmall?.copyWith(
                                  fontSize: 10,
                                  color: theme.colorScheme.primary,
                                  decoration: TextDecoration.underline,
                                ),
                              ),
                            ),
                          ],
                        ),
                      ),
                    ],
                  ],
                ),
              ),

              if (showUnavailableNotice) ...[
                const SizedBox(height: 10),
                Container(
                  width: double.infinity,
                  padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 7),
                  decoration: BoxDecoration(
                    color: isDark
                        ? const Color(0xFF2B2312)
                        : const Color(0xFFFFF8E1),
                    borderRadius: BorderRadius.circular(8),
                    border: Border.all(
                      color: isDark
                          ? const Color(0xFF57441A)
                          : const Color(0xFFFDE68A),
                    ),
                  ),
                  child: Row(
                    children: [
                      Icon(
                        Icons.translate,
                        size: 14,
                        color: isDark
                            ? const Color(0xFFFDE68A)
                            : const Color(0xFF92400E),
                      ),
                      const SizedBox(width: 6),
                      Expanded(
                        child: Text(
                          AppStrings.tr('translation_unavailable', lang: effectiveLang),
                          style: TextStyle(
                            fontSize: 11.5,
                            fontWeight: FontWeight.w600,
                            color: isDark
                                ? const Color(0xFFFDE68A)
                                : const Color(0xFF92400E),
                          ),
                        ),
                      ),
                    ],
                  ),
                ),
              ],

              const SizedBox(height: 10),

              // 3. Honest Verification / Source Classification Panel
              VerificationNoticePanel(card: card, compact: true),
              const SizedBox(height: 10),

              // 4. Publisher Attribution + Bookmark + Story Counter
              Row(
                children: [
                  Icon(
                    Icons.public,
                    size: 15,
                    color: isDark
                        ? const Color(0xFF9CA3AF)
                        : const Color(0xFF6B7280),
                  ),
                  const SizedBox(width: 6),
                  Expanded(
                    child: Text(
                      _getSourcesText(),
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: theme.textTheme.bodySmall?.copyWith(
                        fontSize: 12.5,
                        fontWeight: FontWeight.w600,
                        color: isDark
                            ? const Color(0xFFD1D5DB)
                            : const Color(0xFF374151),
                      ),
                    ),
                  ),
                  if (onToggleBookmark != null)
                    IconButton(
                      icon: Icon(
                        isBookmarked ? Icons.bookmark : Icons.bookmark_border,
                        size: 20,
                        color: isBookmarked
                            ? theme.colorScheme.primary
                            : (isDark
                                ? const Color(0xFF9CA3AF)
                                : const Color(0xFF6B7280)),
                      ),
                      tooltip:
                          isBookmarked ? 'Remove bookmark' : 'Bookmark story',
                      padding: const EdgeInsets.all(10),
                      constraints: const BoxConstraints(minWidth: 44, minHeight: 44),
                      onPressed: onToggleBookmark,
                    ),
                  if (storyIndex != null && storyTotal != null) ...[
                    const SizedBox(width: 4),
                    Flexible(
                      child: Text(
                        'Story $storyIndex of $storyTotal',
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: theme.textTheme.bodySmall?.copyWith(
                          fontSize: 11.5,
                          color: isDark
                              ? const Color(0xFF9CA3AF)
                              : const Color(0xFF6B7280),
                        ),
                      ),
                    ),
                    const SizedBox(width: 2),
                    Icon(
                      Icons.chevron_right,
                      size: 16,
                      color: isDark
                          ? const Color(0xFF9CA3AF)
                          : const Color(0xFF4B5563),
                    ),
                  ],
                ],
              ),
              const SizedBox(height: 10),

              // 5. Primary CTA to open full article briefing
              SizedBox(
                width: double.infinity,
                child: ConstrainedBox(
                  constraints: const BoxConstraints(minHeight: 44),
                  child: ElevatedButton(
                    style: ElevatedButton.styleFrom(
                      backgroundColor: const Color(0xFFD9232D),
                      foregroundColor: Colors.white,
                      elevation: 0,
                      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
                      shape: RoundedRectangleBorder(
                        borderRadius: BorderRadius.circular(999),
                      ),
                    ),
                    onPressed: onTap,
                    child: Row(
                      mainAxisAlignment: MainAxisAlignment.center,
                      children: [
                        Flexible(
                          child: Text(
                            AppStrings.tr('read_full_story', lang: activeLanguageCode),
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            style: const TextStyle(
                              fontSize: 13.5,
                              fontWeight: FontWeight.w700,
                            ),
                          ),
                        ),
                        const SizedBox(width: 6),
                        const Icon(Icons.arrow_forward, size: 16),
                      ],
                    ),
                  ),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }

  String _getSourcesText() {
    if (card.sources.isEmpty) return 'Unknown source';
    if (card.sources.length == 1) return card.sources.first.name;
    return '${card.sources.first.name} +${card.sources.length - 1} more';
  }
}
