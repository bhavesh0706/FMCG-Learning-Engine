import { useLayoutEffect, useRef, useState } from "react";

/* A long text (e.g. a 500-word description): its first line, with View all / Show less.
   The link appears only when the text is longer than one line. */
export default function MoreText({ text, className = "", lines = 1 }) {
  const [open, setOpen] = useState(false);
  const [long, setLong] = useState(false);
  const ref = useRef(null);
  useLayoutEffect(() => {
    const el = ref.current;
    if (el && !open) setLong(el.scrollHeight > el.clientHeight + 2);
  }, [text, open]);
  if (!text) return null;
  return (
    <div className={`more-text ${className}`.trim()}>
      <p ref={ref} className={open ? "" : "is-clamped"} style={open ? undefined : { WebkitLineClamp: lines, lineClamp: lines }}>{text}</p>
      {(long || open) && (
        <button type="button" className="link-btn more-text-toggle" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
          {open ? "Show less" : "View all"}
        </button>
      )}
    </div>
  );
}
