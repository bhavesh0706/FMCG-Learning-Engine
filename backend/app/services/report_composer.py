"""
PowerPoint that follows the person's request.

    request + data pack --(AI)--> outline --(checked against the data)--> slides

The request decides the subject, scope, structure, order, number of slides and level of detail.
The data pack is everything the deck may use, built from the database for the planned products,
surveys and filters: product and recipe, results, aspects with counts and customers' words, question
results, breakdowns, the consolidated report, and short survey summaries.

Nothing is invented:
  * charts and tables are drawn from the data pack by reference (the AI never supplies chart numbers);
  * a bullet with a count, percentage or rating that isn't in the data is removed;
  * a quote that isn't word for word in the customers' feedback is removed;
  * what the request asks for but the data can't support is listed on a "Not in the data" slide.

Outline (JSON from the AI; one entry per slide, in the request's order):
  {"title": "...", "percentages": true|false, "slides": [{
     "layout": "cover|big_numbers|cards|chart|breakdown|before_after|comparison|table|quotes|statement|actions",
     "kicker": "short label (the request's exact slide title)", "headline": "one-sentence insight from the data",
     "data": "<data id>", "rows": ["only these rows"],
     "points": [{"headline": "≤ 8 words", "detail": "≤ 15 words", "proof": {"ref": "<data id>", "item": "<row>"}}],
     "numbers": [{"proof": {...}, "label": "..."}], "quotes": ["exact consumer words"],
     "statement": "...", "why": [proof], "steps": [{"headline", "detail", "owner", "priority", "measure"}],
     "metrics": [...], "stats": true|false}], "unavailable": ["what the request asked but the data lacks"]}

Each point is backed by a proof that points at the data; the visible proof chip ("1 of 5 consumers · Q4",
"Recipe v1 · Step 5", "Cost comparison") is built from the data, and a point whose proof doesn't
resolve is dropped. The AI only suggests a layout: the renderer uses the one that fits the content
(1 figure -> big number, 2–6 items -> cards, more -> chart or table, 1 sentence -> statement,
before / after values -> before -> after), avoids the same layout twice in a row and never adds slides
to a request that fixes their number. Recipe quantities and costs must match the recipe and the
consolidated report's recipe changes (with their cost comparison), and an "X of N" count must be the
count of the aspect or answer it names: numbers typed in the request are not data. Speaker notes
carry the full detail and the sources. The standard deck (no request) is an outline built from the
data (standard_outline) and drawn by the same layouts.
"""

from __future__ import annotations

import io
import json
import re
from typing import Optional

from app.services.currency import current as current_currency, money_text

MAX_SLIDES = 30
COUNT_WORDS = r"(?:%|percent|per cent|of \d|out of|customers?|consumers?|respondents?|people|surveys?|responses?|stars?|/\s*5)"
# "use counts instead of percentages", "no percentages" …
COUNTS_ONLY = re.compile(r"\b(counts?|numbers?)\s+(instead of|rather than|not)\s+(percent|%)|"
                         r"\b(no|without|avoid|never|don'?t (use|show)|do not (use|show))\s+(any\s+)?(percent|%)", re.I)
# Headline numbers a kpis slide or the title slide may show (and other ways the AI writes them)
METRICS = ("responses", "rating", "positive", "mixed", "negative")
METRIC_ALIASES = {"consumers": "responses", "customers": "responses", "surveys": "responses", "response": "responses",
                  "average_rating": "rating", "avg_rating": "rating", "ratings": "rating"}
NOT_AVAILABLE = re.compile(r"\bnot available\b|\bunavailable\b|\bno data\b|\bnot in the data\b|\bisn'?t available\b|\bN/A\b", re.I)


def _norm(text) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(text or "").lower()).strip()


def _cut(text, n) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


# ---------------------------------------------------------------- data pack

def _recipe_source(db, product, rounds) -> tuple:
    """(version, recipe) the surveys tested: the survey's recipe version, else the product's recipe."""
    from app.database.models import RecipeVersion

    version = rounds[-1].recipe_version if rounds else None
    row = (db.query(RecipeVersion).filter(RecipeVersion.product_id == product.id, RecipeVersion.version == version).first()
           if version else None)
    return version, (row.recipe if row else None) or (product.recipe or {})


def _recipe(db, product, rounds) -> Optional[dict]:
    from app.services.recipe_tools import batch_amount

    version, recipe = _recipe_source(db, product, rounds)
    if not recipe:
        return None
    return {
        "version": version,
        "batch": " ".join(str(x) for x in (batch_amount(recipe), recipe.get("batch_size")) if x),
        "ingredients": [{"name": str(i.get("name")).strip(), "quantity": i.get("quantity"), "unit": i.get("unit") or None}
                        for i in (recipe.get("ingredients") or [])[:20] if (i.get("name") or "").strip()],
    }


def _kg_text(kg) -> str:
    return f"{round(kg, 4):g} kg"


def _recipe_changes(db, b) -> Optional[dict]:
    """The consolidated report's recipe changes, as the consolidated PDF shows them: per ingredient the
    current and the recommended quantity (services/recipe_economics.proposal), and what applying them
    would cost (report_cost_comparison). None when the report recommends no recipe change."""
    from app.services.recipe_economics import proposal, report_cost_comparison

    recs = [r for r in ((b.get("narrative") or {}).get("recipe_recommendations") or []) if isinstance(r, dict) and r.get("change")]
    if not recs:
        return None
    _, base = _recipe_source(db, b["product"], b["rounds"])
    lines = {str(i.get("name") or "").strip().lower(): i for i in (base or {}).get("ingredients") or []}
    changes = []
    for rec in recs[:8]:
        p = proposal(rec, base) if base and base.get("ingredients") else {}
        entry = {"ingredient": p.get("ingredient") or (str(rec.get("ingredient") or "").strip() or None),
                 "step": str(rec.get("step") or "").strip() or None, "change": _cut(rec.get("change"), 160),
                 "reason": _cut(rec.get("reason"), 160) or None, "customers": rec.get("customers")}
        if p.get("applicable"):
            line = lines.get(p["ingredient"].lower()) or {}
            current, new = p.get("current_kg"), p["proposed_kg"]
            given = f"{line.get('quantity')} {line.get('unit') or ''}".strip() if line.get("quantity") not in (None, "") else None
            entry.update({"current": given or (_kg_text(current) if current is not None else None), "current_kg": current,
                          "recommended": _kg_text(new), "recommended_kg": new,
                          "direction": None if current is None else ("increase" if new > current else "decrease" if new < current else "no change")})
        changes.append(entry)
    cost = None
    try:
        cc = report_cost_comparison(db, b["report"]) if b.get("report") is not None else None
    except Exception:  # noqa: BLE001 - an estimate must never break the deck
        cc = None
    if cc and None not in (cc["old"].get("cost_per_kg"), cc["new"].get("cost_per_kg"),
                           cc["old"].get("batch_cost"), cc["new"].get("batch_cost")):  # no prices: no cost impact
        cost = {"currency": current_currency()["code"], "recipe_version": cc.get("recipe_version"),
                "ingredients": [{"ingredient": r["ingredient"], "kg_before": r["old_kg"], "kg_after": r["new_kg"],
                                 "batch_cost_before": r["old_batch_cost"], "batch_cost_after": r["new_batch_cost"],
                                 "batch_cost_change": r["batch_cost_change"]} for r in cc["rows"] if r["status"] != "same"],
                "batch_cost_before": cc["old"]["batch_cost"], "batch_cost_after": cc["new"]["batch_cost"],
                "batch_cost_change": cc["change"]["batch_cost"],
                "cost_per_kg_before": cc["old"]["cost_per_kg"], "cost_per_kg_after": cc["new"]["cost_per_kg"],
                "cost_per_kg_change": cc["change"]["cost_per_kg"]}
    return {"changes": changes, "cost": cost}


def _r1(value):
    """Ratings with one decimal, as every slide shows them."""
    return round(value, 1) if isinstance(value, (int, float)) and not isinstance(value, bool) else value


def data_pack(db, plan: dict, blocks: list) -> tuple:
    """(pack for the AI, refs for drawing). Block ids: B1, B2 … in the order of the blocks."""
    from app.services.custom_reports import DIMENSIONS

    from app.database.models import Category

    pack = {"blocks": []}
    refs = {}
    category_names = {c.id: c.name for c in db.query(Category).all()}
    for n, b in enumerate(blocks, 1):
        bid = f"B{n}"
        s = b["stats"] or {}
        nar = b["narrative"] or {}
        count = s.get("response_count") or 0
        sent = s.get("sentiment_distribution") or {}
        aspects = s.get("aspects") or []
        block = {
            "id": bid, "label": b["label"], "product": b["product"].name,
            "category": category_names.get(b["product"].category_id),
            "product_description": _cut(b["product"].description, 300) or None,
            "surveys": [r.number for r in b["rounds"]],
            "recipe": _recipe(db, b["product"], b["rounds"]),
            "responses": count, "average_rating": _r1(s.get("overall_rating")),
            "sentiment": {k: sent.get(k, 0) for k in ("positive", "mixed", "negative", "neutral")},
            "rating_distribution": s.get("rating_distribution") or {},
            "aspects": [{"name": a["name"], "customers": a.get("customers"), "positive": a.get("positive"),
                         "negative": a.get("negative"), "avg_rating": _r1(a.get("avg_rating")),
                         "customer_words": [_cut(e, 160) for e in (a.get("evidence") or [])[:2]],
                         "customer_tones": (a.get("evidence_tones") or [])[:2]} for a in aspects[:14]],
            "questions": [],
            "breakdowns": {},
            "consolidated_report": {
                "conclusion": _cut(nar.get("conclusion"), 400) or None,
                "common_positives": [_cut(x.get("point") or x.get("theme"), 140) for x in (nar.get("common_positives") or [])[:6]],
                "recurring_issues": [_cut(x.get("point") or x.get("theme"), 140) for x in (nar.get("recurring_issues") or [])[:6]],
                "recommended_actions": [_cut(x if isinstance(x, str) else (x.get("point") or x.get("action")), 160)
                                        for x in (nar.get("recommended_actions") or [])[:6]],
                "recipe_recommendations": [{"change": _cut(x.get("change"), 120), "reason": _cut(x.get("reason"), 160),
                                            "customers": x.get("customers")} for x in (nar.get("recipe_recommendations") or [])[:5]],
            } if nar else None,
            "survey_summaries": [],
            "recipe_changes": _recipe_changes(db, b),
        }
        refs[f"{bid}.kpis"] = ("kpis", b)
        if block["recipe_changes"]:
            refs[f"{bid}.recipe_changes"] = ("recipe_changes", b, block["recipe_changes"])
        refs[f"{bid}.rating_distribution"] = ("rating_distribution", b)
        refs[f"{bid}.sentiment"] = ("sentiment", b)
        if any(a.get("positive") for a in aspects):
            refs[f"{bid}.likes"] = ("likes", b)
        if any(a.get("negative") for a in aspects):
            refs[f"{bid}.concerns"] = ("concerns", b)
        for number, q in enumerate(s.get("questions") or [], 1):
            entry = {"id": f"{bid}.q{q['question_id']}", "number": number, "question": _cut(q.get("question"), 160),
                     "type": q.get("type"), "answered": q.get("answered")}
            if q.get("distribution"):
                entry["results"] = q["distribution"]
                refs[entry["id"]] = ("question", b, q)
            if q.get("average") is not None:
                entry["average"] = _r1(q["average"])
            if q.get("text_answers"):
                entry["answers"] = [_cut(t, 140) for t in q["text_answers"][:8]]
            block["questions"].append(entry)
        for dim, label in DIMENSIONS.items():
            groups = [g for g in ((s.get("breakdowns") or {}).get(dim) or []) if g.get("group") != "Not given"]
            if groups:
                block["breakdowns"][f"{bid}.by.{dim}"] = {
                    "dimension": label,
                    "groups": [{"group": g.get("group"), "responses": g.get("responses"), "avg_rating": _r1(g.get("avg_rating")),
                                "positive": g.get("positive"), "negative": g.get("negative")} for g in groups[:8]]}
                refs[f"{bid}.by.{dim}"] = ("breakdown", b, dim, groups)
        for resp, rec in (b["pairs"] or [])[:15]:
            p = (b["people"] or {}).get(resp.respondent_id)
            summary = (getattr(rec, "overall_summary", None) or "").strip()
            if summary:
                block["survey_summaries"].append({
                    "rating": rec.overall_rating, "sentiment": rec.overall_sentiment,
                    "city": getattr(p, "city", None) or getattr(p, "location", None),
                    "respondent_type": getattr(p, "respondent_type", None), "summary": _cut(summary, 220)})
        pack["blocks"].append(block)
    if len(blocks) > 1:
        refs["compare.rating"] = ("compare_rating", blocks)
        refs["compare.table"] = ("compare_table", blocks)
    pack["charts_and_tables"] = sorted(refs)
    return pack, refs


# ---------------------------------------------------------------- the AI writes the outline

def _ask(request: str, plan: dict, pack: dict) -> str:
    limit = f"Use at most {plan['max_slides']} slides." if plan.get("max_slides") else ""
    return f"""You write a consumer-insight PowerPoint in the style of a consultancy / FMCG insight deck:
highlighted points rather than paragraphs, each point backed by proof from the data.

THE PERSON'S REQUEST (this decides the subject, scope, structure, order, slide titles, number of slides and level of detail):
<<<
{request}
>>>
{limit}

DATA (the ONLY source you may use; it comes from the real surveys):
{json.dumps(pack, ensure_ascii=False)}

Rules:
1. Follow the request exactly: the slides it asks for, in its order, with its titles, and nothing it excludes.
   When it states a number of slides, return exactly that many (one slide per item it lists, e.g. one chart slide
   per question when it asks for every question). Don't add slides (no agenda, thank-you or appendix unless asked).
   When the request names a slide's title,
   put that title in "kicker"; "headline" is the one-sentence insight the data supports.
2. Use only facts from DATA. Never invent consumers, quotes, numbers, ratings, trends or conclusions.
   Numbers in the request are not data: if the request says "2 of 5" but DATA says 1, use 1.
   Ratings have one decimal (3.9). Say "consumers", not "customers".
3. Points: "headline" at most 8 words, "detail" one line of at most 15 words, and a "proof" that points at the data:
   {{"ref": an id from DATA.charts_and_tables, "item": a row of it}} — an aspect of B1.likes / B1.concerns, an answer
   of B1.q12, a group of B1.by.city, an ingredient (or "cost") of B1.recipe_changes, a metric of B1.kpis
   (responses, rating, positive, mixed, negative), a product / survey of compare.table. Points without a proof that
   resolves are dropped, so give every point one. Don't write numbers the proof chip already shows.
4. Layout (a suggestion; the slide uses the one that fits the content):
   cover (title slide; "stats": true only when the request asks for headline numbers there),
   big_numbers (1–3 figures: "numbers": [{{"proof": ..., "label": "..."}}]),
   cards (2–6 "points"), chart (set "data"; 2–3 takeaway points that add to the chart, never repeat its values),
   breakdown (data "B1.by.city" …), before_after (data "B1.recipe_changes": recipe changes with their cost),
   comparison (data "compare.table"), table (only when the request asks for a table),
   quotes ("quotes": exact consumer words from customer_words, answers or survey_summaries),
   statement (one recommendation or conclusion in "statement", with 1–3 "why" proofs),
   actions ("steps": [{{"headline", "detail", "owner", "priority", "measure"}}]; owner / priority / measure only when DATA has them).
   "data" is always one id from DATA.charts_and_tables (or empty), never text or an object.
   To show only some rows of the data, list their names in "rows".
5. When the request asks for counts instead of percentages, set "percentages": false.
6. Recipe changes: use recipe_changes (each ingredient's current and recommended quantity) and its cost. Never write a
   quantity or cost that isn't there. Never write "not available" on a slide: put what the data lacks in "unavailable",
   and only what the request asked for.

Answer ONLY with JSON:
{{"title": "deck title", "percentages": true, "slides": [{{"layout": "...", "kicker": "...", "headline": "...",
"data": "...", "rows": [], "points": [{{"headline": "...", "detail": "...", "proof": {{"ref": "...", "item": "..."}}}}],
"numbers": [], "quotes": [], "statement": "", "why": [], "steps": [], "stats": false}}], "unavailable": []}}"""


def compose_outline(request: str, plan: dict, pack: dict, generate=None) -> dict:
    """The AI's outline for the request (raises when the AI is unavailable or answers no JSON)."""
    if generate is None:
        from app.services.ai_client import llm_generate as generate
    raw = generate(_ask(request, plan, pack), num_predict=3000, json_mode=True, timeout=180)
    m = re.search(r"\{.*\}", raw or "", re.S)
    if not m:
        raise ValueError("The AI didn't answer with slides.")
    return json.loads(m.group())


# ---------------------------------------------------------------- checking the outline

def _numbers_in(value, out: set) -> None:
    if isinstance(value, bool) or value is None:
        return
    if isinstance(value, (int, float)):
        out.add(round(float(value), 2))
        out.add(round(float(value), 1))
        out.add(float(round(value)))
        return
    if isinstance(value, str):
        for m in re.findall(r"\d+(?:\.\d+)?", value):
            out.add(round(float(m), 2))
        return
    if isinstance(value, dict):
        for k, v in value.items():
            _numbers_in(k, out)
            _numbers_in(v, out)
        return
    if isinstance(value, (list, tuple)):
        for v in value:
            _numbers_in(v, out)


def allowed_numbers(pack: dict, request: str = "") -> set:
    """Every number the data supports: the data's own numbers and each count as a % of its block.
    Numbers typed in the request are not data (see structural_numbers)."""
    out = set()
    _numbers_in(pack, out)
    for block in pack.get("blocks", []):
        total = block.get("responses") or 0
        counts = set()
        _numbers_in([block.get("sentiment"), block.get("rating_distribution"),
                     [(a.get("customers"), a.get("positive"), a.get("negative")) for a in block.get("aspects", [])],
                     [q.get("results") for q in block.get("questions", [])],
                     [[(g.get("responses"), g.get("positive"), g.get("negative")) for g in d["groups"]]
                      for d in block.get("breakdowns", {}).values()]], counts)
        for c in counts:
            for base in [total] + [q.get("answered") for q in block.get("questions", []) if q.get("answered")]:
                if base and c <= base:
                    share = 100 * c / base
                    out.update({float(round(share)), round(share, 1)})
    return out


def structural_numbers(request: str) -> set:
    """Numbers the request uses for the deck's structure ("4 slides", "top 2"): allowed in slide titles only."""
    out = set()
    for m in re.finditer(r"\b(?:top|first|last|best|worst)\s+(\d+)|\b(\d+)[\s-]*(?:slides?|pages?|points?|items?|reasons?)\b",
                         request or "", re.I):
        out.add(float(m.group(1) or m.group(2)))
    return out


def unsupported_number(text: str, allowed: set) -> Optional[str]:
    """The first count, percentage or rating in the text that the data doesn't contain."""
    text = re.sub(r"(?<=\d),(?=\d{2,3}(?!\d))", "", text or "")  # 13,618.05 / 1,25,000: one number
    for m in re.finditer(r"(\d+(?:\.\d+)?)\s*" + COUNT_WORDS, text, re.I):
        value = float(m.group(1))
        if round(value, 2) not in allowed and round(value, 1) not in allowed:
            return m.group(0)
    for m in re.finditer(r"\d+(?:\.\d+)?", text):  # any other number: small ordinals and years are fine
        value = float(m.group())
        if value <= 10 or 2000 <= value <= 2100:
            continue
        if round(value, 2) not in allowed and round(value, 1) not in allowed:
            return m.group()
    return None


# ---------------------------------------------------------------- recipe quantities and counts

QTY = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)\s*(kgs?|kilograms?|kilos?|grams?|gms?|g|mg|litres?|liters?|ltrs?|l|ml)\b", re.I)
_UNIT_KG = {"kg": 1, "kgs": 1, "kilogram": 1, "kilograms": 1, "kilo": 1, "kilos": 1, "g": 0.001, "gm": 0.001, "gms": 0.001,
            "gram": 0.001, "grams": 0.001, "mg": 1e-6, "l": 1, "ltr": 1, "ltrs": 1, "litre": 1, "litres": 1, "liter": 1,
            "liters": 1, "ml": 0.001}
_GENERIC = {"powder", "mix", "fresh", "refined", "raw", "whole", "pure", "natural", "extract", "paste", "and", "the"}
NEG_WORDS = re.compile(r"complain|concern|negative|issue|problem|dislike|critic|unhappy|worst|fix", re.I)
POS_WORDS = re.compile(r"\blike[sd]?\b|positive|praise|love|enjoy|\bbest\b|happy", re.I)
PEOPLE_N = re.compile(r"(?<![\d.,])(?<!of )(\d+)\s+(?:consumers?|customers?|respondents?|people|shoppers?)\b", re.I)
OF_N = re.compile(r"(?<![\d.,])(\d+)\s+(?:of|out of)\s+(\d+)(?![\d.])", re.I)


def _to_kg(qty, unit) -> Optional[float]:
    m = re.search(r"\d+(?:\.\d+)?", str(qty if qty is not None else "").replace(",", ""))
    u = str(unit or "").strip().lower()
    if not m or not u:
        return None
    try:
        from app.services.units import TO_KG  # Other Master units (a unit added there counts here too)
        factor = TO_KG.get(u)
    except Exception:  # noqa: BLE001 - no database: the common units
        factor = None
    factor = factor or _UNIT_KG.get(u)
    return round(float(m.group()) * factor, 6) if factor else None


def _name_score(words: list, text: str, name: str) -> int:
    """How clearly a sentence names an ingredient / aspect: 3 full name, 2 a word of it, 1 a word's stem."""
    n = _norm(name)
    if not n:
        return 0
    if f" {n} " in f" {text} ":
        return 3
    best = 0
    for w in (w for w in n.split() if len(w) >= 3 and w not in _GENERIC):
        for t in words:
            if t == w or t.rstrip("s") == w.rstrip("s"):
                best = max(best, 2)
            elif len(t) >= 4 and len(w) >= 4 and (w.startswith(t) or t.startswith(w)):
                best = max(best, 1)
    return best


def _named(text: str, names) -> list:
    """The names the text refers to most clearly ("salt balance" -> Saltiness, "pack quantity" -> Quantity)."""
    t = _norm(text)
    scored = [(n, _name_score(t.split(), t, n)) for n in dict.fromkeys(x for x in names if x)]
    top = max((s for _, s in scored), default=0)
    return [n for n, s in scored if s == top and s > 0]


def recipe_quantities(pack: dict) -> dict:
    """{"items": {ingredient: {"kg": allowed kg, "pairs": allowed (before, after) kg}}, "all": every kg}:
    the recipe the surveys tested, the recipe changes and their cost comparison."""
    items = {}

    def add(name, kgs=(), pair=None):
        if not name:
            return
        it = items.setdefault(str(name).strip(), {"kg": set(), "pairs": set()})
        it["kg"].update(round(k, 4) for k in kgs if k is not None)
        if pair and None not in pair:
            it["pairs"].add((round(pair[0], 4), round(pair[1], 4)))

    every = set()
    for b in pack.get("blocks", []):
        recipe = b.get("recipe") or {}
        for i in recipe.get("ingredients") or []:
            if isinstance(i, dict):
                add(i.get("name"), [_to_kg(i.get("quantity"), i.get("unit"))])
        every.update(k for k in (_to_kg(m.group(1), m.group(2)) for m in QTY.finditer(str(recipe.get("batch") or ""))) if k)
        rc = b.get("recipe_changes") or {}
        for c in rc.get("changes") or []:
            add(c.get("ingredient"), [c.get("current_kg"), c.get("recommended_kg")], (c.get("current_kg"), c.get("recommended_kg")))
        for r in (rc.get("cost") or {}).get("ingredients") or []:
            add(r.get("ingredient"), [r.get("kg_before"), r.get("kg_after")], (r.get("kg_before"), r.get("kg_after")))
    for it in items.values():
        every |= it["kg"]
    return {"items": items, "all": every}


def _same(a: float, b: float) -> bool:
    return abs(a - b) <= max(0.0005, 0.005 * max(abs(a), abs(b)))


def _mentions(text: str, names) -> list:
    """[(position, names)] where the text names an ingredient ("Oil" -> "Edible vegetable oil")."""
    out = []
    for m in re.finditer(r"[A-Za-z]+", text):
        token = m.group().lower()
        scored = [(n, _name_score([token], token, n)) for n in names]
        top = max((s for _, s in scored), default=0)
        if top >= 1 and len(token) >= 3:
            out.append((m.start(), tuple(n for n, s in scored if s == top)))
    return out


def bad_quantity(text: str, quantities: dict) -> Optional[str]:
    """The first quantity ("1 kg", "1.5 kg → 1 kg") that the recipe or its recipe changes don't contain.
    A quantity belongs to the ingredient named before it and must be one of that ingredient's; a before /
    after pair for one ingredient must be its recipe change."""
    items = quantities["items"]
    for part in re.split(r"[;\n]|\.\s+(?=[A-Z])", text or ""):
        found = [(m.start(), m.group(0), _to_kg(m.group(1), m.group(2))) for m in QTY.finditer(part)]
        found = [f for f in found if f[2] is not None]
        if not found:
            continue
        mentions = _mentions(part, items)
        owners = {}
        for pos, t, k in found:
            before = [names for p, names in mentions if p < pos]
            owner = before[-1] if before else (mentions[0][1] if mentions else ())
            owners.setdefault(owner, []).append((t, k))
        for owner, qty in owners.items():
            kgs = set().union(*(items[n]["kg"] for n in owner)) if owner else quantities["all"]
            pairs = set().union(*(items[n]["pairs"] for n in owner)) if owner else set()
            for t, k in qty:
                if not any(_same(k, x) for x in kgs):
                    return t
            if pairs and len(qty) >= 2:
                a, b = qty[0][1], qty[1][1]
                if not _same(a, b) and not any(_same(a, x) and _same(b, y) for x, y in pairs):
                    return f"{qty[0][0]} → {qty[1][0]}"
    return None


def _block_counts(block: dict) -> set:
    out = set()
    _numbers_in([block.get("sentiment"), block.get("rating_distribution"),
                 [(a.get("customers"), a.get("positive"), a.get("negative")) for a in block.get("aspects", [])],
                 [q.get("results") for q in block.get("questions", [])],
                 [[(g.get("responses"), g.get("positive"), g.get("negative")) for g in d["groups"]]
                  for d in block.get("breakdowns", {}).values()]], out)
    return out


def check_counts(text: str, blocks: list, context: str = "") -> tuple:
    """(text, corrections): each "X of N" count checked against what it counts. N must be a block's responses
    (or a question's answers); X tied to a named answer or aspect must be that one's own count (corrected when
    it isn't), else a count the block contains. "" when a count can't be supported."""
    out, fixed = text, 0
    for m in reversed(list(OF_N.finditer(text or ""))):
        x, n = int(m.group(1)), int(m.group(2))
        cands = [b for b in blocks if n == (b.get("responses") or 0) or n in [q.get("answered") for q in b.get("questions", [])]]
        if not cands:
            return "", fixed
        cut = max(text.rfind(c, 0, m.start()) for c in (";", "\n", ",", ". ", "•"))
        seg = text[cut + 1:m.start()] if cut >= 0 else text[:m.start()]
        wants = set()
        for b in cands:  # an answer to a question
            for q in b.get("questions", []):
                for opt, cnt in (q.get("results") or {}).items():
                    if _norm(opt) and f" {_norm(opt)} " in f" {_norm(seg)} ":
                        wants.add(cnt)
        if not wants:  # an aspect
            aspects = [a for b in cands for a in b.get("aspects", [])]
            names = _named(seg, [a["name"] for a in aspects]) or (_named(text[:m.start()], [a["name"] for a in aspects]) if cut >= 0 else [])
            tone = context + " " + seg
            kind = "negative" if NEG_WORDS.search(tone) else "positive" if POS_WORDS.search(tone) else None
            for a in (a for a in aspects if a["name"] in names):
                if kind and a.get(kind) is not None:
                    wants.add(a[kind])
                else:
                    own = {a.get("customers"), a.get("positive"), a.get("negative")} - {None}
                    wants.add(x if x in own else a.get("customers"))
        wants.discard(None)
        if not wants:
            if any(x in _block_counts(b) for b in cands):
                continue
            return "", fixed
        if x in wants:
            continue
        if len(wants) > 1:
            return "", fixed  # names several things with different counts: can't tell which
        out = out[:m.start(1)] + str(wants.pop()) + out[m.end(1):]
        fixed += 1
    # "2 consumers mentioned salt balance": a count of people tied to an aspect is that aspect's own count
    text = out
    for m in reversed(list(PEOPLE_N.finditer(text or ""))):
        x = int(m.group(1))
        if any(x == (b.get("responses") or 0) for b in blocks):
            continue  # everyone asked
        cut = max(text.rfind(c, 0, m.start()) for c in (";", "\n", ". ", "•"))
        ends = [i for i in (text.find(c, m.end()) for c in (";", "\n", ". ", "•")) if i >= 0]
        seg = text[cut + 1:min(ends) if ends else len(text)]
        aspects = [a for b in blocks for a in b.get("aspects", [])]
        names = _named(seg, [a["name"] for a in aspects])
        tone = context + " " + seg
        kind = "negative" if NEG_WORDS.search(tone) else "positive" if POS_WORDS.search(tone) else "customers"
        wants = {a.get(kind) for a in aspects if a["name"] in names} - {None}
        if not wants:
            if any(x in _block_counts(b) for b in blocks):
                continue
            return "", fixed
        if x in wants:
            continue
        if len(wants) > 1:
            return "", fixed
        want = wants.pop()
        noun = re.sub(r"s$", "", m.group(0)[len(m.group(1)):].strip()) if want == 1 else m.group(0)[len(m.group(1)):].strip()
        noun = noun if want == 1 or noun.endswith("s") or noun.lower() == "people" else noun + "s"
        out = out[:m.start()] + f"{want} {noun}" + out[m.end():]
        text = out
        fixed += 1
    return out, fixed


def _one_decimal(text: str) -> str:
    """Ratings with one decimal everywhere (3.88 / 5 -> 3.9 / 5)."""
    text = re.sub(r"\b(\d\.\d{2,})(?=\s*(?:/\s*5\b|out of 5\b|stars?\b|★))", lambda m: f"{float(m.group(1)):.1f}", text)
    return re.sub(r"(\brating\b[^\d]{0,25})(\d\.\d{2,})\b", lambda m: m.group(1) + f"{float(m.group(2)):.1f}", text, flags=re.I)


def _metrics(value, default: tuple) -> list:
    """Headline numbers a slide asks for: true = the default ones, a list = those (in METRICS)."""
    if value is True:
        return list(default)
    if not isinstance(value, list):
        return []
    out = [METRIC_ALIASES.get(_norm(v).replace(" ", "_"), _norm(v).replace(" ", "_")) for v in value if isinstance(v, str)]
    return [m for m in dict.fromkeys(out) if m in METRICS]


_TABLE_WORDS = {"before", "after", "cost", "costs", "impact", "batch", "per", "total", "change", "changes", "customers",
                "consumers", "customer", "consumer", "mentioned", "each", "from", "kg", "rs", "count", "counts", "answer", "answers",
                "aspect", "quantity", "quantities", "ingredient", "ingredients", "and", "the", "with", "by", "of", "to", "out"}


def _shown(entry, rows) -> Optional[tuple]:
    """(numbers, names) a table / chart of this data shows for these rows; None when not known."""
    kind, *rest = entry
    keep = set(rows or [])
    nums, names = set(), []

    def add(*values):
        _numbers_in([v for v in values if v is not None], nums)

    if kind in ("likes", "concerns"):
        b = rest[0]
        key = "positive" if kind == "likes" else "negative"
        add((b["stats"] or {}).get("response_count"))
        for a in (b["stats"] or {}).get("aspects") or []:
            if a.get(key) and (not keep or a["name"] in keep):
                names.append(a["name"])
                add(a[key])
    elif kind == "question":
        q = rest[1]
        add(q.get("answered"), sum((q.get("distribution") or {}).values()))
        for k, v in (q.get("distribution") or {}).items():
            if not keep or str(k) in keep:
                names.append(str(k))
                add(v)
    elif kind == "recipe_changes":
        rc = rest[1]
        for c in rc["changes"]:
            if c.get("ingredient") and (not keep or c["ingredient"] in keep):
                names.append(c["ingredient"])
                add(c.get("current_kg"), c.get("recommended_kg"), c.get("current"), c.get("recommended"))
                for r in (rc.get("cost") or {}).get("ingredients") or []:
                    if str(r["ingredient"]).lower() == c["ingredient"].lower():
                        add(r.get("batch_cost_before"), r.get("batch_cost_after"), r.get("batch_cost_change"))
        cost = rc.get("cost") or {}
        add(*(cost.get(k) for k in ("batch_cost_before", "batch_cost_after", "batch_cost_change",
                                    "cost_per_kg_before", "cost_per_kg_after", "cost_per_kg_change")))
        nums |= {abs(v) for v in nums}
    else:
        return None
    return nums, names


def repeats_table(text: str, entry, rows) -> bool:
    """True when a slide's sentence only restates its table / chart: every number in it is shown there,
    and besides the rows' names it says little more than the table's own labels."""
    shown = _shown(entry, rows)
    if not shown or not text:
        return False
    nums, names = shown
    plain = re.sub(r"(?<=\d),(?=\d{2,3}(?!\d))", "", text)
    found = [round(float(x), 2) for x in re.findall(r"\d+(?:\.\d+)?", plain)]
    if not found or any(x not in nums and round(x, 1) not in nums for x in found):
        return False
    vocab = {w.rstrip("s") for n in names for w in _norm(n).split()}
    extra = [w for w in re.findall(r"[a-z]+", plain.lower()) if w not in _TABLE_WORDS and w.rstrip("s") not in vocab
             and not any(len(w) >= 4 and (v.startswith(w) or w.startswith(v)) for v in vocab if len(v) >= 4)]
    return len(extra) <= 3


def _row_names(entry) -> list:
    """The rows a table / chart of this data has (what "rows" may pick from)."""
    kind, *rest = entry
    if kind in ("likes", "concerns"):
        key = "positive" if kind == "likes" else "negative"
        return [a["name"] for a in ((rest[0]["stats"] or {}).get("aspects") or []) if a.get(key)]
    if kind == "question":
        return [str(k) for k in rest[1].get("distribution") or {}]
    if kind == "breakdown":
        return [str(g.get("group")) for g in rest[2]]
    if kind == "recipe_changes":
        return [c["ingredient"] for c in rest[1]["changes"] if c.get("ingredient")]
    if kind in ("compare_rating", "compare_table"):
        return [b["label"] for b in rest[0]]
    return []


# Claims about things outside consumer surveys (competitors, the market, sales …): only allowed when
# the survey data itself talks about them; otherwise they would be invented conclusions.
EXTERNAL_CLAIMS = {
    "competitor": r"\bcompetit\w*", "market": r"\bmarket (?:standard|average|leader|share|price|rate)s?\b|\bthe market\b",
    "industry": r"\bindustry\b", "benchmark": r"\bbenchmark\w*", "sales": r"\bsales\b|\brevenue\b|\bprofit\w*",
    "national": r"\bnational average\b",
}


def external_claim(text: str, pack_text: str) -> Optional[str]:
    """The outside-the-surveys topic a sentence claims something about, when the data doesn't mention it."""
    for name, pattern in EXTERNAL_CLAIMS.items():
        if re.search(pattern, text, re.I) and not re.search(pattern, pack_text, re.I):
            return name
    return None


def _quote_ok(quote: str, sources: list) -> bool:
    q = _norm(quote)
    return len(q) >= 8 and any(q in s for s in sources)


_STOP = {"with", "this", "that", "from", "about", "into", "only", "also", "make", "slide", "slides", "deck", "data",
         "product", "products", "customer", "customers", "consumer", "consumers", "survey", "surveys", "show", "give",
         "what", "their", "them", "they", "have", "each", "using", "real", "detailed", "analysis", "report", "presentation"}


def _words(text) -> set:
    """Meaningful words (4+ letters, simple plural removed) for matching a limitation to the request."""
    return {w.rstrip("s") for w in re.findall(r"[a-z]{4,}", str(text or "").lower()) if w not in _STOP}


def resolve_ref(data, refs: dict) -> Optional[str]:
    """A data id as the AI wrote it -> a real id ("rating_distribution" -> "B1.rating_distribution" when the deck
    covers one product / survey); None when no such data exists."""
    if not data or not isinstance(data, str):
        return None
    data = data.strip()
    if data in refs:
        return data
    blocks = sorted({r.split(".")[0] for r in refs if r.startswith("B")})
    named = re.match(r"^(b\d+)\b", data, re.I)
    if named:
        blocks = [named.group(1).upper()]
    tail = re.sub(r"^b\d+[ ._:-]*", "", data, flags=re.I).strip(" .").replace(" ", "_")
    tail = REF_ALIASES.get(tail.lower(), tail)
    if tail.lower().startswith("compar"):
        tail = "compare.rating" if "rating" in tail.lower() else "compare.table"
    if tail in refs:
        return tail
    if len(blocks) == 1:
        for cand in (f"{blocks[0]}.{tail}", f"{blocks[0]}.by.{tail}", f"{blocks[0]}.{tail.replace('by_', 'by.')}"):
            if cand in refs:
                return cand
    return None


REF_ALIASES = {"recipe": "recipe_changes", "recipes": "recipe_changes", "recipe_change": "recipe_changes",
               "changes": "recipe_changes", "complaints": "concerns", "concern": "concerns", "issues": "concerns",
               "like": "likes", "positives": "likes", "ratings": "rating_distribution", "rating": "rating_distribution",
               "kpi": "kpis", "metrics": "kpis"}


# ---------------------------------------------------------------- proof: each point's evidence, read from the data

SMALL_SAMPLE = 30  # below this many consumers a data slide says "Directional · n = X" and counts read "X of N"
LAYOUTS2 = ("cover", "divider", "big_numbers", "cards", "chart", "breakdown", "before_after", "comparison", "table",
            "quotes", "statement", "actions")
LAYOUT_ALIASES = {"title": "cover", "kpis": "big_numbers", "numbers": "big_numbers", "bullets": "cards", "points": "cards",
                  "point_cards": "cards", "chart_takeaways": "chart", "text": "statement", "recommendation": "statement",
                  "action_plan": "actions", "timeline": "actions", "steps": "actions", "before_after": "before_after",
                  "beforeafter": "before_after", "compare": "comparison", "section": "divider"}
CHARTABLE = ("likes", "concerns", "question", "rating_distribution", "sentiment")
SENTIMENTS = {"positive": ("pos", "Positive"), "mixed": ("mix", "Mixed"), "negative": ("neg", "Negative")}


def _count_text(x, n, counts_only) -> str:
    """"3 of 5" when counts were asked for or the sample is small, else a percentage."""
    if counts_only or not n or n < SMALL_SAMPLE:
        return f"{x} of {n}"
    return f"{round(100 * x / n)}%"


def _question_number(b, q) -> int:
    qs = (b["stats"] or {}).get("questions") or []
    return next((i for i, x in enumerate(qs, 1) if x.get("question_id") == q.get("question_id")), 0)


def _version(b):
    return getattr(b["rounds"][-1], "recipe_version", None) if b and b.get("rounds") else None


def resolve_proof(proof, refs: dict, counts_only: bool = False) -> Optional[dict]:
    """A point's proof ({"ref": data id, "item": a row of it}) -> what the data says:
    {"chip": "1 of 5 consumers · interviews", "source": chip without the value, "value": "1 of 5",
     "name": the row, "numbers": the values shown, "tone": pos/neg/mix/None, "note": for the speaker notes,
     "block": the product / survey}. None when the proof doesn't point at something in the data."""
    out = _resolve_proof(proof, refs, counts_only)
    if out or not isinstance(proof, dict):
        return out
    item = str(proof.get("item") or "").strip()
    if resolve_ref(item, refs):  # the item is itself a data id ({"ref": "B1.questions", "item": "B1.q3"})
        return _resolve_proof({"ref": item, "item": ""}, refs, counts_only)
    # an aspect cited under another id of the same product (B1.kpis / B1.aspects "Oiliness"): its likes / concerns
    raw = str(proof.get("ref") or proof.get("data") or proof.get("id") or "").strip()
    bid = (resolve_ref(raw, refs) or raw).split(".")[0].upper()
    if not item or not re.fullmatch(r"B\d+", bid) or not any(r.startswith(bid + ".") for r in refs):
        return None
    found = [x for x in (_resolve_proof({"ref": f"{bid}.{k}", "item": item}, refs, counts_only) for k in ("concerns", "likes")
                         if f"{bid}.{k}" in refs) if x]
    return max(found, key=lambda x: max(x["numbers"] or {0}), default=None)


def _resolve_proof(proof, refs: dict, counts_only: bool = False) -> Optional[dict]:
    """resolve_proof without the fallbacks."""
    if isinstance(proof, str):
        proof = {"ref": proof}
    if not isinstance(proof, dict):
        return None
    ref = resolve_ref(proof.get("ref") or proof.get("data") or proof.get("id"), refs)
    if not ref:
        return None
    item = str(proof.get("item") or "").strip()
    kind, *rest = refs[ref]
    b = rest[0] if rest and isinstance(rest[0], dict) else None
    n = ((b or {}).get("stats") or {}).get("response_count") or 0
    where = f"{b['label']} · {n} consumers · data {ref}" if b else f"data {ref}"
    out = {"ref": ref, "item": item, "block": b, "numbers": set(), "tone": None}

    def done(chip, source, value, name, numbers, tone=None, note=""):
        out.update(chip=chip, source=source, value=value, name=name, tone=tone, note=f"{note} ({where})")
        _numbers_in(numbers, out["numbers"])
        return out

    if kind in ("likes", "concerns"):
        key = "positive" if kind == "likes" else "negative"
        aspects = [a for a in (b["stats"] or {}).get("aspects") or [] if a.get(key)]
        hit = _named(item, [a["name"] for a in aspects]) if item else []
        if not hit:
            return None
        a = next(a for a in aspects if a["name"] == hit[0])
        value = _count_text(a[key], n, counts_only)
        return done(f"{value} consumers · interviews", "interviews", value, a["name"], [a[key]],
                    "pos" if kind == "likes" else "neg", f"{a['name']}: {a[key]} of {n} consumers raised it "
                    f"{'positively' if kind == 'likes' else 'as a concern'} in the interviews")
    if kind == "question":
        q = rest[1]
        dist = q.get("distribution") or {}
        answered = q.get("answered") or sum(dist.values())
        tag = f"Q{_question_number(b, q)}"
        text = f"{tag}: {q.get('question')} · {answered} answered"
        avg = q.get("average")
        if re.fullmatch(r"(?:the\s+)?(?:average|avg|mean)(?:[\s_]+(?:rating|score|answer))?|rating|score", item, re.I) or (
                avg is not None and re.fullmatch(r"\d+(?:\.\d+)?", item) and item not in map(str, dist)
                and abs(float(item) - avg) < 0.051):
            item = ""
        if not item:
            return done(f"n = {answered} · {tag}", f"n = {answered} · {tag}", f"{avg:.1f}" if avg is not None else str(answered),
                        str(q.get("question")), [answered, avg], None, text)
        number = re.fullmatch(r"\d+(?:\.\d+)?", item)
        hit = [k for k in dist if _norm(k) == _norm(item)] or \
            ([k for k in dist if re.fullmatch(r"\s*\d+(?:\.\d+)?\s*", str(k)) and float(k) == float(item)] if number
             else _named(item, list(dist)))
        if not hit:
            return None
        k = hit[0]
        value = _count_text(dist[k], answered, counts_only)
        return done(f"{value} consumers · {tag}", f"n = {answered} · {tag}", value, str(k), [dist[k]], None,
                    f"{text}; “{k}”: {dist[k]}")
    if kind == "rating_distribution":
        dist = (b["stats"] or {}).get("rating_distribution") or {}
        hit = [k for k in dist if re.sub(r"\D", "", item) and float(k) == float(re.sub(r"[^\d.]", "", item) or -1)]
        if not hit:
            return None
        value = _count_text(dist[hit[0]], n, counts_only)
        return done(f"{value} consumers · {hit[0]}★", "ratings", value, f"{hit[0]}★", [dist[hit[0]]], None,
                    f"{dist[hit[0]]} of {n} consumers rated {hit[0]}")
    if kind in ("sentiment", "kpis"):
        nn, rating, pos, mix, neg = _kpi_of(b)
        metric = (_metrics([item], METRICS) or [""])[0] if item else ""
        if kind == "sentiment" and metric not in SENTIMENTS:
            return None
        if metric == "responses":
            return done(f"{nn} consumers · interviews", "all interviews", str(nn), "Consumers", [nn], None, f"{nn} consumers")
        if metric == "rating" and rating is not None:
            return done(f"Average of {nn} consumers", f"n = {nn}", f"{rating:.1f} / 5", "Average rating", [round(rating, 1), 5],
                        None, f"Average rating {rating:.1f} / 5 from {nn} consumers")
        if metric in SENTIMENTS:
            c = {"positive": pos, "mixed": mix, "negative": neg}[metric]
            value = _count_text(c, nn, counts_only)
            return done(f"{value} consumers · sentiment", "sentiment", value, SENTIMENTS[metric][1], [c],
                        SENTIMENTS[metric][0], f"{c} of {nn} consumers were {metric}")
        return None
    if kind == "breakdown":
        dim, groups = rest[1], rest[2]
        hit = _named(item, [str(g.get("group")) for g in groups]) if item else []
        if not hit:
            return None
        g = next(g for g in groups if str(g.get("group")) == hit[0])
        from app.services.custom_reports import DIMENSIONS

        rating = g.get("avg_rating")
        value = f"{rating:.1f} / 5" if rating is not None else str(g.get("responses"))
        return done(f"{hit[0]} · {value} · n = {g.get('responses')}", f"{DIMENSIONS.get(dim, dim)} · n = {g.get('responses')}",
                    value, hit[0], [round(rating, 1) if rating is not None else None, g.get("responses")], None,
                    f"{DIMENSIONS.get(dim, dim)} {hit[0]}: {g.get('responses')} consumers, rating {value}")
    if kind == "recipe_changes":
        rc, ver = rest[1], _version(b)
        recipe = f"Recipe v{ver}" if ver else "Recipe"
        cost = rc.get("cost")
        if re.search(r"\bcost|price|rs\b", item, re.I):
            if not cost:
                return None
            value = f"{_money(cost['cost_per_kg_before'])} → {_money(cost['cost_per_kg_after'])}"
            return done("Cost comparison", "Cost comparison", value, "Cost per kg",
                        [cost.get(k) for k in ("cost_per_kg_before", "cost_per_kg_after", "cost_per_kg_change",
                                               "batch_cost_before", "batch_cost_after", "batch_cost_change")], None,
                        f"Cost per kg {value} ({_signed(cost.get('cost_per_kg_change'))}); batch "
                        f"{_money(cost.get('batch_cost_before'))} → {_money(cost.get('batch_cost_after'))}")
        changes = [c for c in rc["changes"] if c.get("ingredient")]
        hit = _named(item, [c["ingredient"] for c in changes]) if item else []
        if not hit:
            return None
        c = next(c for c in changes if c["ingredient"] == hit[0])
        value = f"{c.get('current')} → {c.get('recommended')}" if c.get("recommended") else c.get("change") or ""
        chip = " · ".join(x for x in (recipe, c.get("step")) if x)
        return done(chip, chip, value, c["ingredient"], [c.get("current_kg"), c.get("recommended_kg"), c.get("customers")],
                    None, f"{c['ingredient']}: {c.get('change')} — {c.get('reason') or ''}")
    if kind in ("compare_rating", "compare_table"):
        hit = _named(item, [x["label"] for x in rest[0]]) if item else []
        if not hit:
            return None
        x = next(x for x in rest[0] if x["label"] == hit[0])
        nn, rating, pos, _, _ = _kpi_of(x)
        value = f"{rating:.1f} / 5" if rating is not None else str(nn)
        return done(f"{hit[0]} · {value} · n = {nn}", f"n = {nn}", value, hit[0], [round(rating, 1) if rating is not None else None, nn],
                    None, f"{hit[0]}: rating {value} from {nn} consumers")
    return None


def _own_count(text: str, proof: dict, refs: dict) -> tuple:
    """(text, corrections): in a point that names nothing but its proof's row, "X of N" and "X consumers" are
    that row's count (numbers typed in the request are not data)."""
    kind, *rest = refs[proof["ref"]]
    if not text or kind not in ("likes", "concerns", "question", "rating_distribution") or len(proof["numbers"]) != 1:
        return text, 0
    b = proof["block"]
    n = rest[1].get("answered") if kind == "question" else ((b or {}).get("stats") or {}).get("response_count")
    others = set(_named(text, _row_names(refs[proof["ref"]]))) - {proof["name"]}
    if others or not n:
        return text, 0
    count = int(next(iter(proof["numbers"])))
    fixed = 0

    def one(m):
        nonlocal fixed
        if int(m.group(1)) in (count, n) or (m.lastindex > 1 and m.group(2) and int(m.group(2)) != n):
            return m.group(0)
        fixed += 1
        return str(count) + m.group(0)[len(m.group(1)):]

    text = re.sub(r"(?<![\d.])(\d+) (?:out )?of (\d+)\b", one, text)
    text = re.sub(r"^(\d+)(?=\s+(?!of\b|out\b|stars?\b|kg\b|g\b|%)[a-z])", one, text)  # "3 found it too salty"
    text = re.sub(r"(?<![\d.,])(?<!of )(\d+)(?=\s+(?:consumers?|customers?|respondents?|people|shoppers?)\b)", one, text)
    if fixed and count == 1:
        text = re.sub(r"\b1 (consumer|customer|respondent|shopper)s\b", r"1 \1", text)
    return text, fixed


def _kpi_of(b):
    from app.services.custom_reports import _kpi

    return _kpi(b)


def _proof_raw(proof) -> Optional[dict]:
    """The proof as stored in the outline: only the data id and the item (resolved again when drawn)."""
    if isinstance(proof, str):
        return {"ref": proof, "item": ""}
    if isinstance(proof, dict):
        return {"ref": str(proof.get("ref") or proof.get("data") or proof.get("id") or ""), "item": str(proof.get("item") or "")}
    return None


# ---------------------------------------------------------------- checking the outline

def _layout_of(value) -> str:
    v = _norm(value).replace(" ", "_")
    v = LAYOUT_ALIASES.get(v, v)
    return v if v in LAYOUTS2 else "cards"


def _quote_sources(pack: dict) -> list:
    """[(normalised words, who said it, tone, block id)] for every consumer's words in the data."""
    out = []
    for b in pack.get("blocks", []):
        for a in b.get("aspects", []):
            topic = "pos" if (a.get("positive") or 0) >= (a.get("negative") or 0) else "neg"
            tones = a.get("customer_tones") or []
            for i, w in enumerate(a.get("customer_words", [])):
                # the quote's own feeling ("packaging should be more attractive" is not praise)
                own = {"positive": "pos", "negative": "neg", "neutral": "neu"}.get(tones[i]) if i < len(tones) else None
                out.append((_norm(w), f"About {a['name'].lower()}", own or topic, b["id"]))
        for x in b.get("survey_summaries", []):
            who = " · ".join(str(v) for v in (x.get("respondent_type"), x.get("city"),
                                              f"rated {x['rating']:.1f}" if isinstance(x.get("rating"), (int, float)) else None) if v)
            tone = {"positive": "pos", "negative": "neg", "mixed": "mix"}.get(str(x.get("sentiment") or "").lower())
            out.append((_norm(x.get("summary")), who or b["label"], tone, b["id"]))
        for q in b.get("questions", []):
            for t in q.get("answers", []):
                out.append((_norm(t), f"Answer to Q{q.get('number') or ''} · {b['label']}", None, b["id"]))
    return out


def _wants(request: str, word: str) -> bool:
    return bool(re.search(rf"\b{word}", request or "", re.I))


def check_outline(raw: dict, pack: dict, refs: dict, request: str, max_slides: Optional[int] = None,
                  standard: bool = False) -> tuple:
    """(clean outline, warnings): only what the data supports, in the layout that fits its content."""
    warnings = []
    allowed = allowed_numbers(pack, request)
    titles_ok = allowed | structural_numbers(request)
    quantities = recipe_quantities(pack)
    counts_only = bool(COUNTS_ONLY.search(request or "")) or raw.get("percentages") is False
    with_cost = any((b.get("recipe_changes") or {}).get("cost") for b in pack.get("blocks", []))
    sources = _quote_sources(pack)
    removed = corrected = 0
    not_available = []  # "… not available" lines the AI put on slides: they belong in "unavailable"
    pack_text = json.dumps(pack, ensure_ascii=False)

    def clean_text(t, limit, title=False, blocks=(), context=""):
        nonlocal removed, corrected
        if isinstance(t, (int, float)) and not isinstance(t, bool):
            t = str(t)
        if not isinstance(t, str):
            return ""
        t = _cut(t, limit)
        if not t:
            return ""
        t = _one_decimal(t)
        if title:
            if unsupported_number(t, titles_ok):
                removed += 1
                return ""
            return t
        if NOT_AVAILABLE.search(t):  # only that part goes to "unavailable"; the rest is checked like any text
            parts = [p.strip() for p in re.split(r"[;\n]|,\s+", t) if p.strip()]  # "Current: 4 kg, Cost not available"
            not_available.extend(p for p in parts if NOT_AVAILABLE.search(p))
            t = ", ".join(p for p in parts if not NOT_AVAILABLE.search(p))
            if not t:
                return ""
        sizes = {b.get("responses") for b in (list(blocks) or pack.get("blocks", []))} - {None, 0}
        if (counts_only or (sizes and max(sizes) < SMALL_SAMPLE)) and re.search(r"\d\s*%|\bper ?cent", t, re.I):
            # counts were asked for, or the sample is small: "60%" of 10 consumers reads "6 of 10" (checked below)
            n = next(iter(sizes)) if len(sizes) == 1 else 0

            def as_count(m):
                x = float(m.group(1)) * n / 100
                return f"{round(x)} of {n}" if n and abs(x - round(x)) < 0.05 else "\0"

            t = re.sub(r"(\d+(?:\.\d+)?)\s*(?:%|per ?cent\b)", as_count, t, flags=re.I)
            if "\0" in t:
                removed += 1
                return ""
        t, fixed = check_counts(t, list(blocks) or pack.get("blocks", []), context)
        corrected += fixed
        if not t or bad_quantity(t, quantities) or unsupported_number(t, allowed) or external_claim(t, pack_text):
            removed += 1
            return ""
        t = re.sub(r"\bcustomers\b", "consumers", t)
        t = re.sub(r"\bCustomers\b", "Consumers", t)
        return re.sub(r"(?:\bRs\.?|₹|\bGHS|GH₵|GH¢|₵)\s?(\d[\d,]*(?:\.\d+)?)", lambda m: _money(float(m.group(1).replace(",", ""))), t)

    def point(p, own, context):
        """A point checked: its words against the data, its proof must resolve. None when nothing is left."""
        nonlocal corrected
        if isinstance(p, str):
            p = {"headline": p}
        if not isinstance(p, dict):
            return None
        proof = resolve_proof(p.get("proof"), refs, counts_only)
        if proof and proof["ref"].startswith("B"):  # its words are about the product / survey its proof is from
            own = [b for b in pack.get("blocks", []) if b.get("id") == proof["ref"].split(".")[0]] or own
        head = clean_text(p.get("headline") or p.get("title") or p.get("text"), 80, blocks=own, context=context)
        detail = clean_text(p.get("detail") or p.get("subtitle"), 140, blocks=own, context=context)
        if not head and detail:
            head, detail = detail, ""
        if not head:
            return None
        head = head[:1].upper() + head[1:]
        if proof:
            (head, a), (detail, b) = _own_count(head, proof, refs), _own_count(detail, proof, refs)
            corrected += a + b
        return {"headline": head, "detail": detail, "proof": _proof_raw(p.get("proof")) if proof else None,
                "_proof": proof, "_had_proof": bool(p.get("proof"))}

    slides = []
    for s in (raw.get("slides") or [])[:MAX_SLIDES]:
        if not isinstance(s, dict):
            continue
        if isinstance(s.get("data"), dict):  # the slide's content nested in "data"
            nested = s["data"]
            s = {**s, **{k: v for k, v in nested.items() if not s.get(k)},
                 "data": next((v for v in (nested.get(k) for k in ("ref", "id", "data")) if isinstance(v, str)), "")}
        asked = _layout_of(s.get("layout"))
        data = resolve_ref(s.get("data"), refs)
        if not data:
            data, cited = _infer_data(s, asked, refs, counts_only)
            if data and cited and not s.get("rows") and refs[data][0] == "recipe_changes":
                s = {**s, "rows": [x for x in cited if x != "Cost per kg"]}
            if not data and isinstance(s.get("data"), str) and re.fullmatch(r"[\w.]+", s["data"].strip()):
                warnings.append(f"A slide asked for data that doesn't exist (“{_cut(s.get('data'), 40)}”), so it shows text only.")
        own = [b for b in pack.get("blocks", []) if data and b.get("id") == data.split(".")[0]]
        kicker = clean_text(s.get("kicker") or s.get("title"), 60, title=True)
        context = f"{s.get('kicker') or s.get('title') or ''} {data.split('.')[-1] if data else ''}"
        headline = clean_text(s.get("headline") or s.get("subtitle"), 150, blocks=own, context=context)
        slide = {"layout": asked, "kicker": kicker, "headline": headline, "data": data}
        if data:
            wanted = [r for r in (s.get("rows") or s.get("items") or []) if isinstance(r, str) and r.strip()]
            if wanted:
                names = _row_names(refs[data])
                picked = [n for r in wanted for n in _named(r, names)[:1]]
                if picked:
                    slide["rows"] = list(dict.fromkeys(picked))
                else:
                    warnings.append(f"“{kicker or headline}”: none of the rows asked for ({_cut(', '.join(wanted), 60)}) "
                                    "are in the data, so all rows are shown.")
        pts = [x for x in (point(p, own, context) for p in (s.get("points") or s.get("takeaways") or [])[:8]) if x]
        pts += [x for x in (point(b, own, context) for b in (s.get("bullets") or [])[:8]) if x]
        dropped = [x for x in pts if not x["_proof"]]
        slide["points"] = [x for x in pts if x["_proof"]]
        numbers = []
        for nmb in (s.get("numbers") or [])[:4]:
            if isinstance(nmb, dict) and resolve_proof(nmb.get("proof"), refs, counts_only):
                numbers.append({"proof": _proof_raw(nmb["proof"]), "label": clean_text(nmb.get("label"), 40, blocks=own, context=context)})
        metrics = _metrics(s.get("metrics"), METRICS)
        if (asked == "big_numbers" or (data and refs[data][0] == "kpis")) and not numbers:
            bid = (data or "B1").split(".")[0]
            for m in metrics or ["responses", "rating", "positive"]:
                if resolve_proof({"ref": f"{bid}.kpis", "item": m}, refs, counts_only):
                    numbers.append({"proof": {"ref": f"{bid}.kpis", "item": m}, "label": ""})
        slide["numbers"] = numbers[:4]
        quotes = []
        for q in (s.get("quotes") or [])[:4]:
            text = q.get("text") if isinstance(q, dict) else q
            if not isinstance(text, str) or not _quote_ok(text, [x[0] for x in sources]):
                removed += 1
                continue
            who = next(((w, t, bid) for src, w, t, bid in sources if _norm(text) in src), ("", None, None))
            quotes.append({"text": _cut(text, 240), "who": who[0], "tone": who[1], "block": who[2]})
        slide["quotes"] = quotes
        slide["statement"] = clean_text(s.get("statement") or s.get("text"), 300, blocks=own, context=context)
        why = []
        for w in (s.get("why") or [])[:3]:
            if resolve_proof(w, refs, counts_only):
                why.append(_proof_raw(w))
            elif isinstance(w, str) and clean_text(w, 60, blocks=own, context=context):
                why.append({"text": clean_text(w, 60, blocks=own, context=context)})
        slide["why"] = why
        steps = []
        for st in (s.get("steps") or [])[:6]:
            st = {"headline": st} if isinstance(st, str) else st
            if not isinstance(st, dict):
                continue
            head = clean_text(st.get("headline") or st.get("action") or st.get("text"), 90, blocks=own, context=context)
            head = head[:1].upper() + head[1:]
            if head:
                proof = st.get("proof") if resolve_proof(st.get("proof"), refs, counts_only) else None
                steps.append({"headline": head, "detail": clean_text(st.get("detail"), 140, blocks=own, context=context),
                              **{k: _cut(st.get(k), 30) for k in ("owner", "priority", "measure") if isinstance(st.get(k), str) and st.get(k).strip()},
                              "proof": _proof_raw(proof) if proof else None})
        slide["steps"] = steps
        if asked == "cover":
            slide["stats"] = _metrics(s.get("stats"), ("responses", "rating", "positive"))
            slide["headline"] = clean_text(s.get("headline") or s.get("title") or s.get("kicker"), 110, title=True)
            slide["kicker"] = ""
            slide["subtitle"] = clean_text(s.get("subtitle"), 140, blocks=own, context=context)
        # an action slide's points are its steps (recommendations need no proof)
        if asked == "actions" and not steps:
            slide["steps"] = [{"headline": x["headline"], "detail": x["detail"], "proof": x["proof"]} for x in pts][:6]
        elif dropped and not slide["points"] and not data and not slide["statement"] and len(dropped) == 1:
            slide["statement"] = dropped[0]["headline"]  # one unproven sentence: a statement, never a bare box
        if dropped and asked not in ("actions", "statement"):
            removed += sum(1 for x in dropped if x["_had_proof"])
        slide = _arrange(slide, refs, request, counts_only, standard)
        if slide is None:
            continue
        if not slide["kicker"] and not slide["headline"]:
            slide["headline"] = "Consumer feedback"
        if not slide["headline"]:
            slide["headline"], slide["kicker"] = slide["kicker"], ""
        slide["title"] = slide["kicker"] or slide["headline"]
        for x in slide["points"]:
            x.pop("_proof", None)
            x.pop("_had_proof", None)
        slides.append(slide)
    fixed = bool(re.search(r"\b\d+\s*(?:-\s*)?slides?\b|\bslides? \d", request or "", re.I)) or bool(max_slides)
    if not standard and not fixed and _wants(request, r"(?:compar|versus\b|vs\b)") and "compare.table" in refs and \
            not any((s.get("data") or "").startswith("compare.") for s in slides):
        rows = _row_names(refs["compare.table"])
        rated = [(r, x["label"]) for x in refs["compare.table"][1] for r in [_kpi_of(x)[1]] if r is not None]
        top = max(rated, default=None)
        slides.insert(1 if slides and slides[0]["layout"] == "cover" else 0, {
            "layout": "comparison" if len(rows) <= 4 else "table", "kicker": "Comparison",
            "headline": f"{top[1]} is rated highest of {len(rows)}" if top else "",
            "data": "compare.table", "rows": [], "points": [], "numbers": [], "quotes": [], "statement": "", "why": [],
            "steps": [], "title": "Comparison"})
        warnings.append("The request asks for a comparison: a comparison slide from the data was added.")
    slides = _vary(slides, refs)
    if max_slides:
        slides = slides[:max_slides]
    # Only what the request actually asked for (models sometimes list things nobody asked about)
    asked_words = _words(request)
    lacking = list(raw.get("unavailable") or [])
    for t in not_available:  # said on a slide: listed instead (unless the data has it, e.g. the cost comparison)
        if not (with_cost and re.search(r"\bcost", t, re.I)):
            lacking.append(re.sub(r"[\s:–-]*(?:" + NOT_AVAILABLE.pattern + ")", "", t, flags=re.I).strip(" .:–-") or t)
    unavailable = [_cut(u, 160) for u in dict.fromkeys(x for x in lacking if isinstance(x, str))
                   if u.strip() and (standard or _words(u) & asked_words)][:8]
    if removed:
        warnings.append(f"{removed} statement(s) or quote(s) the surveys don't support were left out.")
    if corrected:
        warnings.append(f"{corrected} count(s) were corrected to the surveys' own numbers.")
    if unavailable:
        warnings.append("Not in the survey data: " + "; ".join(unavailable[:3]) + ("…" if len(unavailable) > 3 else ""))
    if not slides:
        raise ValueError("No slide of the request could be supported by the survey data.")
    title = _cut(raw.get("title"), 110)
    if title and unsupported_number(title, titles_ok):
        title = ""
    # A request that fixes the number of slides gets no extra slide: what's missing goes in the speaker notes
    return {"v": 2, "title": title, "slides": slides, "unavailable": unavailable, "counts_only": counts_only,
            "unavailable_slide": bool(unavailable) and not fixed}, warnings


SHAPED = ("recipe_changes", "breakdown", "compare_table", "compare_rating")  # data that has its own layout


def _infer_data(s: dict, asked: str, refs: dict, counts_only: bool) -> tuple:
    """(data id, names cited) for a slide whose "data" is empty or not an id: the recipe changes, breakdown or
    comparison most of its proofs cite, else the one its layout, title and rows name. (None, []) otherwise."""
    proofs = [p.get("proof") for p in list(s.get("points") or []) + list(s.get("numbers") or []) if isinstance(p, dict)]
    cited = [x for x in (resolve_proof(p, refs, counts_only) for p in proofs) if x]
    shaped = [x for x in cited if refs[x["ref"]][0] in SHAPED]
    if shaped and len(shaped) * 2 >= len(proofs) and len({x["ref"] for x in shaped}) == 1:
        return shaped[0]["ref"], [x["name"] for x in shaped]
    if cited or asked in ("cover", "divider", "quotes", "statement", "actions"):
        return None, []
    text = _norm(" ".join(str(s.get(k) or "") for k in ("kicker", "title", "headline")))
    rows = {_norm(r) for r in s.get("rows") or [] if isinstance(r, str)}
    if (asked == "comparison" or re.search(r"\bcompar", text)) and "compare.table" in refs:
        return "compare.table", []
    kinds = {"before_after": ("recipe_changes",), "breakdown": ("breakdown",)}.get(asked) or \
        (("recipe_changes",) if re.search(r"\brecipe", text) else ())
    cands = [r for r in refs if refs[r][0] in kinds and _row_names(refs[r])]

    def score(r):
        named = refs[r][0] == "breakdown" and _norm(refs[r][2]).rstrip("s") in text
        return len(rows & {_norm(n) for n in _row_names(refs[r])}), named

    best = max(cands, key=score, default=None)
    if best and (len(cands) == 1 or any(score(best))):
        return best, []
    return None, []


def _arrange(slide: dict, refs: dict, request: str, counts_only: bool, standard: bool) -> Optional[dict]:
    """The layout that fits the content (the AI only suggests one):
    1 key figure -> big number · 2–6 items -> cards · more -> chart or table · 1 sentence -> statement ·
    before / after values -> before -> after · products / surveys side by side -> comparison."""
    data, asked = slide.get("data"), slide["layout"]
    kind = refs[data][0] if data else None
    points = slide["points"]
    rows = slide.get("rows") or (_row_names(refs[data]) if data else [])

    def done(layout):
        slide["layout"] = layout
        return slide

    if asked in ("cover", "divider"):
        return done(asked)
    if kind == "recipe_changes":
        return done("before_after")
    if kind in ("compare_rating", "compare_table"):
        return done("comparison" if len(rows) <= 4 and not (asked == "table" and _wants(request, "table")) else "table")
    if kind == "breakdown":
        if len(rows) == 1:
            slide["numbers"] = [{"proof": {"ref": data, "item": rows[0]}, "label": ""}]
            return done("big_numbers")
        return done("table" if asked == "table" and _wants(request, "table") else "breakdown")
    if slide["numbers"]:
        if len(slide["numbers"]) <= 4:
            return done("big_numbers")
        slide["points"] = [{"headline": n.get("label") or "", "detail": "", "proof": n["proof"]} for n in slide["numbers"]][:6]
        return done("cards")
    if asked == "quotes" and slide["quotes"]:
        return done("quotes")
    if kind in CHARTABLE:
        if asked == "table" and _wants(request, "table"):
            return done("table")
        live = [r for r in rows if kind in ("question", "likes", "concerns")
                and ((resolve_proof({"ref": data, "item": r}, refs, counts_only) or {}).get("numbers") or {0.0}) - {0.0}]
        if len(live) == 1:  # one figure: a big number
            slide["numbers"] = [{"proof": {"ref": data, "item": live[0]}, "label": ""}]
            return done("big_numbers")
        cards = _card_rows(refs[data], rows)
        chart = not 2 <= len(cards) <= 6 or (asked == "chart" and (standard or _wants(request, "chart|graph")))
        if not chart:
            slide["rows"] = cards
        return done("chart" if chart else "cards")
    if len(slide["steps"]) == 1 and not any(slide["steps"][0].get(k) for k in ("owner", "priority", "measure")):
        st = slide["steps"][0]
        slide["statement"], slide["why"], slide["steps"] = st["headline"], [st["proof"]] if st.get("proof") else [], []
        return done("statement")
    if slide["steps"] or asked == "actions":
        return done("actions") if slide["steps"] else None
    if points:
        if len(points) == 1 and not slide["statement"]:
            p = points[0]
            proof = resolve_proof(p["proof"], refs, counts_only)
            if proof and proof.get("value") and len(str(proof["value"])) <= 14 and len(p["headline"].split()) <= 6:
                slide["numbers"] = [{"proof": p["proof"], "label": p["headline"]}]
                return done("big_numbers")
            slide["statement"], slide["why"] = p["headline"], [p["proof"]]
            slide["points"] = []
            return done("statement")
        return done("cards" if len(points) <= 6 else "table")
    if slide["quotes"]:
        return done("quotes")
    if slide["statement"]:
        return done("statement")
    if slide.get("headline") and asked == "statement":
        slide["statement"] = slide["headline"]
        return done("statement")
    return None  # nothing left that the data supports


def _card_rows(entry, rows) -> list:
    """The rows that can be cards: named, with at least one consumer, and not a numeric scale."""
    kind, *rest = entry
    if kind == "question":
        dist = rest[1].get("distribution") or {}
        if all(re.fullmatch(r"\s*\d+(\.\d+)?\s*", str(k)) for k in dist):
            return []
        return [r for r in rows if dist.get(r)]
    if kind in ("likes", "concerns"):
        return list(rows)
    return []


def _vary(slides: list, refs: dict) -> list:
    """No two consecutive slides in the same layout when the content allows another one."""
    for prev, s in zip(slides, slides[1:]):
        if s["layout"] != prev["layout"]:
            continue
        kind = refs[s["data"]][0] if s.get("data") else None
        rows = s.get("rows") or (_row_names(refs[s["data"]]) if s.get("data") else [])
        if s["layout"] == "cards" and kind in CHARTABLE and len(rows) >= 2:
            s["layout"] = "chart"
        elif s["layout"] == "chart" and kind == "question" and len(_card_rows(refs[s["data"]], rows)) > 6:
            s["layout"] = "table"
        elif s["layout"] == "chart" and kind in ("likes", "concerns", "question") and 2 <= len(_card_rows(refs[s["data"]], rows)) <= 4:
            s["rows"], s["layout"] = _card_rows(refs[s["data"]], rows), "cards"
        elif s["layout"] == "big_numbers" and len(s["numbers"]) >= 2:
            s["points"] = [{"headline": n.get("label") or "", "detail": "", "proof": n["proof"]} for n in s["numbers"]]
            s["numbers"], s["layout"] = [], "cards"
        elif s["layout"] == "big_numbers" and len(s["numbers"]) == 1:  # one figure: the data's own sentence
            pr = resolve_proof(s["numbers"][0]["proof"], refs)
            if pr and pr.get("note"):
                question = refs[pr["ref"]][0] == "question" and pr.get("item")
                s["statement"] = f"{pr['value']} consumers answered “{pr['name']}”" if question else \
                    re.sub(r"\s*\([^()]*\)$", "", pr["note"])
                s["why"], s["numbers"], s["layout"] = [s["numbers"][0]["proof"]], [], "statement"
    return slides


# ---------------------------------------------------------------- the standard deck (no request)

def standard_outline(plan: dict, blocks: list, pack: dict, refs: dict) -> tuple:
    """The standard deck as an outline, drawn by the same layouts as a request: cover, (comparison),
    then per product: executive summary, what consumers like, what holds it back, key questions,
    breakdowns, quotes, recipe changes and next steps. Sections the data doesn't have are left out;
    max_slides keeps the most important ones."""
    from app.services.custom_reports import DIMENSIONS, _actions, _concerns, _likes

    sec = set(plan.get("sections") or [])
    focus = plan.get("focus")
    many = len(blocks) > 1
    slides = []  # (priority, slide); lower is kept first when max_slides cuts; order = list order
    names = list(dict.fromkeys(b["product"].name for b in blocks))
    slides.append((0, {"layout": "cover", "title": plan["title"], "subtitle": " · ".join([", ".join(names[:4])] + [b["label"].split(" · ", 1)[-1] for b in blocks[:1] if " · " in b["label"]]),
                       "stats": ["responses", "rating", "positive"]}))
    if many and ("comparison" in sec or "kpis" in sec) and "compare.table" in refs:
        ranked = sorted(blocks, key=lambda b: -((b["stats"] or {}).get("overall_rating") or 0))
        slides.append((1, {"layout": "comparison", "kicker": "Comparison", "data": "compare.table",
                           "headline": f"{ranked[0]['label']} is rated highest of {len(blocks)}"}))
    for pb, b in zip(pack["blocks"], blocks):
        bid, name = pb["id"], b["product"].name
        nar = b.get("narrative") or {}
        n = pb["responses"]
        section = []
        if "kpis" in sec or "summary" in sec:
            pos = pb["sentiment"].get("positive", 0)
            first = re.split(r"(?<=[.!?])\s+", str(nar.get("conclusion") or "").strip())[0]
            headline = (first if 10 <= len(first) <= 150 else "") or f"{pos} of {n} consumers are positive about {name}"
            section.append((2, {"layout": "big_numbers", "kicker": "Executive summary", "headline": headline, "data": f"{bid}.kpis",
                                "metrics": ["responses", "rating", "positive"]}))
        likes, concerns = _likes(b, 4), _concerns(b, 4)
        if "likes" in sec and focus != "negative" and likes:
            section.append((3 if focus == "positive" else 4, {
                "layout": "cards", "kicker": "What consumers like", "data": f"{bid}.likes", "rows": [x[0] for x in likes],
                "headline": f"{likes[0][0]} is what consumers like most about {name}"}))
        if "concerns" in sec and focus != "positive" and concerns:
            section.append((3 if focus == "negative" else 4, {
                "layout": "cards", "kicker": "What holds it back", "data": f"{bid}.concerns", "rows": [x[0] for x in concerns],
                "headline": f"{concerns[0][0]} is the main concern for {name}"}))
        if "questions" in sec:
            for q in [q for q in pb["questions"] if q.get("results")][:3]:
                top = max(q["results"], key=q["results"].get)
                section.append((8, {"layout": "chart", "kicker": f"Question Q{q['number']}", "data": q["id"],
                                    "headline": _cut(q["question"], 140),
                                    "points": [{"headline": f"“{_cut(top, 40)}” is the most common answer",
                                                "detail": "Chosen by more consumers than any other answer",
                                                "proof": {"ref": q["id"], "item": top}}]
                                    + ([{"headline": f"Average answer: {q['average']:.1f}", "detail": q.get("type") and
                                         f"Across all {q['answered']} consumers who answered" or "",
                                         "proof": {"ref": q["id"], "item": ""}}] if q.get("average") is not None else [])}))
        if "breakdowns" in sec:
            for dim in plan.get("breakdowns") or []:
                key = f"{bid}.by.{dim}"
                groups = [g for g in (pb["breakdowns"].get(key) or {}).get("groups") or [] if g.get("avg_rating") is not None]
                if len(groups) < 2:
                    continue
                best = max(groups, key=lambda g: g["avg_rating"])
                worst = min(groups, key=lambda g: g["avg_rating"])
                section.append((7, {"layout": "breakdown", "kicker": f"By {DIMENSIONS[dim].lower()}", "data": key,
                                    "headline": f"{best['group']} rates {name} highest",
                                    "points": [{"headline": f"{best['group']} is the most positive", "detail": "The highest average rating",
                                                "proof": {"ref": key, "item": best["group"]}},
                                               {"headline": f"{worst['group']} needs attention", "detail": "The lowest average rating",
                                                "proof": {"ref": key, "item": worst["group"]}}]}))
        quotes = [w for a in pb["aspects"] for w in a["customer_words"][:1]][:3] or [x["summary"] for x in pb["survey_summaries"][:3]]
        if quotes and ("likes" in sec or "concerns" in sec or "summary" in sec):
            section.append((6, {"layout": "quotes", "kicker": "In their words", "headline": f"What consumers said about {name}",
                                "quotes": quotes[:3]}))
        if "recipe_recommendations" in sec and pb.get("recipe_changes"):
            k = len(pb["recipe_changes"]["changes"])
            section.append((5, {"layout": "before_after", "kicker": "Recipe changes", "data": f"{bid}.recipe_changes",
                                "headline": f"{k} recipe change{'s' if k != 1 else ''} to test, from the consumer report"}))
        if "recommendations" in sec:
            acts = [re.sub(r"\bcustomers\b", "consumers", a) for a in _actions(b)[:4]]
            if acts:
                section.append((5, {"layout": "actions", "kicker": "Next steps", "headline": f"What to do next for {name}",
                                    "steps": [{"headline": a} for a in acts]}))
        if many and section:
            section.insert(0, (9, {"layout": "divider", "kicker": "Product", "headline": name, "subtitle": b["label"]}))
        slides += section
    limit = plan.get("max_slides")
    if not limit and len(slides) <= 8:
        slides = [x for x in slides if x[1]["layout"] != "divider"]  # dividers only in long decks
    order = sorted(range(len(slides)), key=lambda i: (slides[i][0], i))
    keep = set(order[:limit]) if limit else set(order)
    raw = {"title": plan["title"], "slides": [s for i, (_, s) in enumerate(slides) if i in keep]}
    return check_outline(raw, pack, refs, "", None, standard=True)


# ---------------------------------------------------------------- drawing

def _money(v) -> str:
    """A cost in the applicable currency's code (Master > Currency), e.g. GHS 1,234.50."""
    if v is None:
        return "–"
    return money_text(v)


def _signed(v) -> str:
    if v is None:
        return "–"
    return "no change" if v == 0 else ("+" if v > 0 else "−") + _money(abs(v))


def _upgrade(outline: dict) -> dict:
    """An outline saved before the layout library (title / bullets / kpis / text …) in today's form."""
    if outline.get("v") == 2:
        return outline
    slides = []
    for s in outline.get("slides") or []:
        layout = _layout_of(s.get("layout"))
        slides.append({"layout": "statement" if layout == "cards" and not s.get("data") and len(s.get("bullets") or []) <= 1 else layout,
                       "kicker": s.get("title") or "", "headline": s.get("subtitle") or s.get("title") or "",
                       "title": s.get("title") or "", "data": s.get("data"), "rows": s.get("rows"),
                       "points": [{"headline": b, "detail": "", "proof": None} for b in s.get("bullets") or []],
                       "numbers": [{"proof": {"ref": s["data"], "item": m}, "label": ""} for m in (s.get("metrics") or [])] if s.get("data") else [],
                       "quotes": [{"text": q, "who": "", "tone": None} for q in s.get("quotes") or []],
                       "statement": s.get("text") or ((s.get("bullets") or [""])[0] if not s.get("data") else ""),
                       "why": [], "steps": [], "stats": s.get("stats") or [], "legacy": True})
    return {**outline, "v": 2, "slides": slides}


def render_outline(plan: dict, blocks: list, outline: dict, refs: dict) -> bytes:
    from app.services.custom_reports import DIMENSIONS, _kpi
    from app.services.pptx_design import ACCENTS, AMBER, MIX, NAVY, NEG, POS, SKY, Deck

    outline = _upgrade(outline)
    title = outline.get("title") or plan["title"]
    deck = Deck(footer=title)
    counts_only = bool(outline.get("counts_only"))
    total = sum(_kpi(b)[0] for b in blocks)
    rated = [(b, _kpi(b)) for b in blocks if _kpi(b)[1] is not None]
    avg = round(sum(k[1] * k[0] for _, k in rated) / max(1, sum(k[0] for _, k in rated)), 1) if rated else None
    positive, mixed, negative = (sum(_kpi(b)[i] for b in blocks) for i in (2, 3, 4))
    names = ", ".join(dict.fromkeys(b["product"].name for b in blocks))
    content_no = 0

    def proof(p):
        return resolve_proof(p, refs, counts_only) if p else None

    def shown_numbers(ref, rows):
        got = _shown(refs[ref], rows) if ref else None
        out = set(got[0]) if got else set()
        kind = refs[ref][0] if ref else None
        if kind in ("rating_distribution", "sentiment", "breakdown", "compare_rating", "compare_table") and ref:
            entry = refs[ref]
            if kind == "rating_distribution":
                _numbers_in(list(((entry[1]["stats"] or {}).get("rating_distribution") or {}).values()), out)
            elif kind == "sentiment":
                _numbers_in(list(_kpi(entry[1])[2:]), out)
            elif kind == "breakdown":
                _numbers_in([round(g.get("avg_rating"), 1) for g in entry[3] if g.get("avg_rating") is not None], out)
            else:
                _numbers_in([round(_kpi(x)[1], 1) for x in entry[1] if _kpi(x)[1] is not None], out)
        return out

    def takeaway_cards(points, ref, rows):
        """Takeaways that add to the chart / table: never one that repeats a value it shows."""
        shown = shown_numbers(ref, rows)
        out = []
        for p in points:
            pr = proof(p.get("proof"))
            if not pr and not p.get("legacy"):
                continue
            text_nums = set()
            _numbers_in(f"{p.get('headline')} {p.get('detail')}", text_nums)
            if text_nums & shown:
                continue
            same = pr and pr["ref"] == ref
            chip = (pr["source"] if same else pr["chip"]) if pr else ""
            out.append({"headline": p.get("headline"), "detail": p.get("detail"), "chip": chip, "tone": pr["tone"] if pr else None})
        return out[:3]

    def data_cards(spec, ref):
        """2–6 rows of the data as cards (a 2-row table becomes two cards): each row with its proof and, as
        its detail, what the request's points say about it or the consumers' own words."""
        kind, *rest = refs[ref]
        rows = spec.get("rows") or _row_names(refs[ref])
        said = {}
        for p in spec.get("points") or []:
            pr = proof(p.get("proof"))
            if pr and pr["ref"] == ref:
                said[pr["name"]] = p
        cards = []
        for name in rows[:6]:
            pr = proof({"ref": ref, "item": name})
            if not pr or not (pr["numbers"] - {0.0}):
                continue
            p = said.get(name) or {}
            detail = p.get("detail") or ""
            if not detail and kind in ("likes", "concerns"):
                a = next((a for a in (rest[0]["stats"] or {}).get("aspects") or [] if a["name"] == name), {})
                words = (a.get("evidence") or [""])[0]
                detail = f"“{_cut(words, 110)}”" if words else ""
            cards.append({"headline": p.get("headline") or name, "detail": detail, "chip": pr["chip"], "tone": pr["tone"]})
        others = [p for p in spec.get("points") or [] if p not in said.values()]
        for p in others:
            pr = proof(p.get("proof"))
            # a praise card on a complaints slide (or a complaint on a likes slide) contradicts the slide
            if pr and kind in ("likes", "concerns") and pr["tone"] == ("neg" if kind == "likes" else "pos"):
                continue
            if pr and len(cards) < 6:
                cards.append({"headline": p["headline"], "detail": p.get("detail"), "chip": pr["chip"], "tone": pr["tone"]})
        return cards

    def chart(spec, ref, accent):
        kind, *rest = refs[ref]
        rows = spec.get("rows")

        def keep(items, name=lambda r: r[0]):
            if not rows:
                return items
            order = {k: i for i, k in enumerate(rows)}
            return sorted((r for r in items if name(r) in order), key=lambda r: order[name(r)])

        def draw(x, y, w, h):
            if kind == "rating_distribution":
                dist = (rest[0]["stats"] or {}).get("rating_distribution") or {}
                keys = sorted(dist, key=lambda k: float(k))
                n = _kpi(rest[0])[0]
                deck.bar_chart(s, x, y, w, h, [f"{k}★" for k in keys], [dist[k] for k in keys],
                               colors=[NEG if float(k) <= 2 else (MIX if float(k) < 4 else POS) for k in keys],
                               labels=[_count_text(dist[k], n, counts_only) for k in keys])
            elif kind == "sentiment":
                n, _, pos, mix, neg = _kpi(rest[0])
                deck.stacked_bar(s, x, y, w, h, [rest[0]["label"]], {"▲ Positive": [pos], "● Mixed": [mix], "▼ Negative": [neg]},
                                 [POS, MIX, NEG])
            elif kind in ("likes", "concerns"):
                from app.services.custom_reports import _concerns, _likes

                b = rest[0]
                items = keep(_likes(b, 14) if kind == "likes" else _concerns(b, 14))[:8]
                n = _kpi(b)[0]
                deck.bar_chart(s, x, y, w, h, [r[0] for r in items], [r[1] for r in items], horizontal=True,
                               color=POS if kind == "likes" else NEG, labels=[_count_text(r[1], n, counts_only) for r in items])
            elif kind == "question":
                q = rest[1]
                n = q.get("answered") or sum(q["distribution"].values())
                items = keep(list(q["distribution"].items()), lambda r: str(r[0]))[:8]
                scale = all(re.fullmatch(r"\s*\d+(\.\d+)?\s*", str(k)) for k, _ in items)
                if scale:
                    items.sort(key=lambda r: float(r[0]))
                top = max((v for _, v in items), default=0)
                deck.bar_chart(s, x, y, w, h, [k for k, _ in items], [v for _, v in items], horizontal=not scale,
                               colors=[AMBER if v == top else accent for _, v in items],
                               labels=[_count_text(v, n, counts_only) for _, v in items])
            elif kind == "breakdown":
                groups = keep(sorted(rest[2], key=lambda g: -(g.get("responses") or 0)), lambda g: str(g.get("group")))[:8]
                best = max((g.get("avg_rating") or 0 for g in groups), default=0)
                deck.bar_chart(s, x, y, w, h, [g.get("group") for g in groups], [g.get("avg_rating") for g in groups],
                               horizontal=True, max_value=5.4, number_format="0.0",
                               colors=[AMBER if (g.get("avg_rating") or 0) == best else SKY for g in groups])
            elif kind == "compare_rating":
                ranked = keep(sorted(rest[0], key=lambda b: -(_kpi(b)[1] or 0)), lambda b: b["label"])[:8]
                deck.bar_chart(s, x, y, w, h, [b["label"] for b in ranked], [_kpi(b)[1] for b in ranked], horizontal=True,
                               max_value=5.4, number_format="0.0", colors=[AMBER if i == 0 else accent for i in range(len(ranked))])
        return draw

    def data_table(spec, ref):
        kind, *rest = refs[ref]
        rows = spec.get("rows")

        def keep(items, name=lambda r: r[0]):
            if not rows:
                return items
            order = {k: i for i, k in enumerate(rows)}
            return sorted((r for r in items if name(r) in order), key=lambda r: order[name(r)])

        if kind in ("likes", "concerns"):
            from app.services.custom_reports import _concerns, _likes

            b = rest[0]
            n = _kpi(b)[0]
            items = keep(_likes(b, 14) if kind == "likes" else _concerns(b, 14))
            return ["Aspect", "Consumers"], [[r[0], _count_text(r[1], n, counts_only)] for r in items], set()
        if kind == "question":
            q = rest[1]
            n = q.get("answered") or sum(q["distribution"].values())
            items = keep(list(q["distribution"].items()), lambda r: str(r[0]))
            top = max((v for _, v in items), default=None)
            return (["Answer", "Consumers"], [[str(k), _count_text(v, n, counts_only)] for k, v in items],
                    {i for i, (_, v) in enumerate(items) if v == top})
        if kind == "breakdown":
            dim, groups = rest[1], keep(sorted(rest[2], key=lambda g: -(g.get("responses") or 0)), lambda g: str(g.get("group")))
            best = max((g.get("avg_rating") or 0 for g in groups), default=None)
            return ([DIMENSIONS[dim], "Consumers", "Avg rating", "Positive", "Negative"],
                    [[g.get("group"), g.get("responses"), f"{g['avg_rating']:.1f}" if g.get("avg_rating") is not None else "–",
                      _count_text(g.get("positive") or 0, g.get("responses") or 0, counts_only),
                      _count_text(g.get("negative") or 0, g.get("responses") or 0, counts_only)] for g in groups],
                    {i for i, g in enumerate(groups) if (g.get("avg_rating") or 0) == best})
        if kind in ("compare_rating", "compare_table"):
            ranked = keep(sorted(rest[0], key=lambda b: -(_kpi(b)[1] or 0)), lambda b: b["label"])
            return (["Product / survey", "Consumers", "Rating", "Positive"],
                    [[b["label"], _kpi(b)[0], f"{_kpi(b)[1]:.1f}" if _kpi(b)[1] is not None else "–",
                      _count_text(_kpi(b)[2], _kpi(b)[0], counts_only)] for b in ranked], {0})
        if kind == "rating_distribution":
            dist = (rest[0]["stats"] or {}).get("rating_distribution") or {}
            n = _kpi(rest[0])[0]
            return ["Rating", "Consumers"], [[f"{k}★", _count_text(dist[k], n, counts_only)] for k in sorted(dist, key=float)], set()
        if kind == "sentiment":
            n, _, pos, mix, neg = _kpi(rest[0])
            return ["Feedback", "Consumers"], [["▲ Positive", _count_text(pos, n, counts_only)], ["● Mixed", _count_text(mix, n, counts_only)],
                                               ["▼ Negative", _count_text(neg, n, counts_only)]], set()
        return None

    def block_of(spec):
        ref = spec.get("data")
        if ref and isinstance(refs[ref][1], dict):
            return refs[ref][1]
        for p in (spec.get("points") or []) + [{"proof": n["proof"]} for n in spec.get("numbers") or []] + \
                [{"proof": w} for w in spec.get("why") or []] + list(spec.get("steps") or []):
            pr = proof(p.get("proof"))
            if pr and pr.get("block"):
                return pr["block"]
        said = {q.get("block") for q in spec.get("quotes") or []} - {None}
        if len(said) == 1 and re.fullmatch(r"B\d+", next(iter(said))) and int(next(iter(said))[1:]) <= len(blocks):
            return blocks[int(next(iter(said))[1:]) - 1]  # all the quotes come from one product / survey
        return blocks[0] if len(blocks) == 1 else None

    for spec in outline["slides"]:
        layout, ref = spec["layout"], spec.get("data")
        notes = [x for x in (spec.get("kicker"), spec.get("headline")) if x]
        if layout == "cover":
            stat = {"responses": ("consumers", str(total)), "rating": ("average rating", f"{avg:.1f} / 5" if avg is not None else "–"),
                    "positive": ("positive", _count_text(positive, total, counts_only) if total else "–"),
                    "mixed": ("mixed", _count_text(mixed, total, counts_only)),
                    "negative": ("negative", _count_text(negative, total, counts_only))}
            surveys = sorted({r.number for b in blocks for r in b.get("rounds") or []})
            sub = spec.get("subtitle") or " · ".join(x for x in (names, f"Survey {', '.join(map(str, surveys))}" if surveys else "") if x)
            s = deck.cover(spec.get("headline") or spec.get("kicker") or title, sub,
                           [(v, k) for k, v in (stat[m] for m in spec.get("stats") or [] if m in stat)])
            deck.notes(s, "\n".join(notes + [f"{total} consumers · {names}"]))
            continue
        if layout == "divider":
            s = deck.divider(spec.get("kicker") or "Section", spec.get("headline") or "", spec.get("subtitle") or "")
            deck.notes(s, "\n".join(notes))
            continue
        accent = ACCENTS[content_no % len(ACCENTS)]
        content_no += 1
        b = block_of(spec)
        n = _kpi(b)[0] if b else total
        tag = f"Directional · n = {n}" if n and n < SMALL_SAMPLE else ""
        source = f"{b['label']} · {n} consumers" if b else (f"{len(blocks)} products / surveys · {total} consumers" if blocks else "")
        ver = _version(b) if b else None
        if ref and refs[ref][0] == "recipe_changes" and ver:
            source += f" · recipe v{ver}"
        s = deck.frame(spec.get("kicker") or "", spec.get("headline") or "", accent, b["label"] if b and len(blocks) > 1 else "",
                       tag, source)
        notes.append(f"Source: {source}" + (f" · data {ref}" if ref else ""))
        if layout == "big_numbers":
            items = []
            for x in spec.get("numbers") or []:
                pr = proof(x["proof"])
                if pr:
                    items.append({"value": pr["value"], "label": x.get("label") or pr["name"],
                                  "chip": pr["source"] if str(pr["value"]) in pr["chip"] else pr["chip"], "tone": pr["tone"]})
                    notes.append(f"• {pr['note']}")
            deck.big_numbers(s, items, accent)
        elif layout == "cards":
            cards = data_cards(spec, ref) if ref and refs[ref][0] in CHARTABLE else []
            if not cards:
                for p in spec.get("points") or []:
                    pr = proof(p.get("proof"))
                    if pr or p.get("legacy") or spec.get("legacy"):
                        cards.append({"headline": p.get("headline"), "detail": p.get("detail"), "chip": pr["chip"] if pr else "",
                                      "tone": pr["tone"] if pr else None})
                        if pr:
                            notes.append(f"• {p.get('headline')}: {pr['note']}")
            if len(cards) == 1:
                deck.statement(s, cards[0]["headline"], [(cards[0]["chip"], cards[0]["tone"])] if cards[0]["chip"] else [], accent)
            else:
                deck.point_cards(s, cards, accent)
        elif layout in ("chart", "breakdown"):
            deck.chart_takeaways(s, chart(spec, ref, accent), takeaway_cards(spec.get("points") or [], ref, spec.get("rows")), accent)
        elif layout == "before_after":
            rc = refs[ref][2]
            rows = spec.get("rows")
            changes = [c for c in rc["changes"] if not rows or c.get("ingredient") in rows]
            cost = rc.get("cost")
            items = []
            for c in changes:
                arrow = {"increase": "▲ Increase", "decrease": "▼ Decrease", "no change": "● No change"}.get(c.get("direction") or "", "")
                items.append({"name": c.get("ingredient") or _cut(c.get("change"), 40), "before": c.get("current") or "–",
                              "after": c.get("recommended") or "–", "direction": arrow[2:] if arrow else "",
                              "detail": c.get("reason") or "", "chip": " · ".join(x for x in (f"Recipe v{ver}" if ver else "Recipe", c.get("step")) if x)})
                notes.append(f"• {c.get('ingredient')}: {c.get('change')} — {c.get('reason') or ''}")
            strip = []
            if cost:
                strip = [("Batch cost", f"{_money(cost['batch_cost_before'])} → {_money(cost['batch_cost_after'])}", _signed(cost.get("batch_cost_change"))),
                         ("Cost per kg", f"{_money(cost['cost_per_kg_before'])} → {_money(cost['cost_per_kg_after'])}", _signed(cost.get("cost_per_kg_change")))]
                notes.append("Cost comparison: " + "; ".join(f"{a} {b} ({c})" for a, b, c in strip))
            deck.before_after(s, items, strip, accent)
        elif layout == "comparison":
            entry = refs[ref]
            ranked = sorted(entry[1], key=lambda x: -(_kpi(x)[1] or 0))
            if spec.get("rows"):
                ranked = [x for x in ranked if x["label"] in spec["rows"]]
            cols = []
            for i, x in enumerate(ranked[:4]):
                nn, rating, pos, mix, neg = _kpi(x)
                cols.append({"name": x["label"], "value": f"{rating:.1f}" if rating is not None else "–", "value_label": "average rating out of 5",
                             "leader": i == 0 and len(ranked) > 1, "lead_label": "Highest rated",
                             "metrics": [("Consumers", str(nn)), ("▲ Positive", _count_text(pos, nn, counts_only)),
                                         ("▼ Negative", _count_text(neg, nn, counts_only))]})
            deck.comparison(s, cols, accent)
        elif layout == "table":
            got = data_table(spec, ref) if ref else None
            if got:
                headers, rows, highlight = got
                deck.table(s, 0.6, 2.1, 12.13, headers, rows, highlight=highlight)
            else:
                rows = []
                for p in spec.get("points") or []:
                    pr = proof(p.get("proof"))
                    rows.append([p.get("headline"), p.get("detail") or "", pr["chip"] if pr else ""])
                deck.table(s, 0.6, 2.1, 12.13, ["Point", "Detail", "Proof"], rows, col_w=[3.6, 5.6, 2.93])
        elif layout == "quotes":
            deck.quotes(s, [{"text": q["text"], "who": q.get("who") or "", "tone": q.get("tone"),
                             "tone_label": {"pos": "Positive", "neg": "Concern", "mix": "Mixed", "neu": "Suggestion"}.get(q.get("tone"), "Consumer")}
                            for q in spec.get("quotes") or []], accent)
            notes += [f"“{q['text']}” — {q.get('who') or ''}" for q in spec.get("quotes") or []]
        elif layout == "statement":
            why = []
            for w in spec.get("why") or []:
                pr = proof(w) if not w.get("text") else None
                if pr:
                    why.append((pr["chip"], pr["tone"]))
                    notes.append(f"• {pr['note']}")
                elif w.get("text"):
                    why.append((w["text"], None))
            if not why and n:
                why = [(f"Based on {n} consumers" + (" · directional" if n < SMALL_SAMPLE else ""), None)]
            deck.statement(s, spec.get("statement") or spec.get("headline"), why, accent)
        elif layout == "actions":
            steps = []
            for st in spec.get("steps") or []:
                pr = proof(st.get("proof"))
                steps.append({**{k: st.get(k) for k in ("headline", "detail", "owner", "priority", "measure")}, "chip": pr["chip"] if pr else ""})
            deck.action_plan(s, steps, accent)
            notes += [f"{i}. {st.get('headline')} {st.get('detail') or ''}" for i, st in enumerate(steps, 1)]
        for p in spec.get("points") or []:
            if p.get("detail") or p.get("headline"):
                notes.append(f"- {p.get('headline')}: {p.get('detail') or ''}")
        deck.notes(s, "\n".join(dict.fromkeys(notes)))
    if outline.get("unavailable"):
        if outline.get("unavailable_slide", True):
            s = deck.frame("Note", "Not in the survey data", NAVY, "", "", "the request")
            deck.unavailable(s, outline["unavailable"])
            deck.notes(s, "Asked for in the request, but the surveys don't contain it:\n" + "\n".join(outline["unavailable"]))
        else:
            last = deck.prs.slides[len(deck.prs.slides) - 1]
            text = last.notes_slide.notes_text_frame.text if last.has_notes_slide else ""
            deck.notes(last, (text + "\n\n" if text else "") + "Not in the survey data: " + "; ".join(outline["unavailable"]))
    buf = io.BytesIO()
    deck.save(buf)
    return buf.getvalue()
