import type { PostProcessorModule } from 'i18next'

/**
 * Each 廠區's names for the review grades.
 *
 * 徐州 named them CP / TMTT / 特規. 岡山 judges against the 成品測規's
 * Probing (內規) and QC limits, and "TMTT" means nothing there. The grades
 * are the same three columns underneath (q1 / q2 / q3), so only the words
 * change — and they appear in some thirty strings across every page.
 * Rewriting the finished text is the one place that catches them all.
 */
type Words = { tmtt: string; special: RegExp; specialWord: string }

const SITE_LEVEL_WORDS: Record<string, Record<string, Words>> = {
  PANJIT: {
    'zh-TW': { tmtt: '內規', special: /特規|特规/g, specialWord: 'QC' },
    'zh-CN': { tmtt: '内规', special: /特規|特规/g, specialWord: 'QC' },
    en: { tmtt: 'Probing', special: /\bSpecial\b/g, specialWord: 'QC' },
  },
}

let currentSite: string | null = null

/** Called whenever the signed-in user changes. */
export function setLevelSite(domain?: string | null) {
  currentSite = domain ?? null
}

/** The text as `site` would read it, in `lang`. Pure; exported for checks. */
export function rewriteForSite(value: string, site: string | null, lang: string): string {
  const bySite = site ? SITE_LEVEL_WORDS[site] : undefined
  if (!bySite || typeof value !== 'string') return value
  const words = bySite[lang] ?? bySite[lang.split('-')[0]] ?? bySite['zh-TW']
  return value.replace(/TMTT/g, words.tmtt).replace(words.special, words.specialWord)
}

export const siteLevelsPostProcessor: PostProcessorModule = {
  type: 'postProcessor',
  name: 'siteLevels',
  process(value, _key, options, translator) {
    const lang = (options as { lng?: string })?.lng
      ?? (translator as { language?: string })?.language ?? 'zh-TW'
    return rewriteForSite(value, currentSite, lang)
  },
}
