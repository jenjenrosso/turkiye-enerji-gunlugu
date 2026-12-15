import 'dart:io';

import 'package:flutter/foundation.dart';
import 'package:flutter/widgets.dart';
import 'package:google_mobile_ads/google_mobile_ads.dart';

import '../core/config.dart';

/// AdMob banner slot.
///
/// Disabled by default (`ADS_ENABLED=false`). Licence rule enforced by the
/// backend: ads may only be enabled together with a weather provider that
/// permits commercial use (`open_data_grib` or `met_norway`), never with
/// `open_meteo_free`.
class AdsService {
  bool _initialized = false;

  bool get enabled => AppConfig.adsEnabled && !kIsWeb && (Platform.isAndroid || Platform.isIOS);

  Future<void> initialize() async {
    if (!enabled || _initialized) return;
    try {
      await MobileAds.instance.initialize();
      _initialized = true;
    } catch (error) {
      debugPrint('AdMob init failed: $error');
    }
  }
}

class BannerAdSlot extends StatefulWidget {
  final AdsService ads;
  const BannerAdSlot({super.key, required this.ads});

  @override
  State<BannerAdSlot> createState() => _BannerAdSlotState();
}

class _BannerAdSlotState extends State<BannerAdSlot> {
  BannerAd? _ad;
  bool _loaded = false;

  @override
  void initState() {
    super.initState();
    if (!widget.ads.enabled) return;
    widget.ads.initialize().then((_) {
      if (!mounted) return;
      final ad = BannerAd(
        adUnitId: AppConfig.admobBannerUnitId,
        size: AdSize.banner,
        request: const AdRequest(),
        listener: BannerAdListener(
          onAdLoaded: (ad) {
            if (mounted) setState(() => _loaded = true);
          },
          onAdFailedToLoad: (ad, error) {
            ad.dispose();
            if (mounted) setState(() => _ad = null);
          },
        ),
      );
      _ad = ad;
      ad.load();
    });
  }

  @override
  void dispose() {
    _ad?.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    if (!widget.ads.enabled || !_loaded || _ad == null) return const SizedBox.shrink();
    return SizedBox(
      width: _ad!.size.width.toDouble(),
      height: _ad!.size.height.toDouble(),
      child: AdWidget(ad: _ad!),
    );
  }
}
