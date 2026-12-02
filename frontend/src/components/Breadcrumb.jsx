import BackButton from "./BackButton";
import { useShowsBack } from "../services/navHistory";

/*
  Breadcrumb trail shown at the top of every inner page: ‹ Back │ Home › Products › Masala Peanuts › Recipe.
  items: [{ label, onClick? }, …]; the last item is the current page (not clickable).
  "Home" is added first; it opens the start page of the signed-in role (#/).
  The page's Back button leads the row (back={false} leaves it out, e.g. a breadcrumb inside a card).
*/
export default function Breadcrumb({ items = [], home = true, back = true }) {
  const all = [...(home ? [{ label: "Home", onClick: () => { window.location.hash = "#/"; } }] : []), ...items.filter((i) => i && i.label)];
  const showBack = useShowsBack() && back;
  return (
    <nav className={`breadcrumb${showBack ? " has-back" : ""}`} aria-label="Breadcrumb">
      {showBack && (
        <>
          <BackButton />
          <span className="breadcrumb-divider" aria-hidden="true" />
        </>
      )}
      {all.map((item, i) => {
        const last = i === all.length - 1;
        return (
          <span key={`${i}-${item.label}`} className="breadcrumb-item">
            {last || !item.onClick
              ? <span aria-current={last ? "page" : undefined}>{item.label}</span>
              : <button type="button" className="link-btn" onClick={item.onClick}>{item.label}</button>}
            {!last && <span className="breadcrumb-sep" aria-hidden="true">›</span>}
          </span>
        );
      })}
    </nav>
  );
}
