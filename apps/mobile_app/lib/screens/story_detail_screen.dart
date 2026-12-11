import 'package:flutter/material.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:url_launcher/url_launcher.dart';
import '../api/news_service.dart';
import '../core/storage/bookmarks_store.dart';
import '../core/utils/text_sanitizer.dart';
import '../models/card.dart';
import '../models/card_source.dart';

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

  @override
  void initState() {
    super.initState();
    _loadBookmarkState();
    _ensureTranslation();
  }

  Future<void> _ensureTranslation() async {
    final prefs = await SharedPreferences.getInstance();
    final targetLang = prefs.getString('preferred_language') ?? 'en';
    if (targetLang == 'en') return;
    if (_card.hasTranslation && _card.translationLanguage == targetLang) return;
    if (_card.translationStatus == 'unavailable' && _card.translationLanguage == targetLang) return;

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

  Future<void> _launchUrl(BuildContext context, String url) async {
    if (url.trim().isEmpty) return;
    try {
      final uri = Uri.parse(url.trim());
      final launched = await launchUrl(uri, mode: LaunchMode.externalApplication);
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
                maxLength: 400,
                decoration: const InputDecoration(
                  labelText: 'Optional details',
                  border: OutlineInputBorder(),
                ),
              ),
            ],
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
            ElevatedButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Submit Report')),
          ],
        ),
      ),
    );

    final details = detailsController.text.trim();
    detailsController.dispose();
    if (confirmed != true) return;

    try {
      final prefs = await SharedPreferences.getInstance();
      final deviceId = prefs.getString('device_id');
      await _newsService.submitCardReport(
        cardId: widget.card.id,
        reason: selectedReason,
        details: details,
        deviceId: deviceId,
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

  @override
  Widget build(BuildContext context) {
    final card = _card;
    final theme = Theme.of(context);
    final isDark = theme.brightness == Brightness.dark;
    final headlineText = card.effectiveHeadline(forceOriginal: _showOriginal);
    final summaryText = TextSanitizer.cleanSummary(
      headlineText,
      card.effectiveSummary(forceOriginal: _showOriginal),
    );
    final whyText = card.effectiveWhy(forceOriginal: _showOriginal);

    return Scaffold(
      appBar: AppBar(
        title: Image.asset(
          isDark ? 'assets/images/logo_dark.png' : 'assets/images/logo_light.png',
          height: 24,
          fit: BoxFit.contain,
        ),
        centerTitle: true,
        backgroundColor: theme.scaffoldBackgroundColor,
        elevation: 0,
        actions: [
          IconButton(
            icon: Icon(_isBookmarked ? Icons.bookmark : Icons.bookmark_border),
            tooltip: _isBookmarked ? 'Remove bookmark' : 'Bookmark story',
            onPressed: _toggleBookmark,
          ),
          IconButton(
            icon: const Icon(Icons.flag_outlined),
            tooltip: 'Report Issue',
            onPressed: _showReportDialog,
          ),
        ],
      ),
      body: SingleChildScrollView(
        padding: const EdgeInsets.all(20),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Wrap(
              spacing: 8,
              runSpacing: 6,
              children: [
                Container(
                  padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
                  decoration: BoxDecoration(
                    color: theme.colorScheme.primary.withValues(alpha: 0.1),
                    borderRadius: BorderRadius.circular(4),
                  ),
                  child: Text(
                    card.category.toUpperCase(),
                    style: TextStyle(
                      fontSize: 12,
                      fontWeight: FontWeight.bold,
                      color: theme.colorScheme.primary,
                    ),
                  ),
                ),
                if (card.state != null)
                  Container(
                    padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
                    decoration: BoxDecoration(
                      color: theme.colorScheme.secondary.withValues(alpha: 0.1),
                      borderRadius: BorderRadius.circular(4),
                    ),
                    child: Text(
                      card.state!.toUpperCase(),
                      style: TextStyle(
                        fontSize: 12,
                        fontWeight: FontWeight.bold,
                        color: theme.colorScheme.secondary,
                      ),
                    ),
                  ),
                if (card.hasTranslation)
                  ActionChip(
                    label: Text(_showOriginal ? 'Show Translation' : 'Show Original'),
                    onPressed: () => setState(() => _showOriginal = !_showOriginal),
                  ),
              ],
            ),
            if (card.translationStatus == 'unavailable' &&
                (card.translationLanguage ?? 'en') != 'en') ...[
              const SizedBox(height: 10),
              Container(
                padding: const EdgeInsets.all(10),
                decoration: BoxDecoration(
                  color: Colors.amber.withValues(alpha: 0.12),
                  borderRadius: BorderRadius.circular(8),
                ),
                child: const Text(
                  'Translation unavailable — showing preserved original English.',
                  style: TextStyle(fontSize: 12),
                ),
              ),
            ],
            if (card.imageUrl != null &&
                card.imageUrl!.isNotEmpty &&
                card.imageAuthor != null &&
                card.imageAuthorUrl != null) ...[
              const SizedBox(height: 14),
              ClipRRect(
                borderRadius: BorderRadius.circular(10),
                child: Image.network(
                  card.imageUrl!,
                  height: 200,
                  width: double.infinity,
                  fit: BoxFit.cover,
                  errorBuilder: (context, error, stackTrace) => const SizedBox.shrink(),
                ),
              ),
              const SizedBox(height: 6),
              Wrap(
                spacing: 6,
                children: [
                  Text(
                    card.imageCaption ?? 'Illustrative image',
                    style: theme.textTheme.bodySmall?.copyWith(fontWeight: FontWeight.w600),
                  ),
                  const Text('•'),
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
            const SizedBox(height: 16),
            Directionality(
              textDirection: (!_showOriginal && card.hasTranslation && card.rtl)
                  ? TextDirection.rtl
                  : TextDirection.ltr,
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    headlineText,
                    style: theme.textTheme.headlineSmall?.copyWith(
                      fontWeight: FontWeight.bold,
                      height: 1.3,
                      color: isDark ? Colors.white : const Color(0xFF111111),
                    ),
                  ),
                  const SizedBox(height: 16),
                  Wrap(
                    spacing: 12,
                    runSpacing: 4,
                    crossAxisAlignment: WrapCrossAlignment.center,
                    children: [
                      Row(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          Icon(Icons.access_time, size: 16, color: isDark ? const Color(0xFF9CA3AF) : const Color(0xFF6B7280)),
                          const SizedBox(width: 4),
                          Text(
                            card.publishedAt != null
                                ? 'Source: ${card.publishedAt!.toLocal().toString().split('.')[0]}'
                                : 'Date unavailable',
                            style: theme.textTheme.bodySmall?.copyWith(
                              color: isDark ? const Color(0xFF9CA3AF) : const Color(0xFF6B7280),
                            ),
                          ),
                        ],
                      ),
                      if (card.impactEvidence?['latest_independent_report_at'] != null)
                        Text(
                          'Updated: ${card.impactEvidence!['latest_independent_report_at'].toString().split('.')[0].replaceAll('T', ' ')}',
                          style: theme.textTheme.bodySmall?.copyWith(
                            color: isDark ? const Color(0xFF9CA3AF) : const Color(0xFF6B7280),
                          ),
                        ),
                      if (card.newzzPublishedAt != null)
                        Text(
                          'Curated: ${card.newzzPublishedAt!.toLocal().toString().split('.')[0]}',
                          style: theme.textTheme.bodySmall?.copyWith(
                            color: isDark ? const Color(0xFF9CA3AF) : const Color(0xFF6B7280),
                          ),
                        ),
                    ],
                  ),
                  if (card.verificationType == 'official_source') ...[
                    const SizedBox(height: 16),
                    Container(
                      padding: const EdgeInsets.all(12),
                      decoration: BoxDecoration(
                        color: Colors.blue.withValues(alpha: 0.08),
                        borderRadius: BorderRadius.circular(8),
                        border: Border.all(color: Colors.blue.withValues(alpha: 0.3)),
                      ),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            'Official Source Notice — ${card.issuingAuthority ?? (card.sources.isNotEmpty ? card.sources.first.name : 'Official Institution')}',
                            style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 13),
                          ),
                          const SizedBox(height: 4),
                          const Text(
                            'Published directly by the issuing institution (not independent journalistic corroboration).',
                            style: TextStyle(fontSize: 12),
                          ),
                          if (card.applicablePeriod != null && card.applicablePeriod!.isNotEmpty) ...[
                            const SizedBox(height: 4),
                            Text('Applicable period: ${card.applicablePeriod}', style: const TextStyle(fontSize: 12)),
                          ],
                        ],
                      ),
                    ),
                  ],
                  const SizedBox(height: 24),
                  Text(
                    'Summary',
                    style: theme.textTheme.titleMedium?.copyWith(
                      fontWeight: FontWeight.bold,
                      color: theme.colorScheme.primary,
                    ),
                  ),
                  const SizedBox(height: 8),
                  Text(
                    summaryText,
                    style: theme.textTheme.bodyLarge?.copyWith(
                      height: 1.6,
                      color: isDark ? const Color(0xFFE2E8F0) : const Color(0xFF2D3748),
                    ),
                  ),
                  if (whyText.isNotEmpty) ...[
                    const SizedBox(height: 24),
                    Text(
                      'Why It Matters',
                      style: theme.textTheme.titleMedium?.copyWith(
                        fontWeight: FontWeight.bold,
                        color: theme.colorScheme.primary,
                      ),
                    ),
                    const SizedBox(height: 8),
                    Container(
                      padding: const EdgeInsets.all(16),
                      decoration: BoxDecoration(
                        color: isDark ? const Color(0xFF181A20) : const Color(0xFFF8F9FA),
                        borderRadius: BorderRadius.circular(8),
                        border: Border.all(color: theme.colorScheme.outline),
                      ),
                      child: Text(
                        whyText,
                        style: TextStyle(
                          height: 1.5,
                          fontStyle: FontStyle.italic,
                          color: isDark ? const Color(0xFFCBD5E1) : const Color(0xFF374151),
                        ),
                      ),
                    ),
                  ],
                ],
              ),
            ),
            const SizedBox(height: 24),
            OutlinedButton.icon(
              icon: const Icon(Icons.flag_outlined, size: 18),
              label: const Text('Report Inaccuracy or Translation Issue'),
              onPressed: _showReportDialog,
            ),
            const SizedBox(height: 24),
            const Divider(),
            const SizedBox(height: 16),
            Text(
              'Sources & Citations',
              style: theme.textTheme.titleMedium?.copyWith(fontWeight: FontWeight.bold),
            ),
            const SizedBox(height: 16),
            ...card.sources.map((source) => _buildSourceTile(context, source)),
          ],
        ),
      ),
    );
  }

  Widget _buildSourceTile(BuildContext context, CardSourceOut source) {
    final theme = Theme.of(context);

    IconData icon = Icons.article_outlined;
    Color iconColor = Colors.grey;
    String typeLabel = 'News Source';

    if (source.provenanceStatus == 'verified_identity') {
      iconColor = Colors.green;
      icon = Icons.verified;
      typeLabel = 'Original Reporting';
    } else if (source.urlType == 'aggregator') {
      iconColor = Colors.orange;
      icon = Icons.copy;
      typeLabel = 'Syndicated / Aggregator';
    } else if (source.trustTier == '1' || source.trustTier == 'Tier 1') {
      iconColor = Colors.blue;
      icon = Icons.account_balance;
      typeLabel = 'Official Source';
    }

    return ListTile(
      contentPadding: EdgeInsets.zero,
      leading: CircleAvatar(
        backgroundColor: iconColor.withValues(alpha: 0.1),
        child: Icon(icon, color: iconColor, size: 20),
      ),
      title: Text(source.name, style: const TextStyle(fontWeight: FontWeight.w600)),
      subtitle: Text(typeLabel, style: theme.textTheme.bodySmall?.copyWith(color: iconColor)),
      trailing: IconButton(
        icon: const Icon(Icons.open_in_new),
        onPressed: () => _launchUrl(context, source.url),
      ),
      onTap: () => _launchUrl(context, source.url),
    );
  }
}
