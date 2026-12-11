import 'package:flutter/material.dart';
import '../core/utils/text_sanitizer.dart';
import '../models/card.dart';

/// Calm, legible category pill matching the clean red-and-white editorial system.
class CategoryPill extends StatelessWidget {
  final String label;
  final bool greenTint;

  const CategoryPill({
    super.key,
    required this.label,
    this.greenTint = false,
  });

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final isDark = theme.brightness == Brightness.dark;
    final bg = greenTint
        ? (isDark ? const Color(0xFF0F291E) : const Color(0xFFECFDF5))
        : (isDark ? const Color(0xFF2D161A) : const Color(0xFFFEECEE));
    final fg = greenTint
        ? (isDark ? const Color(0xFF6EE7B7) : const Color(0xFF15803D))
        : theme.colorScheme.primary;

    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
      decoration: BoxDecoration(
        color: bg,
        borderRadius: BorderRadius.circular(999),
      ),
      child: Text(
        label.toUpperCase(),
        style: TextStyle(
          fontSize: 11,
          fontWeight: FontWeight.w800,
          letterSpacing: 0.4,
          color: fg,
        ),
      ),
    );
  }
}

/// Consistent verification disclosure box for Official Source, Corroborated,
/// Developing, or Unverified/Conflicting stories.
class VerificationNoticePanel extends StatelessWidget {
  final CardOut card;
  final bool compact;

  const VerificationNoticePanel({
    super.key,
    required this.card,
    this.compact = false,
  });

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final vType = (card.verificationType ?? '').toLowerCase();
    final primaryPublisher = card.issuingAuthority?.trim().isNotEmpty == true
        ? card.issuingAuthority!.trim()
        : (card.sources.isNotEmpty ? card.sources.first.name : 'Recognised Institution');

    late final Color bg;
    late final Color border;
    late final Color accent;
    late final IconData icon;
    late final String title;
    late final String subtitle;

    if (vType == 'official_source') {
      bg = isDark ? const Color(0xFF132238) : const Color(0xFFEFF6FF);
      border = isDark ? const Color(0xFF1E3A5F) : const Color(0xFFBFDBFE);
      accent = isDark ? const Color(0xFF93C5FD) : const Color(0xFF1D4ED8);
      icon = Icons.account_balance_outlined;
      title = 'Official Source: $primaryPublisher';
      subtitle = compact
          ? 'Published directly by the issuing institution.'
          : 'Published directly by the issuing institution. This does not indicate independent journalistic corroboration.';
    } else if ((vType == 'cross_verified' ||
            vType == 'independently_corroborated' ||
            vType == 'multi_source') &&
        !card.isSingleSource) {
      bg = isDark ? const Color(0xFF0E291D) : const Color(0xFFECFDF5);
      border = isDark ? const Color(0xFF1B4D38) : const Color(0xFFA7F3D0);
      accent = isDark ? const Color(0xFF6EE7B7) : const Color(0xFF15803D);
      icon = Icons.check_circle_outline;
      final countLabel = card.corroborationCount >= 2 ? '${card.corroborationCount}+' : '2+';
      title = 'Corroborated by $countLabel Sources';
      subtitle = compact
          ? 'Independently reported across multiple direct publishers.'
          : 'Supported by $countLabel genuinely independent publishers with traceable URLs.';
    } else if (vType == 'flagged_conflict' || vType == 'conflicting_reports') {
      bg = isDark ? const Color(0xFF2D1619) : const Color(0xFFFEF2F2);
      border = isDark ? const Color(0xFF5C262C) : const Color(0xFFFECACA);
      accent = isDark ? const Color(0xFFFCA5A5) : const Color(0xFFB91C1C);
      icon = Icons.warning_amber_rounded;
      title = 'Unverified / Conflicting Reports';
      subtitle = 'Source accounts contain conflicting claims and require verification.';
    } else if (vType == 'single_source' || card.isSingleSource) {
      bg = isDark ? const Color(0xFF2B2111) : const Color(0xFFFFFBEB);
      border = isDark ? const Color(0xFF59421B) : const Color(0xFFFDE68A);
      accent = isDark ? const Color(0xFFFCD34D) : const Color(0xFFB45309);
      icon = Icons.info_outline;
      title = 'Developing · Single Source';
      subtitle = 'Reported by a single outlet; awaiting independent corroboration.';
    } else {
      bg = isDark ? const Color(0xFF1E212B) : const Color(0xFFF3F4F6);
      border = isDark ? const Color(0xFF333847) : const Color(0xFFE5E7EB);
      accent = isDark ? const Color(0xFF9CA3AF) : const Color(0xFF4B5563);
      icon = Icons.help_outline;
      title = 'Unverified';
      subtitle = 'Verification evidence is insufficient.';
    }

    return Container(
      width: double.infinity,
      padding: EdgeInsets.symmetric(horizontal: 12, vertical: compact ? 9 : 12),
      decoration: BoxDecoration(
        color: bg,
        borderRadius: BorderRadius.circular(10),
        border: Border.all(color: border),
      ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Padding(
            padding: const EdgeInsets.only(top: 1),
            child: Icon(icon, size: compact ? 18 : 20, color: accent),
          ),
          const SizedBox(width: 10),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  title,
                  style: TextStyle(
                    fontSize: compact ? 12.5 : 13.5,
                    fontWeight: FontWeight.w700,
                    color: accent,
                    height: 1.25,
                  ),
                ),
                const SizedBox(height: 2),
                Text(
                  subtitle,
                  style: TextStyle(
                    fontSize: compact ? 11.5 : 12.5,
                    height: 1.35,
                    color: isDark ? const Color(0xFFD1D5DB) : const Color(0xFF374151),
                  ),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

/// Consistent translation notice banner:
/// Displays warm fallback message when translation is unavailable, or compact toggle when translated.
class TranslationNoticeBanner extends StatelessWidget {
  final String title;
  final String subtitle;
  final bool isUnavailable;
  final VoidCallback? onToggleOriginal;
  final String? toggleLabel;

  const TranslationNoticeBanner({
    super.key,
    required this.title,
    required this.subtitle,
    this.isUnavailable = true,
    this.onToggleOriginal,
    this.toggleLabel,
  });

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final bg = isUnavailable
        ? (isDark ? const Color(0xFF2B2312) : const Color(0xFFFFF8E1))
        : (isDark ? const Color(0xFF13221A) : const Color(0xFFF0FDF4));
    final border = isUnavailable
        ? (isDark ? const Color(0xFF57441A) : const Color(0xFFFDE68A))
        : (isDark ? const Color(0xFF1E4631) : const Color(0xFFBBF7D0));
    final fg = isUnavailable
        ? (isDark ? const Color(0xFFFDE68A) : const Color(0xFF78350F))
        : (isDark ? const Color(0xFF86EFAC) : const Color(0xFF166534));

    return Container(
      width: double.infinity,
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
      decoration: BoxDecoration(
        color: bg,
        borderRadius: BorderRadius.circular(12),
        border: Border.all(color: border),
      ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.center,
        children: [
          Icon(Icons.translate, size: 19, color: fg),
          const SizedBox(width: 10),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  title,
                  style: TextStyle(
                    fontSize: 12.5,
                    fontWeight: FontWeight.w700,
                    color: fg,
                  ),
                ),
                const SizedBox(height: 2),
                Text(
                  subtitle,
                  style: TextStyle(
                    fontSize: 11.5,
                    height: 1.3,
                    color: isDark ? const Color(0xFFE5E7EB) : const Color(0xFF4B5563),
                  ),
                ),
              ],
            ),
          ),
          if (onToggleOriginal != null && toggleLabel != null) ...[
            const SizedBox(width: 8),
            TextButton(
              style: TextButton.styleFrom(
                padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
                minimumSize: Size.zero,
                tapTargetSize: MaterialTapTargetSize.shrinkWrap,
              ),
              onPressed: onToggleOriginal,
              child: Text(
                toggleLabel!,
                style: TextStyle(
                  fontSize: 12,
                  fontWeight: FontWeight.w700,
                  color: Theme.of(context).colorScheme.primary,
                ),
              ),
            ),
          ],
        ],
      ),
    );
  }
}

/// Editorial Key Details grid showing only reliable non-empty metadata fields.
class KeyDetailsGrid extends StatelessWidget {
  final List<KeyDetailItem> items;

  const KeyDetailsGrid({super.key, required this.items});

  IconData _iconFor(String kind) {
    switch (kind) {
      case 'date':
        return Icons.calendar_today_outlined;
      case 'people':
        return Icons.groups_outlined;
      case 'org':
        return Icons.account_balance_outlined;
      case 'impact':
        return Icons.analytics_outlined;
      default:
        return Icons.info_outline;
    }
  }

  @override
  Widget build(BuildContext context) {
    if (items.isEmpty) return const SizedBox.shrink();
    final theme = Theme.of(context);
    final isDark = theme.brightness == Brightness.dark;

    return Wrap(
      spacing: 12,
      runSpacing: 12,
      children: items.map((item) {
        return ConstrainedBox(
          constraints: const BoxConstraints(minWidth: 140, maxWidth: 260),
          child: Row(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Padding(
                padding: const EdgeInsets.only(top: 2),
                child: Icon(
                  _iconFor(item.kind),
                  size: 16,
                  color: isDark ? const Color(0xFF9CA3AF) : const Color(0xFF4B5563),
                ),
              ),
              const SizedBox(width: 8),
              Flexible(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      item.label,
                      style: theme.textTheme.labelSmall?.copyWith(
                        fontWeight: FontWeight.w700,
                        color: isDark ? const Color(0xFF9CA3AF) : const Color(0xFF6B7280),
                      ),
                    ),
                    const SizedBox(height: 2),
                    Text(
                      item.value,
                      style: theme.textTheme.bodySmall?.copyWith(
                        fontSize: 12.5,
                        color: isDark ? const Color(0xFFF3F4F6) : const Color(0xFF111827),
                        height: 1.35,
                      ),
                    ),
                  ],
                ),
              ),
            ],
          ),
        );
      }).toList(),
    );
  }
}
