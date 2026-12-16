import { useEffect, useId, useMemo, useRef, useState } from "react";
import { lettersOnly } from "../services/text";
import { getCategories, getProducts, getProductQuestions, reverseGeocode } from "../services/feedbackApi";
import { CATALOG_CHANGED, DATA_CHANGED } from "../services/appEvents";
import { getSession } from "../services/auth";
import { myActionPlans } from "../services/orgApi";
import { AssignedToYou } from "./RoleTodo";
import { dayLabel } from "../services/surveyDates";
import { getMasters } from "../services/nextApi";
import { fillArray, lovChildren, lovMatch, lovValues, masterOptions, onLovLoaded } from "../services/lov";
import { API_BASE_URL } from "../config";
import { captureFix, describeFix, fixFields, isPlaceholder, keepFix, keptFix, placeholderFor } from "../services/gps";
import Select from "./Select";
import { confirmDialog } from "./ConfirmDialog";
import { QuestionMic, QuestionMicMessage, useVoiceAnswers, VoiceAnswersBar } from "./VoiceAnswers";

/*
  Field survey, steps 1-3: Product -> Respondent -> Questions.
  Step 4 (the customer's audio/video feedback) happens on the Analyze page.

  Nothing is saved here. "Continue to feedback" hands the completed survey to
  App.jsx (onReady), which saves it only when the analysis starts. Until then
  every detail can still be edited.

  Props:
    onReady(draft)   the completed survey; App.jsx opens the Analyze page
    locked           true once the survey has been saved: details are read-only
    initialContext   { categoryId, productId, usagePeriod, surveyLocation, coords }
                     to start the next respondent for the same product
*/

const STEPS = ["Product", "Respondent", "Questions"]; // the GPS is taken on its own and shown on the feedback step

// "Recipe v2 · Round 2": the version of the product being tested right now.
// Products with several versions in fieldwork: "2 versions" (the survey person picks one).
export function versionLabel(product) {
  const versions = product?.survey_versions || [];
  if (versions.length > 1) return `${versions.length} versions`;
  const r = product?.live_round;
  if (!r) return "";
  return [r.recipe_version ? `Recipe v${r.recipe_version}` : null, `Survey ${r.number}`].filter(Boolean).join(" · ");
}

// "How long have you been consuming / using <product>?" (the stored codes are unchanged)
const USAGE_PERIODS = [
  { value: "last_week", label: "Less than 7 days" },
  { value: "last_month", label: "For the past 1 month" },
  { value: "last_3_months", label: "For the last 3 months" },
  { value: "more_than_3_months", label: "For more than 3 months" },
];

// "consuming" for food and drink, "using" for everything else (shampoo, soap, detergent ...).
// The category name decides first, then the product name; unclear = "using".
const EDIBLE = /\b(food|beverage|drink|dairy|milk|cereal|snack|confection|chocolate|juice|tea|coffee|water|biscuit|bakery|bread|jelly|jam|sauce|spice|masala|ghee|butter|cheese|curd|yogh?urt|lassi|noodle|pasta|granola|flakes|oats|candy|nutrition|edible|ice ?cream|frozen|rice|atta|flour|dal|honey|pickle|sweets?)/i;
const NON_EDIBLE = /\b(soap|shampoo|detergent|lotion|cosmetic|personal care|home care|cleaner|cleaning|toothpaste|deodorant|perfume|fragrance|hair|skin|laundry|dishwash|tissue|diaper|sanitary|repellent|polish|insecticide|household|beauty|make ?up)/i;
export function usageVerb(productName, categoryName) {
  if (EDIBLE.test(categoryName || "")) return "consuming";
  if (NON_EDIBLE.test(`${productName || ""} ${categoryName || ""}`)) return "using";
  return EDIBLE.test(productName || "") ? "consuming" : "using";
}

const GENDERS = ["Male", "Female", "Other", "Prefer not to say"];
// From the database lists (LOV USAGE_PERIOD, GENDER) once loaded; the values above are the fallback.
onLovLoaded(() => {
  fillArray(USAGE_PERIODS, "USAGE_PERIOD", (v) => ({ value: v.code, label: v.label }));
  fillArray(GENDERS, "GENDER", (v) => v.label);
});


const EXECUTIVE_KEY = "fmcg.survey.executiveName";

const EMPTY_RESPONDENT = {
  name: "", mobile: "", address: "", gender: "", age: "", location: "", consent: false,
  // Next update: country, respondent type, occupation and class (from the master lists)
  country: "India", respondent_type: "", occupation: "", sec_class: "",
  // Country -> State -> City from the LOV lists (CustomerPlace below)
  state: "", city: "",
};

/* Multiple choice: tick any number of options; the answer is "A | B". */
// "Other (please specify)": the answer is saved as "Other: <the respondent's words>".
const isOther = (v) => /^other(:|$)/i.test(String(v || "").trim());
const otherWords = (v) => String(v || "").trim().replace(/^other:?/i, "").trim();
// "|" separates multiple-choice answers, so it can't be part of the written words.
const otherValue = (words) => `Other: ${String(words || "").replace(/\|/g, " ")}`;
// An answer counts once it has something, and an "Other" in it has its words written.
const answerFilled = (v) => {
  const s = String(v ?? "").trim();
  return Boolean(s) && s.split("|").every((p) => !isOther(p) || otherWords(p));
};

function OtherInput({ label, value, onChange }) {
  return (
    <input className="input other-answer" autoFocus aria-label={`${label}: other answer`} maxLength={200}
      placeholder="Please specify" value={otherWords(value)} onChange={(e) => onChange(otherValue(e.target.value))} />
  );
}

function MultiChoice({ label, options, value, onChange, allowOther = false }) {
  const parts = String(value || "").split("|").map((v) => v.trim()).filter(Boolean);
  const picked = parts.filter((p) => !allowOther || !isOther(p));
  const other = allowOther ? parts.find(isOther) : undefined;
  const join = (list, o) => [...options.filter((x) => list.includes(x)), ...(o !== undefined ? [o] : [])].join(" | ");
  const toggle = (o) => {
    const next = picked.includes(o) ? picked.filter((p) => p !== o) : [...picked, o];
    onChange(join(next, other));
  };
  return (
    <>
      <div className="choice-group is-compact" role="group" aria-label={label}>
        {options.map((o) => (
          <button key={o} type="button" className={`choice${picked.includes(o) ? " is-on" : ""}`} aria-pressed={picked.includes(o)} onClick={() => toggle(o)}>
            {picked.includes(o) ? "✓ " : ""}{o}
          </button>
        ))}
        {allowOther && (
          <button type="button" className={`choice${other !== undefined ? " is-on" : ""}`} aria-pressed={other !== undefined}
            onClick={() => onChange(join(picked, other !== undefined ? undefined : "Other:"))}>
            {other !== undefined ? "✓ " : ""}Other
          </button>
        )}
      </div>
      {other !== undefined && <OtherInput label={label} value={other} onChange={(v) => onChange(join(picked, v))} />}
    </>
  );
}

const errorText = (err, fallback) => {
  const d = err?.response?.data?.detail;
  if (typeof d === "string") return d;
  if (d && typeof d === "object" && typeof d.message === "string") return d.message; // e.g. a recipe locked by a collecting survey
  if (Array.isArray(d) && d[0]?.msg) return String(d[0].msg).replace(/^Value error, /, "");
  return err?.message || fallback;
};

// The API may return { categories: [...] }, a plain array, or an axios response.
const listFrom = (data, key) => {
  if (Array.isArray(data)) return data;
  if (Array.isArray(data?.[key])) return data[key];
  if (Array.isArray(data?.data?.[key])) return data.data[key];
  if (Array.isArray(data?.data)) return data.data;
  return [];
};

const readExecutive = () => {
  try {
    return localStorage.getItem(EXECUTIVE_KEY) || "";
  } catch {
    return "";
  }
};

const rememberExecutive = (name) => {
  try {
    localStorage.setItem(EXECUTIVE_KEY, name);
  } catch {
    /* storage unavailable: nothing to remember */
  }
};

/* ---------- Small form helpers (labels are linked to their inputs) ---------- */

function Field({ label, required, hint, children, wide }) {
  const id = useId();
  return (
    <div className={`field${wide ? " is-wide" : ""}`}>
      <label htmlFor={id}>
        {label}
        {required && <span className="req" aria-hidden="true"> *</span>}
      </label>
      {children(id)}
      {hint && <p className="field-hint">{hint}</p>}
    </div>
  );
}

// The consumer group of a survey (stored as "external" / "internal")
const AUDIENCE_LABEL = { external: "External consumer", internal: "Internal (staff, family)" };

/* Product step: the chosen product (name and product code) and the project it is surveyed for,
   matched by the recipe version being tested: project, survey plan, the person's share and dates. */
function ProjectDetailsBox({ product, version, round, plans = [], surveyPerson = false }) {
  const mine = plans.filter((p) => String(p.product_id) === String(product.id));
  const plan = mine.find((p) => version != null && Number(p.recipe_version) === Number(version)) || (version == null ? mine[0] : null) || null;
  const v = plan?.recipe_version ?? version;
  const left = plan?.my_target ? Math.max(0, plan.my_target - (plan.my_done || 0)) : null;
  const rows = [
    ["Product", <>{product.name}{product.sku ? <span className="pd-code">{product.sku}</span> : null}</>],
    ["Recipe", v != null ? `Recipe v${v}${round ? ` · Survey ${round}` : plan?.round ? ` · Survey ${plan.round}` : ""}` : "—"],
  ];
  if (plan?.project) rows.push(["Project", `${plan.project.code} · ${plan.project.name}`]);
  if (plan) {
    rows.push(["Survey plan", plan.plan_name]);
    if (plan.my_target) rows.push(["Your responses", `${plan.my_done || 0} of ${plan.my_target} taken · ${left} to go`]);
    rows.push(["Cities", plan.cities?.length ? plan.cities.join(", ") : "Any city"]);
    if (plan.due_date || plan.end_date) rows.push(["Until", dayLabel(plan.due_date || plan.end_date)]);
  }
  return (
    <section className="project-details-box" aria-labelledby="pd-title">
      <h3 id="pd-title">Project details</h3>
      <dl className="pd-grid">
        {/* Shown as "PRODUCT : Ghana Breezer BRZ-0987-GHN": the label dark, its value lighter */}
        {rows.map(([label, value]) => <div key={label}><dt>{label}<span aria-hidden="true"> :</span></dt><dd>{value}</dd></div>)}
      </dl>
      {surveyPerson && !plan && (
        <p className="muted small pd-none">No project of this recipe is assigned to you: ask your Admin before surveying it.</p>
      )}
    </section>
  );
}

/* The customer's place: Country -> State -> City from the LOV lists COUNTRY / STATE / CITY
   (each list inside the previous one), then the current location, which the address
   lookup (GPS + geocoder) can fill in together with the country, state and city.
   A country without states in the list (added by an admin) gets free-text fields. */
const OTHER_CITY = "__other_city__";

function CustomerPlace({ respondent, setRespondent, onLocated }) {
  const countries = lovValues("COUNTRY") || [];
  const country = lovMatch(countries, respondent.country);
  const states = lovChildren("STATE", country?.id);
  const state = lovMatch(states, respondent.state);
  const cities = lovChildren("CITY", state?.id);
  const [gps, setGps] = useState({ status: "idle", message: "" });
  // "Other city": a city that isn't in the state's list, typed by hand (or found by the lookup).
  const [otherCity, setOtherCity] = useState(false);
  const cityInList = lovMatch(cities, respondent.city);
  const typingCity = cities.length > 0 && (otherCity || Boolean(respondent.city && !cityInList));
  const set = (patch) => setRespondent((r) => ({ ...r, ...patch }));

  // "Use current location": the GPS (on a device that has one) works without internet;
  // the address lookup needs the server. Offline, the position is kept with the survey
  // and the place is filled in from it once back online (only what is still empty).
  const pendingFix = useRef(null);

  const fillFrom = async (found, onlyEmpty = false) => {
    setGps({ status: "resolving", message: "" });
    try {
      const place = (await reverseGeocode(found.latitude, found.longitude)) || {};
      const c = lovMatch(lovValues("COUNTRY") || [], place.country);
      const stateList = lovChildren("STATE", c?.id);
      const st = lovMatch(stateList, place.state);
      // The lookup gives several names (city, town, district ...): the first one in the state's city list.
      const cityList = lovChildren("CITY", st?.id);
      const ci = [place.city, ...(place.places || [])].map((n) => lovMatch(cityList, n)).find(Boolean) || null;
      const where = {
        country: c?.label || place.country || "",
        // A country with a state list: only a value of the list; otherwise the looked-up name.
        state: st?.label || (stateList.length ? "" : place.state || ""),
        // Not in the list: keep the looked-up name (shown as "Other city"), so the city is never lost.
        city: ci?.label || place.city || "",
      };
      const area = place.locality || place.label || "";
      // Chosen or typed by hand while offline: kept.
      setRespondent((r) => ({
        ...r,
        ...(onlyEmpty && r.state && r.city ? {} : where),
        ...(onlyEmpty && (r.location || "").trim() && !isPlaceholder(r.location) ? {} : { location: area }),
      }));
      pendingFix.current = null;
      setOtherCity(false);
      const missing = st && !ci && place.city
        ? ` "${place.city}" isn't in the city list of ${st.label}, so it's filled in as typed. Pick a listed city if one fits, or ask an admin to add it.`
        : c && !st && place.state ? ` Choose the state.` : "";
      // OpenStreetMap knows no town at this spot: the city came from the district's name.
      const fromDistrict = ci && ["state_district", "county"].includes(place.city_from)
        ? ` The city was taken from the district (${place.city}): check it with the customer.`
        : "";
      setGps({ status: missing ? "warn" : "idle", message: `Found: ${place.label || "your location"}.${missing}${fromDistrict}` });
      onLocated?.(found, place);
    } catch (err) {
      setGps({ status: "warn", message: err?.response?.data?.detail || "Couldn't find the address right now (the GPS position is kept). Choose the place and type the area." });
    }
  };

  const locate = async () => {
    setGps({ status: "locating", message: "" });
    let found;
    try {
      found = await captureFix(); // { latitude, longitude, accuracy, captured_at, source }
    } catch (err) {
      setGps({ status: "error", message: `${err.message}`.replace("type the location", "choose the place by hand") });
      return;
    }
    if (navigator.onLine === false) {
      onLocated?.(found, null); // the survey keeps the position (offline too)
      pendingFix.current = found;
      // No address offline: the position is the area for now (replaced when back online,
      // or by the server when the survey is saved).
      setRespondent((r) => ((r.location || "").trim() && !isPlaceholder(r.location) ? r : { ...r, location: placeholderFor(found) }));
      setGps({
        status: "warn",
        message: `Offline: the GPS position (${describeFix(found)}) is used as the area. It becomes the area's name when you're back online. Choose the state and city if they're empty.`,
      });
      return;
    }
    await fillFrom(found);
  };

  // Back online with a position taken offline: fill in the place from it.
  useEffect(() => {
    const onOnline = () => {
      if (pendingFix.current) fillFrom(pendingFix.current, true);
    };
    window.addEventListener("online", onOnline);
    return () => window.removeEventListener("online", onOnline);
  });

  const select = (id, value, options, onChange, what) => (
    <Select id={id} className="input" value={value} onChange={(e) => onChange(e.target.value)}>
      <option value="">{`Choose ${what}`}</option>
      {options.map((o) => <option key={o.id} value={o.label}>{o.label}</option>)}
    </Select>
  );
  const text = (id, value, onChange, placeholder) => (
    <input id={id} className="input" value={value} placeholder={placeholder} onChange={(e) => onChange(e.target.value)} />
  );
  const busy = gps.status === "locating" || gps.status === "resolving";

  // Captured automatically: the country, state and city come from the device's location; the
  // survey person only checks them (Change opens the lists, also used when capture fails).
  const [manual, setManual] = useState(false);
  const autoTried = useRef(false);
  useEffect(() => {
    if (!autoTried.current && !(respondent.city || "").trim() && !(respondent.location || "").trim()) {
      autoTried.current = true;
      locate();
    }
  }); // eslint-disable-line react-hooks/exhaustive-deps
  const placed = (respondent.country && respondent.state && respondent.city) || isPlaceholder(respondent.location);
  if (placed && !manual) {
    return (
      <div className="field is-wide">
        <span className="field-label">From this device's location</span>
        <div className="place-summary">
          <span className="place-pin" aria-hidden="true">📍</span>
          <span className="place-text">
            <strong>{respondent.location && !isPlaceholder(respondent.location) ? `${respondent.location}, ` : ""}{[respondent.city, respondent.state, respondent.country].filter(Boolean).join(", ")
              || "GPS position kept: the address is added when you're back online"}</strong>
          </span>
          <button type="button" className="btn btn-secondary btn-sm" onClick={locate} disabled={busy}>{busy ? "Finding…" : "Update"}</button>
          <button type="button" className="link-btn" onClick={() => setManual(true)}>Change</button>
        </div>
        {gps.message && <span className={`gps-status ${gps.status === "warn" ? "is-warn" : "muted"}`}>{gps.message}</span>}
      </div>
    );
  }

  return (
    <>
      <Field label="Country" required>
        {(id) => countries.length
          ? select(id, country?.label || "", countries, (v) => set({ country: v, state: "", city: "" }), "country")
          : text(id, respondent.country, (v) => set({ country: v }), "e.g. India")}
      </Field>
      <Field label="State" required>
        {(id) => states.length
          ? select(id, state?.label || "", states, (v) => { setOtherCity(false); set({ state: v, city: "" }); }, "state")
          : text(id, respondent.state, (v) => set({ state: v, city: "" }), country ? "Type the state" : "Choose the country first")}
      </Field>
      <Field label="City" required hint={typingCity ? "Not in the city list. An admin can add it in Categories > Master lists." : null}>
        {(id) => !cities.length
          ? text(id, respondent.city, (v) => set({ city: v }), state || !states.length ? "Type the city" : "Choose the state first")
          : typingCity
          ? (
            <div className="gps-row">
              {text(id, respondent.city, (v) => set({ city: v }), "Type the city")}
              <button type="button" className="btn btn-secondary btn-sm" onClick={() => { setOtherCity(false); set({ city: "" }); }}>
                Choose from list
              </button>
            </div>
          )
          : (
            <Select id={id} className="input" value={cityInList?.label || ""}
              onChange={(e) => {
                if (e.target.value === OTHER_CITY) {
                  setOtherCity(true);
                  set({ city: "" });
                } else set({ city: e.target.value });
              }}>
              <option value="">Choose city</option>
              {cities.map((o) => <option key={o.id} value={o.label}>{o.label}</option>)}
              <option value={OTHER_CITY}>Other city (type it)</option>
            </Select>
          )}
      </Field>
      <Field label="Current location (area or locality)" required wide>
        {(id) => (
          <>
            <div className="gps-row">
              <input id={id} className="input" placeholder="e.g. Andheri West, or use the button" value={respondent.location}
                onChange={(e) => set({ location: e.target.value })} />
              <button type="button" className="btn btn-secondary btn-sm" onClick={locate} disabled={busy}>
                {gps.status === "locating" ? "Finding location…" : gps.status === "resolving" ? "Finding the address…" : "Use current location"}
              </button>
            </div>
            <span className={`gps-status ${gps.status === "error" ? "is-error" : gps.status === "warn" ? "is-warn" : "muted"}`} aria-live="polite">
              {gps.message || "Fills in the country, state, city and area from this device's location."}
            </span>
          </>
        )}
      </Field>
    </>
  );
}

function ChoiceGroup({ label, options, value, onChange, compact, allowOther = false }) {
  const other = allowOther && isOther(value);
  return (
    <>
    <div className={`choice-group${compact ? " is-compact" : ""}`} role="radiogroup" aria-label={label}>
      {options.map((opt) => {
        const v = typeof opt === "object" ? opt.value : opt;
        const text = typeof opt === "object" ? opt.label : opt;
        const on = String(value) === String(v);
        return (
          <button
            key={v}
            type="button"
            role="radio"
            aria-checked={on}
            className={`choice${on ? " is-on" : ""}`}
            onClick={() => onChange(String(v))}
          >
            {text}
          </button>
        );
      })}
      {allowOther && (
        <button type="button" role="radio" aria-checked={other} className={`choice${other ? " is-on" : ""}`}
          onClick={() => { if (!other) onChange("Other:"); }}>
          Other
        </button>
      )}
    </div>
    {other && <OtherInput label={label} value={value} onChange={onChange} />}
    </>
  );
}

/* ================================================================
   Workflow
   ================================================================ */

export default function SurveyWorkflow({ onReady, locked = false, initialContext = null, onActivity, active = true }) {
  const [step, setStep] = useState(initialContext?.productId ? 1 : 0);

  // Catalog
  const [categories, setCategories] = useState([]);
  const [products, setProducts] = useState([]);
  const [catalogLoading, setCatalogLoading] = useState(true);
  const [catalogError, setCatalogError] = useState("");
  const [categoryId, setCategoryId] = useState(initialContext?.categoryId ?? "");
  const [productId, setProductId] = useState(initialContext?.productId ?? "");
  // The product version the customer tasted (recipe version), as text; "" = not chosen.
  const [versionChoice, setVersionChoice] = useState(
    initialContext?.recipeVersion != null ? String(initialContext.recipeVersion) : "");
  const [questions, setQuestions] = useState([]);
  const [questionsLoading, setQuestionsLoading] = useState(false);
  // Bumped whenever the catalog changes, so the chosen product's questions reload too.
  const [catalogVersion, setCatalogVersion] = useState(0);
  const [catalogNote, setCatalogNote] = useState("");

  // Respondent and survey context
  const [respondent, setRespondent] = useState(EMPTY_RESPONDENT);
  // The survey is taken where the consumer is, always: the survey location is the consumer's
  // location (area, city, state, country), never typed separately.
  const surveyPlace = { city: respondent.city || "", state: respondent.state || "", country: respondent.country || "" };
  const surveyLocation = !((respondent.location || "").trim() || (respondent.city || "").trim()) ? "" : [respondent.location, respondent.city, respondent.state, respondent.country]
    .map((v) => (v || "").trim()).filter(Boolean)
    .filter((v, i, all) => all.findIndex((x) => x.toLowerCase() === v.toLowerCase()) === i)
    .join(", ");
  // Signed in: the executive is the signed-in person, always (never a name remembered
  // from someone else who used this browser before).
  const signedInName = getSession()?.user?.name || "";
  // Action plans: a survey person surveys only the cities allocated to them (the server checks too)
  const [myPlans, setMyPlans] = useState([]);
  useEffect(() => {
    if (getSession()?.user?.role !== "executive") return;
    myActionPlans().then((r) => setMyPlans(r.plans || [])).catch(() => setMyPlans([]));
  }, []);
  const [executiveName, setExecutiveName] = useState(() => signedInName || readExecutive());
  // On a phone the survey person first sees "Assigned to you" on its own screen; Next (or Take on a
  // project) moves on to choosing the category and product. Wider screens show both together.
  const [isPhone, setIsPhone] = useState(() => typeof window !== "undefined" && window.matchMedia?.("(max-width: 640px)").matches);
  useEffect(() => {
    const mq = window.matchMedia?.("(max-width: 640px)");
    if (!mq) return undefined;
    const on = (e) => setIsPhone(e.matches);
    mq.addEventListener?.("change", on);
    return () => mq.removeEventListener?.("change", on);
  }, []);
  const [assignedDone, setAssignedDone] = useState(Boolean(initialContext?.productId));
  const usagePeriod = initialContext?.usagePeriod ?? ""; // no longer asked (kept for the next-respondent context)
  // Internal (staff, family) or External (real customers) survey
  const [audience, setAudience] = useState(initialContext?.audience ?? "external");
  // Master lists: occupation, class (SEC), respondent type
  const [masters, setMasters] = useState({ occupation: [], sec_class: [], respondent_type: [] });
  useEffect(() => {
    getMasters().then(setMasters).catch(() => {});
  }, []);
  // GPS fix of this survey: { latitude, longitude, accuracy, captured_at, source } (services/gps.js).
  // Kept in this browser until the survey is saved, so a reload or lost connection keeps it.
  const [coords, setCoordsState] = useState(() => initialContext?.coords ?? keptFix());
  const setCoords = (fix) => {
    setCoordsState(fix);
    keepFix(fix);
  };
  const [gpsState, setGpsState] = useState("idle"); // idle | locating | resolving | error
  const [, setGpsMessage] = useState("");

  const [answers, setAnswers] = useState({});
  // Answers filled from a voice recording (shown with a "From Voice" tag until changed by hand).
  const [fromVoice, setFromVoice] = useState(() => new Set());
  const voice = useVoiceAnswers({
    productId,
    // All questions: only fill the ones not answered yet. One question's own mic: replace its answer.
    onAnswers: (found, { questionId }) => {
      const use = found.filter((a) => questionId ? a.question_id === questionId : !answerFilled(answers[a.question_id]));
      if (!use.length) return 0;
      setAnswers((prev) => ({ ...prev, ...Object.fromEntries(use.map((a) => [a.question_id, a.value])) }));
      setFromVoice((prev) => new Set([...prev, ...use.map((a) => a.question_id)]));
      return use.length;
    },
  });
  const [error, setError] = useState("");
  const alertRef = useRef(null);

  const product = useMemo(() => products.find((p) => String(p.id) === String(productId)) || null, [products, productId]);
  const myPlan = myPlans.find((p) => String(p.product_id) === String(productId)) || null;
  // Phone, step 1: "Assigned to you" has its own screen before the category and product
  const phoneAssigned = isPhone && myPlans.length > 0 && !locked;
  const assignedScreen = step === 0 && phoneAssigned && !assignedDone;
  const myCities = myPlan?.cities || [];
  // Occupations of the chosen respondent type (Master lists: an occupation lists its respondent types; none = all)
  const fitsType = (occupation, type) => {
    const o = (masters.occupation || []).find((m) => m.name === occupation);
    return !o || !type || !(o.respondent_types || []).length || o.respondent_types.includes(type);
  };
  const optionsFor = (key) => (key === "occupation"
    ? (masters.occupation || []).filter((m) => fitsType(m.name, respondent.respondent_type))
    : masters[key] || []);
  const planAudience = myPlan?.audience === "internal" || myPlan?.audience === "external" ? myPlan.audience : null;
  useEffect(() => { if (planAudience) setAudience(planAudience); }, [planAudience]);
  // Versions of the chosen product in fieldwork. One: used automatically. Several: the
  // survey person picks (the one collecting now is suggested). None yet: the server
  // files the survey under the product's first round.
  const versions = useMemo(() => product?.survey_versions || [], [product]);
  const autoVersion = versions.length === 1
    ? String(versions[0].version)
    : String(versions.find((v) => v.live)?.version ?? "");
  const versionValue = versions.some((v) => String(v.version) === versionChoice) ? versionChoice : autoVersion;
  const chosenVersion = versions.find((v) => String(v.version) === versionValue) || null;
  const liveForChoice = product?.live_round && (!chosenVersion || product.live_round.recipe_version === chosenVersion.version)
    ? product.live_round : null;
  const categoryProducts = useMemo(
    () => products.filter((p) => String(p.category_id) === String(categoryId)),
    [products, categoryId]
  );
  const answeredCount = questions.filter((q) => answerFilled(answers[q.id])).length;

  // Tell the app whether this form has entries, so starting another survey can ask first.
  const hasEntries =
    !locked && Boolean(respondent.name.trim() || respondent.mobile.trim() || answeredCount > 0 || (step > 0 && productId));
  useEffect(() => {
    onActivity?.(hasEntries);
  }, [hasEntries, onActivity]);

  /* ---------- Errors: shown at the top and focused, so they're never missed ---------- */

  function showError(message) {
    setError(message);
    requestAnimationFrame(() => alertRef.current?.focus());
  }

  /* ---------- Loading ---------- */

  // Latest selection, read by background reloads.
  const selectionRef = useRef({ categoryId, productId, step, locked });
  selectionRef.current = { categoryId, productId, step, locked };

  async function loadCatalog({ silent = false } = {}) {
    if (!silent) setCatalogLoading(true);
    try {
      const [c, p] = await Promise.all([getCategories(), getProducts()]);
      const cats = listFrom(c, "categories");
      const prods = listFrom(p, "products");
      setCategories(cats);
      setProducts(prods);
      setCatalogError("");

      // Keep the selection if it still exists; otherwise clear it and say why.
      const sel = selectionRef.current;
      if (!sel.locked) {
        const catGone = sel.categoryId && !cats.some((x) => String(x.id) === String(sel.categoryId));
        const prodGone = sel.productId && !prods.some((x) => String(x.id) === String(sel.productId));
        if (catGone || prodGone) {
          setProductId("");
          if (catGone) setCategoryId("");
          setStep(0);
          setCatalogNote(
            catGone
              ? "The category you chose was removed from the catalog. Choose another one."
              : "The product you chose was removed from the catalog. Choose another one."
          );
        }
      }
    } catch (err) {
      if (!silent) setCatalogError(errorText(err, "Couldn't reach the server."));
    } finally {
      if (!silent) setCatalogLoading(false);
    }
  }

  useEffect(() => {
    loadCatalog();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Stay in step with the catalog: reload when it changes anywhere in the app,
  // when this page is opened again, and when the browser tab regains focus.
  useEffect(() => {
    if (!active) return undefined;
    const refresh = () => {
      if (document.visibilityState !== "visible") return;
      loadCatalog({ silent: true });
      setCatalogVersion((v) => v + 1);
    };
    refresh(); // just became visible
    const timer = setInterval(refresh, 60000);
    window.addEventListener(CATALOG_CHANGED, refresh);
    window.addEventListener("focus", refresh);
    document.addEventListener("visibilitychange", refresh);
    return () => {
      clearInterval(timer);
      window.removeEventListener(CATALOG_CHANGED, refresh);
      window.removeEventListener("focus", refresh);
      document.removeEventListener("visibilitychange", refresh);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [active]);

  // Changes made while this page is hidden: catch up when it is shown.
  useEffect(() => {
    const mark = () => setCatalogVersion((v) => v + 1);
    window.addEventListener(DATA_CHANGED, mark);
    return () => window.removeEventListener(DATA_CHANGED, mark);
  }, []);

  useEffect(() => {
    let alive = true;
    if (!productId) {
      setQuestions([]);
      return undefined;
    }
    if (locked) return undefined; // already saved: keep exactly what was answered
    setQuestionsLoading(true);
    getProductQuestions(productId)
      .then((data) => {
        if (!alive) return;
        const list = listFrom(data, "questions");
        setQuestions(list);
        // Keep answers to questions that still exist (an admin may have edited the list).
        setAnswers((prev) => Object.fromEntries(list.map((q) => [q.id, prev[q.id] ?? ""])));
      })
      .catch((err) => alive && showError(errorText(err, "Couldn't load the questions for this product.")))
      .finally(() => alive && setQuestionsLoading(false));
    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [productId, catalogVersion, active]);

  /* ---------- Validation per step ---------- */

  const validateProduct = () => {
    if (!categoryId) return "Choose a category.";
    if (!productId || !product) return "Choose the product the customer used.";
    if (!product.survey_ready) return `${product.name} isn't ready for surveys yet: it needs 5 to 10 questions.`;
    if (versions.length > 1 && !chosenVersion) return "Choose the version of the product the customer tasted.";
    return "";
  };

  const validateRespondent = () => {
    if (!respondent.name.trim()) return "Enter the respondent's name.";
    if (myCities.length) {
      const city = (respondent.city || "").trim().toLowerCase();
      if (!city) return `Choose the customer's city: you survey in ${myCities.join(", ")} only.`;
      if (!myCities.some((c) => c.toLowerCase() === city))
        return `You survey customers in ${myCities.join(", ")} only (action plan “${myPlan.plan_name}”).`;
    }
    const digits = respondent.mobile.replace(/\D/g, "");
    if (respondent.mobile.trim() && (digits.length < 10 || digits.length > 13))
      return "Enter a valid mobile number (10 digits, optionally with country code).";
    if (respondent.age !== "") {
      const age = Number(respondent.age);
      if (!Number.isInteger(age) || age < 1 || age > 120) return "Enter an age between 1 and 120.";
    }
    // Offline with a GPS position: the place is filled in from it once back online, so it isn't asked.
    const placeFromGps = isPlaceholder(respondent.location) && coords;
    if (!placeFromGps) {
      if (!(respondent.country || "").trim()) return "Choose the customer's country.";
      if (!(respondent.state || "").trim()) return "Choose the customer's state.";
      if (!(respondent.city || "").trim()) return "Choose the customer's city.";
    }
    if (!respondent.location.trim()) return "Enter the customer's current location (area or locality), or use the location button.";
    if (!executiveName.trim()) return "Enter your name as the survey executive.";
    // Respondent type, occupation and class (SEC) are required (when their list has values in Master)
    for (const [key, label] of [["respondent_type", "respondent type"], ["occupation", "occupation"], ["sec_class", "class (SEC)"]]) {
      if ((masters[key] || []).length && !respondent[key]) return `Choose the customer's ${label}.`;
    }
    if (!respondent.consent) return "The respondent's consent is required before continuing.";
    return "";
  };

  const validateQuestions = () => {
    const missing = questions.find((q) => q.required && !answerFilled(answers[q.id]));
    return missing ? `Answer question ${questions.indexOf(missing) + 1}: "${missing.text}"` : "";
  };

  /* ---------- Handing the completed survey to the Analyze page ---------- */

  function finish() {
    // Re-check every step: details may have been edited after coming back.
    for (const [index, check] of [validateProduct, validateRespondent, validateQuestions].entries()) {
      const problem = check();
      if (problem) {
        setStep(index);
        showError(problem);
        return;
      }
    }
    if (!signedInName) rememberExecutive(executiveName.trim());
    onReady?.({
      productId: Number(productId),
      productName: product?.name || "",
      // The product (recipe) version and round this survey tests: the chosen version's
      // live round, else its latest round (the server files it the same way).
      recipeVersion: chosenVersion?.version ?? product?.live_round?.recipe_version ?? null,
      round: liveForChoice?.number ?? (chosenVersion ? chosenVersion.rounds[chosenVersion.rounds.length - 1] : null)
        ?? product?.live_round?.number ?? null,
      respondentName: respondent.name.trim(),
      questionCount: questions.length,
      // Shown on the feedback step as "Current location".
      place: { label: surveyLocation.trim(), city: surveyPlace?.city || "", state: surveyPlace?.state || "", country: surveyPlace?.country || "", coords },
      respondent: {
        name: respondent.name.trim(),
        mobile: respondent.mobile.trim() || null,
        address: respondent.address.trim() || null,
        gender: respondent.gender || null,
        age: respondent.age === "" ? null : Number(respondent.age),
        location: respondent.location.trim(),
        country: (respondent.country || "").trim() || null,
        state: (respondent.state || "").trim() || null,
        city: (respondent.city || "").trim() || null,
        respondent_type: respondent.respondent_type || null,
        occupation: respondent.occupation || null,
        sec_class: respondent.sec_class || null,
        consent_given: true,
      },
      response: {
        product_id: Number(productId),
        // Saved with the survey; omitted when the product has no version in fieldwork yet.
        ...(chosenVersion ? { recipe_version: chosenVersion.version } : {}),
        executive_name: (signedInName || executiveName).trim(),
        usage_period: null, // no longer asked
        audience,
        location: surveyLocation.trim(),
        // Same fields as the mobile apps: position, accuracy, original capture time, platform.
        ...fixFields(coords),
      },
      answers: questions.map((q) => ({ question_id: q.id, value: String(answers[q.id] ?? "").trim() })),
      // Kept for "Next respondent, same product".
      context: { categoryId, productId, recipeVersion: chosenVersion?.version ?? null, usagePeriod, audience,
        surveyLocation: surveyLocation.trim(), coords },
    });
  }

  function next() {
    setError("");
    if (assignedScreen) {
      setAssignedDone(true); // Assigned to you -> choose the category and product
      window.scrollTo({ top: 0, behavior: "smooth" });
      return;
    }
    if (locked) {
      // Already saved: just move through the read-only steps.
      if (step < 2) setStep((s) => s + 1);
      else onReady?.(null);
      return;
    }
    if (step === 2) {
      finish();
      return;
    }
    const problem = [validateProduct, validateRespondent][step]();
    if (problem) {
      showError(problem);
      return;
    }
    setStep((s) => s + 1);
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  function back() {
    setError("");
    if (step === 0 && phoneAssigned) {
      setAssignedDone(false); // back to Assigned to you
      window.scrollTo({ top: 0, behavior: "smooth" });
      return;
    }
    setStep((s) => Math.max(0, s - 1));
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  /* ---------- GPS ---------- */

  async function captureLocation() {
    setGpsMessage("");
    setGpsState("locating");
    try {
      // The survey's own GPS position (kept with the survey); the place shown is the consumer's location.
      const fix = { ...(await captureFix()), offline: navigator.onLine === false };
      setCoords(fix);
      setGpsState("idle");
    } catch (err) {
      setGpsState("error");
      setGpsMessage(err.message);
    }
  }

  // The survey's GPS is captured on its own as soon as the respondent step opens (no button needed).
  const autoTried = useRef(false);
  useEffect(() => {
    if (step >= 1 && !coords && !locked && !autoTried.current && gpsState === "idle") {
      autoTried.current = true;
      captureLocation();
    }
  }); // eslint-disable-line react-hooks/exhaustive-deps

  // Back online with a position taken offline and no address yet: look it up now.
  useEffect(() => {
    const onOnline = () => {
      setGpsMessage((m) => (m.startsWith("Offline:") ? "" : m));
    };
    window.addEventListener("online", onOnline);
    return () => window.removeEventListener("online", onOnline);
  });

  /* ================================================================
     Render
     ================================================================ */

  return (
    <section className="survey" aria-labelledby="survey-title" data-enter-scope>
      <header className="survey-head">
        <h1 id="survey-title">Take survey</h1>
        {product && step > 0 && (
          <p className="survey-sub">{`${product.name}${versionLabel(product) ? ` · ${versionLabel(product)}` : ""}`}</p>
        )}
      </header>

      <ol className="stepper" aria-label="Survey progress">
        {[...STEPS, "Feedback"].map((label, i) => {
          const done = i < step;
          const current = i === step;
          return (
            <li
              key={label}
              className={`${done ? "is-done" : ""}${current ? " is-current" : ""}`}
              aria-current={current ? "step" : undefined}
            >
              <span className="stepper-dot" aria-hidden="true">{done ? "✓" : i + 1}</span>
              <span className="stepper-label">{label}</span>
            </li>
          );
        })}
      </ol>

      {error && (
        <div ref={alertRef} tabIndex={-1} role="alert" className="alert alert-error survey-alert">
          {error}
        </div>
      )}

      {locked && (
        <p className="locked-note">
          This survey has been saved with its analysis, so its details can no longer be changed. Start a new survey
          from the Analyze page to survey another respondent.
        </p>
      )}

      {/* An error disappears as soon as the executive starts fixing the form. */}
      <div
        className="panel survey-panel"
        onInput={() => error && setError("")}
        onClick={(e) => error && e.target.closest?.(".choice, input[type=checkbox]") && setError("")}
      >
        {/* ---------------- 1. Product ---------------- */}
        {step === 0 && (
          <>
            {/* Survey person: the projects kicked off for them; Take picks the product */}
            {(!isPhone || assignedScreen) && <AssignedToYou plans={myPlans} limit={assignedScreen ? 0 : 3} disabled={locked || catalogLoading} onTake={(p) => {
              setAssignedDone(true);
              setCatalogNote("");
              setCategoryId(String(p.category_id ?? products.find((x) => String(x.id) === String(p.product_id))?.category_id ?? ""));
              setProductId(String(p.product_id));
              setVersionChoice(p.recipe_version != null ? String(p.recipe_version) : "");
              requestAnimationFrame(() => document.getElementById("survey-product-title")?.scrollIntoView?.({ block: "start", behavior: "smooth" }));
            }} />}
            {!assignedScreen && (<>
            <h2 className="survey-step-title" id="survey-product-title">Which product did the consumer use?</h2>

            {catalogNote && (
              <p className="survey-catalog-note" role="status">{catalogNote}</p>
            )}

            {!catalogLoading && (catalogError || categories.length === 0) && (
              <div className="catalog-empty" role="status">
                <strong>{catalogError ? "The product list couldn't be loaded" : "No products have been set up yet"}</strong>
                <p>
                  {catalogError
                    ? `${catalogError} Check that the backend is running at ${API_BASE_URL}.`
                    : "The catalog is empty. An admin needs to add categories and products, or load the sample catalog with: python -m app.database.seed_catalog"}
                </p>
                <button type="button" className="btn btn-secondary" onClick={loadCatalog}>
                  Try again
                </button>
              </div>
            )}

            <fieldset className="form-section" disabled={locked}>
              <div className="form-grid">
                <Field label="Category" required>
                  {(id) => (
                    <Select
                      id={id}
                      className="input"
                      value={categoryId}
                      disabled={catalogLoading}
                      onChange={(e) => {
                        setCatalogNote("");
                        setCategoryId(e.target.value);
                        setProductId("");
                        setVersionChoice("");
                      }}
                    >
                      <option value="">{catalogLoading ? "Loading…" : "Choose a category"}</option>
                      {categories.map((c) => (
                        <option key={c.id} value={c.id}>{c.name}</option>
                      ))}
                    </Select>
                  )}
                </Field>
                <Field label="Product" required>
                  {(id) => (
                    <Select
                      id={id}
                      className="input"
                      value={productId}
                      disabled={!categoryId}
                      onChange={(e) => { setProductId(e.target.value); setVersionChoice(""); }}
                    >
                      <option value="">{categoryId ? "Choose a product" : "Choose a category first"}</option>
                      {categoryProducts.map((p) => (
                        <option key={p.id} value={p.id}>
                          {p.name}{versionLabel(p) ? ` (${versionLabel(p)}${p.live_round?.new_version ? ", new version" : ""})` : ""}
                        </option>
                      ))}
                    </Select>
                  )}
                </Field>
                {versions.length > 1 && (
                  <Field label="Version" required>
                    {(id) => (
                      <Select id={id} className="input" value={versionValue}
                        onChange={(e) => setVersionChoice(e.target.value)}>
                        {!autoVersion && <option value="">Choose the version tasted</option>}
                        {versions.map((v) => (
                          <option key={v.version} value={String(v.version)}>
                            Version {v.version} · Survey{v.rounds.length > 1 ? "s" : ""} {v.rounds.join(", ")}
                            {v.live ? " (collecting now)" : " (complete)"}
                          </option>
                        ))}
                      </Select>
                    )}
                  </Field>
                )}
              </div>
            </fieldset>

            {/* The chosen product and the project it belongs to (from its recipe version) */}
            {product && <ProjectDetailsBox product={product} version={chosenVersion?.version ?? liveForChoice?.recipe_version ?? null}
              round={liveForChoice?.number ?? null} plans={myPlans} surveyPerson={getSession()?.user?.role === "executive"} />}

            {categoryId && !catalogLoading && categoryProducts.length === 0 && (
              <p className="field-hint catalog-hint">No active products in this category yet.</p>
            )}

            {/* Only a problem is worth showing here; the chosen product and survey are in the fields above. */}
            {product && !product.survey_ready && (
              <p className="field-hint catalog-hint">{product.name} needs 5–10 survey questions before it can be surveyed.</p>
            )}
            </>)}
          </>
        )}

        {/* ---------------- 2. Respondent ---------------- */}
        {step === 1 && (
          <>
            {/* The step indicator already says "Respondent"; the heading stays for screen readers. */}
            <h2 className="visually-hidden">Respondent details</h2>

            <div className="respondent-layout">
              <fieldset className="form-section" disabled={locked}>
                <legend>Consumer details</legend>
                <div className="form-grid cols-2">
                  <Field label="Full name" required>
                    {(id) => (
                      <input id={id} className="input" autoComplete="off" value={respondent.name}
                        onChange={(e) => setRespondent({ ...respondent, name: lettersOnly(e.target.value) })} />
                    )}
                  </Field>
                  <Field label="Mobile (optional)">
                    {(id) => (
                      <input id={id} className="input" type="tel" inputMode="tel" autoComplete="off" placeholder="98765 43210"
                        title="Never shown in product reports"
                        value={respondent.mobile} onChange={(e) => setRespondent({ ...respondent, mobile: e.target.value })} />
                    )}
                  </Field>
                  <Field label="Gender">
                    {(id) => (
                      <Select id={id} className="input" value={respondent.gender}
                        onChange={(e) => setRespondent({ ...respondent, gender: e.target.value })}>
                        <option value="">Choose</option>
                        {masterOptions("GENDER").map((g) => <option key={g.code} value={g.label}>{g.label}</option>)}
                      </Select>
                    )}
                  </Field>
                  <Field label="Age">
                    {(id) => (
                      <input id={id} className="input" type="number" inputMode="numeric" min="1" max="120"
                        value={respondent.age} onChange={(e) => setRespondent({ ...respondent, age: e.target.value })} />
                    )}
                  </Field>
                  <Field label="Address (optional)">
                    {(id) => (
                      <input id={id} className="input" value={respondent.address}
                        onChange={(e) => setRespondent({ ...respondent, address: e.target.value })} />
                    )}
                  </Field>
                  {[["respondent_type", "Respondent type"], ["occupation", "Occupation"], ["sec_class", "Class (SEC)"]].map(([key, label]) => (
                    <Field key={key} label={label} required={(masters[key] || []).length > 0}>
                      {(id) => (
                        <Select id={id} className="input" value={respondent[key]} disabled={key === "occupation" && !respondent.respondent_type}
                          placeholder={key === "occupation" && !respondent.respondent_type ? "Choose the respondent type first" : undefined}
                          onChange={(e) => setRespondent((r) => ({
                            ...r, [key]: e.target.value,
                            // a new respondent type clears an occupation that doesn't belong to it
                            ...(key === "respondent_type" && r.occupation && !fitsType(r.occupation, e.target.value) ? { occupation: "" } : {}),
                          }))}>
                          <option value="">Choose</option>
                          {optionsFor(key).map((m) => <option key={m.id} value={m.name}>{m.name}</option>)}
                        </Select>
                      )}
                    </Field>
                  ))}
                </div>

                {/* The survey person's assignment, just above where the consumer (and so the survey) is */}
                {(myPlan?.my_target || myCities.length > 0) && (
                  <div className="ap-notes">
                    {myPlan?.my_target ? (
                      <p className={`ap-note${myPlan.my_done >= myPlan.my_target ? " is-full" : ""}`} role="note">
                        Assigned responses <strong>{myPlan.my_target}</strong> · Submitted <strong>{myPlan.my_done}</strong> ·
                        Remaining <strong>{Math.max(myPlan.my_target - myPlan.my_done, 0)}</strong>
                        {myPlan.my_done >= myPlan.my_target ? " · all done (ask your Admin if more are needed)" : ""}
                      </p>
                    ) : null}
                    {myCities.length > 0 && (
                      <p className="ap-note" role="note">
                        You survey in <strong>{myCities.join(", ")}</strong> only · action plan “{myPlan.plan_name}”
                      </p>
                    )}
                  </div>
                )}

                {/* Where the consumer is: its own box, so it reads apart from the consumer's details */}
                <section className="consumer-place" aria-labelledby="consumer-place-title">
                  <header className="consumer-place-head">
                    <span className="consumer-place-icon" aria-hidden="true">
                      <svg viewBox="0 0 24 24" width="18" height="18"><path d="M12 21s-6.5-5.6-6.5-11a6.5 6.5 0 0113 0c0 5.4-6.5 11-6.5 11z" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinejoin="round" /><circle cx="12" cy="10" r="2.3" fill="none" stroke="currentColor" strokeWidth="1.9" /></svg>
                    </span>
                    <div>
                      <h3 id="consumer-place-title">Consumer's location</h3>
                      <p className="muted small">Country, state, city and area: found from this device's location, or chosen here.</p>
                    </div>
                  </header>
                  <div className="form-grid cols-2">
                    <CustomerPlace respondent={respondent} setRespondent={setRespondent}
                      onLocated={(found) => {
                        // The survey person is where the consumer is: the same GPS position for the survey.
                        setCoords(found);
                      }} />
                  </div>
                </section>
              </fieldset>

              <fieldset className="form-section survey-by" disabled={locked}>
                <legend>Survey taken by</legend>
                {signedInName && (
                  <div className="survey-by-person">
                    <span className="survey-by-avatar" aria-hidden="true">{signedInName.trim().charAt(0).toUpperCase()}</span>
                    <span>
                      <strong>{signedInName}</strong>
                      <span className="muted small">takes this survey{myPlan?.project ? ` for ${myPlan.project.code} · ${myPlan.project.name}` : ""}</span>
                    </span>
                  </div>
                )}
                <div className="field">
                  <span className="field-label" id="audience-label">Audience Type</span>
                  {planAudience ? (
                    // Set by the survey plan: the survey person can't change it (the server uses the plan's too).
                    // Same words as the survey plan card ("Internal only" / "External only").
                    <p className="ap-note audience-fixed" role="note">
                      <strong>{planAudience === "internal" ? "Internal only" : "External only"}</strong>
                    </p>
                  ) : (
                    <ChoiceGroup label="Audience Type" options={[AUDIENCE_LABEL.external, AUDIENCE_LABEL.internal]} compact
                      value={AUDIENCE_LABEL[audience === "internal" ? "internal" : "external"]}
                      onChange={(v) => setAudience(v === AUDIENCE_LABEL.internal ? "internal" : "external")} />
                  )}
                </div>
                <div className="form-grid cols-2">
                  {/* Signed in: the survey person is shown above; otherwise their name is asked */}
                  {!signedInName && (
                    <Field label="Your name (executive)" required>
                      {(id) => (
                        <input id={id} className="input" value={executiveName} title="Remembered on this device"
                          onChange={(e) => setExecutiveName(lettersOnly(e.target.value))} />
                      )}
                    </Field>
                  )}
                  <div className={`field${signedInName ? " is-wide" : ""}`}>
                    <span className="field-label">Assigned City</span>
                    <p className="ap-note survey-place-same" role="note">
                      {surveyLocation
                        ? <><strong>{surveyLocation}</strong><span className="muted small"> · the consumer's location</span></>
                        : <span className="muted">The consumer's location, once it's found or chosen.</span>}
                    </p>
                    <span className="field-hint">The survey is always taken where the consumer is. Change it in the consumer's location.</span>
                  </div>
                </div>
              </fieldset>
            </div>

            <label className={`consent${respondent.consent ? " is-on" : ""}`}>
              <input type="checkbox" checked={respondent.consent} disabled={locked}
                onChange={(e) => setRespondent({ ...respondent, consent: e.target.checked })} />
              <span>
                <strong>The respondent agrees</strong> to the use of their details, answers and recording to analyze
                feedback on this product. Name, mobile and address never appear in reports.
                <span className="req" aria-hidden="true"> *</span>
              </span>
            </label>
          </>
        )}

        {/* ---------------- 3. Questions ---------------- */}
        {step === 2 && (
          <>
            <div className="survey-step-head">
              <h2 className="survey-step-title">Questions about {product?.name}</h2>
              <span className="survey-step-actions">
                <span className="answered-count" aria-live="polite">
                  {answeredCount} of {questions.length} answered
                </span>
                {/* Clear All: empties every answer (typed, tapped or filled by voice), after a confirm */}
                <button type="button" className="btn btn-secondary btn-sm" disabled={answeredCount === 0 || voice.phase !== "idle"}
                  onClick={async () => {
                    const ok = await confirmDialog({ title: "Clear all answers?", message: `All ${answeredCount} ${answeredCount === 1 ? "answer" : "answers"} on this page will be removed. You can answer the questions again.`,
                      confirmLabel: "Clear All", danger: true });
                    if (!ok) return;
                    setAnswers((prev) => Object.fromEntries(Object.keys(prev).map((k) => [k, ""])));
                    setFromVoice(new Set());
                    voice.cancel();
                  }}>Clear All</button>
              </span>
            </div>

            {questionsLoading ? (
              <p className="muted">Loading questions…</p>
            ) : (
              <fieldset className="form-section" disabled={locked}>
                {!locked && <VoiceAnswersBar voice={voice} disabled={!questions.length} />}
                <ol className="question-list">
                  {questions.map((q, i) => {
                    const value = answers[q.id] ?? "";
                    const set = (v) => {
                      setAnswers((a) => ({ ...a, [q.id]: v }));
                      if (fromVoice.has(q.id)) setFromVoice((prev) => { const next = new Set(prev); next.delete(q.id); return next; });
                    };
                    const labelId = `q-${q.id}-label`;
                    return (
                      <li key={q.id} className={`question-card${answerFilled(value) ? " is-answered" : ""}`}>
                        <p className="question-text" id={labelId}>
                          <span className="question-num">{i + 1}</span>
                          <span>
                            {q.text}
                            {q.required && <span className="req" aria-hidden="true"> *</span>}
                            {fromVoice.has(q.id) && answerFilled(value) && <span className="voice-tag">From Voice</span>}
                          </span>
                          {!locked && <QuestionMic voice={voice} question={q} />}
                        </p>
                        <QuestionMicMessage voice={voice} question={q} answered={answerFilled(value)} />
                        {q.question_type === "rating" && (
                          <div className="rating-scale">
                            <ChoiceGroup label={q.text} options={["1", "2", "3", "4", "5"]} value={value} onChange={set} compact />
                            <div className="rating-ends" aria-hidden="true">
                              <span>Poor</span>
                              <span>Excellent</span>
                            </div>
                          </div>
                        )}
                        {q.question_type === "yes_no" && (
                          <ChoiceGroup label={q.text} options={["Yes", "No"]} value={value} onChange={set} compact />
                        )}
                        {(q.question_type === "single_choice" || q.question_type === "preference") && (
                          <ChoiceGroup label={q.text} options={Array.isArray(q.options) ? q.options : ["Sample A", "Sample B"]}
                            value={value} onChange={set} compact={q.question_type === "preference"}
                            allowOther={q.question_type === "single_choice" && Boolean(q.allow_other)} />
                        )}
                        {q.question_type === "multiple_choice" && (
                          <MultiChoice label={q.text} options={Array.isArray(q.options) ? q.options : []} value={value} onChange={set}
                            allowOther={Boolean(q.allow_other)} />
                        )}
                        {q.question_type === "text" && (
                          <>
                            {q.type_label && <span className="answer-type-label">Answer: {q.type_label}</span>}
                            <textarea aria-labelledby={labelId} className="input" rows={q.type_label ? 2 : 3}
                              placeholder={q.type_label ? `Write the ${q.type_label.toLowerCase()}` : "Write down what the customer says"}
                              value={value} onChange={(e) => set(e.target.value)} />
                          </>
                        )}
                      </li>
                    );
                  })}
                </ol>
              </fieldset>
            )}
          </>
        )}
      </div>

      {/* Navigation: Back is always available */}
      <div className="survey-actions">
        {(step > 0 || (step === 0 && phoneAssigned && !assignedScreen)) && (
          <button type="button" className="btn btn-secondary" onClick={back}>
            Back
          </button>
        )}
        <button
          type="button"
          className="btn btn-primary"
          onClick={next}
          disabled={step === 0 && catalogLoading}
        >
          {assignedScreen ? "Next" : step < 2 ? "Continue" : locked ? "Back to the analysis" : "Continue to feedback"}
        </button>
      </div>
    </section>
  );
}