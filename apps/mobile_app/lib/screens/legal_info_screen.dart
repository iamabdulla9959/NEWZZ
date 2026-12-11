import 'package:flutter/material.dart';
import 'package:url_launcher/url_launcher.dart';

class LegalInfoScreen extends StatelessWidget {
  const LegalInfoScreen({super.key});

  static const String publisherEntity = String.fromEnvironment(
    'NEWZZ_PUBLISHER_ENTITY',
    defaultValue: 'NEWZZ Editorial (Stage 1 Release Candidate)',
  );

  static const String supportEmail = String.fromEnvironment(
    'NEWZZ_SUPPORT_EMAIL',
    defaultValue: 'editorial-contact@example.com',
  );

  static const String privacyUrl = String.fromEnvironment(
    'NEWZZ_PRIVACY_URL',
    defaultValue: 'https://newzz.netlify.app/privacy.html',
  );

  static const String contactUrl = String.fromEnvironment(
    'NEWZZ_CONTACT_URL',
    defaultValue: 'https://newzz.netlify.app/contact.html',
  );

  bool get _hasConfiguredEmail => !supportEmail.endsWith('@example.com');

  Future<void> _openExternal(BuildContext context, String url) async {
    try {
      final uri = Uri.parse(url);
      if (!await launchUrl(uri, mode: LaunchMode.externalApplication)) {
        await launchUrl(uri, mode: LaunchMode.platformDefault);
      }
    } catch (_) {
      if (context.mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Could not open $url')),
        );
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Scaffold(
      appBar: AppBar(title: const Text('About, Privacy & Contact')),
      body: ListView(
        padding: const EdgeInsets.all(20),
        children: [
          Text(
            publisherEntity,
            style: theme.textTheme.titleLarge?.copyWith(fontWeight: FontWeight.bold),
          ),
          const SizedBox(height: 8),
          const Text(
            'NEWZZ aggregates and attributes public news notices and independently corroborated journalism with direct links to original publishers.',
          ),
          const SizedBox(height: 20),
          ListTile(
            contentPadding: EdgeInsets.zero,
            leading: const Icon(Icons.email_outlined),
            title: const Text('Editorial & Corrections Contact'),
            subtitle: Text(
              _hasConfiguredEmail
                  ? supportEmail
                  : '$supportEmail (configure NEWZZ_SUPPORT_EMAIL before Play submission)',
            ),
            onTap: () => _openExternal(context, 'mailto:$supportEmail'),
          ),
          ListTile(
            contentPadding: EdgeInsets.zero,
            leading: const Icon(Icons.privacy_tip_outlined),
            title: const Text('Privacy Policy'),
            subtitle: const Text(privacyUrl),
            trailing: const Icon(Icons.open_in_new),
            onTap: () => _openExternal(context, privacyUrl),
          ),
          ListTile(
            contentPadding: EdgeInsets.zero,
            leading: const Icon(Icons.contact_support_outlined),
            title: const Text('Publisher Contact & Corrections Page'),
            subtitle: const Text(contactUrl),
            trailing: const Icon(Icons.open_in_new),
            onTap: () => _openExternal(context, contactUrl),
          ),
          const Divider(height: 32),
          Text(
            'Verification & Media Disclosures',
            style: theme.textTheme.titleMedium?.copyWith(fontWeight: FontWeight.bold),
          ),
          const SizedBox(height: 8),
          const Text(
            '• Corroborated: Supported by 2 or more independent, permission-cleared publishers.\n'
            '• Official Source: Direct notice from an allowlisted institution (such as PIB, RBI, IMD, or NDMA) with original link — not independent cross-verification.\n'
            '• Illustrative image: Curated non-documentary stock imagery displayed with photographer and Unsplash attribution.\n'
            '• Language Beta: Hindi and Telugu translations are unvalidated experimental previews; original English content always remains accessible.',
            style: TextStyle(height: 1.5),
          ),
        ],
      ),
    );
  }
}
