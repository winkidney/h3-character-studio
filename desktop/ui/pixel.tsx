import type {CSSProperties, ReactNode} from 'react';

// Pixel art as SVG: grids of characters, one per pixel, drawn as merged
// rectangles on an integer grid with crisp edges. Animations are CSS
// keyframes with steps(), never JS frame loops.

export type Palette = Record<string, string>;
export type Rect = {x: number; y: number; w: number; h: number; fill: string};

export function pixelRects(grid: string[], palette: Palette): Rect[] {
  const out: Rect[] = [];
  let above = new Map<string, Rect>();
  grid.forEach((row, y) => {
    const here = new Map<string, Rect>();
    let x = 0;
    while (x < row.length) {
      const ch = row[x];
      let end = x + 1;
      while (end < row.length && row[end] === ch) end++;
      const fill = palette[ch];
      if (fill) {
        const key = `${x}:${end}:${fill}`;
        const prev = above.get(key);
        if (prev) {
          prev.h++;
          here.set(key, prev);
        } else {
          const r = {x, y, w: end - x, h: 1, fill};
          out.push(r);
          here.set(key, r);
        }
      }
      x = end;
    }
    above = here;
  });
  return out;
}

export function Pixels({
  grid,
  palette,
  x = 0,
  y = 0,
  className,
  style,
}: {
  grid: string[];
  palette: Palette;
  x?: number;
  y?: number;
  className?: string;
  style?: CSSProperties;
}) {
  const rects = pixelRects(grid, palette).map((r, i) => (
    <rect key={i} x={r.x} y={r.y} width={r.w} height={r.h} fill={r.fill} />
  ));
  return (
    <g transform={x || y ? `translate(${x} ${y})` : undefined}>
      {className || style ? (
        <g className={className} style={style}>
          {rects}
        </g>
      ) : (
        rects
      )}
    </g>
  );
}

export function PixelSvg({
  w,
  h,
  scale,
  label,
  className,
  children,
}: {
  w: number;
  h: number;
  scale: number;
  label?: string;
  className?: string;
  children: ReactNode;
}) {
  return (
    <svg
      className={className ? `pixel ${className}` : 'pixel'}
      width={w * scale}
      height={h * scale}
      viewBox={`0 0 ${w} ${h}`}
      shapeRendering="crispEdges"
      role={label ? 'img' : undefined}
      aria-label={label}
      aria-hidden={label ? undefined : true}
    >
      {label && <title>{label}</title>}
      {children}
    </svg>
  );
}
