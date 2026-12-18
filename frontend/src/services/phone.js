// Consumer mobile numbers: the Ghana standard (same rule as backend/app/services/phone.py).
// Accepted: 0XX XXX XXXX, +233 XX XXX XXXX, or the 9-digit national number.
export const GHANA_MOBILE_PROBLEM = "Enter a Ghana mobile number: 0XX XXX XXXX or +233 XX XXX XXXX.";

// The number as +233 XX XXX XXXX, "" when empty, or null when it isn't a Ghana mobile number.
export function ghanaMobile(value) {
  if (!String(value ?? "").trim()) return "";
  let digits = String(value).replace(/\D/g, "");
  if (digits.startsWith("00233")) digits = digits.slice(2);
  let national;
  if (digits.startsWith("233") && digits.length === 12) national = digits.slice(3);
  else if (digits.startsWith("0") && digits.length === 10) national = digits.slice(1);
  else if (digits.length === 9) national = digits;
  else return null;
  if (national.startsWith("0")) return null;
  return `+233 ${national.slice(0, 2)} ${national.slice(2, 5)} ${national.slice(5)}`;
}
