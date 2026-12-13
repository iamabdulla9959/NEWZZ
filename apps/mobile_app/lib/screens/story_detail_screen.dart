import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:url_launcher/url_launcher.dart';
import '../api/news_service.dart';
import '../core/constants/supported_languages.dart';
import '../core/l10n/app_strings.dart';
import '../core/storage/bookmarks_store.dart';
import '../core/utils/text_sanitizer.dart';
import '../models/card.dart';
import '../models/card_source.dart';
import '../widgets/editorial_components.dart';

class StoryDetailScreen extends StatefulWidget {
  final CardOut card;
  final NewsService? newsService;

  const StoryDetailScreen({super.key, required this.card, this.newsService});

  @override
  State<StoryDetailScreen> createState() => _StoryDetailScreenState();
}

class _StoryDetailScreenState extends State<StoryDetailScreen> {
  late final NewsService _newsService = widget.newsService ?? NewsService();
  late CardOut _card = widget.card;
  bool _isBookmarked = false;
  bool _showOriginal = false;
  String _preferredLanguage = 'en';

  @override
  void initState() {
    super.initState();
    _loadBookmarkState();
    _ensureTranslation();
  }

  Future<void> _ensureTranslation() async {
    final prefs = await SharedPreferences.getInstance();
    final targetLang = prefs.getString('preferred_language') ?? 'en';
    if (mounted && targetLang != _preferredLanguage) {
      setState(() => _preferredLanguage = targetLang);
    }
    if (targetLang == 'en') return;
    if (_card.hasTranslation && _card.translationLanguage == targetLang) return;
    if (_card.translationStatus == 'unavailable' &&
        _card.translationLanguage == targetLang) {
      return;
    }

    try {
      final payload = await _newsService.translateCard(
        _card.id,
        targetLang: targetLang,
        includeContent: true,
      );
      if (!mounted) return;
      setState(() {
        _card = _card.applyTranslationPayload(payload);
      });
    } catch (_) {
      // Fail closed: keep preserved original English when translation cannot be loaded.
    }
  }

  Future<void> _loadBookmarkState() async {
    final marked = await BookmarksStore.isBookmarked(_card.id);
    if (mounted) setState(() => _isBookmarked = marked);
  }

  Future<void> _toggleBookmark() async {
    final added = await BookmarksStore.toggleBookmark(_card);
    if (!mounted) return;
    setState(() => _isBookmarked = added);
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(
        content: Text(added ? 'Saved to bookmarks' : 'Removed from bookmarks'),
        duration: const Duration(seconds: 2),
      ),
    );
  }

  Future<void> _shareStory() async {
    final primaryUrl = _primarySourceUrl();
    final shareText = primaryUrl != null
        ? '${_card.effectiveHeadline(forceOriginal: _showOriginal)}\n$primaryUrl'
        : _card.effectiveHeadline(forceOriginal: _showOriginal);
    await Clipboard.setData(ClipboardData(text: shareText));
    if (!mounted) return;
    ScaffoldMessenger.of(context).showSnackBar(
      const SnackBar(
        content: Text('Story link copied to clipboard'),
        duration: Duration(seconds: 2),
      ),
    );
  }

  String? _primarySourceUrl() {
    for (final s in _card.sources) {
      final u = s.url.trim();
      if (u.startsWith('http://') || u.startsWith('https://')) {
        return u;
      }
    }
    return null;
  }

  Future<void> _launchUrl(BuildContext context, String url) async {
    if (url.trim().isEmpty) return;
    try {
      final uri = Uri.parse(url.trim());
      final launched =
          await launchUrl(uri, mode: LaunchMode.externalApplication);
      if (!launched) {
        await launchUrl(uri, mode: LaunchMode.platformDefault);
      }
    } catch (_) {
      if (context.mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Could not open source link: $url')),
        );
      }
    }
  }

  Future<void> _showReportDialog() async {
    String selectedReason = 'factual_inaccuracy';
    final detailsController = TextEditingController();
    final reasons = <MapEntry<String, String>>[
      const MapEntry('factual_inaccuracy', 'Factual inaccuracy'),
      const MapEntry('misleading_translation', 'Misleading or broken translation'),
      const MapEntry('offensive_or_harmful_ai_content', 'Offensive or harmful AI summary'),
      const MapEntry('attribution_or_copyright_concern', 'Attribution or copyright concern'),
      const MapEntry('other', 'Other issue'),
    ];

    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setDialogState) => AlertDialog(
          title: const Text('Report Story Issue'),
          content: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              DropdownButtonFormField<String>(
                initialValue: selectedReason,
                isExpanded: true,
                decoration: const InputDecoration(
                  labelText: 'Issue Type',
                  border: OutlineInputBorder(),
                ),
                items: reasons
                    .map((e) => DropdownMenuItem(value: e.key, child: Text(e.value)))
                    .toList(),
                onChanged: (val) {
                  if (val != null) setDialogState(() => selectedReason = val);
                },
              ),
              const SizedBox(height: 12),
              TextField(
                controller: detailsController,
                maxLines: 3,
                decoration: const InputDecoration(
                  labelText: 'Additional details (optional)',
                  border: OutlineInputBorder(),
                ),
              ),
            ],
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(ctx, false),
              child: const Text('Cancel'),
            ),
            ElevatedButton(
              onPressed: () => Navigator.pop(ctx, true),
              child: const Text('Submit Report'),
            ),
          ],
        ),
      ),
    );

    if (confirmed != true) return;
    try {
      final prefs = await SharedPreferences.getInstance();
      final devId = prefs.getString('device_id');
      await _newsService.submitCardReport(
        cardId: _card.id,
        reason: selectedReason,
        details: detailsController.text.trim(),
        deviceId: devId,
      );
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Report submitted for editorial review. Thank you.')),
        );
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Could not submit report: $e')),
        );
      }
    }
  }

  Widget _sectionHeading(BuildContext context, String title) {
    final theme = Theme.of(context);
    return Row(
      children: [
        Container(
          width: 3.5,
          height: 20,
          decoration: BoxDecoration(
            color: theme.colorScheme.primary,
            borderRadius: BorderRadius.circular(2),
          ),
        ),
        const SizedBox(width: 8),
        Expanded(
          child: Text(
            title,
            style: theme.textTheme.titleMedium?.copyWith(
              fontSize: 17,
              fontWeight: FontWeight.w800,
            ),
          ),
        ),
      ],
    );
  }

  List<KeyDetailItem> _buildReliableKeyDetails(
    CardOut card,
    List<KeyDetailItem> parsedDetails,
  ) {
    final items = <KeyDetailItem>[...parsedDetails];
    final hasOrg = items.any((d) => d.kind == 'org');
    if (!hasOrg && (card.issuingAuthority?.trim().isNotEmpty ?? false)) {
      items.add(
        KeyDetailItem(
          label: 'Organiser / Authority',
          value: card.issuingAuthority!.trim(),
          kind: 'org',
        ),
      );
    }
    if ((card.applicablePeriod?.trim().isNotEmpty ?? false) &&
        !items.any((d) => d.label.toLowerCase().contains('period'))) {
      items.add(
        KeyDetailItem(
          label: 'Applicable Period',
          value: card.applicablePeriod!.trim(),
          kind: 'date',
        ),
      );
    }
    const invalidLocations = {'in', 'india', 'unknown', 'none', 'null', 'na', 'n/a', 'unspecified'};
    final locationParts = [
      if (card.district != null &&
          card.district!.trim().isNotEmpty &&
          !invalidLocations.contains(card.district!.trim().toLowerCase()))
        card.district!.trim(),
      if (card.state != null &&
          card.state!.trim().isNotEmpty &&
          !invalidLocations.contains(card.state!.trim().toLowerCase()))
        card.state!.trim(),
    ];
    if (locationParts.isNotEmpty &&
        !items.any((d) => d.label.toLowerCase().contains('where'))) {
      items.add(
        KeyDetailItem(
          label: 'Location',
          value: locationParts.join(', '),
          kind: 'date',
        ),
      );
    }
    return items;
  }

  @override
  Widget build(BuildContext context) {
    final card = _card;
    final theme = Theme.of(context);
    final isDark = theme.brightness == Brightness.dark;
    final isRtl = !_showOriginal && card.hasTranslation && card.rtl;

    final headlineText = card.effectiveHeadline(forceOriginal: _showOriginal);
    final rawSummary = card.effectiveSummary(forceOriginal: _showOriginal);
    final breakdown = TextSanitizer.parseEditorialSummary(headlineText, rawSummary);
    final keyDetails = _buildReliableKeyDetails(card, breakdown.keyDetails);
    final rawWhyText = card.effectiveWhy(forceOriginal: _showOriginal).trim();
    final isMechanicalWhy = RegExp(
      r'^(?:corroborated\s+across\s+\d+|supported\s+by\s+\d+|published\s+directly\s+by)',
      caseSensitive: false,
    ).hasMatch(rawWhyText);
    final whyText = isMechanicalWhy ? '' : rawWhyText;
    final primaryUrl = _primarySourceUrl();
    final primarySourceName =
        card.sources.isNotEmpty ? card.sources.first.name : 'Attributed Publisher';

    final effectiveLangCode = card.translationLanguage ?? _preferredLanguage;
    final langOpt = SupportedLanguages.byCode(effectiveLangCode);
    final langDisplayName = langOpt?.name ?? effectiveLangCode.toUpperCase();
    final showUnavailableBanner =
        card.translationStatus == 'unavailable' && effectiveLangCode != 'en';

    return Scaffold(
      body: SafeArea(
        child: SingleChildScrollView(
          padding: const EdgeInsets.fromLTRB(18, 8, 18, 28),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  IconButton(
                    icon: const Icon(Icons.arrow_back),
                    tooltip: AppStrings.tr('back', lang: _preferredLanguage),
                    onPressed: () => Navigator.pop(context),
                  ),
                  const Spacer(),
                  IconButton(
                    icon: Icon(_isBookmarked ? Icons.bookmark : Icons.bookmark_border),
                    tooltip: AppStrings.tr('saved', lang: _preferredLanguage),
                    onPressed: _toggleBookmark,
                  ),
                  IconButton(
                    icon: const Icon(Icons.share_outlined),
                    tooltip: AppStrings.tr('share', lang: _preferredLanguage),
                    onPressed: _shareStory,
                  ),
                ],
              ),
              const SizedBox(height: 6),
              // B. Category + Date/Age row
              Row(
                crossAxisAlignment: CrossAxisAlignment.center,
                children: [
                  CategoryPill(
                    label: AppStrings.categoryLabel(card.category, lang: _preferredLanguage),
                    greenTint: card.category.toLowerCase() == 'national' ||
                        card.category.toLowerCase() == 'india',
                  ),
                const SizedBox(width: 8),
                Expanded(
                  child: Text(
                    TextSanitizer.formatDateAndAge(card.publishedAt),
                    textAlign: TextAlign.right,
                    style: theme.textTheme.bodySmall?.copyWith(fontSize: 12),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 12),

            // Article Headline + Metadata
            Directionality(
              textDirection: isRtl ? TextDirection.rtl : TextDirection.ltr,
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    headlineText,
                    style: theme.textTheme.headlineSmall?.copyWith(
                      fontSize: 22.5,
                      fontWeight: FontWeight.w800,
                      height: 1.24,
                    ),
                  ),
                  const SizedBox(height: 8),
                  Wrap(
                    spacing: 8,
                    runSpacing: 4,
                    crossAxisAlignment: WrapCrossAlignment.center,
                    children: [
                      Text(
                        'By $primarySourceName',
                        style: theme.textTheme.bodySmall?.copyWith(
                          fontWeight: FontWeight.w600,
                          fontSize: 12.5,
                        ),
                      ),
                      const Text('•', style: TextStyle(fontSize: 12)),
                      Text(
                        card.publishedAt != null
                            ? 'Published: ${TextSanitizer.formatReadableDate(card.publishedAt)}'
                            : 'Published: Date unavailable',
                        style: theme.textTheme.bodySmall?.copyWith(fontSize: 12.5),
                      ),
                      if (card.newzzPublishedAt != null) ...[
                        const Text('•', style: TextStyle(fontSize: 12)),
                        Text(
                          'Curated: ${TextSanitizer.formatReadableDate(card.newzzPublishedAt)}',
                          style: theme.textTheme.bodySmall?.copyWith(fontSize: 12),
                        ),
                      ],
                    ],
                  ),
                ],
              ),
            ),

            // C. Consistent Translation Status Notice
            if (showUnavailableBanner) ...[
              const SizedBox(height: 14),
              TranslationNoticeBanner(
                title: 'Original language shown',
                subtitle:
                    'Translation unavailable. You are reading the original English content.',
                isUnavailable: true,
              ),
            ] else if (card.hasTranslation) ...[
              const SizedBox(height: 14),
              TranslationNoticeBanner(
                title: _showOriginal
                    ? 'Original English shown'
                    : 'Translated to $langDisplayName',
                subtitle: _showOriginal
                    ? 'Switch back to view the translated briefing.'
                    : 'Unvalidated automated translation — original English preserved.',
                isUnavailable: false,
                toggleLabel: _showOriginal ? 'Show Translation' : 'Show Original',
                onToggleOriginal: () =>
                    setState(() => _showOriginal = !_showOriginal),
              ),
            ],

            // Optional Permitted Illustrative Image Only
            if (card.imageUrl != null &&
                card.imageUrl!.isNotEmpty &&
                card.imageAuthor != null &&
                card.imageAuthorUrl != null) ...[
              const SizedBox(height: 16),
              Stack(
                children: [
                  ClipRRect(
                    borderRadius: BorderRadius.circular(12),
                    child: Image.network(
                      card.imageUrl!,
                      height: 205,
                      width: double.infinity,
                      fit: BoxFit.cover,
                      errorBuilder: (context, error, stackTrace) =>
                          const SizedBox.shrink(),
                    ),
                  ),
                  Positioned(
                    right: 10,
                    bottom: 10,
                    child: Container(
                      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
                      decoration: BoxDecoration(
                        color: Colors.black.withValues(alpha: 0.72),
                        borderRadius: BorderRadius.circular(6),
                      ),
                      child: Text(
                        card.imageCaption ?? 'Illustrative image',
                        style: const TextStyle(
                          color: Colors.white,
                          fontSize: 11,
                          fontWeight: FontWeight.w600,
                        ),
                      ),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 6),
              Wrap(
                spacing: 6,
                runSpacing: 2,
                children: [
                  InkWell(
                    onTap: () => _launchUrl(context, card.imageAuthorUrl!),
                    child: Text(
                      'Photo by ${card.imageAuthor}',
                      style: theme.textTheme.bodySmall?.copyWith(
                        color: theme.colorScheme.primary,
                        decoration: TextDecoration.underline,
                      ),
                    ),
                  ),
                  if (card.imageSourceUrl != null)
                    InkWell(
                      onTap: () => _launchUrl(context, card.imageSourceUrl!),
                      child: Text(
                        'on ${card.imageSourceName ?? 'Unsplash'}',
                        style: theme.textTheme.bodySmall?.copyWith(
                          color: theme.colorScheme.primary,
                          decoration: TextDecoration.underline,
                        ),
                      ),
                    ),
                ],
              ),
            ],

            const SizedBox(height: 20),

            // E. Natural Readable Editorial Summary
            Directionality(
              textDirection: isRtl ? TextDirection.rtl : TextDirection.ltr,
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  _sectionHeading(context, 'Summary'),
                  const SizedBox(height: 10),
                  Text(
                    breakdown.narrative,
                    style: theme.textTheme.bodyLarge?.copyWith(
                      fontSize: 15.5,
                      height: 1.62,
                    ),
                  ),
                ],
              ),
            ),

            const SizedBox(height: 18),

            // D. Honest Dynamic Verification / Source Notice
            VerificationNoticePanel(card: card, compact: false),

            // F. Key Details (only when reliable backend fields exist)
            if (keyDetails.isNotEmpty) ...[
              const SizedBox(height: 22),
              _sectionHeading(context, 'Key Details'),
              const SizedBox(height: 12),
              KeyDetailsGrid(items: keyDetails),
            ],

            // G. Compact Why It Matters
            if (whyText.isNotEmpty) ...[
              const SizedBox(height: 22),
              _sectionHeading(context, 'Why It Matters'),
              const SizedBox(height: 10),
              Container(
                width: double.infinity,
                padding: const EdgeInsets.all(14),
                decoration: BoxDecoration(
                  color: isDark ? const Color(0xFF1D202A) : const Color(0xFFF3F4F6),
                  borderRadius: BorderRadius.circular(10),
                  border: Border.all(color: theme.colorScheme.outline),
                ),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Directionality(
                      textDirection: isRtl ? TextDirection.rtl : TextDirection.ltr,
                      child: Text(
                        whyText,
                        style: theme.textTheme.bodyMedium?.copyWith(
                          fontSize: 14,
                          height: 1.5,
                        ),
                      ),
                    ),
                  ],
                ),
              ),
            ],

            const SizedBox(height: 22),

            // H. Reporting + Primary Source CTA
            Tooltip(
              message: AppStrings.tr('report_issue', lang: _preferredLanguage),
              child: SizedBox(
                width: double.infinity,
                child: ConstrainedBox(
                  constraints: const BoxConstraints(minHeight: 44),
                  child: OutlinedButton(
                    style: OutlinedButton.styleFrom(
                      foregroundColor: isDark
                          ? const Color(0xFFFCA5A5)
                          : const Color(0xFFB91C26),
                      side: BorderSide(
                        color: isDark
                            ? const Color(0xFF5C262C)
                            : const Color(0xFFB91C26).withValues(alpha: 0.35),
                      ),
                      backgroundColor: isDark
                          ? const Color(0xFF28161A)
                          : const Color(0xFFFEF2F2),
                      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
                      shape: RoundedRectangleBorder(
                        borderRadius: BorderRadius.circular(999),
                      ),
                    ),
                    onPressed: _showReportDialog,
                    child: Row(
                      mainAxisAlignment: MainAxisAlignment.center,
                      children: [
                        const Icon(Icons.flag_outlined, size: 18),
                        const SizedBox(width: 8),
                        Flexible(
                          child: Text(
                            AppStrings.tr('report_issue', lang: _preferredLanguage),
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            style: const TextStyle(fontWeight: FontWeight.w700),
                          ),
                        ),
                      ],
                    ),
                  ),
                ),
              ),
            ),
            if (primaryUrl != null) ...[
              const SizedBox(height: 10),
              SizedBox(
                width: double.infinity,
                child: ConstrainedBox(
                  constraints: const BoxConstraints(minHeight: 46),
                  child: ElevatedButton(
                    style: ElevatedButton.styleFrom(
                      backgroundColor: const Color(0xFFD9232D),
                      foregroundColor: Colors.white,
                      elevation: 0,
                      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 11),
                      shape: RoundedRectangleBorder(
                        borderRadius: BorderRadius.circular(999),
                      ),
                    ),
                    onPressed: () => _launchUrl(context, primaryUrl),
                    child: const Row(
                      mainAxisAlignment: MainAxisAlignment.center,
                      children: [
                        Icon(Icons.open_in_new, size: 18),
                        SizedBox(width: 8),
                        Flexible(
                          child: Text(
                            'Open Original Article',
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            style: TextStyle(fontSize: 15, fontWeight: FontWeight.w700),
                          ),
                        ),
                      ],
                    ),
                  ),
                ),
              ),
            ],

            const SizedBox(height: 24),
            const Divider(),
            const SizedBox(height: 16),

            // I. Sources & Citations
            _sectionHeading(context, AppStrings.tr('sources_citations', lang: _preferredLanguage)),
            const SizedBox(height: 12),
            if (card.sources.isEmpty)
              Text(
                'Original publisher links are unavailable for this record.',
                style: theme.textTheme.bodySmall,
              )
            else
              ...card.sources.map((source) => _buildSourceTile(context, source)),
          ],
        ),
      ),
    ),
    );
  }

  Widget _buildSourceTile(BuildContext context, CardSourceOut source) {
    final theme = Theme.of(context);
    final hasUrl = source.url.trim().isNotEmpty;
    final statusText = source.provenanceStatus == 'verified_identity'
        ? 'Verified publisher identity'
        : source.provenanceStatus == 'unresolved'
            ? 'Unresolved provenance'
            : 'Direct source link';

    return Card(
      margin: const EdgeInsets.only(bottom: 10),
      elevation: 0,
      color: theme.cardColor,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(12),
        side: BorderSide(color: theme.colorScheme.outline),
      ),
      child: ListTile(
        contentPadding: const EdgeInsets.symmetric(horizontal: 14, vertical: 6),
        leading: CircleAvatar(
          backgroundColor: theme.colorScheme.primary.withValues(alpha: 0.1),
          child: Text(
            source.name.isNotEmpty ? source.name[0].toUpperCase() : '?',
            style: TextStyle(
              color: theme.colorScheme.primary,
              fontWeight: FontWeight.bold,
            ),
          ),
        ),
        title: Text(
          source.name,
          style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 14),
        ),
        subtitle: Text(
          '$statusText\n${hasUrl ? source.url : 'No direct URL available'}',
          maxLines: 2,
          overflow: TextOverflow.ellipsis,
          style: TextStyle(
            fontSize: 12,
            color: hasUrl ? theme.colorScheme.primary : Colors.grey,
          ),
        ),
        trailing: hasUrl ? const Icon(Icons.open_in_new, size: 18) : null,
        onTap: hasUrl ? () => _launchUrl(context, source.url) : null,
      ),
    );
  }
}
