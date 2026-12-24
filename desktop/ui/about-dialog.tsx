import {ExternalLinkIcon, XIcon} from 'lucide-react';
import {Button} from '@/components/ui/button';
import {Dialog, DialogClose, DialogContent, DialogDescription, DialogHeader, DialogTitle} from '@/components/ui/dialog';
import {version as studioVersion} from '../package.json';
import {UnitLogo, UnitPlate} from './slassgear-vi';
import {useI18n} from './i18n';

const SLASSGEAR_UNITS = [
  {id: '00', name: 'Magi Dock', zhName: '代理指挥台', color: '#F59E0B', path: '/'},
  {id: '01', name: 'Rift Frame', zhName: '像素角色工坊', color: '#F43F5E', path: '/downloads/#h3-character-studio', current: true},
  {id: '02', name: 'Null Matte', zhName: '序列帧抠图工坊', color: '#22D3EE', path: '/apps/matting/'},
  {id: '03', name: 'Tape Deck', zhName: '本地作曲工坊', color: '#4ADE80', path: '/'},
  {id: '04', name: 'Shot Rail', zhName: '视频导演台', color: '#A855F7', path: '/tools/shot-rail/'},
  {id: '05', name: 'The Silent Cartographer', zhName: '安静制图机', color: '#3B82F6', path: '/tools/silent-cartographer/'},
  {id: '06', name: 'Beat Cel', zhName: '像素动画节拍台', color: '#F472B6', path: '/apps/cadence/'},
] as const;

export function AboutDialog({
  open,
  onOpenChange,
  release,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  release?: string;
}) {
  const {t, locale} = useI18n();
  const ver = release || studioVersion;
  const openUnit = (pathSuffix: string) => {
    void window.studio.openSlassgear(pathSuffix).catch(() => false);
  };
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="about-dialog" data-testid="about-dialog" showCloseButton={false}>
        <DialogHeader className="dialog-head about-head">
          <div className="about-head-meta">
            <DialogTitle>
              SG-01 Rift Frame <span className="about-version mono">v{ver}</span>
            </DialogTitle>
            <DialogDescription>{t('about.subtitle')}</DialogDescription>
          </div>
          <DialogClose asChild>
            <Button size="icon-sm" variant="ghost" aria-label={t('editor.close')}>
              <XIcon />
            </Button>
          </DialogClose>
        </DialogHeader>
        <div className="about-body">
          <UnitPlate lang={locale === 'zh-CN' ? 'zh' : 'en'} />
          <div className="about-dossier">
            <p className="about-engine mono">{t('about.engine')}</p>
            <p className="about-archive">{t('about.archive')}</p>
            <div className="about-tags mono">
              <span data-testid="about-license">{t('about.license')}</span>
              <span>Offline-First</span>
            </div>
            <p className="about-license-note">
              {t('about.licenseNote')}{' '}
              <button type="button" className="about-site-link" onClick={() => void window.studio.showLicenses().catch(() => false)}>
                {t('about.licenseFiles')}
              </button>
            </p>
            <p className="about-license-note" data-testid="about-h3-note">{t('about.h3Note')}</p>
          </div>
        </div>
        <div className="about-hangar" aria-label={t('about.suiteLabel')}>
          <div className="about-hangar-grid">
            {SLASSGEAR_UNITS.map(unit => {
              const title = locale === 'zh-CN' ? `${unit.name} · ${unit.zhName}` : unit.name;
              if ('current' in unit && unit.current) {
                return (
                  <div
                    key={unit.id}
                    className="about-unit-chip sg-host current"
                    style={{'--unit-color': unit.color} as React.CSSProperties}
                    aria-current="true"
                  >
                    <UnitLogo id={unit.id} size={24} still />
                    <span className="about-unit-name">
                      <b className="mono">SG-{unit.id}</b>
                      <small>{unit.name}</small>
                    </span>
                  </div>
                );
              }
              return (
                <button
                  key={unit.id}
                  type="button"
                  className="about-unit-chip sg-host"
                  style={{'--unit-color': unit.color} as React.CSSProperties}
                  title={`SG-${unit.id} ${title} — slassgear.com`}
                  onClick={() => openUnit(unit.path)}
                >
                  <UnitLogo id={unit.id} size={24} still />
                  <span className="about-unit-name">
                    <b className="mono">SG-{unit.id}</b>
                    <small>{unit.name}</small>
                  </span>
                  <ExternalLinkIcon className="about-unit-ext" aria-hidden="true" />
                </button>
              );
            })}
          </div>
          <footer className="about-footer mono">
            <span>SlassGear · winkidney</span>
            <button type="button" className="about-site-link" onClick={() => openUnit('/')}>
              slassgear.com
            </button>
          </footer>
        </div>
      </DialogContent>
    </Dialog>
  );
}
