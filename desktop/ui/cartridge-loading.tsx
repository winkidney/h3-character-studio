import {Pixels, PixelSvg, type Palette} from './pixel';

// Plan A cartridge insertion loading animation (32x38 grid):
// Beat 1 (0-25%): chamfered cartridge drops into dark-steel slot in steps(4)
// Beat 2 (25-50%): 3 crimson LEDs light up sequentially (1 -> 2 -> 3)
// Beat 3 (50-100%): twin crimson frames alternate stepping offset in glass window
// Failed state: cartridge pops up half-notch (-3px) and 3 LEDs slow-blink red.
const LOAD_W = 32;
const LOAD_H = 38;

const CART_BODY = [
  '.......OOOOOOOOOOOOOOOOOOOOO....',
  '......OHHHHHBBBBBBBBBBBBBBBBO...',
  '.....OHHBBBGGGGGGGBBKKKKKKKKBO..',
  '....OHBBBBGGGGGGGGBBKWWWWWWKBO..',
  '...OHBBBBBGGGGGGGBBBKWWWWWWKBO..',
  '..OHBBBBBBBBBBBBBBBBKKKKKKKKBO..',
  '.OHBWWWWWWWWWWWWWWWWWWWWWWWBBO..',
  '.OHBWSWWWWWWWWWWWWWWWWWWWWWBBO..',
  '.OBBWWWWWWWWWWWWWWWWWWWWWWWBBO..',
  '.OBBWWWWWWWWWWWWWWWWWWWWWWWBBO..',
  '.OBBWWWWWWWWWWWWWWWWWWWWWWWBBO..',
  '.OBBWWWWWWWWWWWWWWWWWWWWWWWBBO..',
  '.OBBWWWWWWWWWWWWWWWWWWWWWWWBBO..',
  '.OBBWWWWWWWWWWWWWWWWWWWWWWWBBO..',
  '.OBBWWWWWWWWWWWWWWWWWWWWWWWBBO..',
  '.OBBWWWWWWWWWWWWWWWWWWWWWWWBBO..',
  '.OBBWWWWWWWWWWWWWWWWWWWWWWWBBO..',
  '.OBBWWWWWWWWWWWWWWWWWWWWWWWBBO..',
  '.OBBWWWWWWWWWWWWWWWWWWWWWWWBBO..',
  '.OBBWWWWWWWWWWWWWWWWWWWWWWWBBO..',
  '.OBBWWWWWWWWWWWWWWWWWWWWWWWBBO..',
  '.OBBGGGWWWWWWWWWWWWWBBBBBBBBBO..',
  '.OBBGHGGWWWWWWWWWWWBBKKKKKKKKO..',
  '.OBBGGGGWWWWWWWWWWBBNWWWWWWWNBO.',
  '.OBBGGGWWWWWWWWWWWBBNWWWWWWWNBO.',
  '.OBBBBBBBBBBBBBBBBBBNWWWWWWWNBO.',
  '.OBBBBBBBBBBBBBBBBBBKKKKKKKKBBO.',
  '..OOBBPPBPPBPPBPPBPPBPPBPPBBOO..',
  '...OOBPPBPPBPPBPPBPPBPPBPPBOO...',
  '....OOOOOOOOOOOOOOOOOOOOOOOO....',
];

// Crisp "01" stamp inside bottom-right plate (x=21, y=23 -> cols 21..27, rows 23..26)
const STAMP_01 = [
  '.NN..N.',
  'N.N.NN.',
  'N.N..N.',
  '.NN.NNN',
];

// Single 1x2 LED bar inside top-right recess (recess interior: cols 21..26, rows 3..4)
const LED_BAR = ['L', 'L'];

// Twin crimson frames inside the smoked glass window (cols 4..26, rows 6..20)
const FRAME_BACK = [
  'FFFFFFFFFF',
  'FF......FF',
  'FF......FF',
  'FF......FF',
  'FF......FF',
  'FF......FF',
  'FFFFFFFFFF',
];

const FRAME_FRONT = [
  '##########',
  '##WWWWWW##',
  '##WWWWWW##',
  '##WWWWWW##',
  '##WWWWWW##',
  '##WWWWWW##',
  '##########',
];

// Fixed dark-steel dock slot at the bottom of the 32x38 canvas (y=32..37)
const DOCK_SLOT = [
  'OOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOO',
  'OHHHHHHHHHHHHHHHHHHHHHHHHHHHHHHO',
  'OBBDDDDDDDDDDDDDDDDDDDDDDDDDDBBO',
  'OBBDDDDDDDDDDDDDDDDDDDDDDDDDDBBO',
  'OBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBO',
  'OOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOO',
];

const PALETTE: Palette = {
  O: 'var(--sg-cart-outline)',
  B: 'var(--sg-cart-body)',
  H: 'var(--sg-cart-hi)',
  G: 'var(--sg-cart-groove)',
  K: 'var(--sg-cart-recess)',
  W: 'var(--sg-cart-glass)',
  S: 'var(--sg-cart-sheen)',
  P: 'var(--sg-cart-pin)',
  N: 'var(--sg-cart-stamp)',
  D: 'var(--sg-slot-well)',
  L: '#F43F5E',
  F: '#BE2E4A',
  '#': '#F43F5E',
};

export function CartridgeLoading({
  state = 'loading',
  label,
  detail,
  scale = 2,
  compact = false,
}: {
  state?: 'loading' | 'failed';
  label: string;
  detail?: string;
  scale?: number;
  compact?: boolean;
}) {
  return (
    <div
      className={compact ? 'rf-loading rf-loading-compact' : 'rf-loading'}
      data-state={state}
      data-testid="cartridge-loading"
      role={state === 'failed' ? 'alert' : 'status'}
    >
      <PixelSvg w={LOAD_W} h={LOAD_H} scale={scale} label={label} className="rf-loading-svg">
        <g transform="translate(0 4)">
          <g className="rf-load-cart">
            <Pixels grid={CART_BODY} palette={PALETTE} />
            <Pixels grid={STAMP_01} palette={{N: 'var(--sg-cart-pin)'}} x={21} y={23} />
            <Pixels grid={LED_BAR} palette={PALETTE} x={21} y={3} className="rf-led rf-led-1" />
            <Pixels grid={LED_BAR} palette={PALETTE} x={23} y={3} className="rf-led rf-led-2" />
            <Pixels grid={LED_BAR} palette={PALETTE} x={25} y={3} className="rf-led rf-led-3" />
            <Pixels grid={FRAME_BACK} palette={PALETTE} x={7} y={8} className="rf-load-back" />
            <Pixels grid={FRAME_FRONT} palette={PALETTE} x={13} y={12} className="rf-load-front" />
          </g>
        </g>
        <Pixels grid={DOCK_SLOT} palette={PALETTE} x={0} y={32} className="rf-dock-slot" />
      </PixelSvg>
      <div className="rf-loading-copy">
        <strong className="mono">{label}</strong>
        {detail && <small>{detail}</small>}
      </div>
    </div>
  );
}
