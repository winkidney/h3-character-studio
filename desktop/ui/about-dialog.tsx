import {ExternalLinkIcon, XIcon} from 'lucide-react';
import {Button} from '@/components/ui/button';
import {Dialog, DialogClose, DialogContent, DialogDescription, DialogHeader, DialogTitle} from '@/components/ui/dialog';
import {version as studioVersion} from '../package.json';
import unitSprite from '../branding/sg-01-unit-64.png';
import {MiniCartridge} from './brand';
import {useI18n} from './i18n';

const SLASSGEAR_UNITS = [
  {code: 'SG-00', name: 'Magi Dock', zhName: '代理指挥台', color: '#F59E0B', path: '/'},
  {code: 'SG-01', name: 'Rift Frame', zhName: '像素角色工坊', color: '#F43F5E', path: '/downloads/#h3-character-studio', current: true},
  {code: 'SG-02', name: 'Null Matte', zhName: '序列帧抠图工坊', color: '#22D3EE', path: '/apps/matting/'},
  {code: 'SG-03', name: 'Tape Deck', zhName: '本地作曲工坊', color: '#4ADE80', path: '/'},
  {code: 'SG-06', name: 'Beat Cel', zhName: '像素动画节拍台', color: '#F472B6', path: '/apps/cadence/'},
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
            <span className="eyebrow">SLASSGEAR // UNIT NAMEPLATE</span>
            <DialogTitle>SG-01 Rift Frame</DialogTitle>
            <DialogDescription>{t('about.subtitle')}</DialogDescription>
          </div>
          <DialogClose asChild>
            <Button size="icon-sm" variant="ghost" aria-label={t('editor.close')}>
              <XIcon />
            </Button>
          </DialogClose>
        </DialogHeader>
        <div className="about-body">
          <div className="about-bay" aria-hidden="true">
            <span className="about-bay-code">[SG-01]</span>
            <img
              src={unitSprite}
              width={128}
              height={128}
              alt="SG-01 Rift Frame unit sprite"
              className="about-unit-sprite"
            />
            <span className="about-bay-spec">64×64 · 2× NN</span>
          </div>
          <div className="about-dossier">
            <div className="about-title-row">
              <strong>Rift Frame</strong>
              <span className="about-version mono">v{ver}</span>
            </div>
            <p className="about-engine mono">{t('about.engine')}</p>
            <p className="about-archive">{t('about.archive')}</p>
            <div className="about-tags mono">
              <span>MIT</span>
              <span>Offline-First</span>
              <span>#F43F5E</span>
            </div>
          </div>
        </div>
        <div className="about-hangar" aria-label={t('about.suiteLabel')}>
          <div className="about-hangar-grid">
            {SLASSGEAR_UNITS.map(unit => {
              const title = locale === 'zh-CN' ? `${unit.name} · ${unit.zhName}` : unit.name;
              if ('current' in unit && unit.current) {
                return (
                  <div
                    key={unit.code}
                    className="about-unit-chip current"
                    style={{'--unit-color': unit.color} as React.CSSProperties}
                    aria-current="true"
                  >
                    <MiniCartridge color={unit.color} scale={2} />
                    <span>
                      <b className="mono">{unit.code}</b>
                      <small>{unit.name}</small>
                    </span>
                  </div>
                );
              }
              return (
                <button
                  key={unit.code}
                  type="button"
                  className="about-unit-chip"
                  style={{'--unit-color': unit.color} as React.CSSProperties}
                  title={`${unit.code} ${title} — slassgear.com`}
                  onClick={() => openUnit(unit.path)}
                >
                  <MiniCartridge color={unit.color} scale={2} />
                  <span>
                    <b className="mono">{unit.code}</b>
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
