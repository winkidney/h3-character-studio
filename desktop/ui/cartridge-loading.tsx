import {UnitLoading} from './slassgear-vi';

// The cartridge goes into its slot and runs while the service starts; when that
// fails it sits half ejected with red LEDs, beside the text that says why.
export function CartridgeLoading({
  state = 'loading',
  label,
  detail,
  compact = false,
}: {
  state?: 'loading' | 'failed';
  label: string;
  detail?: string;
  compact?: boolean;
}) {
  return (
    <div
      className={compact ? 'rf-loading rf-loading-compact' : 'rf-loading'}
      data-state={state}
      data-testid="cartridge-loading"
      role={state === 'failed' ? 'alert' : 'status'}
    >
      <UnitLoading size={compact ? 72 : 120} error={state === 'failed'} />
      <div className="rf-loading-copy">
        <strong className="mono">{label}</strong>
        {detail && <small>{detail}</small>}
      </div>
    </div>
  );
}
