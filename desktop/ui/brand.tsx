import {UnitLockup} from './slassgear-vi';

// Top bar: animated cartridge, pixel wordmark and the badge that opens the nameplate.
export function BrandLockup({onOpenAbout, aboutLabel}: {onOpenAbout: () => void; aboutLabel: string}) {
  return (
    <div className="brand sg-host" data-testid="brand-lockup">
      <UnitLockup />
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
