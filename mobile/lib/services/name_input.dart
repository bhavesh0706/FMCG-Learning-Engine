import 'package:flutter/services.dart';

/// Person names: letters only (any language, with its vowel signs) and spaces. Typing a number
/// or a special character does nothing (the server checks the same: text_limits.py).
final List<TextInputFormatter> nameInputFormatters = [
  FilteringTextInputFormatter.allow(RegExp(r'[\p{L}\p{M} ]', unicode: true)),
];
