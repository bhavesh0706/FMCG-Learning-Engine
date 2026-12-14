import { useCallback, useId, useState } from "react";
import Select from "./Select";

/* ---------- Table paging: "Rows per page" 10 / 20 / 50 / All ----------
   Each table remembers its own choice on this device (localStorage), so a
   person who picks 50 on Survey history keeps 50 there after a refresh. */
export const PAGE_SIZES = [10, 20, 50, 0]; // 0 = all rows on one page
const DEFAULT_PAGE_SIZE = 20;

export function usePageSize(table) {
  const key = `fmcg.pageSize.${table}`;
  const [size, setSize] = useState(() => {
    try {
      const saved = localStorage.getItem(key);
      return saved !== null && PAGE_SIZES.includes(Number(saved)) ? Number(saved) : DEFAULT_PAGE_SIZE;
    } catch {
      return DEFAULT_PAGE_SIZE;
    }
  });
  const change = useCallback(
    (next) => {
      setSize(next);
      try {
        localStorage.setItem(key, String(next));
      } catch {
        // storage blocked: the choice lasts until the page is reloaded
      }
    },
    [key]
  );
  return [size, change];
}

export function paginate(rows, page, size) {
  const per = size > 0 ? size : Math.max(rows.length, 1);
  const pages = Math.max(1, Math.ceil(rows.length / per));
  const current = Math.min(Math.max(page, 1), pages);
  const start = (current - 1) * per;
  return {
    pages,
    current,
    pageRows: rows.slice(start, start + per),
    from: rows.length ? start + 1 : 0,
    to: Math.min(start + per, rows.length),
  };
}

export function Pager({ label, total, from, to, current, pages, pageSize, onPageSize, onPage, note = "" }) {
  const sizeId = useId();
  return (
    <nav className="pager" aria-label={label}>
      <span className="muted">
        Showing {formatCount(from)}–{formatCount(to)} of {formatCount(total)}
        {note}
      </span>
      <div className="pager-controls">
        <div className="pager-size">
          <label htmlFor={sizeId}>Rows per page</label>
          <Select id={sizeId} className="select select-sm" value={pageSize} onChange={(e) => onPageSize(Number(e.target.value))}>
            {PAGE_SIZES.map((n) => (
              <option key={n} value={n}>{n > 0 ? n : "All"}</option>
            ))}
          </Select>
        </div>
        <div className="pager-buttons">
          <button type="button" className="btn btn-secondary btn-sm" onClick={() => onPage(current - 1)} disabled={current <= 1}>
            Previous
          </button>
          <span className="pager-page" aria-current="page">
            Page {current} of {pages}
          </span>
          <button type="button" className="btn btn-secondary btn-sm" onClick={() => onPage(current + 1)} disabled={current >= pages}>
            Next
          </button>
        </div>
      </div>
    </nav>
  );
}

const formatCount = (n) => Number(n || 0).toLocaleString();
