import 'package:flutter/material.dart';

import '../main.dart';
import '../screens/org_screens.dart' show showMessage;
import '../services/admin_api.dart';
import '../services/api_service.dart' show ApiException;

/*
  Admin: approve or reject a survey's feedback (web: Survey history > All surveys).
  Approve (POST /product-feedback/surveys/{id}/approve): only approved feedback goes into the
  consolidated reports. Reject (.../reject) instead of deleting: the survey, its answers, analysis and
  recording are kept, but it leaves every count and report. Optionally the survey person is asked to
  take the feedback again.
*/
class RejectFeedbackCard extends StatefulWidget {
  const RejectFeedbackCard({super.key, required this.responseId});

  final int responseId;

  @override
  State<RejectFeedbackCard> createState() => _RejectFeedbackCardState();
}

class _RejectFeedbackCardState extends State<RejectFeedbackCard> {
  bool _rejected = false;
  bool _approved = false;
  bool _busy = false;

  @override
  void initState() {
    super.initState();
    AdminApi.survey(widget.responseId).then((s) {
      if (!mounted) return;
      setState(() {
        _rejected = s['status'] == 'rejected';
        _approved = s['approval'] != null;
      });
    }).catchError((_) {});
  }

  Future<void> _approve() async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Approve this feedback?'),
        content: Text(
            "The feedback goes into the product's consolidated report. The Super Admin sees it once you approve that "
            "survey's report in Report Approvals. You can still reject it later.",
            style: TextStyle(fontSize: 14.5, height: 1.45, color: AppColors.ink2)),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          FilledButton(
            style: FilledButton.styleFrom(backgroundColor: AppColors.pos),
            onPressed: () => Navigator.pop(ctx, true),
            child: const Text('Approve feedback'),
          ),
        ],
      ),
    );
    if (ok != true || !mounted) return;
    setState(() => _busy = true);
    try {
      await AdminApi.approveSurvey(widget.responseId);
      if (!mounted) return;
      setState(() => _approved = true);
      showMessage(context, 'Approved: this feedback goes into the consolidated report.');
    } on ApiException catch (e) {
      if (mounted) showMessage(context, e.message, error: true);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _reject() async {
    final reason = TextEditingController();
    var retake = true;
    String? error;
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setLocal) => AlertDialog(
          title: const Text('Reject this feedback?'),
          content: SingleChildScrollView(
            child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
              Text('Nothing is deleted. The feedback leaves every count and report, the consolidated report too. You can restore it later.',
                  style: TextStyle(fontSize: 14.5, height: 1.45, color: AppColors.ink2)),
              const SizedBox(height: 14),
              TextField(
                controller: reason,
                minLines: 2,
                maxLines: 4,
                maxLength: 1000,
                decoration: const InputDecoration(labelText: 'Why is it rejected? *', hintText: "e.g. The consumer didn't taste the product"),
              ),
              CheckboxListTile(
                contentPadding: EdgeInsets.zero,
                value: retake,
                onChanged: (v) => setLocal(() => retake = v ?? false),
                title: const Text('Ask the survey person to take this feedback again', style: TextStyle(fontWeight: FontWeight.w700)),
                subtitle: const Text("They're notified, and this response opens again in their count."),
              ),
              if (error != null) Text(error!, style: TextStyle(color: AppColors.neg, fontSize: 13)),
            ]),
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
            FilledButton(
              style: FilledButton.styleFrom(backgroundColor: AppColors.neg),
              onPressed: () {
                if (reason.text.trim().length < 3) {
                  setLocal(() => error = 'Write why this feedback is rejected (the survey person sees it).');
                  return;
                }
                Navigator.pop(ctx, true);
              },
              child: const Text('Reject feedback'),
            ),
          ],
        ),
      ),
    );
    if (ok != true || !mounted) return;
    setState(() => _busy = true);
    try {
      await AdminApi.rejectSurvey(widget.responseId, reason.text.trim(), retake);
      if (!mounted) return;
      setState(() {
        _rejected = true;
        _approved = false;
      });
      showMessage(context, retake ? 'Rejected. The survey person was asked to take it again.' : 'Feedback rejected.');
    } on ApiException catch (e) {
      if (mounted) showMessage(context, e.message, error: true);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _restore() async {
    setState(() => _busy = true);
    try {
      await AdminApi.restoreSurvey(widget.responseId);
      if (!mounted) return;
      setState(() {
        _rejected = false;
        _approved = false;
      });
      showMessage(context, 'Feedback restored: approve it to put it in the reports.');
    } on ApiException catch (e) {
      if (mounted) showMessage(context, e.message, error: true);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.fromLTRB(14, 12, 14, 12),
      decoration: BoxDecoration(
        color: _rejected ? AppColors.negSoft : AppColors.surface,
        borderRadius: BorderRadius.circular(14),
        border: Border.all(color: AppColors.line),
      ),
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Text(
          _rejected
              ? 'Rejected: out of every count and report.'
              : _approved
                  ? 'Approved: this feedback is in the consolidated report.'
                  : 'Waiting for your approval. Only approved feedback goes into the consolidated report.',
          style: TextStyle(fontSize: 13.5, height: 1.35, color: AppColors.ink2),
        ),
        const SizedBox(height: 10),
        if (_rejected)
          OutlinedButton(onPressed: _busy ? null : _restore, child: const Text('Restore'))
        else if (!_approved)
          Row(children: [
            if (!_approved) ...[
              Expanded(child: FilledButton(onPressed: _busy ? null : _approve, child: const Text('Approve'))),
              const SizedBox(width: 10),
            ],
            Expanded(
              child: OutlinedButton(
                style: OutlinedButton.styleFrom(foregroundColor: AppColors.neg, side: BorderSide(color: AppColors.neg.withValues(alpha: 0.5))),
                onPressed: _busy ? null : _reject,
                child: const Text('Reject'),
              ),
            ),
          ]),
      ]),
    );
  }
}
