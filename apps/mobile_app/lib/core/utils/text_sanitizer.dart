class KeyDetailItem {
  final String label;
  final String value;
  final String kind; // 'date', 'people', 'org', 'impact', 'info'

  const KeyDetailItem({
    required this.label,
    required this.value,
    this.kind = 'info',
  });
}

class EditorialBreakdown {
  final String narrative;
  final List<KeyDetailItem> keyDetails;

  const EditorialBreakdown({
    required this.narrative,
    required this.keyDetails,
  });
}

class TextSanitizer {
  static const List<String> _months = [
    'Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun',
    'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec',
  ];

  static final List<_SectionSpec> _sectionSpecs = [
    _SectionSpec(RegExp(r'^What happened\?\s*', caseSensitive: false), 'what_happened'),
    _SectionSpec(RegExp(r'^Who was involved\?\s*', caseSensitive: false), 'who_involved'),
    _SectionSpec(RegExp(r'^When and where\?\s*', caseSensitive: false), 'when_where'),
    _SectionSpec(RegExp(r'^Why did it happen\?\s*', caseSensitive: false), 'why'),
    _SectionSpec(RegExp(r'^Important details[:\s]*', caseSensitive: false), 'important_details'),
    _SectionSpec(RegExp(r'^What happens next\?\s*', caseSensitive: false), 'what_next'),
    _SectionSpec(RegExp(r'^Who is affected\?\s*', caseSensitive: false), 'who_affected'),
    _SectionSpec(RegExp(r'^What is the impact\?\s*', caseSensitive: false), 'impact'),
    _SectionSpec(RegExp(r'^Why does it matter\?\s*', caseSensitive: false), 'why_it_matters'),
    _SectionSpec(RegExp(r'^What is still unknown\?\s*', caseSensitive: false), 'unknown'),
  ];

  static bool _isPlaceholderValue(String value) {
    final v = value.trim().toLowerCase().replaceAll(RegExp(r'[.\s]+$'), '');
    return v.isEmpty ||
        v == 'unknown' ||
        v == 'none' ||
        v == 'n/a' ||
        v == 'na' ||
        v == 'not specified' ||
        v == 'not stated' ||
        v == 'not available' ||
        v == 'unspecified';
  }

  /// Parses structured Q&A summary blocks from the backend into natural narrative
  /// prose + structured key-detail entries without inventing or dropping facts.
  static EditorialBreakdown parseEditorialSummary(String headline, String summary) {
    final cleaned = cleanSummary(headline, summary);
    final rawParagraphs = summary
        .split(RegExp(r'\r?\n\s*\r?\n'))
        .map((p) => p.trim())
        .where((p) => p.isNotEmpty)
        .toList();

    final extracted = <String, String>{};
    final narrativeParts = <String>[];
    bool detectedStructured = false;

    for (final para in rawParagraphs) {
      String? matchedKey;
      String body = para;
      for (final spec in _sectionSpecs) {
        final m = spec.pattern.firstMatch(para);
        if (m != null) {
          matchedKey = spec.key;
          body = para.substring(m.end).trim();
          detectedStructured = true;
          break;
        }
      }
      if (matchedKey != null) {
        if (!_isPlaceholderValue(body)) {
          extracted[matchedKey] = body;
        }
      } else if (!_isPlaceholderValue(para)) {
        narrativeParts.add(para);
      }
    }

    if (!detectedStructured) {
      return EditorialBreakdown(narrative: cleaned, keyDetails: const []);
    }

    final storyParagraphs = <String>[];
    for (final key in const ['what_happened', 'why', 'impact', 'what_next']) {
      final val = extracted[key];
      if (val != null && val.isNotEmpty) {
        storyParagraphs.add(cleanSummary(headline, val));
      }
    }
    if (storyParagraphs.isEmpty && extracted['why_it_matters'] != null) {
      storyParagraphs.add(cleanSummary(headline, extracted['why_it_matters']!));
    }
    if (storyParagraphs.isEmpty && narrativeParts.isNotEmpty) {
      storyParagraphs.add(cleanSummary(headline, narrativeParts.join(' ')));
    }
    final narrative = storyParagraphs.isNotEmpty ? storyParagraphs.join('\n\n') : cleaned;

    final keyDetails = <KeyDetailItem>[];
    if (extracted['when_where'] != null) {
      keyDetails.add(KeyDetailItem(label: 'When & Where', value: extracted['when_where']!, kind: 'date'));
    }
    if (extracted['who_involved'] != null) {
      keyDetails.add(KeyDetailItem(label: 'Involved', value: extracted['who_involved']!, kind: 'org'));
    }
    if (extracted['who_affected'] != null) {
      keyDetails.add(KeyDetailItem(label: 'Who Is Affected', value: extracted['who_affected']!, kind: 'people'));
    }
    if (extracted['important_details'] != null) {
      keyDetails.add(KeyDetailItem(label: 'Important Details', value: extracted['important_details']!, kind: 'impact'));
    }
    if (extracted['unknown'] != null) {
      keyDetails.add(KeyDetailItem(label: 'Open Questions', value: extracted['unknown']!, kind: 'info'));
    }

    return EditorialBreakdown(narrative: narrative, keyDetails: keyDetails);
  }

  /// Short scannable card snippet free of Q&A prefixes and duplicate headlines.
  static String cleanCardSnippet(String headline, String summary) {
    final parsed = parseEditorialSummary(headline, summary);
    final firstPara = parsed.narrative.split(RegExp(r'\r?\n\s*\r?\n')).first.trim();
    return firstPara.isNotEmpty ? firstPara : cleanSummary(headline, summary);
  }

  static String formatReadableDate(DateTime? date) {
    if (date == null) return 'Date unavailable';
    final local = date.toLocal();
    return '${local.day} ${_months[local.month - 1]} ${local.year}';
  }

  static String formatRelativeAge(DateTime? date) {
    if (date == null) return 'Date unavailable';
    final diff = DateTime.now().difference(date);
    if (diff.inSeconds < 0) return 'Date unverified';
    if (diff.inMinutes < 1) return 'Just now';
    if (diff.inMinutes < 60) return '${diff.inMinutes}m ago';
    if (diff.inHours < 24) return '${diff.inHours}h ago';
    return '${diff.inDays}d ago';
  }

  static String formatDateAndAge(DateTime? date) {
    if (date == null) return 'Date unavailable';
    return '${formatReadableDate(date)} • ${formatRelativeAge(date)}';
  }

  /// Strips repeated headline, publisher prefixes, and duplicate opening clauses from the summary.
  static String cleanSummary(String headline, String summary) {
    if (summary.isEmpty) return summary;

    var s = summary.trim();
    final h = headline.trim();

    if (s.toLowerCase().startsWith(h.toLowerCase())) {
      s = s.substring(h.length).trim();
    } else {
      final hWords = h.split(RegExp(r'\s+'));
      final sWords = s.split(RegExp(r'\s+'));

      if (hWords.length >= 3 && sWords.length > hWords.length) {
        bool matches = true;
        for (int i = 0; i < hWords.length && i < sWords.length; i++) {
          final w1 = hWords[i].replaceAll(RegExp(r'[^\w]'), '').toLowerCase();
          final w2 = sWords[i].replaceAll(RegExp(r'[^\w]'), '').toLowerCase();
          if (w1 != w2) {
            matches = false;
            break;
          }
        }
        if (matches) {
          s = sWords.skip(hWords.length).join(' ').trim();
        }
      }
    }

    s = s.replaceFirst(RegExp(r'^[\.\:\-\–\—\,\s]+'), '').trim();

    s = s.replaceFirst(
      RegExp(
        r'^(NBC News|BBC News|BBC|Reuters|CNN|The Hindu|Times of India|NDTV News|NDTV|Livemint|The Economic Times)\s*[\:\-\–\—\.]*\s*',
        caseSensitive: false,
      ),
      '',
    ).trim();

    final sentences = s.split(RegExp(r'(?<=[.!?])\s+'));
    if (sentences.length >= 2) {
      final s1 = sentences[0].replaceAll(RegExp(r'[^\w]'), '').toLowerCase();
      final s2 = sentences[1].replaceAll(RegExp(r'[^\w]'), '').toLowerCase();
      if (s1.isNotEmpty && s1 == s2) {
        s = sentences.skip(1).join(' ').trim();
      }
    }

    if (s.length < 15) {
      return 'Read the verified journalistic reporting and full timeline developments in the dossier below.';
    }

    return s[0].toUpperCase() + s.substring(1);
  }
}

class _SectionSpec {
  final RegExp pattern;
  final String key;
  const _SectionSpec(this.pattern, this.key);
}
