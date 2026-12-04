import 'package:flutter/material.dart';

import '../main.dart';
import '../services/api_service.dart';
import '../services/session.dart';
import 'media_player.dart';

/*
  A consumer recording on the analysis page. Recordings are stored encrypted
  (services/recording_vault.dart, backend services/recording_crypto.py) and play without a passkey:

    Super Admin, Admin  any recording
    survey person       the recordings of their own surveys
  The server checks the role and streams it decrypted (10-minute link, never saved on the phone);
  every play is logged.
*/
class ProtectedRecording extends StatefulWidget {
  const ProtectedRecording({super.key, required this.feedbackId, required this.isVideo, this.durationHint});

  final int feedbackId;
  final bool isVideo;
  final double? durationHint;

  @override
  State<ProtectedRecording> createState() => _ProtectedRecordingState();
}

class _ProtectedRecordingState extends State<ProtectedRecording> {
  String? _url;
  bool _isVideo = false;
  bool _busy = false;
  String? _error;

  bool get _canPlay => Session.user.value?.role == 'admin' || Session.isClient || Session.user.value?.role == 'executive';

  @override
  void initState() {
    super.initState();
    if (_canPlay) _play(); // the player appears straight away
  }

  Future<void> _play() async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final r = await ApiService().authoriseRecording(widget.feedbackId);
      if (mounted) {
        setState(() {
          _url = r.url;
          _isVideo = r.isVideo;
        });
      }
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    if (_url != null) {
      return MediaPlayerCard(key: ValueKey(_url), url: _url, isVideo: _isVideo || widget.isVideo, durationHint: widget.durationHint ?? 0);
    }
    return Container(
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(color: AppColors.surface, borderRadius: BorderRadius.circular(16), border: Border.all(color: AppColors.line)),
      child: Row(
        children: [
          Container(
            width: 44,
            height: 44,
            decoration: BoxDecoration(color: AppColors.brandSoft, borderRadius: BorderRadius.circular(12)),
            child: Icon(Icons.play_arrow_rounded, color: AppColors.brand),
          ),
          const SizedBox(width: 12),
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text('${widget.isVideo ? 'Video' : 'Audio'} recording', style: TextStyle(fontWeight: FontWeight.w800, color: AppColors.ink)),
              const SizedBox(height: 2),
              Text(
                !_canPlay ? "Protected for the customer's privacy." : _busy ? 'Loading the recording…' : 'Stored encrypted. Every play is logged.',
                style: TextStyle(fontSize: 13, height: 1.35, color: AppColors.muted),
              ),
              if (_error != null) Text(_error!, style: TextStyle(fontSize: 12.5, color: AppColors.neg)),
            ]),
          ),
          if (_canPlay && _error != null) ...[
            const SizedBox(width: 8),
            FilledButton.icon(
              onPressed: _busy ? null : _play,
              icon: const Icon(Icons.refresh_rounded),
              label: Text(_busy ? 'Opening…' : 'Try again'),
            ),
          ],
        ],
      ),
    );
  }
}
