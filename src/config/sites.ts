// Short site (廠區) labels for AD domain codes — mirrors AD_DOMAINS on the
// backend (server/app/services/ad_auth.py). Used to badge which site a lot
// belongs to (mainly for admins, who see every site).
export const SITE_LABELS: Record<string, string> = {
  PANJIT: '台灣',
  PYNMAX: '璟茂',
  WXPJ: '無錫',
  PJWS: '深圳',
  GDPJ: '蘇州',
  PJXZ: '徐州',
  PJSD: '山東',
}

/** Friendly short label for a domain code; '未分廠' for null/legacy lots. */
export function siteLabel(domain?: string | null): string {
  if (!domain) return '未分廠'
  return SITE_LABELS[domain] ?? domain
}

/** Options for a site filter Select: an "all sites" entry (value '') + every site. */
export function siteOptions(allLabel: string): { value: string; label: string }[] {
  return [
    { value: '', label: allLabel },
    ...Object.keys(SITE_LABELS).map((code) => ({ value: code, label: siteLabel(code) })),
  ]
}

/**
 * A colour per 廠區, for the badges an administrator scans down a long list.
 *
 * Low-saturation tints rather than full hues: the terracotta accent is the one
 * saturated colour in this interface and these must not compete with it. Each
 * is distinguishable from its neighbours at badge size, and from the warning
 * amber and error red that appear on the same row.
 *
 * Returned as a full class string because Tailwind only emits classes it can
 * see written out — a template literal built at runtime would be purged.
 */
const SITE_TONE: Record<string, string> = {
  PANJIT: 'bg-[#E3EDF2] text-[#3C5A68]',   // 台灣 — slate blue
  PYNMAX: 'bg-[#EAE6F0] text-[#54496B]',   // 璟茂 — muted violet
  WXPJ:   'bg-[#E2EEE6] text-[#3B6349]',   // 無錫 — green
  PJWS:   'bg-[#F1E7DC] text-[#6B5236]',   // 深圳 — tan
  GDPJ:   'bg-[#E6EDE3] text-[#4D6141]',   // 蘇州 — olive
  PJXZ:   'bg-[#F4E4E0] text-[#7A4336]',   // 徐州 — clay
  PJSD:   'bg-[#E8E9F0] text-[#4A4E68]',   // 山東 — indigo grey
}

const SITE_TONE_FALLBACK = 'bg-bg-page text-text-secondary'

/** Badge classes for a 廠區; the neutral tone for an unassigned/unknown one. */
export function siteTone(domain?: string | null): string {
  if (!domain) return SITE_TONE_FALLBACK
  return SITE_TONE[domain] ?? SITE_TONE_FALLBACK
}

/**
 * The 廠區 a given user may actually assign something to.
 *
 * A site user may keep a template or product, or share it with everyone — but
 * handing one to a *different* site has no undo and is an administrator's
 * call, so the server rejects it. Offering all seven sites in the dropdown
 * therefore guaranteed a 403 for six of them: the control was showing choices
 * that could not be made.
 *
 * `unassignedLabel` leads the list because that is the other thing a site may
 * legitimately pick.
 */
export function assignableSiteOptions(
  unassignedLabel: string,
  userDomain?: string | null,
  isAdmin = false,
): { value: string; label: string }[] {
  const all = Object.keys(SITE_LABELS).map((code) => ({ value: code, label: siteLabel(code) }))
  const allowed = isAdmin
    ? all
    : all.filter((o) => o.value === userDomain)
  return [{ value: '', label: unassignedLabel }, ...allowed]
}
