/*
  A one-line colour key, shown where the colours are first seen, so nobody has to work out what a
  colour means: "[v2] Current version  [v1] Earlier version  [● Survey] Collecting now".

    <ColorLegend items={[{ swatch: <span className="version-chip is-latest">v2</span>, label: "Current version" }]} />
*/
export default function ColorLegend({ items, label = "Colour key" }) {
  return (
    <ul className="color-legend" aria-label={label}>
      {items.map(({ swatch, label: text }) => (
        <li key={text} className="color-legend-item">
          <span className="color-legend-swatch" aria-hidden="true">{swatch}</span>
          <span>{text}</span>
        </li>
      ))}
    </ul>
  );
}