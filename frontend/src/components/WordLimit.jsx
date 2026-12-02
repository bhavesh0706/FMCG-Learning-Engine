/* Descriptions are limited to 500 words (the server checks the same: services/text_limits.py). */
export const MAX_WORDS = 500;
export const wordCount = (text) => String(text || "").trim().split(/\s+/).filter(Boolean).length;
export const overWords = (text, max = MAX_WORDS) => wordCount(text) > max;

/** "120 / 500 words" under a description box; red with a message when over the limit. */
export function WordCounter({ value, max = MAX_WORDS }) {
  const n = wordCount(value);
  const over = n > max;
  return (
    <span className={`word-counter${over ? " is-over" : ""}`} role={over ? "alert" : undefined} aria-live="polite">
      {over ? `${n} / ${max} words: shorten it by ${n - max} word${n - max === 1 ? "" : "s"} to save.` : `${n} / ${max} words`}
    </span>
  );
}
