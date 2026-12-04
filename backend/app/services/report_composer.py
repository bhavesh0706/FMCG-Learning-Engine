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

Outline (JSON from the AI):
  {"title": "...", "slides": [{"layout": "title|bullets|chart|table|kpis|quotes|text",
     "title": "...", "subtitle": "...", "bullets": ["..."], "data": "<data id>", "text": "...",
     "quotes": ["exact customer words"]}], "unavailable": ["what the request asked but the data lacks"]}
"""

from __future__ import annotations

import io
import json
import re
from typing import Optional

LAYOUTS = ("title", "bullets", "chart", "table", "kpis", "quotes", "text")
MAX_SLIDES = 30
COUNT_WORDS = r"(?:%|percent|per cent|of \d|out of|customers?|consumers?|respondents?|people|surveys?|responses?|stars?|/\s*5)"


def _norm(text) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(text or "").lower()).strip()


def _cut(text, n) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


# ---------------------------------------------------------------- data pack

def _recipe(db, product, rounds) -> Optional[dict]:
    from app.database.models import RecipeVersion
    from app.services.recipe_tools import batch_amount

    version = rounds[-1].recipe_version if rounds else None
    row = (db.query(RecipeVersion).filter(RecipeVersion.product_id == product.id, RecipeVersion.version == version).first()
           if version else None)
    recipe = (row.recipe if row else None) or (product.recipe or {})
    if not recipe:
        return None
    return {
        "version": version,
        "batch": " ".join(str(x) for x in (batch_amount(recipe), recipe.get("batch_size")) if x),
        "ingredients": [f"{i.get('name')} {i.get('quantity') or ''} {i.get('unit') or ''}".strip()
                        for i in (recipe.get("ingredients") or [])[:20] if (i.get("name") or "").strip()],
    }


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
            "responses": count, "average_rating": s.get("overall_rating"),
            "sentiment": {k: sent.get(k, 0) for k in ("positive", "mixed", "negative", "neutral")},
            "rating_distribution": s.get("rating_distribution") or {},
            "aspects": [{"name": a["name"], "customers": a.get("customers"), "positive": a.get("positive"),
                         "negative": a.get("negative"), "avg_rating": a.get("avg_rating"),
                         "customer_words": [_cut(e, 160) for e in (a.get("evidence") or [])[:2]]} for a in aspects[:14]],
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
        }
        refs[f"{bid}.kpis"] = ("kpis", b)
        refs[f"{bid}.rating_distribution"] = ("rating_distribution", b)
        refs[f"{bid}.sentiment"] = ("sentiment", b)
        if any(a.get("positive") for a in aspects):
            refs[f"{bid}.likes"] = ("likes", b)
        if any(a.get("negative") for a in aspects):
            refs[f"{bid}.concerns"] = ("concerns", b)
        for q in s.get("questions") or []:
            entry = {"id": f"{bid}.q{q['question_id']}", "question": _cut(q.get("question"), 160), "type": q.get("type"),
                     "answered": q.get("answered")}
            if q.get("distribution"):
                entry["results"] = q["distribution"]
                refs[entry["id"]] = ("question", b, q)
            if q.get("average") is not None:
                entry["average"] = q["average"]
            if q.get("text_answers"):
                entry["answers"] = [_cut(t, 140) for t in q["text_answers"][:8]]
            block["questions"].append(entry)
        for dim, label in DIMENSIONS.items():
            groups = [g for g in ((s.get("breakdowns") or {}).get(dim) or []) if g.get("group") != "Not given"]
            if groups:
                block["breakdowns"][f"{bid}.by.{dim}"] = {
                    "dimension": label,
                    "groups": [{"group": g.get("group"), "responses": g.get("responses"), "avg_rating": g.get("avg_rating"),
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
    return f"""You write the slides of a PowerPoint about consumer feedback.

THE PERSON'S REQUEST (this decides the subject, scope, structure, order, slide titles, number of slides and level of detail):
<<<
{request}
>>>
{limit}

DATA (the ONLY source you may use; it comes from the real surveys):
{json.dumps(pack, ensure_ascii=False)}

Rules:
1. Follow the request exactly: cover the topics it asks for, in the order it asks, with the slides it asks for.
   Don't add a generic "likes / concerns / actions" structure unless the request asks for it.
2. Use only facts from DATA. Never invent customers, quotes, numbers, percentages, ratings, trends or conclusions.
   Any number you write must be in DATA (you may turn a count into a % of that block's responses).
3. When the request asks for a chart, graph or table, use layout "chart" or "table" and set "data" to one id from
   DATA.charts_and_tables (e.g. "B1.rating_distribution", "B1.likes",
   "B1.concerns", "B1.q12", "B1.by.city", "compare.rating"); the numbers are drawn from the data, not from you.
4. Quotes: copy customers' words exactly from customer_words, answers or survey_summaries.
5. Only if the request itself asks for something DATA doesn't contain (e.g. sales, prices, competitors, a period with
   no surveys), don't make it up: put a short line for it in "unavailable". Don't list things the request didn't ask for.
6. Recommendations must follow from the data (e.g. the consolidated report's actions or the concerns customers raised).

Answer ONLY with JSON:
{{"title": "deck title", "slides": [{{"layout": "title|bullets|chart|table|kpis|quotes|text", "title": "...",
"subtitle": "...", "bullets": ["..."], "data": "<id from charts_and_tables, for chart/table/kpis>",
"text": "...", "quotes": ["..."]}}], "unavailable": ["..."]}}"""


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


def allowed_numbers(pack: dict, request: str) -> set:
    """Every number the data supports: the data's own numbers and each count as a % of its block."""
    out = set()
    _numbers_in(pack, out)
    _numbers_in(request, out)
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


def unsupported_number(text: str, allowed: set) -> Optional[str]:
    """The first count, percentage or rating in the text that the data doesn't contain."""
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
    tail = re.sub(r"^b\d+[ ._:-]*", "", data, flags=re.I).strip(" .").replace(" ", "_")
    if len(blocks) == 1:
        for cand in (f"{blocks[0]}.{tail}", f"{blocks[0]}.by.{tail}", f"{blocks[0]}.{tail.replace('by_', 'by.')}"):
            if cand in refs:
                return cand
    return None


def check_outline(raw: dict, pack: dict, refs: dict, request: str, max_slides: Optional[int] = None) -> tuple:
    """(clean outline, warnings): only what the data supports."""
    warnings = []
    allowed = allowed_numbers(pack, request)
    sources = [_norm(w) for b in pack.get("blocks", []) for a in b.get("aspects", []) for w in a.get("customer_words", [])]
    sources += [_norm(x.get("summary")) for b in pack.get("blocks", []) for x in b.get("survey_summaries", [])]
    sources += [_norm(t) for b in pack.get("blocks", []) for q in b.get("questions", []) for t in q.get("answers", [])]
    removed = 0
    pack_text = json.dumps(pack, ensure_ascii=False)

    def clean_text(t, limit, title=False):
        nonlocal removed
        t = _cut(t, limit)
        bad = unsupported_number(t, allowed) if t else None
        if bad or (t and not title and external_claim(t, pack_text)):
            removed += 1
            return ""
        return t

    slides = []
    for s in (raw.get("slides") or [])[:MAX_SLIDES]:
        if not isinstance(s, dict):
            continue
        layout = s.get("layout") if s.get("layout") in LAYOUTS else "bullets"
        title = clean_text(s.get("title"), 90, title=True) or ""
        slide = {"layout": layout, "title": title, "subtitle": clean_text(s.get("subtitle"), 140)}
        data = resolve_ref(s.get("data"), refs)
        if data and layout not in ("chart", "table", "kpis"):
            layout = slide["layout"] = "chart"  # a data id on a text slide: show it
        if layout in ("chart", "table", "kpis"):
            if data not in refs:
                if s.get("data"):
                    warnings.append(f"A slide asked for data that doesn't exist (“{_cut(s.get('data'), 40)}”), so it shows text only.")
                layout = slide["layout"] = "bullets"
            else:
                slide["data"] = data
        slide["bullets"] = [t for t in (clean_text(b, 170) for b in (s.get("bullets") or [])[:8] if isinstance(b, str)) if t]
        slide["text"] = clean_text(s.get("text"), 420)
        quotes = [q for q in (s.get("quotes") or []) if isinstance(q, str)]
        kept = [_cut(q, 200) for q in quotes if _quote_ok(q, sources)]
        if len(kept) < len(quotes):
            removed += len(quotes) - len(kept)
        slide["quotes"] = kept[:5]
        if layout == "quotes" and not kept:
            layout = slide["layout"] = "bullets"
        empty = not (slide["bullets"] or slide["text"] or slide["quotes"] or slide.get("data"))
        if layout not in ("title",) and empty:
            continue  # nothing left that the data supports
        if not slide["title"]:
            slide["title"] = "Consumer feedback"
        slides.append(slide)
    if max_slides:
        slides = slides[:max_slides]
    # Only what the request actually asked for (models sometimes list things nobody asked about)
    asked = _words(request)
    unavailable = [_cut(u, 160) for u in (raw.get("unavailable") or [])
                   if isinstance(u, str) and u.strip() and _words(u) & asked][:8]
    if removed:
        warnings.append(f"{removed} statement(s) or quote(s) the surveys don't support were left out.")
    if unavailable:
        warnings.append("Not in the survey data: " + "; ".join(unavailable[:3]) + ("…" if len(unavailable) > 3 else ""))
    if not slides:
        raise ValueError("No slide of the request could be supported by the survey data.")
    title = _cut(raw.get("title"), 110)
    if title and unsupported_number(title, allowed):
        title = ""
    return {"title": title, "slides": slides, "unavailable": unavailable}, warnings


# ---------------------------------------------------------------- drawing

def render_outline(plan: dict, blocks: list, outline: dict, refs: dict) -> bytes:
    from app.services.custom_reports import DIMENSIONS, _concerns, _kpi, _likes
    from app.services.pptx_design import GOLD, MIX, NAVY, NEG, POS, SKY, Deck, pct, stars

    title = outline.get("title") or plan["title"]
    deck = Deck(footer=title)
    total = sum(_kpi(b)[0] for b in blocks)
    rated = [(b, _kpi(b)) for b in blocks if _kpi(b)[1] is not None]
    avg = round(sum(k[1] * k[0] for _, k in rated) / max(1, sum(k[0] for _, k in rated)), 1) if rated else None
    positive = sum(_kpi(b)[2] for b in blocks)
    names = ", ".join(dict.fromkeys(b["product"].name for b in blocks))

    def chip(ref):
        entry = refs.get(ref)
        b = entry[1] if entry and not isinstance(entry[1], list) else None
        return f"{b['label']}" if b else ""

    def bullet_list(s, items, x=0.6, y=1.95, w=12.15):
        for i, t in enumerate(items[:6]):
            y += deck.numbered(s, x, y, w, i + 1, t) + 0.1
            if y > 6.5:
                break

    def draw_data(s, ref, x, y, w, h):
        kind, *rest = refs[ref]
        if kind == "rating_distribution":
            dist = (rest[0]["stats"] or {}).get("rating_distribution") or {}
            keys = sorted(dist, key=lambda k: float(k))
            deck.bar_chart(s, x, y, w, h, [f"{k}★" for k in keys], [dist[k] for k in keys], number_format="0",
                           colors=[NEG if float(k) <= 2 else (MIX if float(k) < 4 else POS) for k in keys])
        elif kind == "sentiment":
            n, _, pos, mix, neg = _kpi(rest[0])
            deck.donut(s, x, y, min(w, 4.5), h, ["Positive", "Mixed", "Negative"], [pos, mix, neg], [POS, MIX, NEG])
        elif kind in ("likes", "concerns"):
            b = rest[0]
            rows = _likes(b, 7) if kind == "likes" else _concerns(b, 7)
            deck.bar_chart(s, x, y, w, h, [r[0] for r in rows], [r[1] for r in rows], horizontal=True, number_format="0",
                           color=POS if kind == "likes" else NEG)
        elif kind == "question":
            q = rest[1]
            items = list(q["distribution"].items())[:8]
            deck.bar_chart(s, x, y, w, h, [k for k, _ in items], [v for _, v in items], horizontal=True, number_format="0",
                           colors=[GOLD if v == max(z for _, z in items) else NAVY for _, v in items])
        elif kind == "breakdown":
            groups = sorted(rest[2], key=lambda g: -(g.get("responses") or 0))[:8]
            deck.bar_chart(s, x, y, w, h, [g.get("group") for g in groups], [g.get("avg_rating") for g in groups],
                           horizontal=True, max_value=5.4, color=SKY)
        elif kind == "compare_rating":
            ranked = sorted(rest[0], key=lambda b: -(_kpi(b)[1] or 0))[:8]
            deck.bar_chart(s, x, y, w, h, [b["label"] for b in ranked], [_kpi(b)[1] for b in ranked], horizontal=True,
                           max_value=5.4, colors=[GOLD if i == 0 else NAVY for i in range(len(ranked))])
        elif kind == "kpis":
            b = rest[0]
            n, rating, pos, mix, neg = _kpi(b)
            cw = (w - 0.45) / 4
            deck.kpi(s, x, y, cw, 1.35, str(n), "Surveys", NAVY, "customers heard")
            deck.kpi(s, x + (cw + 0.15), y, cw, 1.35, f"{rating if rating is not None else '–'}", "Average rating", GOLD,
                     f"{stars(rating)}  out of 5" if rating is not None else "")
            deck.kpi(s, x + 2 * (cw + 0.15), y, cw, 1.35, pct(pos, n), "Positive", POS, f"{pos} of {n} customers")
            deck.kpi(s, x + 3 * (cw + 0.15), y, cw, 1.35, pct(neg, n), "Negative", NEG, f"{neg} of {n} customers")
        else:
            table_data(s, ref, x, y, w)

    def table_data(s, ref, x, y, w):
        kind, *rest = refs[ref]
        if kind == "breakdown":
            dim, groups = rest[1], rest[2]
            deck.table(s, x, y, w, [DIMENSIONS[dim], "Surveys", "Avg rating", "Positive", "Negative"],
                       [[str(g.get("group"))[:28], g.get("responses"), g.get("avg_rating"), g.get("positive"), g.get("negative")]
                        for g in sorted(groups, key=lambda g: -(g.get("responses") or 0))], max_rows=10)
        elif kind == "question":
            q = rest[1]
            n = q.get("answered") or sum(q["distribution"].values())
            deck.table(s, x, y, w, ["Answer", "Customers", "Share"],
                       [[str(k)[:40], v, pct(v, n)] for k, v in q["distribution"].items()], max_rows=10)
        elif kind in ("likes", "concerns"):
            b = rest[0]
            rows = _likes(b, 8) if kind == "likes" else _concerns(b, 8)
            n = _kpi(b)[0]
            deck.table(s, x, y, w, ["Aspect", "Customers", "Share"], [[r[0][:40], r[1], pct(r[1], n)] for r in rows], max_rows=10)
        elif kind in ("compare_rating", "compare_table"):
            ranked = sorted(rest[0], key=lambda b: -(_kpi(b)[1] or 0))
            deck.table(s, x, y, w, ["Product / survey", "Responses", "Rating", "Positive"],
                       [[b["label"][:40], _kpi(b)[0], _kpi(b)[1], pct(_kpi(b)[2], _kpi(b)[0])] for b in ranked], max_rows=10)
        else:
            draw_data(s, ref, x, y, w, 4.6)

    for spec in outline["slides"]:
        layout, ref = spec["layout"], spec.get("data")
        if layout == "title":
            deck.cover(spec["title"], spec.get("subtitle") or names,
                       [("surveys analysed", str(total)), ("average rating", f"{avg if avg is not None else '–'} / 5"),
                        ("positive customers", pct(positive, total))])
            continue
        s = deck.slide(spec.get("kicker") or "", spec["title"], spec.get("subtitle") or "", chip(ref) if ref else "")
        side = spec["bullets"] or ([spec["text"]] if spec["text"] else [])
        if layout in ("chart", "table", "kpis") and ref:
            if layout == "kpis":
                draw_data(s, ref, 0.6, 1.95, 12.15, 1.35)
                if side:
                    bullet_list(s, side, y=3.6)
            elif side:  # the data on the left, the slide's points on the right
                if layout == "chart":
                    draw_data(s, ref, 0.5, 1.95, 7.6, 4.8)
                else:
                    table_data(s, ref, 0.6, 2.0, 7.4)
                deck.callout(s, 8.4, 2.0, 4.35, 4.7, "What it shows", "\n".join(f"• {t}" for t in side[:5])[:600])
            elif layout == "chart":
                draw_data(s, ref, 0.5, 1.95, 12.3, 4.85)
            else:
                table_data(s, ref, 0.6, 2.0, 12.15)
        elif layout == "quotes":
            y = 1.95
            for q in spec["quotes"][:5]:
                deck.callout(s, 0.6, y, 12.15, 0.9, "Customer", f"“{q}”")
                y += 1.0
            if spec["bullets"] and y < 6.0:
                bullet_list(s, spec["bullets"][:2], y=y)
        elif layout == "text":
            deck.callout(s, 0.6, 2.0, 12.15, 4.6, "Summary", spec["text"] or "\n".join(spec["bullets"]))
        else:
            bullet_list(s, side)
    if outline.get("unavailable"):
        s = deck.slide("Note", "Not in the survey data", "Asked for in the request, but the surveys don't contain it")
        y = 1.95
        for t in outline["unavailable"][:6]:
            y += deck.numbered(s, 0.6, y, 12.15, "–", t) + 0.1
    buf = io.BytesIO()
    deck.save(buf)
    return buf.getvalue()
