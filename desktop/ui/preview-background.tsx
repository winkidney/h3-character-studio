import {createContext, useContext} from 'react';
import {RadioGroup} from 'radix-ui';
import {useI18n, type PreviewBackground} from './i18n';

export const previewBackgrounds: PreviewBackground[] = ['checker','gray','black','white'];

// One Studio preference: every preview shares the background, so switching in one keeps the others in step.
const Background = createContext<{value: PreviewBackground; set: (value: PreviewBackground) => void}>(
  {value: 'checker', set: () => {}});
export const PreviewBackgroundProvider = Background.Provider;

// nokey: arrow keys move between swatches, never the selected canvas card.
export function PreviewBackgroundSwitch({labelledBy}: {labelledBy?: string}) {
  const {t} = useI18n();
  const {value, set} = useContext(Background);
  return <RadioGroup.Root className="preview-bg-switch nokey" value={value} onValueChange={next => set(next as PreviewBackground)}
    {...labelledBy ? {'aria-labelledby': labelledBy} : {'aria-label': t('preview.background')}}>
    {previewBackgrounds.map(background => <RadioGroup.Item key={background} value={background} data-bg={background}
      aria-label={t(`preview.bg.${background}`)} title={t(`preview.bg.${background}`)}/>)}
  </RadioGroup.Root>;
}
