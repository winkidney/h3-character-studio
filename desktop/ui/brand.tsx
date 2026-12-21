import {Pixels, PixelSvg, type Palette} from './pixel';

// 20x18 SG-01 Rift Frame chamfered micro-cartridge (top-left 45-degree notch,
// smoked glass window, top-right crimson LED, bottom contact pins, and twin
// offset crimson frames inside the glass).
export const MICRO_CART_W = 20;
export const MICRO_CART_H = 18;

const MICRO_SHELL = [
  '.....OOOOOOOOOOOOO..',
  '....OHHHBBBBBBBBBBO.',
  '...OHBGGGGGBBBBBBBBO',
  '..OHBBBBBBBBBBBBBBBO',
  '.OHBWWWWWWWWWWWWWBBO',
  '.OHBWSWWWWWWWWWWWBBO',
  '.OBBWWWWWWWWWWWWWBBO',
  '.OBBWWWWWWWWWWWWWBBO',
  '.OBBWWWWWWWWWWWWWBBO',
  '.OBBWWWWWWWWWWWWWBBO',
  '.OBBWWWWWWWWWWWWWBBO',
  '.OBBWWWWWWWWWWWWWBBO',
  '.OBBWWWWWWWWWWWWWBBO',
  '.OBBWWWWWWWWWWWWWBBO',
  '.OBBBBBBBBBBBBBBBBBO',
  '..OOBPBPBPBPBPBPBOO.',
  '...OOOOOOOOOOOOOOO..',
  '....................',
];

const MICRO_LED = ['LL'];

const MICRO_FRAME_BACK = [
  'FFFFFFF',
  'F.....F',
  'F.....F',
  'F.....F',
  'F.....F',
  'FFFFFFF',
];

const MICRO_FRAME_FRONT = [
  '#######',
  '#WWWWW#',
  '#WWWWW#',
  '#WWWWW#',
  '#WWWWW#',
  '#######',
];

const CART_PALETTE: Palette = {
  O: 'var(--sg-cart-outline)',
  B: 'var(--sg-cart-body)',
  H: 'var(--sg-cart-hi)',
  G: 'var(--sg-cart-groove)',
  W: 'var(--sg-cart-glass)',
  S: 'var(--sg-cart-sheen)',
  P: 'var(--sg-cart-pin)',
  L: '#F43F5E',
  F: '#C8324F',
  '#': '#F43F5E',
};

// 7-row lowercase pixel font (matching the SlassGear / pixel.tsx family spec).
export const GLYPHS: Record<string, string[]> = {
  r: ['....', '....', '#.##', '##..', '#...', '#...', '#...'],
  i: ['#', '.', '#', '#', '#', '#', '#'],
  f: ['.##', '#..', '###', '#..', '#..', '#..', '#..'],
  t: ['.#.', '.#.', '###', '.#.', '.#.', '.#.', '..#'],
  a: ['....', '....', '.##.', '...#', '.###', '#..#', '.###'],
  m: ['.....', '.....', '##.#.', '#.#.#', '#.#.#', '#.#.#', '#.#.#'],
  e: ['....', '....', '.##.', '#..#', '####', '#...', '.###'],
};

export function layoutWordmark(text: string): {
  letters: {x: number; glyph: string[]}[];
  width: number;
} {
  let x = 0;
  const letters: {x: number; glyph: string[]}[] = [];
  for (const ch of text) {
    if (ch === ' ') {
      x += 2;
      continue;
    }
    const glyph = GLYPHS[ch];
    if (!glyph) continue;
    letters.push({x, glyph});
    x += glyph[0].length + 1;
  }
  return {letters, width: Math.max(0, x - 1)};
}

export function RiftFrameCartridge({scale = 2, label}: {scale?: number; label?: string}) {
  return (
    <PixelSvg w={MICRO_CART_W} h={MICRO_CART_H} scale={scale} label={label} className="rf-cart-svg">
      <Pixels grid={MICRO_SHELL} palette={CART_PALETTE} />
      <Pixels grid={MICRO_LED} palette={CART_PALETTE} x={15} y={2} className="rf-cart-led" />
      <Pixels grid={MICRO_FRAME_BACK} palette={CART_PALETTE} x={5} y={5} className="rf-frame-back" />
      <Pixels grid={MICRO_FRAME_FRONT} palette={CART_PALETTE} x={9} y={7} className="rf-frame-front" />
    </PixelSvg>
  );
}

export function RiftFrameWordmark({scale = 2}: {scale?: number}) {
  const {letters, width} = layoutWordmark('rift frame');
  const totalWidth = width + 1 + 2; // 1px gap + 2x2 crimson full stop
  return (
    <PixelSvg w={totalWidth} h={7} scale={scale} label="Rift Frame" className="rf-wordmark-svg">
      {letters.map((item, idx) => (
        <Pixels key={idx} grid={item.glyph} palette={{'#': 'currentColor'}} x={item.x} y={0} />
      ))}
      <Pixels grid={['##', '##']} palette={{'#': '#F43F5E'}} x={width + 1} y={5} />
    </PixelSvg>
  );
}

// Mini 10x9 cartridge for the SlassGear four-unit bar inside the About dialog.
const MINI_CART = [
  '..OOOOOOO.',
  '.OHBBBBBLO',
  'OHBWWWWBBO',
  'OBBWWWWBBO',
  'OBBWCCWBBO',
  'OBBWCCWBBO',
  'OBBWWWWBBO',
  '.OBPBPBBO.',
  '..OOOOOO..',
];

export function MiniCartridge({color, scale = 2}: {color: string; scale?: number}) {
  return (
    <PixelSvg w={10} h={9} scale={scale} className="sg-mini-cart">
      <Pixels
        grid={MINI_CART}
        palette={{
          O: 'var(--sg-cart-outline)',
          B: 'var(--sg-cart-body)',
          H: 'var(--sg-cart-hi)',
          W: 'var(--sg-cart-glass)',
          P: 'var(--sg-cart-pin)',
          L: color,
          C: color,
        }}
      />
    </PixelSvg>
  );
}

export function BrandLockup({
  onOpenAbout,
  aboutLabel,
  subtitle,
}: {
  onOpenAbout: () => void;
  aboutLabel: string;
  subtitle?: string;
}) {
  return (
    <div className="brand" data-testid="brand-lockup">
      <div className="brand-mark-group" aria-label="Rift Frame">
        <RiftFrameCartridge scale={2} />
        <div className="brand-word">
          <RiftFrameWordmark scale={2} />
          {subtitle && <small>{subtitle}</small>}
        </div>
      </div>
      <button
        type="button"
        className="sg-unit-badge"
        data-testid="sg-about-trigger"
        onClick={onOpenAbout}
        aria-label={aboutLabel}
        title={aboutLabel}
        aria-haspopup="dialog"
      >
        [SG-01]
      </button>
    </div>
  );
}
