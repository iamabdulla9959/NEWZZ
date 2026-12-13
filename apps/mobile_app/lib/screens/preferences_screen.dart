import 'package:flutter/material.dart';
import 'package:shared_preferences/shared_preferences.dart';
import '../api/news_service.dart';
import '../core/constants/supported_languages.dart';
import '../core/l10n/app_strings.dart';
import '../core/l10n/locale_controller.dart';
import '../core/theme/app_theme.dart';
import 'landing_onboarding_screen.dart';
import 'legal_info_screen.dart';

class PreferencesScreen extends StatefulWidget {
  final NewsService? newsService;
  const PreferencesScreen({super.key, this.newsService});

  @override
  State<PreferencesScreen> createState() => _PreferencesScreenState();
}

class _PreferencesScreenState extends State<PreferencesScreen> {
  late final _newsService = widget.newsService ?? NewsService();
  bool _isLoading = true;
  String? _deviceId;

  final List<String> _availableCategories = [
    'Technology', 'Politics', 'Business', 'National', 'World',
    'Science', 'Health', 'Sports', 'Entertainment', 'Environment'
  ];

  List<String> _selectedCategories = [];
  String? _selectedState;
  String _selectedLanguage = 'en';
  String _selectedScript = '';

  final List<String> _states = [
    // 28 Indian States
    'Andhra Pradesh', 'Arunachal Pradesh', 'Assam', 'Bihar', 'Chhattisgarh',
    'Goa', 'Gujarat', 'Haryana', 'Himachal Pradesh', 'Jharkhand',
    'Karnataka', 'Kerala', 'Madhya Pradesh', 'Maharashtra', 'Manipur',
    'Meghalaya', 'Mizoram', 'Nagaland', 'Odisha', 'Punjab',
    'Rajasthan', 'Sikkim', 'Tamil Nadu', 'Telangana', 'Tripura',
    'Uttar Pradesh', 'Uttarakhand', 'West Bengal',
    // 8 Union Territories
    'Andaman and Nicobar Islands', 'Chandigarh',
    'Dadra and Nagar Haveli and Daman and Diu', 'Delhi',
    'Jammu and Kashmir', 'Ladakh', 'Lakshadweep', 'Puducherry'
  ];

  @override
  void initState() {
    super.initState();
    _loadPreferences();
  }

  Future<void> _loadPreferences() async {
    final prefs = await SharedPreferences.getInstance();
    String? deviceId = prefs.getString('device_id');

    if (deviceId == null) {
      deviceId = 'dev_${DateTime.now().millisecondsSinceEpoch}';
      await prefs.setString('device_id', deviceId);
    }

    _selectedState = prefs.getString('selected_state');
    _selectedLanguage = SupportedLanguages.normalize(prefs.getString('preferred_language'));
    _selectedScript = prefs.getString('preferred_script') ?? SupportedLanguages.defaultScriptFor(_selectedLanguage);
    final cachedCats = prefs.getStringList('selected_categories');
    if (cachedCats != null && cachedCats.isNotEmpty) {
      _selectedCategories = List<String>.from(cachedCats);
    }

    try {
      final userPrefs = await _newsService
          .getUserPreferences(deviceId)
          .timeout(const Duration(seconds: 2));
      if (mounted) {
        setState(() {
          _deviceId = deviceId;
          _selectedCategories = List<String>.from(userPrefs.categoryOrder);
          if (userPrefs.preferredLanguage.isNotEmpty) {
            _selectedLanguage = SupportedLanguages.normalize(userPrefs.preferredLanguage);
          }
          _isLoading = false;
        });
      }
    } catch (e) {
      if (mounted) {
        setState(() {
          _deviceId = deviceId;
          _isLoading = false;
        });
      }
    }
  }

  Future<void> _savePreferences() async {
    if (_deviceId == null) return;

    setState(() => _isLoading = true);

    try {
      final prefs = await SharedPreferences.getInstance();
      if (_selectedState != null) {
        await prefs.setString('selected_state', _selectedState!);
      } else {
        await prefs.remove('selected_state');
      }
      await prefs.setStringList('selected_categories', _selectedCategories);
      await LocaleController.setLanguage(_selectedLanguage, scriptCode: _selectedScript);

      try {
        await _newsService
            .updateUserPreferences(
              _deviceId!,
              _selectedCategories,
              preferredLanguage: _selectedLanguage,
              preferredState: _selectedState,
            )
            .timeout(const Duration(seconds: 8));
      } catch (_) {
        // Local SharedPreferences are already saved; keep UI responsive even on transient sync timeouts.
      }

      if (mounted) {
        Navigator.pop(context, true);
      }
    } catch (e) {
      if (mounted) {
        setState(() => _isLoading = false);
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Failed to save preferences: $e')),
        );
      }
    }
  }

  void _toggleCategory(String category) {
    setState(() {
      if (_selectedCategories.contains(category)) {
        _selectedCategories.remove(category);
      } else {
        _selectedCategories.add(category);
      }
    });
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final scriptVariants = SupportedLanguages.scriptVariants[_selectedLanguage] ?? const <ScriptVariant>[];

    return Scaffold(
      body: SafeArea(
        child: _isLoading
            ? const Center(child: CircularProgressIndicator())
            : ListView(
                padding: const EdgeInsets.fromLTRB(16, 12, 16, 24),
                children: [
                  Row(
                    children: [
                      IconButton(
                        icon: const Icon(Icons.arrow_back),
                        tooltip: AppStrings.tr('back', lang: _selectedLanguage),
                        onPressed: () => Navigator.pop(context),
                      ),
                      const SizedBox(width: 4),
                      Expanded(
                        child: Text(
                          AppStrings.tr('preferences', lang: _selectedLanguage),
                          style: theme.textTheme.headlineSmall,
                        ),
                      ),
                      FilledButton.icon(
                        onPressed: _savePreferences,
                        icon: const Icon(Icons.check, size: 18),
                        label: Text(AppStrings.tr('save', lang: _selectedLanguage)),
                      ),
                    ],
                  ),
                  const SizedBox(height: 16),
                  Text(AppStrings.tr('regional_news', lang: _selectedLanguage), style: theme.textTheme.titleLarge),
                  const SizedBox(height: 12),
                  DropdownButtonFormField<String>(
                    initialValue: _selectedState,
                    decoration: InputDecoration(
                      labelText: AppStrings.tr('state_label', lang: _selectedLanguage),
                      border: const OutlineInputBorder(),
                    ),
                    items: [
                      DropdownMenuItem<String>(
                        value: null,
                        child: Text(AppStrings.tr('all_india', lang: _selectedLanguage)),
                      ),
                      ..._states.map((s) => DropdownMenuItem(value: s, child: Text(s))),
                    ],
                    onChanged: (val) {
                      setState(() {
                        _selectedState = val;
                      });
                    },
                  ),
                  const SizedBox(height: 24),
                  Text(AppStrings.tr('reading_language', lang: _selectedLanguage), style: theme.textTheme.titleLarge),
                  const SizedBox(height: 12),
                  DropdownButtonFormField<String>(
                    initialValue: SupportedLanguages.normalize(_selectedLanguage),
                    isExpanded: true,
                    decoration: InputDecoration(
                      labelText: AppStrings.tr('reading_language', lang: _selectedLanguage),
                      border: const OutlineInputBorder(),
                    ),
                    items: SupportedLanguages.all
                        .map((l) => DropdownMenuItem(value: l.code, child: Text(l.displayLabel, overflow: TextOverflow.ellipsis)))
                        .toList(),
                    onChanged: (val) {
                      if (val != null) {
                        setState(() {
                          _selectedLanguage = val;
                          _selectedScript = SupportedLanguages.defaultScriptFor(val);
                        });
                      }
                    },
                  ),
                  if (scriptVariants.isNotEmpty) ...[
                    const SizedBox(height: 14),
                    DropdownButtonFormField<String>(
                      initialValue: scriptVariants.any((v) => v.code == _selectedScript)
                          ? _selectedScript
                          : scriptVariants.first.code,
                      isExpanded: true,
                      decoration: InputDecoration(
                        labelText: AppStrings.tr('script_variant', lang: _selectedLanguage),
                        border: const OutlineInputBorder(),
                      ),
                      items: scriptVariants
                          .map((v) => DropdownMenuItem(value: v.code, child: Text(v.label, overflow: TextOverflow.ellipsis)))
                          .toList(),
                      onChanged: (val) {
                        if (val != null) setState(() => _selectedScript = val);
                      },
                    ),
                  ],
                  const SizedBox(height: 24),
                  Text(AppStrings.tr('favorite_categories', lang: _selectedLanguage), style: theme.textTheme.titleLarge),
                  const SizedBox(height: 12),
                  Wrap(
                    spacing: 8,
                    runSpacing: 8,
                    children: _availableCategories.map((cat) {
                      final isSelected = _selectedCategories.contains(cat);
                      return FilterChip(
                        label: Text(AppStrings.categoryLabel(cat, lang: _selectedLanguage)),
                        selected: isSelected,
                        onSelected: (_) => _toggleCategory(cat),
                        selectedColor: theme.colorScheme.primary.withValues(alpha: 0.16),
                        checkmarkColor: theme.colorScheme.primary,
                      );
                    }).toList(),
                  ),
                  const SizedBox(height: 24),
                  const Divider(),
                  const SizedBox(height: 16),
                  Text(AppStrings.tr('appearance', lang: _selectedLanguage), style: theme.textTheme.titleLarge),
                  const SizedBox(height: 12),
                  ValueListenableBuilder<ThemeMode>(
                    valueListenable: appThemeNotifier,
                    builder: (context, mode, _) {
                      final isDark = mode == ThemeMode.dark;
                      return SegmentedButton<ThemeMode>(
                        segments: [
                          ButtonSegment(
                            value: ThemeMode.light,
                            icon: const Icon(Icons.light_mode_outlined),
                            label: Text(AppStrings.tr('light', lang: _selectedLanguage)),
                          ),
                          ButtonSegment(
                            value: ThemeMode.dark,
                            icon: const Icon(Icons.dark_mode_outlined),
                            label: Text(AppStrings.tr('dark', lang: _selectedLanguage)),
                          ),
                        ],
                        selected: {isDark ? ThemeMode.dark : ThemeMode.light},
                        onSelectionChanged: (newSelection) async {
                          final chosen = newSelection.first;
                          appThemeNotifier.value = chosen;
                          final prefs = await SharedPreferences.getInstance();
                          await prefs.setString('app_theme_mode', chosen == ThemeMode.dark ? 'dark' : 'light');
                        },
                      );
                    },
                  ),
                  const SizedBox(height: 24),
                  const Divider(),
                  const SizedBox(height: 16),
                  OutlinedButton.icon(
                    icon: const Icon(Icons.explore_outlined),
                    label: Text(AppStrings.tr('onboarding_next', lang: _selectedLanguage)),
                    style: OutlinedButton.styleFrom(
                      padding: const EdgeInsets.symmetric(vertical: 14),
                    ),
                    onPressed: () {
                      Navigator.push(
                        context,
                        MaterialPageRoute(builder: (context) => const LandingOnboardingScreen()),
                      );
                    },
                  ),
                  const SizedBox(height: 12),
                  OutlinedButton.icon(
                    icon: const Icon(Icons.privacy_tip_outlined),
                    label: const Text('NEWZZ · About & Privacy'),
                    style: OutlinedButton.styleFrom(
                      padding: const EdgeInsets.symmetric(vertical: 14),
                    ),
                    onPressed: () {
                      Navigator.push(
                        context,
                        MaterialPageRoute(builder: (context) => const LegalInfoScreen()),
                      );
                    },
                  ),
                ],
              ),
      ),
    );
  }
}
