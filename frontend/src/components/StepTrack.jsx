/* A workflow's steps in the app's step indicator (the same .stepper as Take survey): a number, or
   ✓ when done, and the step's name. Steps still to do are amber and blink; the next one is marked
   as current. A step opens the page where it is completed. */
export default function StepTrack({ steps, nextKey = null, pathOf = () => null, label = "Steps", onOpen }) {
  return (
    <ol className="stepper is-track" aria-label={label}>
      {steps.map((s, i) => {
        const path = pathOf(s);
        const current = s.key === nextKey;
        const cls = `${s.done ? "is-done" : "is-todo"}${current ? " is-current" : ""}${s.optional ? " is-optional" : ""}`;
        const text = `${s.label}: ${s.done ? "done" : current ? "next" : "pending"}${s.optional ? " (optional)" : ""}`;
        const inner = (
          <>
            <span className="stepper-dot" aria-hidden="true">{s.done ? "✓" : i + 1}</span>
            <span className="stepper-label">{s.label}</span>
          </>
        );
        return (
          <li key={s.key} className={cls} aria-current={current ? "step" : undefined}>
            {path ? (
              <button type="button" className="stepper-btn" title={`${text}. ${s.detail || ""}`} aria-label={`${i + 1}. ${text}. Open`}
                onClick={() => onOpen?.(path, s)}>{inner}</button>
            ) : (
              <span className="stepper-btn" title={`${text}. ${s.detail || ""}`}>{inner}</span>
            )}
          </li>
        );
      })}
    </ol>
  );
}
