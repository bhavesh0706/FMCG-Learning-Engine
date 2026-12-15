import { useRef, useState } from "react";
import Modal from "./Modal";
import { navigate } from "../services/navHistory";
import {
  checkSetupFile,
  downloadSetupErrors,
  downloadSetupTemplate,
  importSetupFile,
  setupImportError,
} from "../services/setupImportApi";

/* Import From Excel (Super Admin): download the template, upload it filled in, check it (nothing is
   saved), see the problems or what will be created, then confirm: everything is created at once, or
   nothing. Manual entry stays as it is; imported projects are ready to kick off (never kicked off). */

const COUNTS = [
  ["categories", "Category", "Categories"],
  ["products", "Product", "Products"],
  ["recipes", "Recipe", "Recipes"],
  ["standards", "Recipe Standard", "Recipe Standards"],
  ["questions", "Survey Question", "Survey Questions"],
  ["projects", "Project", "Projects"],
  ["plans", "Survey Plan", "Survey Plans"],
];

const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;

/** The problems of a file, grouped by sheet: row, column and a plain message. */
export function SetupErrors({ errors }) {
  const sheets = [];
  for (const e of errors) {
    let g = sheets.find((s) => s.sheet === e.sheet);
    if (!g) sheets.push((g = { sheet: e.sheet, items: [] }));
    g.items.push(e);
  }
  return (
    <div className="setup-errors" role="alert">
      <p className="setup-errors-head">
        <strong>{plural(errors.length, "Problem", "Problems")} Found.</strong> Nothing was saved: fix them in the file and check it again.
      </p>
      {sheets.map((g) => (
        <section key={g.sheet} className="setup-error-sheet">
          <h4>{g.sheet}</h4>
          <table className="data-table compact-table">
            <thead>
              <tr><th scope="col">Row</th><th scope="col">Column</th><th scope="col">Problem</th></tr>
            </thead>
            <tbody>
              {g.items.map((e, i) => (
                <tr key={i}>
                  <td>{e.row ?? "—"}</td>
                  <td>{e.column || "—"}</td>
                  <td>{e.message}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      ))}
    </div>
  );
}

/** What the file creates (preview) or created (result, with links). */
export function SetupSummary({ summary, done = false, onOpen = () => {} }) {
  const c = summary?.counts || {};
  return (
    <div className="setup-summary">
      <ul className="setup-counts">
        {COUNTS.map(([k, one, many]) => (
          <li key={k}><strong>{c[k] ?? 0}</strong><span>{(c[k] ?? 0) === 1 ? one : many}</span></li>
        ))}
      </ul>
      {(c.categories_reused > 0 || c.new_ingredients > 0) && (
        <p className="muted small">
          {c.categories_reused > 0 && `${plural(c.categories_reused, "existing category is", "existing categories are")} reused. `}
          {c.new_ingredients > 0 && `${plural(c.new_ingredients, "new ingredient is", "new ingredients are")} added to the ingredient master.`}
        </p>
      )}
      <div className="setup-lists">
        {summary?.categories?.length > 0 && (
          <section>
            <h4>Categories</h4>
            <ul>
              {summary.categories.map((x) => (
                <li key={`c${x.id}`}>
                  {done ? <button type="button" className="link-btn" onClick={() => onOpen(`catalog/category/${x.id}`)}>{x.name}</button> : x.name}
                  <span className="muted">{x.new ? ` · ${x.code || "New"}` : " · Existing, Reused"}</span>
                </li>
              ))}
            </ul>
          </section>
        )}
        {summary?.products?.length > 0 && (
          <section>
            <h4>Products</h4>
            <ul>
              {summary.products.map((x) => (
                <li key={`p${x.id}`}>
                  {done ? <button type="button" className="link-btn" onClick={() => onOpen(`catalog/product/${x.id}`)}>{x.name}</button> : x.name}
                  <span className="muted"> · {x.sku}{x.recipe ? <> · Recipe <span className="no-caps">v{x.recipe.version}</span></> : ""}{x.questions ? ` · ${plural(x.questions, "Question", "Questions")}` : ""}</span>
                </li>
              ))}
            </ul>
          </section>
        )}
        {summary?.projects?.length > 0 && (
          <section>
            <h4>Projects</h4>
            <ul>
              {summary.projects.map((x) => (
                <li key={`j${x.id}`}>
                  {done ? <button type="button" className="link-btn" onClick={() => onOpen(`projects/${x.id}`)}>{x.name}</button> : x.name}
                  <span className="muted"> · {x.product} · {plural(x.plans, "Survey Plan", "Survey Plans")}</span>
                  {done && x.ready_to_kick_off && <span className="status-chip is-ok setup-ready">Ready to Kick Off</span>}
                </li>
              ))}
            </ul>
          </section>
        )}
      </div>
    </div>
  );
}

export default function SetupImportDialog({ onClose, onImported = () => {} }) {
  const [file, setFile] = useState(null);
  const [state, setState] = useState({ step: "choose" }); // choose | invalid | ready | done
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");

  const run = async (what, fn) => {
    setBusy(what);
    setError("");
    try {
      await fn();
    } catch (e) {
      const d = e?.response?.data?.detail;
      if (d && typeof d === "object" && Array.isArray(d.errors)) setState({ step: "invalid", errors: d.errors });
      else setError(setupImportError(e, "The file couldn't be processed."));
    } finally {
      setBusy("");
    }
  };
  const fileInput = useRef(null);
  const choose = (e) => {
    const f = e.target.files?.[0] || null;
    setFile(f);
    setState({ step: "choose" });
    setError(f && !/\.xlsx$/i.test(f.name) ? "Choose an Excel workbook (.xlsx)." : "");
  };
  const check = () => run("check", async () => {
    const r = await checkSetupFile(file);
    setState(r.ok ? { step: "ready", summary: r.summary } : { step: "invalid", errors: r.errors });
  });
  const confirm = () => run("import", async () => {
    const r = await importSetupFile(file);
    setState({ step: "done", summary: r.summary });
  });
  // The page behind refreshes only when the result card is closed, not straight after the import.
  const imported = state.step === "done";
  const close = () => {
    if (imported) onImported(state.summary);
    onClose();
  };
  const open = (path) => {
    close();
    navigate(path);
  };
  const fileOk = file && /\.xlsx$/i.test(file.name);

  const footer = state.step === "done" ? (
    <button type="button" className="btn btn-primary" onClick={close}>Confirm Import</button>
  ) : (
    <>
      <button type="button" className="btn btn-secondary" onClick={onClose}>Cancel</button>
      {state.step === "ready" ? (
        <button type="button" className="btn btn-primary" onClick={confirm} disabled={Boolean(busy)}>
          {busy === "import" ? "Importing…" : "Save & Next"}
        </button>
      ) : (
        <button type="button" className="btn btn-primary" onClick={check} disabled={!fileOk || Boolean(busy)}>
          {busy === "check" ? "Checking…" : "Check File"}
        </button>
      )}
    </>
  );

  return (
    <Modal title="Import From Excel" icon="excel" size="setup" onClose={close} footer={footer}
      subtitle="Set up categories, products, recipes, survey questions, projects and survey plans from one file.">
      {state.step === "done" ? (
        <>
          <p className="setup-done" role="status"><strong>Import Complete.</strong> Everything below was created. Open a project to kick it off.</p>
          <SetupSummary summary={state.summary} done onOpen={open} />
        </>
      ) : (
        <>
          <ol className="setup-steps">
            <li>
              <span className="setup-step-num">1</span>
              <div>
                <strong>Download the Template</strong>
                <p className="muted small">One sheet per step, with dropdowns from Master and an example row in each sheet.</p>
              </div>
              <button type="button" className="btn btn-secondary" disabled={busy === "template"}
                onClick={() => run("template", downloadSetupTemplate)}>
                {busy === "template" ? "Preparing…" : "Download Template"}
              </button>
            </li>
            <li>
              <span className="setup-step-num">2</span>
              <div>
                <strong>Upload the Filled File</strong>
                <p className="muted small">.xlsx only, up to 5 MB and 2,000 rows per sheet. Checking it saves nothing.</p>
              </div>
              {/* A real button, so Tab reaches it (with its focus ring) and Enter / Space open the file picker */}
              <button type="button" className="btn btn-secondary" onClick={() => fileInput.current?.click()}>
                {file ? "Change File" : "Choose File"}
              </button>
              <input ref={fileInput} type="file" className="setup-file-input" tabIndex={-1} hidden
                accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                onChange={(e) => { choose(e); e.target.value = ""; }} aria-label="Excel file to import" />
            </li>
          </ol>
          {file && <p className="setup-file-name">Selected: <strong>{file.name}</strong></p>}
          {error && <p className="form-error" role="alert">{error}</p>}
          {state.step === "invalid" && (
            <>
              <SetupErrors errors={state.errors} />
              <button type="button" className="btn btn-secondary" disabled={Boolean(busy)}
                onClick={() => run("errors", () => downloadSetupErrors(file))}>
                {busy === "errors" ? "Preparing…" : "Download File With Errors Marked"}
              </button>
            </>
          )}
          {state.step === "ready" && (
            <>
              <p className="setup-ok" role="status"><strong>The File Is Valid.</strong> Confirm to create the following (all at once, or nothing):</p>
              <SetupSummary summary={state.summary} />
            </>
          )}
        </>
      )}
    </Modal>
  );
}
