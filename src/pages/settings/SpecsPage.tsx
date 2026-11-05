import { useState, useEffect, useMemo, Fragment } from 'react'
import { useTranslation } from 'react-i18next'
import { useConfirm } from '@/components/ui/useConfirm'
import {
  Plus, Trash2, Check, Pencil, X, ChevronDown, ChevronRight, Search, Loader2, Table2, Download,
} from 'lucide-react'
import PageHeader from '@/components/layout/PageHeader'
import {
  createProduct, getProducts, getVendors,
  type Product, type Vendor,
} from '@/services/vendors'
import { getProductParams, getAllProductParams, getRules } from '@/services/rules'
import {
  getPackagingSpecs,
  createPackagingSpec,
  updatePackagingSpec,
  deletePackagingSpec,
  type PackagingSpec,
} from '@/services/packaging_specs'
import { useAuthStore } from '@/store/authStore'
import { siteLabel, siteOptions, siteTone } from '@/config/sites'
import Select from '@/components/ui/Select'
import SearchSelect from '@/components/ui/SearchSelect'
import HelpButton, { type HelpStep } from '@/components/ui/HelpButton'
import { downloadBlob } from '@/utils/downloadBlob'

/* ------------------------------------------------------------------ */
/* Page help                                                           */
/* ------------------------------------------------------------------ */

/** Reads one page's help steps out of the locale file.
 *
 *  Steps are numbered keys rather than an array: i18next hands back the key
 *  itself for anything missing, so the end of the list is something to detect
 *  rather than to trust a stored count about. */
function pageHelp(
  t: (k: string, o?: Record<string, unknown>) => string,
  page: string,
): HelpStep[] {
  const out: HelpStep[] = []
  for (let i = 1; i <= 12; i++) {
    const heading = t(`help.${page}.s${i}_h`)
    if (!heading || heading.startsWith(`help.${page}`)) break
    out.push({ heading, lines: t(`help.${page}.s${i}_b`).split('\n') })
  }
  return out
}

type SpecDraft = Omit<PackagingSpec, 'id' | 'product_code' | 'vendor_code'>

/* ------------------------------------------------------------------ */
/* Spec row (view + edit)                                              */
/* ------------------------------------------------------------------ */

function SpecRow({
  spec,
  productId,
  presetParam,
  onSaved,
  onDeleted,
}: {
  spec: PackagingSpec | null
  productId: number
  /** Seeds the name of a brand-new row, so filling in a spec for a test the
   *  CP files already report does not mean retyping its name. */
  presetParam?: string
  onSaved: (s: PackagingSpec) => void
  onDeleted?: () => void
}) {
  const { t } = useTranslation('settings')
  const { t: tc } = useTranslation('common')
  const { ask, dialog } = useConfirm()
  const [editing, setEditing] = useState(spec === null)
  const [draft, setDraft] = useState<SpecDraft>(
    spec ?? {
      product_id: productId,
      param_name: presetParam ?? '',
      lower_limit: null,
      upper_limit: null,
      unit: null,
      test_condition: null,
    },
  )
  const [saving, setSaving] = useState(false)

  async function save() {
    if (!draft.param_name.trim()) return
    setSaving(true)
    try {
      const saved = spec
        ? await updatePackagingSpec(spec.id, draft)
        : await createPackagingSpec(draft)
      onSaved(saved)
      setEditing(false)
    } finally {
      setSaving(false)
    }
  }

  function cancel() {
    if (spec === null) onDeleted?.()
    else {
      setDraft({
        product_id: spec.product_id,
        param_name: spec.param_name,
        lower_limit: spec.lower_limit,
        upper_limit: spec.upper_limit,
        unit: spec.unit,
        test_condition: spec.test_condition,
      })
      setEditing(false)
    }
  }

  function remove() {
    if (!spec) return
    ask({ title: t('specs.confirmDelete'), subject: spec.param_name,
          confirmLabel: tc('actions.delete'), danger: true },
        async () => { await deletePackagingSpec(spec.id); onDeleted?.() })
  }

  if (!editing) {
    return (
      <tr className="border-b border-border-light hover:bg-bg-page transition-colors">
      {dialog}
        <td className="px-4 py-2.5 text-sm font-medium text-text-primary">{spec?.param_name}</td>
        <td className="px-3 py-2.5 text-sm text-text-secondary text-right">{spec?.lower_limit ?? '—'}</td>
        <td className="px-3 py-2.5 text-sm text-text-secondary text-right">{spec?.upper_limit ?? '—'}</td>
        <td className="px-3 py-2.5 text-sm text-text-secondary">{spec?.unit ?? '—'}</td>
        <td className="px-3 py-2.5 text-sm text-text-secondary">{spec?.test_condition ?? '—'}</td>
        <td className="px-3 py-2.5 text-right">
          <div className="flex justify-end gap-1">
            {/* A pencil, not a tick. A tick beside a row of limits reads as
                "approve these", and 徐州 read it that way — it has always
                only ever opened the row for editing. The tick on the editing
                row stays a tick: there it really does mean confirm. */}
            <button onClick={() => setEditing(true)} className="p-1 text-text-muted hover:text-accent cursor-pointer">
              <Pencil size={14} />
            </button>
            <button onClick={remove} className="p-1 text-text-muted hover:text-danger cursor-pointer">
              <Trash2 size={14} />
            </button>
          </div>
        </td>
      </tr>
    )
  }

  return (
    <tr className="border-b border-accent/30 bg-bg-page/50">
      <td className="px-2 py-2">
        <input
          className="w-full bg-bg-card border border-border-light px-2 py-1 text-sm text-text-primary outline-none focus:border-accent"
          value={draft.param_name}
          onChange={(e) => setDraft((d) => ({ ...d, param_name: e.target.value }))}
          placeholder={t('specs.paramName')}
        />
      </td>
      <td className="px-2 py-2">
        <input
          type="number"
          step="any"
          className="w-full bg-bg-card border border-border-light px-2 py-1 text-sm text-text-primary outline-none focus:border-accent text-right"
          value={draft.lower_limit ?? ''}
          onChange={(e) =>
            setDraft((d) => ({ ...d, lower_limit: e.target.value === '' ? null : Number(e.target.value) }))
          }
        />
      </td>
      <td className="px-2 py-2">
        <input
          type="number"
          step="any"
          className="w-full bg-bg-card border border-border-light px-2 py-1 text-sm text-text-primary outline-none focus:border-accent text-right"
          value={draft.upper_limit ?? ''}
          onChange={(e) =>
            setDraft((d) => ({ ...d, upper_limit: e.target.value === '' ? null : Number(e.target.value) }))
          }
        />
      </td>
      <td className="px-2 py-2">
        <input
          className="w-full bg-bg-card border border-border-light px-2 py-1 text-sm text-text-primary outline-none focus:border-accent"
          value={draft.unit ?? ''}
          onChange={(e) => setDraft((d) => ({ ...d, unit: e.target.value || null }))}
          placeholder={t('specs.unit')}
        />
      </td>
      <td className="px-2 py-2">
        <input
          className="w-full bg-bg-card border border-border-light px-2 py-1 text-sm text-text-primary outline-none focus:border-accent"
          value={draft.test_condition ?? ''}
          onChange={(e) => setDraft((d) => ({ ...d, test_condition: e.target.value || null }))}
          placeholder={t('specs.testCondition')}
        />
      </td>
      <td className="px-2 py-2">
        <div className="flex justify-end gap-1">
          <button
            onClick={save}
            disabled={saving}
            className="p-1 text-accent hover:text-accent/80 cursor-pointer disabled:opacity-50"
          >
            <Check size={14} />
          </button>
          <button onClick={cancel} className="p-1 text-text-muted hover:text-text-primary cursor-pointer">
            <X size={14} />
          </button>
        </div>
      </td>
    </tr>
  )
}

/* ------------------------------------------------------------------ */
/* Spec group card                                                     */
/* ------------------------------------------------------------------ */

interface SpecGroup {
  productId: number
  productCode: string
  vendorCode: string | null
  domain?: string | null
  specs: PackagingSpec[]
}

function SpecGroupCard({
  group,
  expanded,
  onToggle,
  addingNew,
  onAddClick,
  onAddCancel,
  onSaved,
  onDeletedSpec,
  unset,
  knownCount,
  ready,
}: {
  group: SpecGroup
  expanded: boolean
  onToggle: () => void
  addingNew: boolean
  onAddClick: () => void
  onAddCancel: () => void
  onSaved: (s: PackagingSpec) => void
  onDeletedSpec: (id: number) => void
  /** Parameters this product is known to measure that carry no spec. Worked
   *  out once for the page: the badge has to be legible without opening the
   *  card it sits on. */
  unset: string[]
  /** How many names are known for it at all. Zero is its own situation. */
  knownCount: number
  /** Whether both sources behind `unset` have arrived. */
  ready: boolean
}) {
  const { t } = useTranslation('settings')
  // Two sources, both asked for only once the card is open: the tests this
  // product's CP files report, and the parameters it already has a 審核規則
  // for. CP data alone showed nothing for products whose limits arrived by
  // rules import and never by an uploaded lot — which is most of them.
  const [filling, setFilling] = useState<string | null>(null)
  // Collapsed: these are an offer, and 23 grey rows under 2 real ones reads
  // as a problem rather than as a convenience.
  const [showUnset, setShowUnset] = useState(false)

  return (
    <div className="bg-bg-card border border-border-light">
      <div
        className="flex items-center gap-3 px-4 py-3 cursor-pointer hover:bg-bg-page select-none"
        onClick={onToggle}
      >
        <div className="text-text-muted shrink-0">
          {expanded ? <ChevronDown size={16} /> : <ChevronRight size={16} />}
        </div>
        {group.vendorCode && (
          <span className="px-2 py-0.5 bg-accent/10 text-accent text-xs font-semibold rounded shrink-0">
            {group.vendorCode}
          </span>
        )}
        {group.domain && (
          <span className="px-2 py-0.5 bg-bg-page text-text-secondary text-[11px] font-semibold rounded shrink-0">
            {siteLabel(group.domain)}
          </span>
        )}
        <span className="font-mono text-sm font-semibold text-text-primary">{group.productCode}</span>
        <span className="text-xs text-text-muted">
          {t('specs.specsCount', { count: group.specs.length })}
        </span>
        {/* No warning badge here, unlike 審核規則. compare_specs skips a CP
            parameter with no packaging spec rather than reporting it, so a
            packaging spec covering only some parameters is the design, not a
            gap — and an orange "23 項未設" on a product with two specs was
            raising an alarm about nothing. The names stay available inside
            the card, as an offer. */}
        <div className="ml-auto flex items-center gap-1" onClick={(e) => e.stopPropagation()}>
          <button
            onClick={onAddClick}
            className="p-1.5 text-text-muted hover:text-accent cursor-pointer"
            title={t('specs.addSpecFor')}
          >
            <Plus size={14} />
          </button>
        </div>
      </div>
      {expanded && (
        <div className="overflow-auto border-t border-border-light">
          <table className="w-full text-left">
            <thead className="bg-bg-page">
              <tr className="border-b-2 border-border-light">
                <th className="px-4 py-2.5 text-xs font-semibold text-text-muted uppercase tracking-[1px]">
                  {t('specs.paramName')}
                </th>
                <th className="px-3 py-2.5 text-xs font-semibold text-text-muted uppercase tracking-[1px] text-right">
                  {t('specs.lowerLimit')}
                </th>
                <th className="px-3 py-2.5 text-xs font-semibold text-text-muted uppercase tracking-[1px] text-right">
                  {t('specs.upperLimit')}
                </th>
                <th className="px-3 py-2.5 text-xs font-semibold text-text-muted uppercase tracking-[1px]">
                  {t('specs.unit')}
                </th>
                <th className="px-3 py-2.5 text-xs font-semibold text-text-muted uppercase tracking-[1px]">
                  {t('specs.testCondition')}
                </th>
                <th className="px-3 py-2.5 w-16" />
              </tr>
            </thead>
            <tbody>
              {group.specs.length === 0 && !addingNew && (
                <tr>
                  <td colSpan={6} className="px-4 py-6 text-sm text-text-muted text-center">
                    {t('specs.noSpecs')}
                  </td>
                </tr>
              )}
              {group.specs.map((spec) => (
                <SpecRow
                  key={spec.id}
                  spec={spec}
                  productId={group.productId}
                  onSaved={onSaved}
                  onDeleted={() => onDeletedSpec(spec.id)}
                />
              ))}
              {addingNew && (
                <SpecRow
                  spec={null}
                  productId={group.productId}
                  onSaved={(s) => {
                    onSaved(s)
                    onAddCancel()
                  }}
                  onDeleted={onAddCancel}
                />
              )}
                          {/* Below the real specs and visibly lighter: these are not
                  specs, they are the absence of one. Offered rather than only
                  counted, because typing the name by hand is the part people
                  get wrong. */}
              <tr className="border-t-2 border-border-light bg-bg-page/60">
                <td colSpan={6} className="px-4 py-1.5 text-[11px] text-text-muted">
                  {!ready ? (
                    t('specs.unsetLoading')
                  ) : unset.length > 0 ? (
                    <button
                      onClick={() => setShowUnset((v) => !v)}
                      title={t('specs.unsetWhy')}
                      className="inline-flex items-center gap-1 text-[11px] text-text-muted hover:text-accent cursor-pointer"
                    >
                      {showUnset ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
                      {t('specs.unsetHint', { count: unset.length })}
                    </button>
                  ) : knownCount === 0 ? (
                    t('specs.unsetNoSource')
                  ) : (
                    t('specs.unsetAllCovered', { count: knownCount })
                  )}
                </td>
              </tr>
              {showUnset && unset.map((name) => (
                filling === name ? (
                  <SpecRow
                    key={`fill-${name}`}
                    spec={null}
                    productId={group.productId}
                    presetParam={name}
                    onSaved={(sp) => { onSaved(sp); setFilling(null) }}
                    onDeleted={() => setFilling(null)}
                  />
                ) : (
                  <tr key={`unset-${name}`} className="border-b border-border-light bg-bg-page/30">
                    <td className="px-4 py-2 text-sm text-text-muted">{name}</td>
                    <td className="px-3 py-2 text-right text-sm text-text-muted">—</td>
                    <td className="px-3 py-2 text-right text-sm text-text-muted">—</td>
                    <td className="px-3 py-2 text-sm text-text-muted">—</td>
                    <td className="px-3 py-2 text-sm text-text-muted">—</td>
                    <td className="px-3 py-2 text-right">
                      <button
                        onClick={() => setFilling(name)}
                        className="whitespace-nowrap border border-border-light px-2 py-0.5
                                   text-[11px] text-text-secondary hover:bg-bg-card
                                   hover:text-accent cursor-pointer"
                      >
                        {t('specs.unsetSet')}
                      </button>
                    </td>
                  </tr>
                )
              ))}
</tbody>
          </table>
        </div>
      )}
    </div>
  )
}

/* ------------------------------------------------------------------ */
/* Matrix view: 型號 × 參數, editable in place                          */
/* ------------------------------------------------------------------ */

interface SpecTarget {
  productId: number
  productCode: string
  param: string
  /** Null where the grid shows a slash: this product has no spec for that
   *  parameter yet, and saving creates one. */
  spec: PackagingSpec | null
  x: number
  y: number
}

/* Roughly what the panel measures; only used to keep it on screen. */
const SPEC_EDITOR_W = 340
const SPEC_EDITOR_H = 300

/**
 * One spec, edited where it is read.
 *
 * A cell is 70px wide, so turning the cell itself into an input would have
 * people typing a limit into a box narrower than the number. The unit that
 * makes sense is the spec — one product, one parameter, two limits, a unit
 * and a condition — which is what the row editor edits and what the endpoint
 * takes. Saving goes through those same endpoints, so the audit record is
 * written without this screen knowing about it.
 */
function SpecCellEditor({
  target,
  onClose,
  onSaved,
  onDeleted,
}: {
  target: SpecTarget
  onClose: () => void
  onSaved: (s: PackagingSpec) => void
  onDeleted: (id: number) => void
}) {
  const { t } = useTranslation('settings')
  const { t: tc } = useTranslation('common')
  const { ask, dialog } = useConfirm()
  const { spec } = target
  const [lower, setLower] = useState(spec?.lower_limit != null ? String(spec.lower_limit) : '')
  const [upper, setUpper] = useState(spec?.upper_limit != null ? String(spec.upper_limit) : '')
  const [unit, setUnit] = useState(spec?.unit ?? '')
  const [condition, setCondition] = useState(spec?.test_condition ?? '')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')

  const left = Math.max(8, Math.min(target.x, window.innerWidth - SPEC_EDITOR_W - 8))
  const top = Math.max(8, Math.min(target.y, window.innerHeight - SPEC_EDITOR_H - 8))

  async function save() {
    setSaving(true)
    setError('')
    const body = {
      lower_limit: lower === '' ? null : Number(lower),
      upper_limit: upper === '' ? null : Number(upper),
      unit: unit.trim() || null,
      test_condition: condition.trim() || null,
    }
    try {
      const saved = spec
        ? await updatePackagingSpec(spec.id, body)
        : await createPackagingSpec({
            product_id: target.productId,
            param_name: target.param,
            ...body,
          })
      onSaved(saved)
      onClose()
    } catch (e) {
      // Kept open with the message: closing would throw away what they typed.
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setSaving(false)
    }
  }

  function remove() {
    if (!spec) return
    ask({ title: t('specs.confirmDelete'), subject: spec.param_name,
          confirmLabel: tc('actions.delete'), danger: true },
        async () => {
          await deletePackagingSpec(spec.id)
          onDeleted(spec.id)
          onClose()
        })
  }

  return (
    <>
      {dialog}
      {/* Both layers stay under ConfirmDialog's z-60, or the delete
          confirmation's buttons end up behind a transparent sheet that closes
          the editor instead of confirming. */}
      <div className="fixed inset-0 z-[55]" onClick={onClose} />
      <div
        className="fixed z-[56] w-[340px] border border-border-light bg-bg-card shadow-lg"
        style={{ left, top }}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-2 border-b border-border-light px-3 py-2">
          <div className="min-w-0">
            <div className="truncate font-mono text-[12px] font-bold text-text-primary">
              {target.productCode}
            </div>
            <div className="truncate font-mono text-[11px] text-text-muted">
              {target.param}
            </div>
          </div>
          <button
            onClick={onClose}
            className="shrink-0 p-0.5 text-text-muted hover:text-text-primary cursor-pointer"
          >
            <X size={14} />
          </button>
        </div>

        <div className="grid grid-cols-2 gap-x-3 gap-y-2 px-3 py-3">
          <label className="flex flex-col gap-1">
            <span className="text-[10px] font-semibold uppercase tracking-[0.5px] text-text-muted">
              {t('specs.lowerLimit')}
            </span>
            <input
              type="number"
              step="any"
              value={lower}
              onChange={(e) => setLower(e.target.value)}
              className="w-full border border-border-light bg-bg-page px-2 py-1 text-right text-[12px] tabular-nums text-text-primary outline-none focus:border-accent"
            />
          </label>
          <label className="flex flex-col gap-1">
            <span className="text-[10px] font-semibold uppercase tracking-[0.5px] text-text-muted">
              {t('specs.upperLimit')}
            </span>
            <input
              type="number"
              step="any"
              value={upper}
              onChange={(e) => setUpper(e.target.value)}
              className="w-full border border-border-light bg-bg-page px-2 py-1 text-right text-[12px] tabular-nums text-text-primary outline-none focus:border-accent"
            />
          </label>
          <label className="flex flex-col gap-1">
            <span className="text-[10px] font-semibold uppercase tracking-[0.5px] text-text-muted">
              {t('specs.unit')}
            </span>
            <input
              value={unit}
              onChange={(e) => setUnit(e.target.value)}
              className="w-full border border-border-light bg-bg-page px-2 py-1 text-[12px] text-text-primary outline-none focus:border-accent"
            />
          </label>
          <label className="col-span-2 flex flex-col gap-1">
            <span className="text-[10px] font-semibold uppercase tracking-[0.5px] text-text-muted">
              {t('specs.testCondition')}
            </span>
            <input
              value={condition}
              onChange={(e) => setCondition(e.target.value)}
              className="w-full border border-border-light bg-bg-page px-2 py-1 text-[12px] text-text-primary outline-none focus:border-accent"
            />
          </label>
        </div>

        {error && <p className="px-3 pb-2 text-[11px] text-error">{error}</p>}

        <div className="flex items-center justify-between gap-2 border-t border-border-light px-3 py-2">
          {spec ? (
            <button
              onClick={remove}
              className="flex items-center gap-1 text-[11px] text-text-muted hover:text-error cursor-pointer"
            >
              <Trash2 size={12} /> {tc('actions.delete')}
            </button>
          ) : (
            <span className="text-[11px] text-text-muted">{t('specs.matrixCellNew')}</span>
          )}
          <div className="flex items-center gap-2">
            <button
              onClick={onClose}
              className="px-2.5 py-1 text-[12px] text-text-secondary hover:text-text-primary cursor-pointer"
            >
              {tc('actions.cancel')}
            </button>
            <button
              onClick={save}
              disabled={saving}
              className="flex items-center gap-1.5 bg-accent px-3 py-1 text-[12px] font-medium text-white hover:bg-accent/90 cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed"
            >
              {saving && <Loader2 size={12} className="animate-spin" />}
              {tc('actions.save')}
            </button>
          </div>
        </div>
      </div>
    </>
  )
}

/**
 * Every spec at once: 型號 down, 參數 across, 下限/上限 under each.
 *
 * The card list answers "what are this product's specs". It cannot answer
 * "which products have a limit for this test, and do they agree" without
 * expanding every card, which is the question a spec comparison actually
 * starts from.
 *
 * Deliberately a separate component from 審核規則's matrix rather than a
 * shared one: the two differ in the sub-columns (two against six), in what a
 * cell edits, and in the endpoints behind it. The shared part is a visual
 * language, and parameterising a working, load-bearing grid to save a table
 * header costs more than it returns.
 */
function SpecsMatrixModal({
  groups,
  onClose,
  onSaved,
  onDeleted,
}: {
  groups: SpecGroup[]
  onClose: () => void
  onSaved: (s: PackagingSpec) => void
  onDeleted: (id: number) => void
}) {
  const { t } = useTranslation('settings')
  const [target, setTarget] = useState<SpecTarget | null>(null)
  // A crosshair: the 型號 is frozen far to the left of whatever is under the
  // pointer, so the grid has to keep answering "which 型號" and "which 參數".
  const [hoverRow, setHoverRow] = useState<number | null>(null)
  const [hoverCol, setHoverCol] = useState<number | null>(null)
  const [selProduct, setSelProduct] = useState('')
  const [selParam, setSelParam] = useState('')

  // "All" is an entry in the list, not a separate clear button: the picker
  // shows what is chosen, so undoing the choice belongs where it was made.
  const allProductsLabel = t('specs.matrixAllProducts')
  const allParamsLabel = t('specs.matrixAllParams')

  const productOptions = useMemo(() => {
    const seen = new Set<string>()
    for (const g of groups) seen.add(g.productCode)
    return [allProductsLabel, ...Array.from(seen).sort()]
  }, [groups, allProductsLabel])

  const paramOptions = useMemo(() => {
    const seen = new Set<string>()
    for (const g of groups) {
      if (selProduct && g.productCode !== selProduct) continue
      for (const sp of g.specs) seen.add(sp.param_name)
    }
    return [allParamsLabel, ...Array.from(seen).sort()]
  }, [groups, selProduct, allParamsLabel])

  function pickProduct(v: string) {
    const next = v === allProductsLabel ? '' : v
    setSelProduct(next)
    // The parameter already chosen may not exist for the new product.
    if (
      selParam &&
      !groups.some(
        (g) => (!next || g.productCode === next) &&
               g.specs.some((sp) => sp.param_name === selParam),
      )
    ) {
      setSelParam('')
    }
  }

  const { params, rows, totalParams, units } = useMemo(() => {
    const matched = selProduct
      ? groups.filter((g) => g.productCode === selProduct)
      : groups
    const paramSet = new Set<string>()
    for (const g of matched) for (const sp of g.specs) paramSet.add(sp.param_name)
    const allParams = Array.from(paramSet).sort()
    const paramsArr = selParam ? allParams.filter((x) => x === selParam) : allParams

    // The unit belongs to the parameter, not to each limit, so it goes in the
    // column header — but only where every product agrees on it. Where they
    // disagree the header says nothing rather than picking a winner.
    const unitMap: Record<string, string | null> = {}
    for (const p of paramsArr) {
      const seen = new Set<string>()
      for (const g of matched) {
        for (const sp of g.specs) {
          if (sp.param_name === p && sp.unit) seen.add(sp.unit)
        }
      }
      unitMap[p] = seen.size === 1 ? Array.from(seen)[0] : null
    }

    const rowsArr = matched.map((g) => {
      const byName = new Map<string, PackagingSpec>()
      g.specs.forEach((sp) => byName.set(sp.param_name, sp))
      return {
        productId: g.productId,
        vendorCode: g.vendorCode,
        domain: g.domain ?? null,
        productCode: g.productCode,
        cells: paramsArr.map((x) => byName.get(x) ?? null),
      }
    })
    // Picking a parameter is asking who has a limit for it; a product with
    // none of them would just be a row of slashes.
    const visible = selParam
      ? rowsArr.filter((r) => r.cells.some((c) => c !== null))
      : rowsArr
    return {
      params: paramsArr, rows: visible,
      totalParams: allParams.length, units: unitMap,
    }
  }, [groups, selProduct, selParam])

  // What the crosshair marks while the editor is open: the spec being edited,
  // not whatever the pointer crossed on the way to the panel.
  const pinned = useMemo(
    () => (target
      ? { row: target.productId, col: params.indexOf(target.param) }
      : null),
    [target, params],
  )

  const noValue = t('specs.matrixNoValue')
  const fmt = (v: number | null | undefined) => (v == null ? noValue : String(v))

  /** Anchored under the clicked cell, so the panel appears where the eye is. */
  function openCell(
    e: React.MouseEvent<HTMLTableCellElement>,
    row: { productId: number; productCode: string },
    paramIndex: number,
    spec: PackagingSpec | null,
  ) {
    const r = e.currentTarget.getBoundingClientRect()
    setTarget({
      productId: row.productId,
      productCode: row.productCode,
      param: params[paramIndex],
      spec,
      x: r.left,
      y: r.bottom + 4,
    })
  }

  function exportCsv() {
    const BOM = '﻿'
    const row1 = ['', '', '']
    params.forEach((p) => row1.push(units[p] ? `${p} (${units[p]})` : p, ''))
    const row2 = [t('specs.filterVendor'), t('scores.site'), t('specs.matrixColProduct')]
    params.forEach(() => row2.push(t('specs.lowerLimit'), t('specs.upperLimit')))
    const esc = (v: string) => (/[",\n]/.test(v) ? `"${v.replace(/"/g, '""')}"` : v)
    const lines = [row1, row2].map((r) => r.map(esc).join(','))
    for (const row of rows) {
      const cells: string[] = [
        row.vendorCode ?? '',
        row.domain ? siteLabel(row.domain) : '',
        row.productCode,
      ]
      row.cells.forEach((sp) => {
        cells.push(sp?.lower_limit != null ? String(sp.lower_limit) : '')
        cells.push(sp?.upper_limit != null ? String(sp.upper_limit) : '')
      })
      lines.push(cells.map(esc).join(','))
    }
    const blob = new Blob([BOM + lines.join('\n')], { type: 'text/csv;charset=utf-8' })
    downloadBlob(
      blob, `packaging-specs-matrix-${new Date().toISOString().slice(0, 10)}.csv`)
  }

  const subColLabels = [t('specs.lowerLimit'), t('specs.upperLimit')]
  const subColKeys: ('lower_limit' | 'upper_limit')[] = ['lower_limit', 'upper_limit']

  // One source of truth for the frozen columns: each sticky offset is the
  // running sum of the widths before it. When the two disagree the frozen
  // block eats the left edge of the first value column.
  const W_VENDOR = 48
  const W_SITE = 92
  const W_PRODUCT = 168
  const LEFT_SITE = W_VENDOR
  const LEFT_PRODUCT = W_VENDOR + W_SITE

  return (
    <div
      className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-6"
      onClick={onClose}
    >
      <div
        className="bg-bg-card w-full max-w-[95vw] max-h-[90vh] flex flex-col border border-border-light"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex items-center justify-between gap-4 px-6 py-4 border-b border-border-light shrink-0">
          <div>
            <h3 className="text-base font-heading font-bold text-text-primary">
              {t('specs.matrixTitle')}
            </h3>
            <p className="text-xs text-text-muted mt-0.5">{t('specs.matrixDesc')}</p>
          </div>
          <div className="flex items-center gap-2 ml-auto">
            <SearchSelect
              className="w-52"
              items={productOptions}
              value={selProduct || allProductsLabel}
              onChange={pickProduct}
              searchPlaceholder={t('specs.filterProduct')}
            />
            <SearchSelect
              className="w-52"
              items={paramOptions}
              value={selParam || allParamsLabel}
              onChange={(v) => setSelParam(v === allParamsLabel ? '' : v)}
              searchPlaceholder={t('specs.filterParam')}
            />
            <button
              onClick={exportCsv}
              disabled={rows.length === 0 || params.length === 0}
              className="flex items-center gap-2 px-3 py-1.5 bg-accent text-white text-sm font-medium hover:bg-accent/90 cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed"
            >
              <Download size={14} /> {t('specs.matrixExportCsv')}
            </button>
            <button
              onClick={onClose}
              className="p-1.5 text-text-muted hover:text-text-primary cursor-pointer"
              title={t('specs.matrixClose')}
            >
              <X size={18} />
            </button>
          </div>
        </div>

        {/* Body */}
        <div className="flex-1 overflow-auto min-h-0">
          {rows.length === 0 || params.length === 0 ? (
            <div className="p-12 text-center text-sm text-text-muted">
              {selProduct || selParam
                ? t('specs.matrixNoMatch')
                : t('specs.matrixNoSpecs')}
            </div>
          ) : (
            <table className="text-xs border-collapse" style={{ tableLayout: 'fixed' }}>
              <colgroup>
                <col style={{ width: `${W_VENDOR}px` }} />
                <col style={{ width: `${W_SITE}px` }} />
                <col style={{ width: `${W_PRODUCT}px` }} />
                {params.map((p) => (
                  <Fragment key={`cg-${p}`}>
                    <col style={{ width: '70px' }} />
                    <col style={{ width: '70px' }} />
                  </Fragment>
                ))}
              </colgroup>
              <thead className="sticky top-0 z-20">
                <tr className="bg-bg-page">
                  <th
                    className="sticky z-30 bg-bg-page px-1.5 py-2 text-[11px] font-semibold text-text-muted uppercase tracking-[1px] whitespace-nowrap text-left overflow-hidden"
                    rowSpan={2}
                    style={{ left: 0, boxShadow: 'inset -1px 0 0 var(--color-border-light)' }}
                  >
                    {t('specs.filterVendor')}
                  </th>
                  <th
                    className="sticky z-30 bg-bg-page px-2 py-2 text-[11px] font-semibold text-text-muted uppercase tracking-[1px] whitespace-nowrap text-left"
                    rowSpan={2}
                    style={{ left: LEFT_SITE }}
                  >
                    {t('scores.site')}
                  </th>
                  <th
                    className="sticky z-30 bg-bg-page px-2 py-2 text-[11px] font-semibold text-text-muted uppercase tracking-[1px] whitespace-nowrap text-left"
                    rowSpan={2}
                    style={{
                      left: LEFT_PRODUCT,
                      boxShadow: 'inset -2px 0 0 var(--color-border-light)',
                    }}
                  >
                    {t('specs.matrixColProduct')}
                  </th>
                  {params.map((p, pi) => (
                    <th
                      key={p}
                      colSpan={2}
                      className={`px-3 py-2 text-[11px] font-mono font-semibold text-center whitespace-nowrap border-b border-border-light ${
                        hoverCol === pi ? 'bg-accent text-white' : 'text-text-primary'
                      } ${pi < params.length - 1 ? 'border-r-2 border-border-light' : ''}`}
                    >
                      {p}
                      {units[p] && (
                        <span className={hoverCol === pi ? 'text-white/70' : 'text-text-muted'}>
                          {' '}({units[p]})
                        </span>
                      )}
                    </th>
                  ))}
                </tr>
                <tr className="bg-bg-page">
                  {params.map((p, pi) => (
                    <Fragment key={`sub-${p}`}>
                      {subColLabels.map((lbl, si) => (
                        <th
                          key={`${p}-sub-${si}`}
                          className={`px-2 py-1.5 text-[10px] font-semibold tracking-wide whitespace-nowrap text-right border-b-2 border-border-light ${
                            hoverCol === pi ? 'bg-accent/20 text-accent' : 'text-text-muted'
                          } ${
                            si === 1 && pi < params.length - 1
                              ? 'border-r-2 border-border-light'
                              : ''
                          }`}
                        >
                          {lbl}
                        </th>
                      ))}
                    </Fragment>
                  ))}
                </tr>
              </thead>
              {/* Cleared here rather than per cell: leaving one cell for the
                  next fires leave after enter, so a per-cell handler puts the
                  crosshair out on every move across the row. */}
              <tbody onMouseLeave={() => { setHoverRow(null); setHoverCol(null) }}>
                {rows.map((row) => {
                  const rowLit = pinned
                    ? pinned.row === row.productId
                    : hoverRow === row.productId
                  // The frozen columns are opaque, so a background on the <tr>
                  // never reaches them — and they are the half that matters.
                  const frozenBg = rowLit ? 'bg-accent/20' : 'bg-bg-card'
                  const litRow = () => { setHoverRow(row.productId); setHoverCol(null) }
                  return (
                    <tr
                      key={row.productId}
                      className={`border-b border-border-light ${rowLit ? 'bg-accent/10' : ''}`}
                    >
                      <td
                        onMouseEnter={litRow}
                        className={`sticky z-10 ${frozenBg} px-1.5 py-1.5 whitespace-nowrap overflow-hidden`}
                        style={{
                          left: 0,
                          boxShadow: rowLit
                            ? 'inset 3px 0 0 var(--color-accent), inset -1px 0 0 var(--color-border-light)'
                            : 'inset -1px 0 0 var(--color-border-light)',
                        }}
                      >
                        {row.vendorCode ? (
                          <span className="px-1 py-0.5 bg-accent/10 text-accent text-[10px] font-semibold rounded">
                            {row.vendorCode}
                          </span>
                        ) : (
                          <span className="text-text-muted">—</span>
                        )}
                      </td>
                      <td
                        onMouseEnter={litRow}
                        className={`sticky z-10 ${frozenBg} px-2 py-1.5 whitespace-nowrap`}
                        style={{ left: LEFT_SITE }}
                      >
                        {row.domain ? (
                          <span className={`px-1.5 py-0.5 text-[10px] font-semibold ${siteTone(row.domain)}`}>
                            {siteLabel(row.domain)}
                          </span>
                        ) : (
                          <span className="text-text-muted">—</span>
                        )}
                      </td>
                      <td
                        onMouseEnter={litRow}
                        className={`sticky z-10 ${frozenBg} px-2 py-1.5 font-mono text-[11px] font-semibold whitespace-nowrap overflow-hidden text-ellipsis ${
                          rowLit ? 'text-accent' : 'text-text-primary'
                        }`}
                        style={{
                          left: LEFT_PRODUCT,
                          boxShadow: 'inset -2px 0 0 var(--color-border-light)',
                        }}
                      >
                        {row.productCode}
                      </td>
                      {row.cells.map((spec, pi) => {
                        const colLit = pinned ? pinned.col === pi : hoverCol === pi
                        const cellLit = rowLit && colLit
                        return (
                          <Fragment key={`cell-${row.productId}-${pi}`}>
                            {subColKeys.map((k, si) => {
                              const v = spec?.[k]
                              return (
                                <td
                                  key={`cell-${row.productId}-${pi}-${si}`}
                                  onMouseEnter={() => { setHoverRow(row.productId); setHoverCol(pi) }}
                                  onClick={(e) => openCell(e, row, pi, spec)}
                                  title={t('specs.matrixCellHint')}
                                  className={`cursor-pointer px-2 py-1.5 text-right tabular-nums whitespace-nowrap ${
                                    cellLit
                                      ? 'bg-accent/30 font-semibold text-text-primary'
                                      : colLit ? 'bg-accent/10' : ''
                                  } ${
                                    !cellLit && v == null ? 'text-text-muted' : 'text-text-primary'
                                  } ${
                                    si === 1 && pi < params.length - 1
                                      ? 'border-r-2 border-border-light'
                                      : ''
                                  }`}
                                >
                                  {fmt(v)}
                                </td>
                              )
                            })}
                          </Fragment>
                        )
                      })}
                    </tr>
                  )
                })}
              </tbody>
            </table>
          )}
        </div>

        {/* Footer */}
        <div className="px-6 py-3 border-t border-border-light text-xs text-text-muted shrink-0">
          {t('specs.summary', {
            products: rows.length,
            specs: rows.reduce((n, r) => n + r.cells.filter((c) => c !== null).length, 0),
          })}
          {' · '}
          {t('specs.matrixParamsShown', { shown: params.length, total: totalParams })}
          {' · '}
          <span>{t('specs.matrixEditHint')}</span>
        </div>
      </div>

      {target && (
        <SpecCellEditor
          target={target}
          onClose={() => setTarget(null)}
          onSaved={onSaved}
          onDeleted={onDeleted}
        />
      )}
    </div>
  )
}

/* ------------------------------------------------------------------ */
/* New spec (and, if needed, the 型號 to hang it on)                    */
/* ------------------------------------------------------------------ */

/**
 * Add a packaging spec without going through 審核規則.
 *
 * Every spec here today arrived as a side effect of a 審核規則 import — the
 * 測試條件 column still says "由審核規則 Q2 帶入". That works only for limits
 * that happen to exist as review rules; a packaging limit the vendor measures
 * and nobody wrote a CP rule for has had no way in at all, and a product with
 * no specs could only be reached through the master list's "+".
 *
 * Creation goes through the same endpoints the row editor uses, so the audit
 * trail (create_product / create_spec) is written without this form knowing
 * anything about it.
 */
function NewSpecModal({
  vendors,
  products,
  specs,
  ruleParams,
  isAdmin,
  userDomain,
  defaultSite,
  onClose,
  onCreated,
}: {
  vendors: Vendor[]
  products: Product[]
  specs: PackagingSpec[]
  /** Parameter names per product id that already carry a 審核規則. A spec
   *  mirrors a rule, so those are this 型號's own names too. */
  ruleParams: Record<number, string[]>
  isAdmin: boolean
  userDomain: string | null
  defaultSite: string
  onClose: () => void
  onCreated: () => void
}) {
  const { t } = useTranslation('settings')
  const { t: tc } = useTranslation('common')
  const [vendorCode, setVendorCode] = useState('')
  const [site, setSite] = useState(isAdmin ? defaultSite : (userDomain ?? ''))
  const [productCode, setProductCode] = useState('')
  const [paramName, setParamName] = useState('')
  const [lower, setLower] = useState('')
  const [upper, setUpper] = useState('')
  const [unit, setUnit] = useState('')
  const [condition, setCondition] = useState('')
  const [knownParams, setKnownParams] = useState<string[]>([])
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')

  const vendor = vendors.find((v) => v.code === vendorCode) ?? null

  const siteProducts = useMemo(
    () => products.filter(
      (p) => (!vendor || p.vendor_id === vendor.id) && (p.domain ?? '') === site,
    ),
    [products, vendor, site],
  )
  const existing = siteProducts.find((p) => p.product_code === productCode) ?? null

  // What this product's CP files actually report.
  useEffect(() => {
    if (!existing) { setKnownParams([]); return }
    let stale = false
    getProductParams(existing.id)
      .then((ps) => { if (!stale) setKnownParams(ps) })
      .catch(() => { if (!stale) setKnownParams([]) })
    return () => { stale = true }
  }, [existing])

  // This 型號's own names only. Sibling products are deliberately not a
  // source: 廠商 + 型號 + 電性 is the key, so another model measuring X says
  // nothing about whether this one does — and a list mixing the two cannot be
  // read as either a requirement or a convenience.
  const ownParams = useMemo(() => {
    const names = new Set<string>()
    if (existing) {
      for (const sp of specs) if (sp.product_id === existing.id) names.add(sp.param_name)
      for (const n of ruleParams[existing.id] ?? []) names.add(n)
    }
    return Array.from(names).sort((a, b) => a.localeCompare(b))
  }, [specs, ruleParams, existing])

  const paramOptions = useMemo(() => {
    const seen = new Set<string>()
    const out: string[] = []
    for (const n of [...knownParams, ...ownParams]) {
      if (n && !seen.has(n)) { seen.add(n); out.push(n) }
    }
    return out
  }, [knownParams, ownParams])

  // Already specced on this product. Shown greyed rather than dropped, so
  // someone hunting for the name learns it is here and why it is unavailable.
  const takenParams = useMemo<Record<string, string>>(() => {
    if (!existing) return {}
    const out: Record<string, string> = {}
    for (const sp of specs) {
      if (sp.product_id === existing.id) out[sp.param_name] = t('specs.paramTaken')
    }
    return out
  }, [specs, existing, t])


  const ready = !!vendor && !!productCode.trim() && !!paramName.trim()
    && (isAdmin ? !!site : true)

  async function save() {
    if (!vendor || !ready) return
    if (takenParams[paramName.trim()]) {
      setError(t('specs.paramTakenError', { name: paramName.trim() }))
      return
    }
    setSaving(true)
    setError('')
    try {
      // The endpoint is idempotent on (code, 廠區), so two people typing the
      // same new code land on one product rather than one of them failing.
      const product = existing ?? await createProduct({
        product_code: productCode.trim(),
        vendor_id: vendor.id,
        domain: site || null,
      })
      await createPackagingSpec({
        product_id: product.id,
        param_name: paramName.trim(),
        lower_limit: lower === '' ? null : Number(lower),
        upper_limit: upper === '' ? null : Number(upper),
        unit: unit.trim() || null,
        test_condition: condition.trim() || null,
      })
      onCreated()
      onClose()
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setSaving(false)
    }
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-6"
      onClick={onClose}
    >
      <div
        className="max-h-[85vh] w-full max-w-[520px] overflow-auto bg-bg-card"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between border-b border-border-light px-6 py-4">
          <div>
            <h3 className="font-heading text-base font-bold text-text-primary">
              {t('specs.newSpecTitle')}
            </h3>
            <p className="mt-0.5 text-xs text-text-muted">{t('specs.newSpecDesc')}</p>
          </div>
          <button
            onClick={onClose}
            className="p-1.5 text-text-muted hover:text-text-primary cursor-pointer"
          >
            <X size={18} />
          </button>
        </div>

        {/* <div>, not <label>: a <label> forwards a click anywhere inside it to
            the first labelable control it contains — the dropdown's own trigger
            button — so choosing an item closed the menu and the forwarded click
            reopened it. */}
        <div className="flex flex-col gap-4 px-6 py-5">
          <div className="grid grid-cols-2 gap-4">
            <div className="flex flex-col gap-1.5">
              <span className="text-[11px] font-bold uppercase tracking-[0.5px] text-text-tertiary">
                {t('specs.filterVendor')}
              </span>
              <Select
                value={vendorCode}
                onChange={(v) => { setVendorCode(v); setProductCode('') }}
                options={[
                  { value: '', label: t('specs.newSpecPickVendor') },
                  ...vendors.map((v) => ({ value: v.code, label: `${v.code} — ${v.name}` })),
                ]}
              />
            </div>
            <div className="flex flex-col gap-1.5">
              <span className="text-[11px] font-bold uppercase tracking-[0.5px] text-text-tertiary">
                {t('scores.site')}
              </span>
              {isAdmin ? (
                <Select
                  value={site}
                  onChange={(v) => { setSite(v); setProductCode('') }}
                  options={[
                    { value: '', label: t('specs.newSpecPickSite') },
                    ...siteOptions('').slice(1),
                  ]}
                />
              ) : (
                <span className={`flex h-[38px] items-center px-2 text-[13px] font-semibold ${siteTone(site)}`}>
                  {siteLabel(site)}
                </span>
              )}
            </div>
          </div>

          <div className="flex flex-col gap-1.5">
            <span className="text-[11px] font-bold uppercase tracking-[0.5px] text-text-tertiary">
              {t('specs.newSpecProduct')}
            </span>
            <SearchSelect
              items={siteProducts.map((p) => p.product_code)}
              value={productCode}
              onChange={setProductCode}
              placeholder={t('specs.newSpecPickProduct')}
              disabled={!vendor || (isAdmin && !site)}
              allowCustom
              searchPlaceholder={t('specs.filterProduct')}
              customLabel={(q) => t('specs.newSpecCreateProduct', { code: q })}
            />
            {/* Said before saving, not after: creating a 型號 is the part of
                this form with consequences beyond the one spec. */}
            {productCode && !existing && (
              <span className="text-[11px] text-warning">
                {t('specs.newSpecWillCreate', {
                  code: productCode, site: siteLabel(site),
                })}
              </span>
            )}
          </div>

          <div className="flex flex-col gap-1.5">
            <span className="text-[11px] font-bold uppercase tracking-[0.5px] text-text-tertiary">
              {t('specs.paramName')}
            </span>
            <SearchSelect
              items={paramOptions}
              value={paramName}
              onChange={setParamName}
              placeholder={t('specs.newSpecPickParam')}
              disabled={!productCode}
              unavailable={takenParams}
              allowCustom
              searchPlaceholder={t('specs.filterParam')}
              customLabel={(q) => t('specs.newSpecCustomParam', { name: q })}
            />
            <span className="text-[11px] text-text-muted">
              {knownParams.length === 0
                ? t('specs.newSpecNoCpParams')
                : t('specs.newSpecParamHint')}
            </span>
          </div>

          <div className="grid grid-cols-3 gap-x-4 gap-y-3">
            <label className="flex flex-col gap-1">
              <span className="text-[10px] font-semibold uppercase tracking-[0.5px] text-text-muted">
                {t('specs.lowerLimit')}
              </span>
              <input
                type="number"
                step="any"
                value={lower}
                onChange={(e) => setLower(e.target.value)}
                className="w-full border border-border-light bg-bg-page px-2 py-1.5 text-right text-[13px] tabular-nums text-text-primary outline-none focus:border-accent"
              />
            </label>
            <label className="flex flex-col gap-1">
              <span className="text-[10px] font-semibold uppercase tracking-[0.5px] text-text-muted">
                {t('specs.upperLimit')}
              </span>
              <input
                type="number"
                step="any"
                value={upper}
                onChange={(e) => setUpper(e.target.value)}
                className="w-full border border-border-light bg-bg-page px-2 py-1.5 text-right text-[13px] tabular-nums text-text-primary outline-none focus:border-accent"
              />
            </label>
            <label className="flex flex-col gap-1">
              <span className="text-[10px] font-semibold uppercase tracking-[0.5px] text-text-muted">
                {t('specs.unit')}
              </span>
              <input
                value={unit}
                onChange={(e) => setUnit(e.target.value)}
                className="w-full border border-border-light bg-bg-page px-2 py-1.5 text-[13px] text-text-primary outline-none focus:border-accent"
              />
            </label>
          </div>

          <label className="flex flex-col gap-1">
            <span className="text-[10px] font-semibold uppercase tracking-[0.5px] text-text-muted">
              {t('specs.testCondition')}
            </span>
            <input
              value={condition}
              onChange={(e) => setCondition(e.target.value)}
              className="w-full border border-border-light bg-bg-page px-2 py-1.5 text-[13px] text-text-primary outline-none focus:border-accent"
            />
          </label>

          {error && (
            <div className="bg-badge-fail px-3 py-2 text-[12px] font-medium text-error">
              {error}
            </div>
          )}
        </div>

        <div className="flex justify-end gap-2 border-t border-border-light px-6 py-3">
          <button
            onClick={onClose}
            className="px-4 py-2 text-sm text-text-secondary hover:text-text-primary cursor-pointer"
          >
            {tc('actions.cancel')}
          </button>
          <button
            onClick={save}
            disabled={!ready || saving}
            className="flex items-center gap-2 bg-accent px-5 py-2 text-sm font-medium text-white hover:bg-accent/90 cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed"
          >
            {saving && <Loader2 size={14} className="animate-spin" />}
            {tc('actions.save')}
          </button>
        </div>
      </div>
    </div>
  )
}

/* ------------------------------------------------------------------ */
/* Main page                                                           */
/* ------------------------------------------------------------------ */

const PAGE_SIZE = 10

export default function SpecsPage() {
  const { t } = useTranslation('settings')
  const isAdmin = useAuthStore((s) => s.user?.role === 'admin')
  const [specs, setSpecs] = useState<PackagingSpec[]>([])
  const [products, setProducts] = useState<Product[]>([])
  const [filterVendor, setFilterVendor] = useState('')
  const [filterSite, setFilterSite] = useState('')
  const [filterProduct, setFilterProduct] = useState('')
  const [filterParam, setFilterParam] = useState('')
  const [showEmpty, setShowEmpty] = useState(false)
  const [expanded, setExpanded] = useState<Set<number>>(new Set())
  const [addingNewFor, setAddingNewFor] = useState<number | null>(null)
  const [vendors, setVendors] = useState<Vendor[]>([])
  const [newSpecOpen, setNewSpecOpen] = useState(false)
  const [matrixMode, setMatrixMode] = useState(false)
  // Both keyed by product id, fetched once for the page so the "N 項未設"
  // badge is readable without opening a card. null until each arrives, and
  // nothing is counted until both have: they land at different times, and a
  // badge that says 2 and then 21 for the same product is worse than one that
  // appears a moment late.
  const [cpParams, setCpParams] = useState<Record<string, string[]> | null>(null)
  const [ruleParams, setRuleParams] = useState<Record<number, string[]> | null>(null)
  const sourcesReady = cpParams !== null && ruleParams !== null
  const userDomain = useAuthStore((s) => s.user?.domain ?? null)
  const [loading, setLoading] = useState(true)
  const [page, setPage] = useState(1)

  async function loadSpecs() {
    const data = await getPackagingSpecs()
    setSpecs(data)
    setLoading(false)
  }

  useEffect(() => {
    loadSpecs()
    getProducts().then(setProducts)
    getVendors().then(setVendors).catch(() => setVendors([]))
    getAllProductParams().then(setCpParams).catch(() => setCpParams({}))
    getRules()
      .then((rs) => {
        const by: Record<number, string[]> = {}
        for (const r of rs) (by[r.product_id] ??= []).push(r.param_name)
        setRuleParams(by)
      })
      .catch(() => setRuleParams({}))
  }, [])

  /** A spec created from the modal may have brought a brand-new 型號 with it,
   *  which nothing on this page knows the code or 廠商 of yet. */
  async function reloadAfterCreate() {
    const [fresh, freshProducts] = await Promise.all([
      getPackagingSpecs(), getProducts(),
    ])
    setSpecs(fresh)
    setProducts(freshProducts)
  }

  // Group: all products with packaging specs, plus every product without specs
  // so users can still add specs for them via the master list.
  const groups = useMemo(() => {
    const map = new Map<number, SpecGroup>()

    // Seed from all products so products with zero specs still appear
    for (const p of products) {
      map.set(p.id, {
        productId: p.id,
        productCode: p.product_code,
        vendorCode: p.vendor_code ?? null,
        domain: p.domain ?? null,
        specs: [],
      })
    }

    for (const s of specs) {
      let g = map.get(s.product_id)
      if (!g) {
        g = {
          productId: s.product_id,
          productCode: s.product_code ?? `#${s.product_id}`,
          vendorCode: s.vendor_code ?? null,
          specs: [],
        }
        map.set(s.product_id, g)
      }
      // Keep enrichment current even if `products` hasn't loaded yet
      if (!g.productCode && s.product_code) g.productCode = s.product_code
      if (!g.vendorCode && s.vendor_code) g.vendorCode = s.vendor_code
      g.specs.push(s)
    }

    let arr = Array.from(map.values())
    arr.sort((a, b) => {
      const vc = (a.vendorCode ?? '').localeCompare(b.vendorCode ?? '')
      if (vc !== 0) return vc
      return a.productCode.localeCompare(b.productCode)
    })
    if (filterVendor) arr = arr.filter((g) => g.vendorCode === filterVendor)
    if (filterSite) arr = arr.filter((g) => (g.domain ?? '') === filterSite)
    if (filterProduct) {
      const q = filterProduct.toLowerCase()
      arr = arr.filter((g) => g.productCode.toLowerCase().includes(q))
    }
    if (filterParam) {
      const q = filterParam.toLowerCase()
      arr = arr
        .map((g) => ({ ...g, specs: g.specs.filter((s) => s.param_name.toLowerCase().includes(q)) }))
        .filter((g) => g.specs.length > 0)
    }
    if (!showEmpty) arr = arr.filter((g) => g.specs.length > 0)
    return arr
  }, [specs, products, filterVendor, filterSite, filterProduct, filterParam, showEmpty])

  // How many products the toggle would reveal, before it is switched on.
  const emptyCount = useMemo(
    () => products.filter((p) => !specs.some((sp) => sp.product_id === p.id)).length,
    [products, specs],
  )

  // Measured at CP or already judged by a rule, with no packaging spec to
  // compare against — exactly the gap 規格比較 exists to close.
  const knownByProduct = useMemo(() => {
    const out: Record<number, string[]> = {}
    if (!cpParams || !ruleParams) return out
    for (const g of groups) {
      const seen = new Set<string>()
      const list: string[] = []
      for (const n of [...(cpParams[String(g.productId)] ?? []),
                       ...(ruleParams[g.productId] ?? [])]) {
        if (n && !seen.has(n)) { seen.add(n); list.push(n) }
      }
      out[g.productId] = list
    }
    return out
  }, [groups, cpParams, ruleParams])

  const unsetByProduct = useMemo(() => {
    const out: Record<number, string[]> = {}
    if (!sourcesReady) return out
    for (const g of groups) {
      const have = new Set(g.specs.map((sp) => sp.param_name))
      out[g.productId] = (knownByProduct[g.productId] ?? []).filter((n) => !have.has(n))
    }
    return out
  }, [groups, knownByProduct, sourcesReady])

  const totalSpecsShown = useMemo(
    () => groups.reduce((n, g) => n + g.specs.length, 0),
    [groups],
  )

  const totalPages = Math.max(1, Math.ceil(groups.length / PAGE_SIZE))
  const currentPage = Math.min(page, totalPages)
  const pagedGroups = groups.slice((currentPage - 1) * PAGE_SIZE, currentPage * PAGE_SIZE)

  // Reset to first page whenever filters change
  useEffect(() => {
    setPage(1)
  }, [filterVendor, filterSite, filterProduct, filterParam, showEmpty])

  const vendorOptions = useMemo(() => {
    const set = new Set<string>()
    for (const s of specs) if (s.vendor_code) set.add(s.vendor_code)
    for (const p of products) if (p.vendor_code) set.add(p.vendor_code)
    return Array.from(set).sort()
  }, [specs, products])

  const isExpanded = (pid: number) => expanded.has(pid) || !!filterParam

  function toggleExpand(pid: number) {
    setExpanded((prev) => {
      const next = new Set(prev)
      if (next.has(pid)) next.delete(pid)
      else next.add(pid)
      return next
    })
  }

  function handleSaved(saved: PackagingSpec) {
    setSpecs((prev) => {
      const idx = prev.findIndex((s) => s.id === saved.id)
      if (idx >= 0) {
        const next = [...prev]
        // Preserve enrichment when backend create/update doesn't populate them
        next[idx] = {
          ...saved,
          product_code: saved.product_code ?? prev[idx].product_code,
          vendor_code: saved.vendor_code ?? prev[idx].vendor_code,
        }
        return next
      }
      // New spec: enrich from another spec or from product list
      const sibling = prev.find((s) => s.product_id === saved.product_id)
      const product = products.find((p) => p.id === saved.product_id)
      return [
        ...prev,
        {
          ...saved,
          product_code: saved.product_code ?? sibling?.product_code ?? product?.product_code ?? null,
          vendor_code: saved.vendor_code ?? sibling?.vendor_code ?? product?.vendor_code ?? null,
        },
      ]
    })
  }

  function handleDeletedSpec(specId: number) {
    setSpecs((prev) => prev.filter((s) => s.id !== specId))
  }

  return (
    <div className="p-9 pl-11 flex flex-col gap-6">
      <PageHeader
        title={t('specs.title')}
        subtitle={t('specs.desc')}
        titleAfter={
          <HelpButton
            title={t('help.specs.title')}
            label={t('help.specs.label')}
            steps={pageHelp(t, 'specs')}
          />
        }
        actions={
          <button
            onClick={() => setNewSpecOpen(true)}
            className="flex items-center gap-2 whitespace-nowrap bg-accent px-4 py-2 text-sm font-medium text-white hover:bg-accent/90 cursor-pointer"
          >
            <Plus size={16} /> {t('specs.newSpecTitle')}
          </button>
        }
      />

      {matrixMode && (
        <SpecsMatrixModal
          groups={groups}
          onClose={() => setMatrixMode(false)}
          onSaved={handleSaved}
          onDeleted={handleDeletedSpec}
        />
      )}

      {newSpecOpen && (
        <NewSpecModal
          vendors={vendors}
          products={products}
          specs={specs}
          ruleParams={ruleParams ?? {}}
          isAdmin={isAdmin}
          userDomain={userDomain}
          defaultSite={filterSite}
          onClose={() => setNewSpecOpen(false)}
          onCreated={reloadAfterCreate}
        />
      )}

      {/* Filter bar */}
      <div className="flex flex-wrap items-center gap-4 bg-bg-card border border-border-light px-4 py-3">
        {isAdmin && (
          <div className="flex items-center gap-2">
            <label className="text-xs font-semibold text-text-muted uppercase tracking-[1px]">
              {t('scores.site')}
            </label>
            <Select
              className="w-28"
              value={filterSite}
              onChange={setFilterSite}
              options={siteOptions(t('scores.allSites'))}
            />
          </div>
        )}
        <div className="flex items-center gap-2">
          <label className="text-xs font-semibold text-text-muted uppercase tracking-[1px]">
            {t('specs.filterVendor')}
          </label>
          <Select
            className="w-32"
            value={filterVendor}
            onChange={setFilterVendor}
            options={[{ value: '', label: t('specs.allVendors') }, ...vendorOptions.map((v) => ({ value: v, label: v }))]}
          />
        </div>
        <div className="flex items-center gap-2">
          <Search size={14} className="text-text-muted" />
          <input
            type="text"
            placeholder={t('specs.filterProduct')}
            value={filterProduct}
            onChange={(e) => setFilterProduct(e.target.value)}
            className="bg-bg-card border border-border-light px-2 py-1 text-sm text-text-primary outline-none focus:border-accent w-44"
          />
        </div>
        <div className="flex items-center gap-2">
          <Search size={14} className="text-text-muted" />
          <input
            type="text"
            placeholder={t('specs.filterParam')}
            value={filterParam}
            onChange={(e) => setFilterParam(e.target.value)}
            className="bg-bg-card border border-border-light px-2 py-1 text-sm text-text-primary outline-none focus:border-accent w-44"
          />
        </div>
        <label className="flex items-center gap-1.5 text-xs text-text-secondary cursor-pointer">
          <input
            type="checkbox"
            checked={showEmpty}
            onChange={(e) => setShowEmpty(e.target.checked)}
            className="accent-accent"
          />
          {t('specs.showEmpty', { count: emptyCount })}
        </label>
        {/* A view mode belongs with the list it switches, not up in the page
            header beside the action that creates things. */}
        <div className="ml-auto flex items-center gap-3 text-xs text-text-muted">
          <button
            onClick={() => setMatrixMode(true)}
            disabled={groups.length === 0}
            className="flex items-center gap-1.5 border border-border-light bg-bg-card
                       px-2.5 py-1 text-text-secondary hover:bg-bg-page
                       disabled:opacity-40 disabled:cursor-not-allowed cursor-pointer"
          >
            <Table2 size={13} /> {t('specs.matrixView')}
          </button>
          <span>{t('specs.summary', { products: groups.length, specs: totalSpecsShown })}</span>
        </div>
      </div>

      {/* Groups */}
      {loading ? (
        <p className="text-sm text-text-muted">…</p>
      ) : groups.length === 0 ? (
        <div className="bg-bg-card border border-border-light p-8 text-center">
          <p className="text-sm text-text-muted">{t('specs.noSpecsAtAll')}</p>
        </div>
      ) : (
        <div className="flex flex-col gap-3">
          {pagedGroups.map((group) => (
            <SpecGroupCard
              key={group.productId}
              group={group}
              expanded={isExpanded(group.productId)}
              onToggle={() => toggleExpand(group.productId)}
              addingNew={addingNewFor === group.productId}
              onAddClick={() => {
                setAddingNewFor(group.productId)
                setExpanded((prev) => new Set(prev).add(group.productId))
              }}
              onAddCancel={() => setAddingNewFor(null)}
              onSaved={handleSaved}
              unset={unsetByProduct[group.productId] ?? []}
              knownCount={(knownByProduct[group.productId] ?? []).length}
              ready={sourcesReady}
              onDeletedSpec={handleDeletedSpec}
            />
          ))}
          {totalPages > 1 && (
            <div className="flex items-center justify-center gap-3 pt-2">
              <button
                onClick={() => setPage((p) => Math.max(1, p - 1))}
                disabled={currentPage <= 1}
                className="px-3 py-1.5 border border-border-light text-sm text-text-secondary hover:bg-bg-page cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed"
              >
                {t('pagination.prev')}
              </button>
              <span className="text-sm text-text-muted tabular-nums">
                {t('pagination.pageInfo', { page: currentPage, total: totalPages })}
              </span>
              <button
                onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                disabled={currentPage >= totalPages}
                className="px-3 py-1.5 border border-border-light text-sm text-text-secondary hover:bg-bg-page cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed"
              >
                {t('pagination.next')}
              </button>
            </div>
          )}
        </div>
      )}
    </div>
  )
}
