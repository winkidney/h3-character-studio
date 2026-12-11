import {translate, useI18n, type Message} from './i18n';

/** A localized problem with its evidence: conflicting character colors are shown as swatches. */
export function IssueText({issue, className = 'card-issue'}: {issue: Message; className?: string}) {
  const {t} = useI18n();
  const colors = issue.values?.colors;
  return <p className={className}>
    {translate(t, issue)}
    {Array.isArray(colors) && colors.length > 0 && <span className="issue-swatches" aria-hidden="true">
      {colors.map(color => <span key={color} title={color} style={{background: color}}/>)}
    </span>}
  </p>;
}
