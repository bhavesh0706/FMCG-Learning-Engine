import { jsPDF } from "jspdf";
import { clean, normalizeNarrative } from "./consolidatedReportPdf";
import { moneyText } from "./currency";

// Ingredient names come from the AI in lower case ("edible vegetable oil"): show them as names
// ("Edible Vegetable Oil"), also where the change sentence mentions them.
const ingredientName = (s) => String(s || "").replace(/\b([a-z])/g, (c) => c.toUpperCase());
const withIngredientName = (text, ing) => {
  if (!text || !ing) return text || "";
  const rx = new RegExp(String(ing).replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "gi");
  return String(text).replace(rx, ingredientName(ing));
};

/*
  Consolidated consumer feedback report: the designed, multi-page PDF.

  Pages (each section starts on a new page):
    cover · 01 Executive summary · 02 Consumer verdict · 03 Drivers and barriers ·
    04 Voice of the consumer · 05 Action plan and recipe impact ·
    A1 Survey answers · A2 Breakdowns and trend · A3 Method, sample and sign-off

  Everything shown comes from the saved report (stats + narrative) and the survey rounds.
  A section or card with no data is left out rather than filled with placeholders.
*/

const NAVY = [0, 29, 57];
const ORANGE = [245, 166, 35];
const BLUE = [12, 62, 110];
const BLUE2 = [37, 110, 180];
const PALE = [170, 190, 214];
const TRACK = [236, 240, 245];
const CONCERN = [204, 85, 34];
const INK = [16, 32, 48];
const INK2 = [64, 78, 94];
const MUTED = [110, 122, 136];
const LINE = [222, 228, 236];
const SOFT = [244, 246, 250];
const BLUESOFT = [226, 236, 248];
const CONSOFT = [252, 236, 226];
const AMBERSOFT = [254, 244, 226];
const AMBERINK = [150, 96, 10];
const WHITE = [255, 255, 255];

const TARGET_SCORE = 4.0; // planning target for the headline score (stated as such in A3)
const SMALL_SAMPLE = 30;

const plural = (k, one, many = `${one}s`) => `${k} ${k === 1 ? one : many}`;
const cap = (t) => (t ? t[0].toUpperCase() + t.slice(1) : t);
const lower = (t) => (t && /^[A-Z][a-z]/.test(t) ? t[0].toLowerCase() + t.slice(1) : t || "");
const num1 = (v) => (v == null ? "-" : Number(v).toFixed(1));
const isLatin = (s) => {
  const t = String(s || "");
  if (!t.trim()) return false;
  const latin = t.replace(/[^A-Za-z]/g, "").length;
  const letters = t.replace(/[\s\d\p{P}\p{S}]/gu, "").length;
  return letters > 0 && latin / letters > 0.8;
};
const parseDate = (v) => {
  if (!v) return null;
  const d = new Date(String(v).endsWith("Z") || String(v).includes("+") ? v : `${v}Z`);
  return Number.isNaN(d.getTime()) ? null : d;
};
const fmtDate = (d) => d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
const fmtMonth = (d) => d.toLocaleDateString("en-GB", { month: "short", year: "numeric" });

export function downloadDesignedReport({ report, product, survey = null, rounds = [], org = "", fileName }) {
  const stats = report.stats || {};
  const nv = normalizeNarrative(report.narrative);
  const n = stats.response_count || report.response_count || 0;
  const cs = stats.client_summary || {};
  const sd = stats.sentiment_distribution || {};
  const bd = stats.breakdowns || {};
  const aspects = (stats.aspects || []).filter((a) => a && a.name);
  const name = String(product?.name || "Product").replace(/\s·\sSurvey\s\d+$/, "");
  const surveyNo = survey?.number ?? null;
  const recipeV = survey?.recipe_version ?? null;
  // A report recounted for one breakdown group ("View Report For"): every page is that group only.
  const group = report.breakdown?.value ? `${report.breakdown.label || report.breakdown.by}: ${report.breakdown.value}` : "";
  const surveyLabel = [surveyNo && `Survey ${surveyNo}`, recipeV && `Recipe v${recipeV}`].filter(Boolean).join(" · ");
  const generated = parseDate(report.generated_at) || new Date();
  const reportId = `SV-RPT-${generated.getFullYear()}-${String(report.id || surveyNo || 1).padStart(4, "0")}`;
  const small = n < SMALL_SAMPLE;
  const orgUp = String(org || "").toUpperCase();

  // ---------- figures ----------
  const rd = stats.rating_distribution || {};
  const score = cs.score && cs.score.scale ? cs.score : null;
  const avg = score?.average ?? stats.overall_rating ?? null;
  const dist = score
    ? Object.fromEntries(score.rows.map((r) => [String(r.option), r.count]))
    : Object.fromEntries(["1", "2", "3", "4", "5"].map((k) => [k, rd[k] || 0]));
  const rated = score ? score.answered : stats.rated_responses || n;
  const top2 = (dist["4"] || 0) + (dist["5"] || 0);
  const intent = cs.purchase_intent || null;
  const intentYes = intent?.rows?.[0] || null;
  const intentPct = intent?.positive_pct ?? null;
  const price = cs.price || null;
  // Earlier surveys' scores are for all their consumers, so a group report doesn't compare with them.
  const prevRound = surveyNo && !group
    ? [...rounds].filter((r) => r.number < surveyNo && r.rating != null).sort((a, b) => b.number - a.number)[0]
    : null;
  const short = (p) => {
    let t = String(p || "").replace(/\s*\([^)]*\)?/g, "").split(/:|\s[-–]\s/)[0].trim();
    if (t.length > 42) t = `${t.slice(0, 40).replace(/\s+\S*$/, "")}...`;
    return t;
  };
  const positives = (nv.common_positives || []).map((p) => ({ ...p, point: short(p.point) })).filter((p) => p.point);
  const issues = (nv.recurring_issues || []).map((p) => ({ ...p, point: short(p.point) })).filter((p) => p.point);

  // ---------- document ----------
  const doc = new jsPDF({ unit: "pt", format: "a4" });
  const W = doc.internal.pageSize.getWidth();
  const H = doc.internal.pageSize.getHeight();
  const M = 50;
  const CW = W - 2 * M;
  const BOTTOM = H - 50;
  let y = 0;
  let section = null; // { no, title } of the page being written: for headers and "continued"

  const font = (size, style = "normal", color = INK) => {
    doc.setFont("helvetica", style);
    doc.setFontSize(size);
    doc.setTextColor(...color);
  };
  const txt = (s, x, yy, opts) => doc.text(clean(s), x, yy, opts);
  const wrap = (s, width) => doc.splitTextToSize(clean(s), width);
  const fill = (c) => doc.setFillColor(...c);
  const stroke = (c, w = 0.6) => {
    doc.setDrawColor(...c);
    doc.setLineWidth(w);
  };
  const rrect = (x, yy, w, h, r, f, s = null) => {
    if (f) fill(f);
    if (s) stroke(s);
    doc.roundedRect(x, yy, w, h, r, r, f && s ? "FD" : f ? "F" : "S");
  };
  const tri = (x, yy, size, up, color) => {
    fill(color);
    if (up) doc.triangle(x, yy + size, x + size, yy + size, x + size / 2, yy, "F");
    else doc.triangle(x, yy, x + size, yy, x + size / 2, yy + size, "F");
  };
  const dot = (x, yy, r, color) => {
    fill(color);
    doc.circle(x, yy, r, "F");
  };
  const tick = (x, yy, color) => {
    stroke(color, 1.3);
    doc.line(x, yy + 3, x + 2.5, yy + 5.5);
    doc.line(x + 2.5, yy + 5.5, x + 7, yy);
  };
  const bar = (x, yy, w, h, frac, color) => {
    rrect(x, yy, w, h, h / 2.5, TRACK);
    const fw = Math.max(0, Math.min(1, frac)) * w;
    if (fw > 0.5) rrect(x, yy, Math.max(fw, 2), h, h / 2.5, color);
    else {
      fill(PALE);
      doc.rect(x, yy, 1.4, h, "F");
    }
  };
  // A label + bar + "k of n" row, as used throughout the report.
  const countRow = (x, yy, w, label, k, total, strong, labelW = 0.4) => {
    font(9.5, strong ? "bold" : "normal", strong ? INK : INK2);
    const lw = w * labelW;
    // Long labels shrink to fit instead of being cut at a word ("Reasonable pricing" stayed "Reasonable")
    const size = doc.getFontSize();
    let fs = size;
    while (fs > 7 && doc.setFontSize(fs) && doc.getTextWidth(clean(label)) > lw - 8) fs -= 0.5;
    const ln = wrap(label, lw - 8);
    txt(ln.length > 1 ? `${ln[0].replace(/[.,;:]?$/, "")}...` : ln[0] || "", x, yy + 8);
    doc.setFontSize(size);
    bar(x + lw, yy, w - lw - 56, 11, total ? k / total : 0, strong ? BLUE : PALE);
    font(10, "bold", INK);
    const right = x + w;
    font(8.5, "normal", MUTED);
    const ofW = doc.getTextWidth(` of ${total}`);
    txt(` of ${total}`, right - ofW, yy + 8.5);
    font(10.5, "bold", INK);
    txt(String(k), right - ofW, yy + 8.5, { align: "right" });
  };
  const badge = (x, yy, label, bg, color, bold = true) => {
    font(7.5, bold ? "bold" : "normal", color);
    const w = doc.getTextWidth(clean(label)) + 14;
    rrect(x, yy, w, 15, 4, bg);
    txt(label, x + 7, yy + 10.3);
    return w;
  };
  const directional = (right, yy) => {
    if (!small) return 0;
    font(7.5, "bold", AMBERINK);
    const label = `DIRECTIONAL · N = ${n}`;
    const w = doc.getTextWidth(label) + 30;
    rrect(right - w, yy, w, 17, 4, AMBERSOFT, [240, 200, 120]);
    dot(right - w + 10, yy + 8.5, 4.2, ORANGE);
    font(6.5, "bold", WHITE);
    txt("!", right - w + 10, yy + 11, { align: "center" });
    font(7.5, "bold", AMBERINK);
    txt(label, right - w + 19, yy + 11.6);
    return w;
  };

  const startSection = (no, title, sub) => {
    doc.addPage();
    section = { no, title };
    y = 66;
    font(10, "bold", ORANGE);
    txt(no, M, y + 10);
    font(24, "bold", NAVY);
    txt(title, M, y + 38);
    const titleW = doc.getTextWidth(clean(title));
    const hasBadge = directional(W - M, y + 2);
    if (sub) {
      font(9, "normal", MUTED);
      const lines = wrap(sub, Math.max(120, Math.min(230, CW - titleW - 24))).slice(0, 3);
      lines.forEach((ln, i) => txt(ln, W - M, y + (hasBadge ? 30 : 22) + i * 12, { align: "right" }));
    }
    y += 50;
    stroke(NAVY, 2);
    doc.line(M, y, W - M, y);
    y += 22;
  };
  const ensure = (h) => {
    if (y + h <= BOTTOM) return;
    doc.addPage();
    y = 66;
    font(9, "bold", MUTED);
    txt(`${section.no} · ${section.title} (continued)`, M, y + 8);
    y += 24;
  };
  const fits = (h) => y + h <= BOTTOM;
  const sectionTitle = (title, sub) => {
    ensure(46);
    font(13, "bold", NAVY);
    txt(title, M, y + 12);
    y += 18;
    if (sub) {
      font(9, "normal", MUTED);
      wrap(sub, CW).forEach((ln) => {
        txt(ln, M, y + 9);
        y += 12;
      });
    }
    y += 8;
  };
  const leadSentence = (text, highlights = []) => {
    font(13, "bold", NAVY);
    const lines = wrap(text, CW);
    ensure(lines.length * 18 + 10);
    lines.forEach((ln) => {
      // Theme words in blue, the rest navy
      let x = M;
      const parts = highlights.length
        ? ln.split(new RegExp(`(${highlights.map((h) => clean(h).replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|")})`, "i"))
        : [ln];
      parts.forEach((p) => {
        if (!p) return;
        const hl = highlights.some((h) => clean(h).toLowerCase() === p.toLowerCase());
        font(13, "bold", hl ? BLUE2 : NAVY);
        doc.text(p, x, y + 13);
        x += doc.getTextWidth(p);
      });
      y += 18;
    });
    y += 10;
  };
  const card = (x, yy, w, h, bg = WHITE) => rrect(x, yy, w, h, 8, bg, LINE);

  // ================= COVER =================
  const coverH = H * 0.715;
  fill(NAVY);
  doc.rect(0, 0, W, coverH, "F");
  // logo
  rrect(M, 52, 26, 26, 6, [30, 90, 160]);
  fill(ORANGE);
  doc.rect(M + 6, 68, 14, 3.5, "F");
  font(14, "bold", WHITE);
  txt("Shelf", M + 34, 70);
  const sw = doc.getTextWidth("Shelf");
  font(14, "bold", ORANGE);
  txt("Voice", M + 34 + sw, 70);
  if (org) {
    font(13, "bold", WHITE);
    const ow = doc.getTextWidth(orgUp) + 20;
    stroke([90, 120, 150], 0.7);
    doc.setLineDashPattern([2, 2], 0);
    doc.roundedRect(W - M - ow, 50, ow, 30, 4, 4, "S");
    doc.setLineDashPattern([], 0);
    txt(orgUp, W - M - ow + 10, 70);
    font(7.5, "normal", [150, 170, 195]);
    txt("PREPARED FOR", W - M - ow - 10, 68, { align: "right" });
  }
  font(9.5, "bold", ORANGE);
  doc.setCharSpace(1.6);
  txt("CONSOLIDATED CONSUMER FEEDBACK REPORT", M, 232);
  doc.setCharSpace(0);
  font(36, "bold", WHITE);
  const titleLines = wrap(name, CW - 40).slice(0, 2);
  titleLines.forEach((ln, i) => doc.text(ln, M, 280 + i * 40));
  let cy = 280 + (titleLines.length - 1) * 40;
  if (surveyLabel) {
    font(24, "bold", [160, 190, 225]);
    txt(surveyLabel, M, cy + 40);
    cy += 40;
  }
  if (group) {
    font(18, "bold", [245, 170, 40]);
    txt(clean(`Only ${group}`), M, cy + 34);
    cy += 34;
  }
  fill(ORANGE);
  doc.rect(M, cy + 22, 70, 4, "F");
  font(11.5, "normal", [200, 214, 230]);
  wrap("What consumers think of the product, why they buy it, what holds it back, and what to change in the recipe before the next survey.", CW - 140)
    .forEach((ln, i) => txt(ln, M, cy + 56 + i * 17));
  // chips
  let chipX = M;
  const chipY = coverH - 60;
  font(7.5, "bold", NAVY);
  doc.setCharSpace(0.8);
  const conf = "CONFIDENTIAL";
  let cw = doc.getTextWidth(conf) + conf.length * 0.8 + 24;
  rrect(chipX, chipY, cw, 22, 4, ORANGE);
  txt(conf, chipX + 12, chipY + 14.5);
  chipX += cw + 10;
  const chips = [org ? `FOR ${orgUp} INTERNAL USE ONLY` : "FOR INTERNAL USE ONLY", small && `DIRECTIONAL · SMALL SAMPLE (n = ${n})`].filter(Boolean);
  chips.forEach((c) => {
    font(7.5, "normal", [170, 186, 205]);
    cw = doc.getTextWidth(clean(c)) + clean(c).length * 0.8 + 24;
    rrect(chipX, chipY, cw, 22, 4, null, [60, 90, 120]);
    txt(c, chipX + 12, chipY + 14.5);
    chipX += cw + 10;
  });
  doc.setCharSpace(0);
  // at a glance
  let gy = coverH + 40;
  font(8, "bold", MUTED);
  doc.setCharSpace(1);
  txt("AT A GLANCE", M, gy);
  doc.setCharSpace(0);
  gy += 18;
  const cities = (bd.city || []).filter((g) => g.group && g.group !== "Not given").map((g) => g.group);
  const fieldwork = cities.length ? (cities.length <= 2 ? cities.join(", ") : `${cities.length} cities`) : "Not given";
  const ended = survey?.status && survey.status !== "live";
  const glance = [
    group ? ["Consumers in this group", `${n} of ${report.breakdown.of ?? n}`, true] : ["Consumers surveyed", String(n), true],
    ["Category", product?.category_name || "-", true],
    ["Product code", product?.sku || "-", true],
    ["Fieldwork", fieldwork, true],
    ["Report ID", reportId, false],
    ["Version", `v1.0 · ${fmtDate(generated)}`, false],
    ["Prepared by", "ShelfVoice research team", false],
    ["Status", ended ? "Final · for sign-off" : "Interim · survey still collecting", false],
  ];
  const gw = (CW - 3 * 20) / 4;
  glance.forEach(([label, value, big], i) => {
    const gx = M + (i % 4) * (gw + 20);
    const row = Math.floor(i / 4);
    const yy = gy + row * 66;
    if (row === 0) {
      stroke(NAVY, 2);
      doc.line(gx, yy, gx + gw, yy);
    }
    font(8.5, "normal", MUTED);
    txt(label, gx, yy + (row === 0 ? 22 : 8));
    font(big ? (label === "Product code" ? 10.5 : 14) : 9, "bold", INK);
    wrap(value, gw).slice(0, 2).forEach((ln, k) => txt(ln, gx, yy + (row === 0 ? 42 : 26) + k * (big ? 15 : 11)));
  });

  // ================= 01 EXECUTIVE SUMMARY =================
  startSection("01", "Executive summary", `Based on ${plural(n, "consumer survey")}${recipeV ? ` · Recipe v${recipeV}` : ""}`);
  {
    const liked = positives.slice(0, 2).map((p) => lower(p.point));
    const held = issues.slice(0, 2).map((p) => lower(p.point));
    let lead = `${n} consumers surveyed.`;
    if (liked.length) lead = `Consumers like ${name} for its ${liked.join(" and ")}`;
    if (intentYes) lead += `${liked.length ? ", and" : ""} ${intentYes.count} of ${intent.answered} would buy it again${price?.ideal ? ` at ${price.ideal}` : ""}`;
    lead += ".";
    if (held.length) lead += ` ${cap(held.join(" and "))} ${held.length > 1 ? "hold" : "holds"} the score ${avg != null && avg < TARGET_SCORE ? "below target" : "back"}.`;
    leadSentence(lead, [...liked, ...held, price?.ideal].filter(Boolean));

    // recommendation
    const stop = (avg != null && avg < 3) || (intentPct != null && intentPct < 40);
    const go = !stop && avg != null && avg >= TARGET_SCORE && (intentPct == null || intentPct >= 70) && !small && !(sd.negative > 0);
    const verdict = stop ? "Stop" : go ? "Go" : "Tweak and retest";
    const verdictText = stop
      ? "Rethink the recipe before another survey."
      : go
      ? "Move forward: keep the recipe and confirm it with production."
      : `Act on the main concerns, then run the next survey${small ? " with a larger, mixed sample" : ""}.`;
    // Two sentences at most: the full conclusion is in the app.
    const sentences = String(nv.conclusion || "").match(/[^.!?]+[.!?]+/g) || (nv.conclusion ? [nv.conclusion] : []);
    let why = sentences.slice(0, 2).join(" ").trim();
    if (why.length > 240) why = `${why.slice(0, 237).replace(/\s+\S*$/, "")}...`;
    if (small) why = `${why} ${n} consumers are too few to confirm a launch decision.`.trim();
    font(10, "normal", INK2);
    const whyLines = wrap(`${verdictText} ${why}`.trim(), CW - 290);
    const boxH = Math.max(70, whyLines.length * 13 + 28);
    ensure(boxH + 16);
    rrect(M, y, CW, boxH, 10, WHITE, NAVY);
    font(7.5, "bold", MUTED);
    doc.setCharSpace(1);
    txt("RECOMMENDATION", M + 22, y + 26);
    doc.setCharSpace(0);
    let bx = M + 22;
    ["Go", "Tweak and retest", "Stop"].forEach((opt) => {
      const on = opt === verdict;
      font(8.5, "bold", on ? WHITE : MUTED);
      const w = doc.getTextWidth(opt) + (on ? 30 : 22);
      rrect(bx, y + 36, w, 24, 4, on ? NAVY : SOFT);
      if (on) tick(bx + 9, y + 44.5, ORANGE);
      txt(opt, bx + (on ? 20 : 11), y + 51.5);
      bx += w + 6;
    });
    // first sentence bold, rest normal
    let ty = y + 20;
    font(10, "bold", INK);
    const boldLines = wrap(verdictText, CW - 290);
    boldLines.forEach((ln) => {
      txt(ln, M + 270, ty + 4);
      ty += 13;
    });
    font(10, "normal", INK2);
    wrap(why, CW - 290).forEach((ln) => {
      txt(ln, M + 270, ty + 4);
      ty += 13;
    });
    y += boxH + 16;

    // KPI strip
    const kH = 132;
    ensure(kH + 16);
    const kw = [CW * 0.33, CW * 0.223, CW * 0.223, CW * 0.224];
    rrect(M, y, CW, kH, 10, WHITE, LINE);
    let kx = M;
    const kpi = (i, render) => {
      const x = kx;
      const w = kw[i];
      if (i === 0) {
        fill(NAVY);
        doc.roundedRect(x, y, w, kH, 10, 10, "F");
        doc.rect(x + w - 12, y, 12, kH, "F");
      } else {
        stroke(LINE);
        doc.line(x, y, x, y + kH);
      }
      render(x + 18, y + 22, w - 36, i === 0);
      kx += w;
    };
    const label = (x, yy, t, dark) => {
      font(7.5, "bold", dark ? [170, 186, 205] : MUTED);
      doc.setCharSpace(0.9);
      txt(t, x, yy);
      doc.setCharSpace(0);
    };
    const footRow = (x, yy, w, l, r, dark, rColor) => {
      font(8.5, "normal", dark ? [170, 186, 205] : MUTED);
      txt(l, x, yy);
      font(8.5, "bold", rColor || (dark ? WHITE : INK));
      txt(r, x + w, yy, { align: "right" });
    };
    kpi(0, (x, yy, w, dark) => {
      label(x, yy, "HEADLINE · TASTE SCORE", dark);
      font(34, "bold", WHITE);
      const v = avg != null ? num1(avg) : "-";
      txt(v, x, yy + 40);
      const vw = doc.getTextWidth(v);
      font(13, "normal", [170, 186, 205]);
      txt("/ 5", x + vw + 4, yy + 40);
      font(8.5, "normal", [200, 214, 230]);
      txt(`${top2} of ${rated} gave 4 or 5 stars (top-2-box)`, x, yy + 58);
      stroke([40, 70, 100]);
      doc.line(x, yy + 70, x + w, yy + 70);
      if (avg != null) {
        const diff = avg - TARGET_SCORE;
        font(8.5, "normal", [170, 186, 205]);
        txt("Target", x, yy + 88);
        font(8.5, "bold", diff >= 0 ? [140, 200, 255] : ORANGE);
        const t = `${Math.abs(diff).toFixed(1)} ${diff >= 0 ? "above" : "below"}`;
        txt(t, x + w, yy + 88, { align: "right" });
        const tw = doc.getTextWidth(t);
        tri(x + w - tw - 10, yy + 81, 6, diff >= 0, diff >= 0 ? [140, 200, 255] : ORANGE);
        font(8.5, "bold", WHITE);
        txt(num1(TARGET_SCORE), x + w - tw - 14, yy + 88, { align: "right" });
      }
      footRow(x, yy + 104, w, "vs last survey", prevRound ? `${num1(prevRound.rating)} (Survey ${prevRound.number})` : "Baseline", true);
    });
    kpi(1, (x, yy, w) => {
      label(x, yy, "WOULD BUY AGAIN", false);
      if (!intentYes) {
        font(10, "normal", MUTED);
        wrap("Not asked in this survey", w).forEach((ln, j) => txt(ln, x, yy + 32 + j * 13));
        return;
      }
      font(30, "bold", INK);
      txt(String(intentYes.count), x, yy + 38);
      const vw = doc.getTextWidth(String(intentYes.count));
      font(12, "normal", MUTED);
      txt(`of ${intent.answered}`, x + vw + 4, yy + 38);
      font(8.5, "normal", MUTED);
      const others = intent.answered - intentYes.count;
      txt(others ? `${others} would not` : "Everyone would", x, yy + 56);
      stroke(LINE);
      doc.line(x, yy + 70, x + w, yy + 70);
      footRow(x, yy + 88, w, "Share", `${intentPct ?? 0}%`, false, intentPct >= 70 ? BLUE2 : CONCERN);
    });
    kpi(2, (x, yy, w) => {
      label(x, yy, "IDEAL PRICE", false);
      if (!price?.ideal) {
        font(10, "normal", MUTED);
        wrap("Not asked in this survey", w).forEach((ln, j) => txt(ln, x, yy + 32 + j * 13));
        return;
      }
      font(24, "bold", INK);
      txt(wrap(price.ideal, w)[0], x, yy + 36);
      font(8.5, "normal", MUTED);
      const ideal = price.rows.find((r) => r.option === price.ideal);
      txt(`${ideal?.count ?? 0} of ${price.answered} chose it`, x, yy + 56);
      stroke(LINE);
      doc.line(x, yy + 70, x + w, yy + 70);
      price.rows.filter((r) => r.option !== price.ideal).slice(0, 2).forEach((r, i) =>
        footRow(x, yy + 88 + i * 16, w, wrap(r.option, w - 30)[0], String(r.count), false));
    });
    kpi(3, (x, yy, w) => {
      label(x, yy, "SENTIMENT", false);
      font(30, "bold", INK);
      txt(String(sd.positive || 0), x, yy + 38);
      const vw = doc.getTextWidth(String(sd.positive || 0));
      font(11, "normal", MUTED);
      txt(`of ${n} positive`, x + vw + 4, yy + 38);
      font(8.5, "normal", MUTED);
      txt(`${sd.mixed || 0} mixed · ${sd.negative || 0} negative`, x, yy + 56);
      stroke(LINE);
      doc.line(x, yy + 70, x + w, yy + 70);
      footRow(x, yy + 88, w, "Negative", sd.negative ? `${sd.negative}` : "none", false, sd.negative ? CONCERN : BLUE2);
    });
    y += kH + 14;

    // likes / holds back
    const half = (CW - 18) / 2;
    const listCard = (x, title, items) => {
      const rows = items.slice(0, 3);
      const h = 64 + rows.length * 22;
      card(x, y, half, h);
      font(11.5, "bold", NAVY);
      txt(title, x + 18, y + 26);
      font(8.5, "normal", MUTED);
      txt("Consumers who mentioned it", x + 18, y + 40);
      rows.forEach((p, i) => countRow(x + 18, y + 54 + i * 22, half - 36, p.point, p.customers ?? 0, n, i < 2));
      return h;
    };
    if (positives.length || issues.length) {
      const h = 64 + Math.max(Math.min(positives.length, 3), Math.min(issues.length, 3)) * 22;
      ensure(h + 16);
      if (positives.length) listCard(M, "What consumers like", positives);
      if (issues.length) listCard(M + half + 18, "What holds it back", issues);
      y += h + 14;
    }

    // top actions
    const actions = topActions().slice(0, 3);
    if (actions.length) {
      const h = 44 + actions.length * 34;
      ensure(h);
      rrect(M, y, CW, h, 10, SOFT);
      font(12, "bold", NAVY);
      txt("Top actions", M + 18, y + 26);
      const tw = doc.getTextWidth("Top actions");
      font(8.5, "bold", BLUE2);
      txt(" · full action plan in section 05", M + 18 + tw, y + 26);
      actions.forEach((a, i) => {
        const ry = y + 38 + i * 34;
        rrect(M + 18, ry + 4, 22, 14, 7, a.p === "P1" ? NAVY : BLUESOFT);
        font(7.5, "bold", a.p === "P1" ? WHITE : BLUE);
        txt(a.p, M + 29, ry + 13.5, { align: "center" });
        font(10, "bold", INK);
        txt(wrap(a.title, CW - 200)[0], M + 52, ry + 13);
        font(8.5, "normal", MUTED);
        txt(wrap(a.meta, CW - 200)[0] || "", M + 52, ry + 26);
        txt(a.count, W - M - 18, ry + 13, { align: "right" });
        if (i < actions.length - 1) {
          stroke(LINE);
          doc.line(M + 18, ry + 31, W - M - 18, ry + 31);
        }
      });
      y += h + 10;
    }
  }

  // Actions for the summary and the plan, from the report's recommendations.
  function topActions() {
    const out = [];
    (nv.recipe_recommendations || []).forEach((r) => {
      const where = [recipeV && `Recipe v${recipeV}`, r.step, r.ingredient && ingredientName(r.ingredient)].filter(Boolean).join(" · ");
      out.push({
        p: "P1",
        title: withIngredientName(r.change, r.ingredient),
        meta: [where, "R&D"].filter(Boolean).join(" · "),
        count: r.customers != null ? `${r.customers} of ${n} asked` : "",
        evidence: [r.customers != null && `${r.customers} of ${n}`, r.reason].filter(Boolean).join("; "),
        owner: "R&D / food technologist",
        effort: "Low",
        success: `No complaints about ${lower(r.ingredient || "this item")} in the next survey`,
        link: where,
      });
    });
    if (small) {
      out.push({
        p: "P1",
        title: "Run the next survey with a larger, mixed sample",
        meta: "Confirms the changes · Research team",
        count: `n = ${n} today`,
        evidence: `n = ${n}${(bd.gender || []).length === 1 ? `, all ${lower(bd.gender[0].group)}` : ""}${cities.length === 1 ? ", one city" : ""}`,
        owner: "Research team",
        effort: "Medium",
        success: `${SMALL_SAMPLE}+ consumers, both genders, 2+ cities`,
        link: "Survey plan",
      });
    }
    (nv.recommended_actions || []).forEach((t) => {
      const theme = issues.find((i) => t.toLowerCase().includes(String(i.point).toLowerCase().split(" ")[0]));
      out.push({
        p: "P2",
        title: t,
        meta: theme ? `Addresses ${lower(theme.point)}` : "Before launch",
        count: theme?.customers != null ? `${theme.customers} of ${n} raised it` : "",
        evidence: theme?.customers != null ? `${theme.customers} of ${n}; ${lower(theme.point)}` : "Research team observation",
        owner: "Product team",
        effort: "Medium",
        success: "Theme rated 3.5+ in the next survey",
        link: theme ? cap(theme.point) : "",
      });
    });
    const seen = new Set(out.map((a) => a.title.toLowerCase().slice(0, 18)));
    (nv.suggestions || []).filter((t) => !seen.has(t.toLowerCase().slice(0, 18))).forEach((t) =>
      out.push({ p: "P3", title: t, meta: "Consumer suggestion", count: "", evidence: "Suggested by consumers", owner: "Product team", effort: "Low", success: "Checked in the next survey", link: "" }));
    return out;
  }

  // ================= 02 CONSUMER VERDICT =================
  startSection("02", "Consumer verdict", "How consumers scored the product, what they would pay and whether they would buy again");
  {
    const half = (CW - 30) / 2;
    const blocks = [];
    // overall score
    blocks.push({
      h: 60 + 5 * 22 + 50,
      draw: (x, yy) => {
        font(12, "bold", NAVY);
        txt("Overall taste score", x, yy + 12);
        const tw = doc.getTextWidth("Overall taste score");
        font(8.5, "bold", MUTED);
        txt(" · headline measure", x + tw, yy + 12);
        font(8.5, "normal", MUTED);
        txt(wrap(score?.question || "Overall rating from every analysed interview", half)[0], x, yy + 26);
        font(30, "bold", NAVY);
        txt(avg != null ? num1(avg) : "-", x, yy + 62);
        font(9, "normal", MUTED);
        txt(`out of 5 · target ${num1(TARGET_SCORE)}`, x + 56, yy + 60);
        let ry = yy + 76;
        ["5", "4", "3", "2", "1"].forEach((k) => {
          countRow(x, ry, half, `${k} star${k === "1" ? "" : "s"}`, dist[k] || 0, rated, (dist[k] || 0) === Math.max(...Object.values(dist)) && dist[k] > 0, 0.28);
          ry += 22;
        });
        note(x, ry + 4, half, `${top2} of ${rated} rated it 4 or 5 stars${(dist["5"] || 0) === 0 ? "; nobody gave 5 stars, which keeps the score down" : ""}.`);
      },
    });
    if (intent) {
      blocks.push({
        h: 120,
        draw: (x, yy) => {
          font(12, "bold", NAVY);
          txt("Purchase intent", x, yy + 12);
          font(8.5, "normal", MUTED);
          txt(wrap(intent.question, half)[0], x, yy + 26);
          font(30, "bold", NAVY);
          txt(String(intentYes.count), x, yy + 62);
          const cw2 = doc.getTextWidth(String(intentYes.count));
          font(11, "bold", MUTED);
          txt(`of ${intent.answered} would buy again`, x + cw2 + 6, yy + 60);
          splitBar(x, yy + 74, half, intent.rows);
          note(x, yy + 102, half, `${intentPct ?? 0}% would buy it again.`);
        },
      });
    }
    if (price) {
      blocks.push({
        h: 50 + price.rows.length * 22 + 44,
        draw: (x, yy) => {
          font(12, "bold", NAVY);
          txt("Price willingness", x, yy + 12);
          font(8.5, "normal", MUTED);
          txt(wrap(price.question, half)[0], x, yy + 26);
          let ry = yy + 40;
          price.rows.forEach((r) => {
            countRow(x, ry, half, r.option, r.count, price.answered, r.option === price.ideal, 0.28);
            ry += 22;
          });
          if (price.ideal) note(x, ry + 4, half, `Ideal price point: ${price.ideal}. ${price.ideal_pct}% would buy at this price.`);
        },
      });
    }
    if (cs.preference) {
      const pref = cs.preference;
      blocks.push({
        h: 120,
        draw: (x, yy) => {
          font(12, "bold", NAVY);
          txt("Sample preference", x, yy + 12);
          font(8.5, "normal", MUTED);
          txt(wrap(pref.question, half)[0], x, yy + 26);
          splitBar(x, yy + 40, half, pref.overall);
          note(x, yy + 84, half, `${pref.preferred_pct}% of ${pref.answered} prefer ${pref.this_product}.`);
        },
      });
    }
    [cs.ease, cs.improvement && !cs.improvement.from_text ? cs.improvement : null].filter(Boolean).forEach((q) => {
      blocks.push({
        h: 50 + Math.min(q.rows.length, 6) * 22 + 10,
        draw: (x, yy) => {
          font(12, "bold", NAVY);
          txt(q === cs.ease ? "Ease of use" : "Areas of improvement", x, yy + 12);
          font(8.5, "normal", MUTED);
          txt(wrap(q.question, half)[0], x, yy + 26);
          let ry = yy + 40;
          const top = Math.max(...q.rows.map((r) => r.count));
          q.rows.slice(0, 6).forEach((r) => {
            countRow(x, ry, half, r.option, r.count, q.answered, r.count === top && top > 0, 0.36);
            ry += 22;
          });
        },
      });
    });
    // sentiment, when the survey had few tagged questions
    if (blocks.length < 4) {
      blocks.push({
        h: 120,
        draw: (x, yy) => {
          font(12, "bold", NAVY);
          txt("Sentiment", x, yy + 12);
          font(8.5, "normal", MUTED);
          txt("Overall tone of each recorded interview", x, yy + 26);
          splitBar(x, yy + 40, half, [
            { option: "Positive", count: sd.positive || 0 },
            { option: "Mixed", count: sd.mixed || 0 },
            { option: "Negative", count: sd.negative || 0 },
          ]);
          note(x, yy + 84, half, `${sd.positive || 0} of ${n} positive, ${sd.negative || 0} negative.`);
        },
      });
    }
    for (let i = 0; i < blocks.length; i += 2) {
      const h = Math.max(blocks[i].h, blocks[i + 1]?.h || 0);
      ensure(h + 14);
      blocks[i].draw(M, y);
      if (blocks[i + 1]) blocks[i + 1].draw(M + half + 30, y);
      y += h + 14;
    }
    const next = [...(nv.recommended_actions || []), ...(nv.suggestions || [])].slice(0, 4);
    if (next.length) {
      font(9, "normal", INK2);
      const colW = (CW - 36 - (next.length - 1) * 16) / next.length;
      const hh = Math.max(...next.map((t) => wrap(t, colW).length)) * 12 + 66;
      ensure(hh);
      rrect(M, y, CW, hh, 10, SOFT);
      font(12, "bold", NAVY);
      txt(`What this means for ${surveyNo ? `Survey ${surveyNo + 1}` : "the next survey"}`, M + 18, y + 26);
      next.forEach((t, i) => {
        const x = M + 18 + i * (colW + 16);
        font(7.5, "bold", MUTED);
        doc.setCharSpace(0.9);
        txt(`STEP ${i + 1}`, x, y + 46);
        doc.setCharSpace(0);
        font(9, "normal", INK2);
        wrap(t, colW).forEach((ln, k) => txt(ln, x, y + 60 + k * 12));
      });
      y += hh + 10;
    }
  }
  function note(x, yy, w, text) {
    font(9, "normal", INK2);
    const lines = wrap(text, w - 24);
    const h = lines.length * 12 + 14;
    rrect(x, yy, w, h, 4, AMBERSOFT);
    fill(ORANGE);
    doc.rect(x, yy, 3, h, "F");
    lines.forEach((ln, i) => txt(ln, x + 14, yy + 16 + i * 12));
  }
  function splitBar(x, yy, w, rows) {
    const total = rows.reduce((s, r) => s + (r.count || 0), 0) || 1;
    let bx = x;
    const shown = rows.filter((r) => r.count > 0);
    shown.forEach((r, i) => {
      const bw = (r.count / total) * w;
      const strong = i === 0;
      fill(strong ? BLUE : PALE);
      doc.rect(bx, yy, bw, 22, "F");
      font(8.5, "bold", strong ? WHITE : NAVY);
      const label = `${r.option} · ${r.count}`;
      if (doc.getTextWidth(clean(label)) < bw - 8) txt(label, bx + bw / 2, yy + 14.5, { align: "center" });
      bx += bw;
    });
    const hidden = rows.filter((r) => !r.count);
    if (hidden.length) {
      font(8, "normal", MUTED);
      txt(hidden.map((r) => `${r.option} · 0`).join("   "), x, yy + 34);
    }
  }

  // ================= 03 DRIVERS AND BARRIERS =================
  const plotted = aspects.filter((a) => a.avg_rating != null);
  if (aspects.length) {
    startSection("03", "Drivers and barriers", "What to fix first, and the tone of each feedback theme");
    const t = n <= 5 ? 2 : Math.max(2, Math.round(n * 0.2));
    const keep = plotted.filter((a) => a.customers >= t && a.avg_rating >= 3.5);
    const fix = plotted.filter((a) => a.customers >= t && a.avg_rating < 3.5);
    const monitor = plotted.filter((a) => a.customers < t);
    if (plotted.length) {
      sectionTitle("Priority matrix", "Each feedback theme placed by how many consumers raised it and the average rating they gave it");
      const pw = CW * 0.66;
      const ph = 250;
      ensure(ph + 40);
      const px = M + 26;
      const py = y;
      const maxX = Math.max(5, n);
      const sx = (c) => px + ((c - 0.5) / maxX) * (pw - 26);
      const sy = (r) => py + ph - ((r - 1) / 4) * ph;
      const split = sx(t - 0.5);
      fill(SOFT);
      doc.rect(px, py, split - px, ph, "F");
      fill(BLUESOFT);
      doc.rect(split, py, px + pw - 26 - split, sy(3.5) - py, "F");
      fill(CONSOFT);
      doc.rect(split, sy(3.5), px + pw - 26 - split, py + ph - sy(3.5), "F");
      stroke([150, 160, 175], 0.6);
      doc.setLineDashPattern([3, 3], 0);
      doc.line(split, py, split, py + ph);
      doc.line(px, sy(3.5), px + pw - 26, sy(3.5));
      doc.setLineDashPattern([], 0);
      font(8, "normal", MUTED);
      [1, 2, 3, 4, 5].forEach((r) => txt(String(r), px - 12, sy(r) + 3, { align: "right" }));
      const ticks = maxX <= 10 ? Array.from({ length: maxX }, (_, i) => i + 1) : [1, Math.round(maxX / 4), Math.round(maxX / 2), Math.round((3 * maxX) / 4), maxX];
      ticks.forEach((c) => txt(String(c), sx(c), py + ph + 14, { align: "center" }));
      font(8, "bold", INK2);
      txt("How many consumers raised it (importance) ->", px + (pw - 26) / 2, py + ph + 30, { align: "center" });
      txt("Average rating (performance) ->", px - 26, py + ph / 2 + 60, { angle: 90 });
      font(8, "bold", BLUE);
      txt("KEEP · STRENGTHS", split + 8, py + 12);
      font(8, "bold", CONCERN);
      txt("FIX FIRST", px + pw - 32, py + ph - 8, { align: "right" });
      font(8, "bold", MUTED);
      txt("MONITOR", px + 6, py + ph - 18);
      font(7, "normal", MUTED);
      txt(`fewer than ${t} consumers`, px + 6, py + ph - 8);
      const used = [];
      plotted.forEach((a) => {
        const cx = sx(a.customers);
        let cyy = sy(a.avg_rating);
        const dotY = cyy;
        const color = a.customers < t ? [140, 150, 165] : a.avg_rating >= 3.5 ? BLUE2 : CONCERN;
        dot(cx, dotY, a.customers < t ? 3.2 : 4.6, color);
        if (a.customers >= t || monitor.length <= 3) {
          while (used.some((u) => Math.abs(u[0] - cx) < 60 && Math.abs(u[1] - cyy) < 10)) cyy += 11;
          used.push([cx, cyy]);
          font(8, "bold", INK);
          const label = clean(a.name);
          const lw = doc.getTextWidth(label);
          const left = cx + 8 + lw + 22 > px + pw - 26;
          doc.text(label, left ? cx - 8 : cx + 8, cyy + 3, { align: left ? "right" : "left" });
          font(8, "normal", MUTED);
          doc.text(num1(a.avg_rating), left ? cx - 10 - lw : cx + 10 + lw, cyy + 3, { align: left ? "right" : "left" });
        }
      });
      // legend boxes
      const lx = M + pw + 12;
      const lw = CW - pw - 12;
      let ly = py;
      const legend = (title, color, bg, body, up) => {
        font(8.5, "normal", INK2);
        const lines = wrap(body, lw - 22);
        const h = lines.length * 11 + 34;
        rrect(lx, ly, lw, h, 6, bg);
        if (up === null) dot(lx + 14, ly + 15, 3.5, color);
        else tri(lx + 10, ly + 11, 7, up, color);
        font(10, "bold", color);
        txt(title, lx + 22, ly + 18);
        font(8.5, "normal", INK2);
        lines.forEach((ln, i) => txt(ln, lx + 11, ly + 32 + i * 11));
        ly += h + 8;
      };
      const names = (list) => list.map((a) => lower(a.name)).join(", ");
      legend("Fix first", CONCERN, CONSOFT, fix.length ? `Raised by several consumers, rated below 3.5: ${names(fix)}.` : "No theme raised by several consumers is rated below 3.5.", false);
      legend("Keep", BLUE2, BLUESOFT, keep.length ? `Raised often and rated well: ${names(keep)}. Protect these when changing the recipe.` : "No strong theme yet.", true);
      legend("Monitor", MUTED, SOFT, monitor.length ? `Raised by fewer than ${t} consumers${monitor.length <= 4 ? `, such as ${names(monitor.slice(0, 3))}` : ""}. Check again in the next survey.` : "Every theme was raised by several consumers.", null);
      y = py + ph + 44;
    }

    // tone table
    sectionTitle("Tone of each theme", "Consumers who raised a concern (left) or spoke positively (right) about each theme in the recorded interviews");
    const rows = aspects.slice(0, plotted.length ? 10 : 18);
    const colName = M;
    const center = M + CW * 0.56;
    const half = CW * 0.17;
    const neutralX = M + CW * 0.83;
    const ratingX = W - M;
    ensure(40);
    font(7.5, "bold", MUTED);
    doc.setCharSpace(0.8);
    txt("THEME", colName, y + 8);
    txt("CONCERNS", center - 6, y + 8, { align: "right" });
    txt("POSITIVE", center + 6, y + 8);
    txt("NEUTRAL", neutralX, y + 8, { align: "center" });
    txt("AVG RATING", ratingX - doc.getTextWidth("AVG RATING") - 0.8 * 9, y + 8);
    doc.setCharSpace(0);
    y += 14;
    stroke(NAVY, 1.4);
    doc.line(M, y, W - M, y);
    const maxC = Math.max(1, ...rows.map((a) => Math.max(a.positive, a.negative)));
    rows.forEach((a) => {
      ensure(22);
      const ry = y + 4;
      font(9.5, "bold", INK);
      const nm = wrap(a.name, CW * 0.3)[0];
      txt(nm, colName, ry + 10);
      const nw = doc.getTextWidth(nm);
      font(8, "normal", MUTED);
      txt(` ${a.customers} of ${n}`, colName + nw, ry + 10);
      stroke(NAVY, 0.8);
      doc.line(center, ry, center, ry + 15);
      if (a.negative) {
        const bw = (a.negative / maxC) * half;
        fill(CONCERN);
        doc.rect(center - bw, ry + 3, bw, 9, "F");
        font(8.5, "bold", INK);
        txt(String(a.negative), center - bw - 6, ry + 10.5, { align: "right" });
      }
      if (a.positive) {
        const bw = (a.positive / maxC) * half;
        fill(BLUE2);
        doc.rect(center, ry + 3, bw, 9, "F");
        font(8.5, "bold", INK);
        txt(String(a.positive), center + bw + 6, ry + 10.5);
      }
      font(8.5, "normal", MUTED);
      txt(a.neutral ? String(a.neutral) : "-", neutralX, ry + 10.5, { align: "center" });
      if (a.avg_rating != null) {
        const r = a.avg_rating;
        const tone = r >= 4 ? "up" : r < 3 ? "down" : "mid";
        const bg = tone === "up" ? BLUESOFT : tone === "down" ? CONSOFT : SOFT;
        const fg = tone === "up" ? BLUE2 : tone === "down" ? CONCERN : INK2;
        rrect(ratingX - 40, ry, 40, 15, 7.5, bg);
        if (tone === "mid") dot(ratingX - 31, ry + 7.5, 2.2, fg);
        else tri(ratingX - 34, ry + 4.5, 6, tone === "up", fg);
        font(8.5, "bold", fg);
        txt(num1(r), ratingX - 6, ry + 11, { align: "right" });
      }
      y += 22;
      stroke(LINE);
      doc.line(M, y, W - M, y);
    });
    y += 12;
    ensure(20);
    fill(CONCERN);
    doc.rect(M, y, 8, 8, "F");
    font(8.5, "normal", INK2);
    txt("Concern", M + 12, y + 7);
    fill(BLUE2);
    doc.rect(M + 62, y, 8, 8, "F");
    txt("Positive", M + 74, y + 7);
    txt("Neutral = mentioned without a clear view", M + 124, y + 7);
    txt("Avg rating: 4.0+ good · 3.0-3.9 middle · below 3.0 poor", W - M, y + 7, { align: "right" });
    y += 20;
  }

  // ================= 04 VOICE OF THE CONSUMER =================
  const voiced = aspects
    .map((a) => ({ ...a, quotes: (a.evidence || []).filter(isLatin).slice(0, 2) }))
    .filter((a) => a.quotes.length)
    .slice(0, 6);
  if (voiced.length) {
    startSection("04", "Voice of the consumer", "Verbatim comments from the recorded interviews, grouped by theme");
    const praised = voiced.filter((a) => a.positive > a.negative);
    const concerns = voiced.filter((a) => a.negative > a.positive);
    const mixed = voiced.filter((a) => a.negative === a.positive);
    const names = (list) => list.slice(0, 3).map((a) => lower(a.name));
    let lead = "";
    if (praised.length) lead += `Consumers praise the ${names(praised).join(", ").replace(/, ([^,]*)$/, " and $1")}.`;
    if (concerns.length) lead += ` Comments on ${names(concerns).join(" and ")} point to the same fixes as the scores.`;
    if (lead) leadSentence(lead.trim(), [...names(praised), ...names(concerns)]);
    const half = (CW - 18) / 2;
    const toneOf = (a) => (a.negative > a.positive ? "concern" : a.positive > a.negative ? "positive" : "mixed");
    const cardH = (a) => {
      font(10, "italic", INK);
      return 46 + a.quotes.reduce((s, q) => s + wrap(`"${q}"`, half - 50).slice(0, 4).length * 13 + 26, 0);
    };
    for (let i = 0; i < voiced.length; i += 2) {
      const pair = [voiced[i], voiced[i + 1]].filter(Boolean);
      const h = Math.max(...pair.map(cardH));
      ensure(h + 14);
      pair.forEach((a, k) => {
        const x = M + k * (half + 18);
        card(x, y, half, h);
        font(11, "bold", NAVY);
        txt(a.name, x + 18, y + 26);
        const tone = toneOf(a);
        const pill = tone === "concern" ? ["Concern", CONSOFT, CONCERN] : tone === "positive" ? ["Mostly positive", BLUESOFT, BLUE2] : ["Mixed", SOFT, INK2];
        font(7.5, "bold", pill[2]);
        const pw = doc.getTextWidth(pill[0]) + 22;
        rrect(x + half - 18 - pw, y + 15, pw, 16, 8, pill[1]);
        if (tone === "mixed") dot(x + half - 18 - pw + 8, y + 23, 2.2, pill[2]);
        else tri(x + half - 18 - pw + 5, y + 19.5, 6, tone === "positive", pill[2]);
        txt(pill[0], x + half - 18 - pw + 14, y + 26);
        let qy = y + 42;
        a.quotes.forEach((q) => {
          font(10, "italic", INK);
          const lines = wrap(`"${q}"`, half - 50).slice(0, 4);
          const qh = lines.length * 13 + 16;
          fill(tone === "concern" ? CONCERN : tone === "positive" ? BLUE : PALE);
          doc.rect(x + 18, qy - 2, 2.5, qh, "F");
          lines.forEach((ln, j) => txt(ln, x + 28, qy + 9 + j * 13));
          qy += qh + 10;
        });
      });
      y += h + 14;
    }
    const sumH = 96;
    ensure(sumH);
    rrect(M, y, CW, sumH, 10, SOFT);
    font(12, "bold", NAVY);
    const total = voiced.reduce((s, a) => s + a.quotes.length, 0);
    txt("What the comments add up to", M + 18, y + 26);
    const tw = doc.getTextWidth("What the comments add up to");
    font(8.5, "normal", MUTED);
    txt(` · ${total} comments shown`, M + 18 + tw, y + 26);
    const colW = (CW - 36 - 32) / 3;
    [["Praised", BLUESOFT, BLUE2, praised], ["Concerns", CONSOFT, CONCERN, concerns], ["Mixed", SOFT, INK2, mixed]].forEach(([title, bg, fg, list], i) => {
      const x = M + 18 + i * (colW + 16);
      badge(x, y + 38, title, bg, fg);
      font(9, "normal", INK2);
      wrap(list.length ? `${cap(list.map((a) => lower(a.name)).join(", "))}.` : "None.", colW).slice(0, 3).forEach((ln, j) => txt(ln, x, y + 68 + j * 12));
    });
    y += sumH + 10;
  }

  // ================= 05 ACTION PLAN =================
  const plan = topActions();
  const cc = nv.cost_comparison;
  if (plan.length || (cc && Array.isArray(cc.rows))) {
    startSection("05", "Action plan and recipe impact", "What to change, who owns it and what it costs");
    if (plan.length) {
      const cols = [
        ["PRIORITY", 0, 52],
        ["ACTION · LINKED ITEM", 52, 150],
        ["EVIDENCE", 210, 92],
        ["OWNER", 308, 66],
        ["EFFORT", 378, 38],
        ["SUCCESS MEASURE", 420, CW - 420],
      ];
      ensure(40);
      font(7.5, "bold", MUTED);
      cols.forEach(([h, x, w]) => {
        doc.setCharSpace(Math.max(0, Math.min(0.7, (w - 2 - doc.getTextWidth(h)) / Math.max(1, h.length - 1))));
        txt(h, M + x, y + 8);
      });
      doc.setCharSpace(0);
      y += 14;
      stroke(NAVY, 1.4);
      doc.line(M, y, W - M, y);
      plan.slice(0, 6).forEach((a) => {
        font(9.5, "bold", INK);
        const t1 = wrap(a.title, cols[1][2] - 6);
        font(8, "bold", BLUE2);
        const t2 = a.link ? wrap(a.link, cols[1][2] - 6) : [];
        font(8.5, "normal", INK2);
        const ev = wrap(a.evidence, cols[2][2] - 6);
        const ow = wrap(a.owner, cols[3][2] - 6);
        const su = wrap(a.success, cols[5][2]);
        const h = Math.max(t1.length * 12 + t2.length * 10, ev.length, ow.length, su.length) + 22;
        const hh = Math.max(t1.length * 12 + t2.length * 10 + 16, ev.length * 11 + 16, su.length * 11 + 16, h - 6);
        ensure(hh + 4);
        const ry = y + 10;
        rrect(M, ry, 24, 14, 7, a.p === "P1" ? NAVY : a.p === "P2" ? BLUESOFT : SOFT);
        font(7.5, "bold", a.p === "P1" ? WHITE : a.p === "P2" ? BLUE : MUTED);
        txt(a.p, M + 12, ry + 9.8, { align: "center" });
        font(9.5, "bold", INK);
        t1.forEach((ln, i) => txt(ln, M + cols[1][1], ry + 9 + i * 12));
        font(8, "bold", BLUE2);
        t2.forEach((ln, i) => txt(ln, M + cols[1][1], ry + 9 + t1.length * 12 + i * 10));
        font(8.5, "normal", INK2);
        ev.forEach((ln, i) => txt(ln, M + cols[2][1], ry + 9 + i * 11));
        ow.forEach((ln, i) => txt(ln, M + cols[3][1], ry + 9 + i * 11));
        txt(a.effort, M + cols[4][1], ry + 9);
        su.forEach((ln, i) => txt(ln, M + cols[5][1], ry + 9 + i * 11));
        y += hh + 4;
        stroke(LINE);
        doc.line(M, y, W - M, y);
      });
      y += 10;
      ensure(20);
      let lx = M;
      [["P1", "before the next survey", NAVY, WHITE], ["P2", "before launch", BLUESOFT, BLUE], ["P3", "when convenient", SOFT, MUTED]].forEach(([p, t, bg, fg]) => {
        rrect(lx, y, 24, 14, 7, bg);
        font(7.5, "bold", fg);
        txt(p, lx + 12, y + 9.8, { align: "center" });
        font(8.5, "normal", INK2);
        txt(t, lx + 30, y + 10);
        lx += 30 + doc.getTextWidth(t) + 20;
      });
      y += 30;
    }
    if (cc && Array.isArray(cc.rows)) {
      const changed = cc.rows.filter((r) => r.status !== "same");
      const kg = (v) => (v == null ? "-" : `${+Number(v).toFixed(3)} kg`);
      const rs = (v) => moneyText(v, "-");
      if (changed.length) {
        sectionTitle("Recipe changes to test");
        const half = (CW - 18) / 2;
        for (let i = 0; i < changed.length; i += 2) {
          ensure(84);
          [changed[i], changed[i + 1]].filter(Boolean).forEach((r, k) => {
            const x = M + k * (half + 18);
            card(x, y, half, 72);
            font(7.5, "bold", MUTED);
            doc.setCharSpace(0.9);
            txt(wrap(String(r.ingredient).toUpperCase(), half - 100)[0], x + 18, y + 22);
            doc.setCharSpace(0);
            font(12, "normal", MUTED);
            const from = kg(r.old_kg);
            txt(from, x + 18, y + 46);
            const fw = doc.getTextWidth(from);
            font(12, "bold", ORANGE);
            txt("»", x + 24 + fw, y + 46);
            font(16, "bold", INK);
            txt(kg(r.new_kg), x + 40 + fw, y + 47);
            const up = Number(r.new_kg) > Number(r.old_kg);
            badge(x + half - 70, y + 34, up ? "Increase" : r.new_kg ? "Reduce" : "Remove", BLUESOFT, BLUE);
            const rec = (nv.recipe_recommendations || []).find((x2) => String(x2.ingredient || "").toLowerCase() === String(r.ingredient).toLowerCase());
            font(8.5, "normal", MUTED);
            if (rec?.customers != null) txt(`${rec.customers} of ${n} asked`, x + 18, y + 62);
          });
          y += 84;
        }
      }
      sectionTitle("Cost comparison", `Recipe${cc.recipe_version ? ` v${cc.recipe_version}` : ""} with the changes above applied · estimate per batch`);
      const cols = [["INGREDIENT", 0, "left"], ["QUANTITY", CW * 0.42, "right"], ["COST PER KG", CW * 0.57, "right"], ["BATCH COST", CW * 0.86, "right"], ["CHANGE", CW, "right"]];
      ensure(40);
      font(7.5, "bold", MUTED);
      cols.forEach(([h, x, a]) => txt(h, M + x, y + 8, { align: a }));
      y += 14;
      stroke(NAVY, 1.4);
      doc.line(M, y, W - M, y);
      const change = (v, fmt) => {
        if (v == null || Number(v) === 0) return ["No Change", MUTED, null];
        return [fmt(Math.abs(v)), Number(v) < 0 ? BLUE2 : CONCERN, Number(v) > 0];
      };
      const line = (cells, ch, bold, shade) => {
        ensure(28);
        if (shade) {
          fill(SOFT);
          doc.rect(M, y, CW, 26, "F");
        }
        font(9.5, bold ? "bold" : "normal", INK);
        cells.forEach((c, i) => c != null && txt(c, M + cols[i][1] + (i === 0 ? 10 : 0), y + 17, { align: cols[i][2] }));
        const [t, color, up] = ch;
        font(9.5, "bold", color);
        txt(t, W - M, y + 17, { align: "right" });
        if (up !== null) tri(W - M - doc.getTextWidth(clean(t)) - 10, y + 11.5, 6, up, color);
        y += 26;
        stroke(bold ? NAVY : LINE, bold ? 1 : 0.6);
        doc.line(M, y, W - M, y);
      };
      // The complete batch: changed ingredients first, then the unchanged ones, then the total weight
      const balanced = new Set((cc.balanced || []).map((x) => String(x).toLowerCase()));
      const all = [...changed, ...cc.rows.filter((r) => r.status === "same")];
      all.forEach((r) => line([`${r.ingredient}${balanced.has(String(r.ingredient).toLowerCase()) ? " (keeps batch)" : ""}`,
        r.old_kg === r.new_kg ? kg(r.new_kg) : `${kg(r.old_kg)} » ${kg(r.new_kg)}`, rs(r.new_cost_per_kg),
        r.status === "same" ? rs(r.new_batch_cost) : `${rs(r.old_batch_cost)} » ${rs(r.new_batch_cost)}`], change(r.batch_cost_change, rs)));
      if (cc.batch) {
        const b = cc.batch;
        line([`Total weight${b.batch_kg ? ` (batch ${kg(b.batch_kg)})` : ""}`, `${kg(b.old_total_kg)} » ${kg(b.new_total_kg)}`, "", ""],
          b.matches ? ["Matches The Batch", BLUE2, null] : change(b.new_total_kg - b.batch_kg, kg), true, true);
      }
      line(["Total batch cost", "", "", `${rs(cc.old.batch_cost)} » ${rs(cc.new.batch_cost)}`], change(cc.change.batch_cost, rs), true, true);
      line(["Product cost per kg", "", "", `${rs(cc.old.cost_per_kg)} » ${rs(cc.new.cost_per_kg)}`], change(cc.change.cost_per_kg, rs), true, true);
      y += 14;
      font(9, "normal", INK2);
      const msg = wrap("Before production: test the changes in small batches with your food technologist, then apply or reject each change in Recipe > Add new recipe version and check the cost before releasing it.", CW - 32);
      if (fits(msg.length * 12 + 24)) {
        rrect(M, y, CW, msg.length * 12 + 22, 8, BLUESOFT);
        msg.forEach((ln, i) => txt(ln, M + 16, y + 18 + i * 12));
        y += msg.length * 12 + 32;
      }
    }
  }

  // ================= A1 SURVEY ANSWERS =================
  const qs = (stats.questions || []).filter((q) => q.distribution && Object.keys(q.distribution).length);
  if (qs.length) {
    startSection("A1", "Survey answers", `${qs.length < (stats.questions || []).length ? `The ${qs.length} questions with answer options` : "Every question of the survey"}, answered by ${n === 1 ? "the consumer" : `all ${n} consumers`}`);
    const perRow = qs.length > 6 ? 3 : 2;
    const half = (CW - 22 * (perRow - 1)) / perRow;
    const prep = qs.map((q, i) => {
      const entries = q.type === "rating"
        ? ["5", "4", "3", "2", "1"].map((k) => [`${k} star${k === "1" ? "" : "s"}`, q.distribution[k] || 0])
        : Object.entries(q.distribution).slice(0, 8);
      const total = q.type === "multiple_choice" ? q.answered : entries.reduce((s, [, v]) => s + v, 0);
      font(8.5, "normal", MUTED);
      const qLines = wrap(q.question, half - 76).slice(0, 3);
      const top = entries.reduce((a, b) => (b[1] > a[1] ? b : a), entries[0]);
      const summary = q.type === "rating"
        ? `Avg ${num1(q.average)} · top-2-box ${(q.distribution["4"] || 0) + (q.distribution["5"] || 0)} of ${total}`
        : q.type === "multiple_choice"
        ? `${top[0]} is chosen most`
        : `${top[0]} leads · ${top[1]} of ${total}`;
      return { i, q, entries, total, qLines, top, summary, h: 34 + qLines.length * 11 + entries.length * 18 + 42 };
    });
    for (let i = 0; i < prep.length; i += perRow) {
      const pair = prep.slice(i, i + perRow);
      const h = Math.max(...pair.map((p) => p.h));
      ensure(h + 16);
      pair.forEach((p, k) => {
        const x = M + k * (half + 22);
        card(x, y, half, h);
        rrect(x + 18, y + 18, 28, 18, 4, AMBERSOFT);
        font(8.5, "bold", AMBERINK);
        txt(`Q${p.i + 1}`, x + 32, y + 30.5, { align: "center" });
        font(10.5, "bold", NAVY);
        const head = wrap(p.q.question, half - 76);
        txt(head[0], x + 56, y + 30);
        font(8.5, "normal", MUTED);
        head.slice(1, 3).forEach((ln, j) => txt(ln, x + 56, y + 43 + j * 11));
        let ry = y + 34 + Math.max(1, head.length) * 11 + 8;
        p.entries.forEach(([label, v]) => {
          countRow(x + 18, ry, half - 36, label, v, p.total, label === p.top[0] && v > 0, perRow === 3 ? 0.5 : 0.34);
          ry += 18;
        });
        stroke(LINE);
        doc.line(x + 18, y + h - 30, x + half - 18, y + h - 30);
        font(8.5, "bold", INK);
        txt(wrap(p.summary, half - 90)[0], x + 18, y + h - 13);
        font(8.5, "normal", MUTED);
        txt(`n = ${p.q.answered}`, x + half - 18, y + h - 13, { align: "right" });
      });
      y += h + 16;
    }
  }

  // ================= A2 BREAKDOWNS AND TREND =================
  const groups = [["gender", "BY GENDER", "genders"], ["age_group", "BY AGE", "age groups"], ["city", "BY CITY", "cities"], ["usage_period", "BY USAGE PERIOD", "usage periods"]]
    .filter(([k]) => (bd[k] || []).length);
  const trend = (group ? [] : [...rounds])
    .map((r) => (avg != null && surveyNo != null && r.number === surveyNo ? { ...r, rating: avg } : r))
    .filter((r) => r.rating != null)
    .sort((a, b) => a.number - b.number);
  if (groups.length || trend.length) {
    startSection("A2", "Breakdowns and trend", "Who answered, how each group rated it, and the score across survey rounds");
    if (groups.length) {
      sectionTitle("Breakdowns", "Responses per group, the tone of their feedback and their average rating in the recorded interviews (this can differ slightly from the taste score). Groups with fewer than 3 people are not compared, to avoid reading too much into one person.");
      const half = (CW - 22) / 2;
      const prep = groups.map(([k, title, word]) => {
        const all = bd[k];
        const list = all.slice(0, 4);
        const real = all.filter((g) => g.group !== "Not given");
        const rest = all.slice(4);
        const comment = real.length === 1
          ? `All respondents are in "${real[0].group}", so ${word} cannot be compared.`
          : rest.length ? `And ${rest.length} more: ${rest.map((g) => g.group).join(", ")} (${plural(rest.reduce((s, g) => s + g.responses, 0), "response")}).` : "";
        const rowH = (g) => (g.responses < 3 && list.length > 1 ? 30 : 40);
        return { title, list, comment, rowH, h: 44 + list.reduce((s, g) => s + rowH(g), 0) + (comment ? 34 : 6) };
      });
      for (let i = 0; i < prep.length; i += 2) {
        const pair = [prep[i], prep[i + 1]].filter(Boolean);
        const h = Math.max(...pair.map((p) => p.h));
        ensure(h + 14);
        pair.forEach((p, k) => {
          const x = M + k * (half + 22);
          card(x, y, half, h);
          font(7.5, "bold", MUTED);
          doc.setCharSpace(0.9);
          txt(p.title, x + 18, y + 24);
          doc.setCharSpace(0);
          stroke(LINE);
          doc.line(x + 18, y + 34, x + half - 18, y + 34);
          let ry = y + 44;
          p.list.forEach((g) => {
            font(10, "bold", INK);
            txt(wrap(g.group, half * 0.42)[0], x + 18, ry + 12);
            font(8.5, "normal", MUTED);
            txt(plural(g.responses, "response"), x + 18, ry + 25);
            if (g.responses < 3 && p.list.length > 1) {
              font(8.5, "italic", MUTED);
              txt("Too few to show (fewer than 3)", x + half - 18, ry + 18, { align: "right" });
            } else {
              const bx = x + half * 0.5;
              const bw = half * 0.25;
              const tot = Math.max(1, g.positive + g.mixed + g.negative);
              let cx = bx;
              [[g.positive, BLUE2], [g.mixed, [140, 150, 168]], [g.negative, CONCERN]].forEach(([v, c]) => {
                if (!v) return;
                fill(c);
                doc.rect(cx, ry + 10, (v / tot) * bw, 9, "F");
                cx += (v / tot) * bw;
              });
              if (g.avg_rating != null) {
                font(12, "bold", INK);
                const t = num1(g.avg_rating);
                txt(t, x + half - 34, ry + 19, { align: "right" });
                font(8, "normal", MUTED);
                txt("avg", x + half - 18, ry + 19, { align: "right" });
              }
            }
            ry += p.rowH(g);
          });
          if (p.comment) {
            font(8.5, "normal", INK2);
            wrap(p.comment, half - 36).slice(0, 2).forEach((ln, j) => txt(ln, x + 18, ry + 6 + j * 11));
          }
        });
        y += h + 14;
      }
      ensure(20);
      [["Positive", BLUE2], ["Mixed", [140, 150, 168]], ["Negative", CONCERN]].reduce((lx, [t, c]) => {
        fill(c);
        doc.rect(lx, y, 8, 8, "F");
        font(8.5, "normal", INK2);
        txt(t, lx + 12, y + 7);
        return lx + 22 + doc.getTextWidth(t);
      }, M);
      y += 26;
    }
    if (trend.length) {
      const ch = 150;
      ensure(ch + 70);
      card(M, y, CW, ch + 60);
      font(12, "bold", NAVY);
      txt("Taste score by survey round", M + 18, y + 26);
      font(8.5, "normal", MUTED);
      txt(`Headline measure against the target. Survey ${trend[0].number} is the baseline.`, M + 18, y + 40);
      const px = M + 50;
      const pw = CW - 80;
      const py = y + 56;
      const lo = Math.min(3, Math.floor(Math.min(...trend.map((r) => r.rating)) * 2) / 2);
      const steps = [];
      for (let v = lo; v <= 5.0001; v += 0.5) steps.push(+v.toFixed(1));
      const syy = (v) => py + ch - 40 - ((v - lo) / (5 - lo)) * (ch - 50);
      steps.forEach((v) => {
        stroke(LINE, 0.5);
        doc.line(px, syy(v), px + pw, syy(v));
        font(8.5, "normal", MUTED);
        txt(String(v), px - 10, syy(v) + 3, { align: "right" });
      });
      stroke(BLUE, 1);
      doc.setLineDashPattern([4, 3], 0);
      doc.line(px, syy(TARGET_SCORE), px + pw, syy(TARGET_SCORE));
      doc.setLineDashPattern([], 0);
      font(9, "bold", BLUE);
      txt(`Target ${num1(TARGET_SCORE)}`, px + pw, syy(TARGET_SCORE) - 5, { align: "right" });
      const slots = Math.max(4, trend[trend.length - 1].number);
      const sxx = (k) => px + 40 + ((k - 1) / Math.max(1, slots - 1)) * (pw - 80);
      let prev = null;
      for (let k = 1; k <= slots; k++) {
        const r = trend.find((t) => t.number === k);
        const x = sxx(k);
        font(9.5, r ? "bold" : "normal", r ? INK : MUTED);
        txt(r ? `Survey ${k}${r.recipe_version ? ` · v${r.recipe_version}` : ""}` : `Survey ${k}`, x, py + ch - 8, { align: "center" });
        if (r) {
          if (prev) {
            stroke(BLUE, 1.4);
            doc.line(prev[0], prev[1], x, syy(r.rating));
          }
          dot(x, syy(r.rating), 7, NAVY);
          font(10, "bold", NAVY);
          txt(num1(r.rating), x + 11, syy(r.rating) + 4);
          prev = [x, syy(r.rating)];
        } else {
          stroke(PALE, 0.8);
          doc.setLineDashPattern([2, 2], 0);
          doc.circle(x, syy(TARGET_SCORE) + 10, 6, "S");
          doc.setLineDashPattern([], 0);
        }
      }
      if (trend.length < slots) {
        font(8.5, "normal", MUTED);
        txt("Filled in as later surveys are completed", sxx(Math.min(slots, trend.length + 1)) + (pw / slots) * 0.4, syy(TARGET_SCORE) + 28, { align: "center" });
      }
      y += ch + 70;
    }
  }

  // ================= A3 METHOD, SAMPLE AND SIGN-OFF =================
  startSection("A3", "Method, sample and sign-off", "How the survey was run, who took part, its limits and who approved it");
  {
    const half = (CW - 22) / 2;
    const started = parseDate(survey?.started_at) || generated;
    const method = [
      ["Product", [name, recipeV && `Recipe v${recipeV}`, surveyNo && `Survey ${surveyNo}`].filter(Boolean).join(" · ")],
      ["Recruitment", `Consumers approached in person by the survey team${cities.length ? ` in ${cities.slice(0, 3).join(", ")}${cities.length > 3 ? " and more" : ""}` : ""}`],
      ["Fieldwork", `Survey questions plus a recorded video interview, ${fmtMonth(started)}`],
      ["Analysis", "Each interview transcribed and analysed by AI, then checked by the research team"],
      ["Questions", `${plural((stats.questions || []).length, "survey question")}${qs.length && qs.length < (stats.questions || []).length ? ` (${qs.length} in A1)` : " (see A1)"} and open interview feedback`],
    ];
    font(9, "normal", INK);
    const mh = 48 + method.reduce((s, [, v]) => s + Math.max(1, wrap(v, half - 118).length) * 12 + 12, 0);
    const dims = [["Gender", bd.gender], ["Age", bd.age_group], ["City", bd.city], ["Usage", bd.usage_period]].filter(([, l]) => (l || []).length);
    const wh = 56 + dims.length * 30;
    const topH = Math.max(mh, wh);
    ensure(topH + 16);
    card(M, y, half, topH);
    font(12, "bold", NAVY);
    txt("Method", M + 18, y + 28);
    let my = y + 40;
    method.forEach(([k, v]) => {
      stroke(LINE);
      doc.line(M + 18, my, M + half - 18, my);
      font(9, "bold", MUTED);
      txt(k, M + 18, my + 16);
      font(9, "normal", INK);
      const lines = wrap(v, half - 118);
      lines.forEach((ln, j) => txt(ln, M + 96, my + 16 + j * 12));
      my += Math.max(1, lines.length) * 12 + 12;
    });
    const x2 = M + half + 22;
    card(x2, y, half, topH);
    font(12, "bold", NAVY);
    txt("Who took part", x2 + 18, y + 28);
    font(8.5, "normal", MUTED);
    txt(plural(n, "consumer"), x2 + 18, y + 42);
    let wy = y + 58;
    dims.forEach(([label, list]) => {
      font(9, "normal", MUTED);
      txt(label, x2 + 18, wy + 12);
      const bx = x2 + 90;
      const bw = half - 108;
      const tot = list.reduce((s, g) => s + g.responses, 0) || 1;
      let cx = bx;
      list.slice(0, 4).forEach((g, j) => {
        const w = (g.responses / tot) * bw;
        rrect(cx, wy, Math.max(w - 1, 2), 18, 4, j === 0 ? BLUE : PALE);
        font(8, "bold", j === 0 ? WHITE : NAVY);
        const t = `${g.group} · ${g.responses}`;
        const short = `${g.responses}`;
        const fits = doc.getTextWidth(clean(t)) < w - 8;
        if (fits || doc.getTextWidth(short) < w - 6) txt(fits ? t : short, cx + w / 2, wy + 12, { align: "center" });
        cx += w;
      });
      wy += 32;
    });
    y += topH + 16;

    // limitations + glossary
    const lim = [];
    if (small) lim.push(`${n} consumers is a small sample. Results show a direction, not statistical certainty.`);
    const one = (k) => (bd[k] || []).filter((g) => g.group !== "Not given");
    const parts = [];
    if (one("gender").length === 1) parts.push(`all respondents are ${lower(one("gender")[0].group)}`);
    if (cities.length === 1) parts.push(`all are from ${cities[0]}`);
    if (parts.length) lim.push(`${cap(parts.join(" and "))}, so the results may not hold for ${[one("gender").length === 1 && "other genders", cities.length === 1 && "other cities"].filter(Boolean).join(" or ")}.`);
    if (one("usage_period").length === 1) lim.push(`Everyone had used the product for "${lower(one("usage_period")[0].group)}", so long-term liking is not measured.`);
    lim.push("The interview themes are identified by AI and checked by the research team; small wording differences can change a theme.");
    lim.push(`Targets shown in this report (a ${num1(TARGET_SCORE)} headline score) are planning targets, not market benchmarks.`);
    const gloss = [
      ["n", "Number of consumers who answered"],
      ["Top-2-box", "Consumers who gave 4 or 5 out of 5"],
      ["Average", "Sum of the ratings divided by n"],
      ["Directional", "A sample too small to prove a result"],
      ["Baseline", "First survey, the base for comparing later ones"],
      ["Theme", "A topic raised in the interviews"],
    ];
    font(9, "normal", INK2);
    const limH = 46 + lim.reduce((s, t) => s + wrap(t, half - 50).length * 12 + 8, 0);
    const glH = 46 + gloss.reduce((s, [, v]) => s + Math.max(1, wrap(v, half - 100).length) * 12 + 10, 0);
    const h2 = Math.max(limH, glH);
    ensure(h2 + 16);
    card(M, y, half, h2);
    font(12, "bold", NAVY);
    txt("Limitations", M + 18, y + 28);
    let ly = y + 46;
    lim.forEach((t) => {
      font(10, "bold", CONCERN);
      txt("-", M + 20, ly + 9);
      font(9, "normal", INK2);
      const lines = wrap(t, half - 50);
      lines.forEach((ln, j) => txt(ln, M + 34, ly + 9 + j * 12));
      ly += lines.length * 12 + 8;
    });
    card(x2, y, half, h2);
    font(12, "bold", NAVY);
    txt("Glossary", x2 + 18, y + 28);
    let gyy = y + 40;
    gloss.forEach(([k, v]) => {
      stroke(LINE);
      doc.line(x2 + 18, gyy, x2 + half - 18, gyy);
      font(9, "bold", INK);
      txt(k, x2 + 18, gyy + 16);
      font(9, "normal", INK2);
      const lines = wrap(v, half - 100);
      lines.forEach((ln, j) => txt(ln, x2 + 82, gyy + 16 + j * 12));
      gyy += Math.max(1, lines.length) * 12 + 10;
    });
    y += h2 + 16;

    // sign-off
    font(8, "normal", MUTED);
    const ctl = wrap(`${reportId} · v1.0 · Confidential.${org ? ` For ${org} internal use only; do not share outside ${org}.` : " For internal use only."}`, CW - 36).slice(0, 2);
    const sh = 85 + ctl.length * 11;
    ensure(sh);
    card(M, y, CW, sh);
    font(12, "bold", NAVY);
    txt("Document control and sign-off", M + 18, y + 28);
    const cw3 = (CW - 36 - 2 * 20) / 3;
    [["Prepared by", `ShelfVoice research team · ${fmtDate(generated)}`], ["Reviewed by", "Name, role and date"], ["Approved for release", "Name, role and date"]].forEach(([k, v], i) => {
      const x = M + 18 + i * (cw3 + 20);
      stroke(NAVY, 1.6);
      doc.line(x, y + 44, x + cw3, y + 44);
      font(9.5, "bold", INK);
      txt(k, x, y + 58);
      font(8.5, "normal", MUTED);
      txt(wrap(v, cw3)[0], x, y + 72);
    });
    font(8, "normal", MUTED);
    ctl.forEach((ln, i) => txt(ln, M + 18, y + 86 + i * 11));
    y += sh;
  }

  // ================= running header and footer =================
  const pages = doc.getNumberOfPages();
  for (let p = 2; p <= pages; p++) {
    doc.setPage(p);
    rrect(M, 30, 12, 12, 3, BLUE);
    fill(ORANGE);
    doc.rect(M + 3, 38, 6, 1.6, "F");
    font(8.5, "bold", NAVY);
    txt("ShelfVoice", M + 17, 39.5);
    font(8, "normal", MUTED);
    txt(`${name}${surveyNo ? ` · Survey ${surveyNo}` : ""}${group ? ` · ${report.breakdown.value}` : ""}`, W / 2, 39.5, { align: "center" });
    font(8, "bold", NAVY);
    txt(orgUp || "CONSOLIDATED REPORT", W - M, 39.5, { align: "right" });
    stroke(LINE);
    doc.line(M, H - 40, W - M, H - 40);
    font(7.5, "bold", INK2);
    const fid = `${reportId} · v1.0`;
    txt(fid, M, H - 26);
    font(7.5, "normal", MUTED);
    txt(` · Confidential${org ? ` · for ${org} internal use only` : ""}`, M + doc.getTextWidth(clean(fid)), H - 26);
    txt(`${p} / ${pages}`, W - M, H - 26, { align: "right" });
  }

  const safe = (s) => clean(s).replace(/[^\w-]+/g, "-").replace(/-+/g, "-").replace(/^-|-$/g, "");
  doc.save(fileName || `${safe(name)}${surveyNo ? `-Survey-${surveyNo}` : ""}${group ? `-${safe(report.breakdown.value)}` : ""}-report.pdf`);
}
