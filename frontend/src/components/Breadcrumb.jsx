/*
  Breadcrumb trail shown at the top of every inner page: Home › Products › Masala Peanuts › Recipe.
  items: [{ label, onClick? }, …]; the last item is the current page (not clickable).
  "Home" is added first; it opens the start page of the signed-in role (#/).
*/
export default function Breadcrumb({ items = [], home = true }) {
  const all = [...(home ? [{ label: "Home", onClick: () => { window.location.hash = "#/"; } }] : []), ...items.filter((i) => i && i.label)];
  return (
    <nav className="breadcrumb" aria-label="Breadcrumb">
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
