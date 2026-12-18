// Consumer mobile numbers: the Ghana standard (same rule as the server and the web app).
// Accepted: 0XX XXX XXXX, +233 XX XXX XXXX, or the 9-digit national number.
const ghanaMobileProblem = 'Enter a Ghana mobile number: 0XX XXX XXXX or +233 XX XXX XXXX.';

/// The number as +233 XX XXX XXXX, '' when empty, or null when it isn't a Ghana mobile number.
String? ghanaMobile(String value) {
  if (value.trim().isEmpty) return '';
  var digits = value.replaceAll(RegExp(r'\D'), '');
  if (digits.startsWith('00233')) digits = digits.substring(2);
  String national;
  if (digits.startsWith('233') && digits.length == 12) {
    national = digits.substring(3);
  } else if (digits.startsWith('0') && digits.length == 10) {
    national = digits.substring(1);
  } else if (digits.length == 9) {
    national = digits;
  } else {
    return null;
  }
  if (national.startsWith('0')) return null;
  return '+233 ${national.substring(0, 2)} ${national.substring(2, 5)} ${national.substring(5)}';
}
