import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/screens/home_screens.dart';

void main() {
  test('Assigned to you: newest project first, undated last', () {
    final plans = <Map<String, dynamic>>[
      {'product_name': 'Old', 'start_date': '2026-11-01'},
      {'product_name': 'Undated'},
      {'product_name': 'New', 'start_date': '2026-12-08'},
      {'product_name': 'Mid', 'start_date': '2026-12-01'},
    ];
    expect(newestFirst(plans).map((p) => p['product_name']), ['New', 'Mid', 'Old', 'Undated']);
  });

  test('timeline: today along start -> end', () {
    final p = <String, dynamic>{'start_date': '2026-12-01', 'end_date': '2026-12-11'};
    expect(timelineProgress(p, DateTime(2026, 12, 6)), closeTo(0.5, 0.01));
    expect(timelineProgress(p, DateTime(2026, 11, 20)), 0);
    expect(timelineProgress(p, DateTime(2026, 12, 20)), 1);
    expect(timelineProgress({'start_date': '2026-12-01'}, DateTime(2026, 12, 6)), isNull);
  });
}
