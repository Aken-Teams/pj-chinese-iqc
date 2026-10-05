import { useTranslation } from 'react-i18next'

/**
 * The three 審核 grades, by the names 徐州 asked for: CP / TMTT / 特規
 * (previously shown as Q1 / Q2 / Q3).
 *
 * Only the display names changed. The API fields, database columns and the
 * `q1_*` / `q2_*` / `q3_*` identifiers throughout the code still carry the old
 * spelling — renaming those would be a migration with no benefit to anyone
 * reading the screen.
 *
 * They label columns in the review, settings and analysis namespaces alike, so
 * the strings live in `common` and every caller reads them from here rather
 * than hardcoding a Chinese word into a component.
 */
export function useLevelNames() {
  const { t } = useTranslation('common')
  return {
    cp: t('level.cp'),
    tmtt: t('level.tmtt'),
    special: t('level.special'),
  }
}
