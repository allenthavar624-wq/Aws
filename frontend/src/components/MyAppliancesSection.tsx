import { useMemo, useRef, useState } from 'react'
import {
  AlertCircle,
  Check,
  CheckCircle2,
  Coffee,
  CookingPot,
  Fan,
  Flame,
  Info,
  Microwave,
  Pencil,
  Plug,
  Plus,
  Refrigerator,
  Save,
  Snowflake,
  Thermometer,
  Trash2,
  Tv,
  WashingMachine,
  Zap,
} from 'lucide-react'
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import type {
  ApplianceCatalogItem,
  HouseholdApplianceConfig,
} from '../types'

const ICON_MAP: Record<string, typeof Flame> = {
  Flame,
  Thermometer,
  Snowflake,
  Refrigerator,
  WashingMachine,
  CookingPot,
  Microwave,
  Coffee,
  Zap,
  Tv,
  Fan,
  Plug,
}

interface MyAppliancesSectionProps {
  catalog: ApplianceCatalogItem[]
  selectedAppliances: HouseholdApplianceConfig[]
  savedAppliances: HouseholdApplianceConfig[]
  billingCycleDays: number
  meterProjectedUnits: number | null
  isDemoSample: boolean
  loading: boolean
  saving: boolean
  errorMsg: string | null
  savedBanner: boolean
  onChangeAppliances: (next: HouseholdApplianceConfig[]) => void
  onSaveAppliances: () => Promise<void>
}

function validateApplianceItem(
  item: HouseholdApplianceConfig,
  maxDays: number
): string | null {
  if (!item.name.trim()) return 'Appliance name cannot be empty.'
  if (!Number.isFinite(item.wattage) || item.wattage <= 0 || item.wattage > 25000) {
    return `Wattage for "${item.name}" must be between 1 W and 25,000 W.`
  }
  if (!Number.isInteger(item.quantity) || item.quantity < 1 || item.quantity > 50) {
    return `Quantity for "${item.name}" must be a whole number (1–50).`
  }
  if (!Number.isFinite(item.daily_hours) || item.daily_hours < 0 || item.daily_hours > 24) {
    return `Daily hours for "${item.name}" must be between 0 and 24.`
  }
  if (!Number.isFinite(item.days_per_month) || item.days_per_month < 0 || item.days_per_month > maxDays) {
    return `Days per month for "${item.name}" must be between 0 and ${maxDays}.`
  }
  return null
}

export function MyAppliancesSection({
  catalog,
  selectedAppliances,
  savedAppliances,
  billingCycleDays,
  meterProjectedUnits,
  isDemoSample,
  loading,
  saving,
  errorMsg,
  savedBanner,
  onChangeAppliances,
  onSaveAppliances,
}: MyAppliancesSectionProps) {
  const [editingId, setEditingId] = useState<string | null>(null)
  const [showAvailable, setShowAvailable] = useState<boolean>(true)
  const availableSectionRef = useRef<HTMLDivElement | null>(null)

  const maxAllowedDays = Math.max(31, billingCycleDays)
  const selectedIds = useMemo(
    () => new Set(selectedAppliances.map((a) => a.appliance_id)),
    [selectedAppliances]
  )

  const availableCatalog = useMemo(
    () => catalog.filter((item) => !selectedIds.has(item.appliance_id)),
    [catalog, selectedIds]
  )

  const catalogById = useMemo(() => {
    const map = new Map<string, ApplianceCatalogItem>()
    for (const c of catalog) map.set(c.appliance_id, c)
    return map
  }, [catalog])

  const computedRows = useMemo(() => {
    const cycle = Math.max(1, billingCycleDays)
    const raw = selectedAppliances.map((a) => {
      const meta = catalogById.get(a.appliance_id)
      const effectiveDays = Math.min(Math.max(0, Number(a.days_per_month) || 0), cycle)
      const w = Math.max(0, Number(a.wattage) || 0)
      const q = Math.max(0, Number(a.quantity) || 0)
      const h = Math.max(0, Number(a.daily_hours) || 0)
      const dailyKwh = Math.round(((w * q * h) / 1000) * 100) / 100
      const estimatedKwh = Math.round(((w * q * h * effectiveDays) / 1000) * 100) / 100
      return {
        ...a,
        meta,
        effectiveDays,
        dailyKwh,
        estimatedKwh,
      }
    })
    raw.sort((a, b) => b.estimatedKwh - a.estimatedKwh || a.name.localeCompare(b.name))
    const totalKwh = Math.round(raw.reduce((sum, r) => sum + r.estimatedKwh, 0) * 100) / 100
    return raw.map((r) => ({
      ...r,
      sharePct: totalKwh > 0 ? Math.round(((r.estimatedKwh / totalKwh) * 100) * 10) / 10 : 0,
    }))
  }, [selectedAppliances, catalogById, billingCycleDays])

  const totalEstimatedKwh = useMemo(
    () => Math.round(computedRows.reduce((sum, r) => sum + r.estimatedKwh, 0) * 100) / 100,
    [computedRows]
  )
  const highestAppliance = computedRows.length > 0 && totalEstimatedKwh > 0 ? computedRows[0] : null

  const validationErrors = useMemo(() => {
    const errs: Record<string, string> = {}
    for (const item of selectedAppliances) {
      const msg = validateApplianceItem(item, maxAllowedDays)
      if (msg) errs[item.appliance_id] = msg
    }
    return errs
  }, [selectedAppliances, maxAllowedDays])

  const hasValidationError = Object.keys(validationErrors).length > 0
  const hasUnsavedChanges = useMemo(
    () => JSON.stringify(selectedAppliances.map(({ updated_at: _u, ...rest }) => rest)) !==
      JSON.stringify(savedAppliances.map(({ updated_at: _u, ...rest }) => rest)),
    [selectedAppliances, savedAppliances]
  )

  const handleAddAppliance = (item: ApplianceCatalogItem) => {
    const nextItem: HouseholdApplianceConfig = {
      appliance_id: item.appliance_id,
      name: item.name,
      wattage: item.default_wattage,
      quantity: item.default_quantity,
      daily_hours: item.default_daily_hours,
      days_per_month: Math.min(item.default_days_per_month, billingCycleDays),
    }
    onChangeAppliances([...selectedAppliances, nextItem])
    setEditingId(item.appliance_id)
  }

  const handleRemoveAppliance = (applianceId: string) => {
    onChangeAppliances(selectedAppliances.filter((a) => a.appliance_id !== applianceId))
    if (editingId === applianceId) setEditingId(null)
  }

  const handleUpdateField = (
    applianceId: string,
    patch: Partial<HouseholdApplianceConfig>
  ) => {
    onChangeAppliances(
      selectedAppliances.map((a) => (a.appliance_id === applianceId ? { ...a, ...patch } : a))
    )
  }

  const meterComparison = useMemo(() => {
    if (meterProjectedUnits === null || selectedAppliances.length === 0) return null
    const diff = Math.round((meterProjectedUnits - totalEstimatedKwh) * 10) / 10
    if (totalEstimatedKwh > meterProjectedUnits + 5) {
      return {
        tone: 'amber' as const,
        text: `Your appliance estimate (${totalEstimatedKwh} units) exceeds your meter-based monthly estimate (${meterProjectedUnits} units). Configured daily hours or wattages may be higher than actual use.`,
      }
    }
    if (diff > 25) {
      return {
        tone: 'blue' as const,
        text: `Your meter-based estimate (${meterProjectedUnits} units) is ${diff} units above your selected appliances (${totalEstimatedKwh} units). The difference is potentially unexplained usage such as unlisted or standby devices.`,
      }
    }
    return {
      tone: 'green' as const,
      text: `Your appliance estimate (${totalEstimatedKwh} units) closely matches your meter-based monthly projection (${meterProjectedUnits} units).`,
    }
  }, [meterProjectedUnits, selectedAppliances.length, totalEstimatedKwh])

  return (
    <section className="rounded-3xl bg-white border border-slate-200/80 p-5 sm:p-6 shadow-sm space-y-6">
      {/* Header */}
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-lg font-bold text-slate-900">My Appliances</h3>
            {hasUnsavedChanges ? (
              <span className="text-[11px] font-semibold px-2.5 py-0.5 rounded-full bg-amber-50 text-amber-800 border border-amber-200">
                Unsaved changes
              </span>
            ) : selectedAppliances.length > 0 ? (
              <span className="text-[11px] font-semibold px-2.5 py-0.5 rounded-full bg-green-50 text-green-800 border border-green-200">
                Saved to household
              </span>
            ) : null}
          </div>
          <p className="text-sm text-slate-600">
            Select the appliances you use at home to get more accurate electricity predictions.
          </p>
          {isDemoSample && (
            <p className="text-xs text-slate-500 flex items-center gap-1.5 pt-0.5">
              <Info className="h-3.5 w-3.5 text-green-700 shrink-0" />
              Sample home presets do not overwrite your personal saved appliances; select only what you own below.
            </p>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => {
              setShowAvailable(true)
              window.setTimeout(() => {
                availableSectionRef.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
              }, 30)
            }}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-slate-200 bg-white hover:bg-slate-50 text-xs font-semibold text-slate-700 cursor-pointer transition"
          >
            <Plus className="h-3.5 w-3.5 text-green-700" />
            Add Appliance
          </button>
          <button
            type="button"
            disabled={saving || loading || hasValidationError}
            onClick={() => void onSaveAppliances()}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-green-700 hover:bg-green-800 text-white text-xs font-semibold cursor-pointer transition disabled:opacity-50"
          >
            <Save className="h-3.5 w-3.5" />
            {saving ? 'Saving...' : 'Save Appliances'}
          </button>
        </div>
      </div>

      {/* API / Validation Feedback */}
      {errorMsg && (
        <div className="rounded-2xl bg-red-50 border border-red-200 p-3.5 text-xs text-red-700 flex items-start gap-2">
          <AlertCircle className="h-4 w-4 shrink-0 mt-0.5 text-red-600" />
          <span>{errorMsg}</span>
        </div>
      )}

      {savedBanner && !hasUnsavedChanges && (
        <div className="rounded-2xl bg-green-50 border border-green-200 p-3.5 text-xs text-green-800 flex items-center gap-2">
          <CheckCircle2 className="h-4 w-4 shrink-0 text-green-700" />
          <span>Your selected appliances are saved to this household and will stay intact on refresh.</span>
        </div>
      )}

      {/* Group A: Selected Appliances */}
      <div className="space-y-3">
        <div className="flex items-center justify-between">
          <h4 className="text-xs font-bold uppercase tracking-wider text-slate-500">
            Selected Appliances ({selectedAppliances.length})
          </h4>
          {selectedAppliances.length > 0 && (
            <span className="text-xs text-slate-500">
              Suggested wattages are simplified estimates—tap Edit to customize
            </span>
          )}
        </div>

        {loading && selectedAppliances.length === 0 ? (
          <p className="text-xs text-slate-500 py-3">Loading saved appliances...</p>
        ) : selectedAppliances.length === 0 ? (
          <div className="rounded-2xl bg-[#f8faf8] border border-dashed border-slate-300 p-6 text-center space-y-2.5">
            <Plug className="h-7 w-7 mx-auto text-slate-400" />
            <p className="text-sm font-semibold text-slate-800">No appliances selected yet</p>
            <p className="text-xs text-slate-600 max-w-md mx-auto">
              Choose only the appliances you own from &quot;Available Appliances&quot; below. Your meter readings always
              remain the primary source for your bill estimate.
            </p>
            <button
              type="button"
              onClick={() => {
                setShowAvailable(true)
                availableSectionRef.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
              }}
              className="mt-1 inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-green-700 hover:bg-green-800 text-white text-xs font-semibold cursor-pointer transition"
            >
              <Plus className="h-3.5 w-3.5" />
              Add Appliance
            </button>
          </div>
        ) : (
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-3.5">
            {computedRows.map((row) => {
              const Icon = ICON_MAP[row.meta?.icon || 'Plug'] || Plug
              const isEditing = editingId === row.appliance_id
              const itemErr = validationErrors[row.appliance_id]

              return (
                <div
                  key={row.appliance_id}
                  className={`rounded-2xl border p-4 space-y-3 transition ${
                    itemErr
                      ? 'border-red-300 bg-red-50/30'
                      : isEditing
                      ? 'border-green-600 bg-green-50/30'
                      : 'border-slate-200/80 bg-[#f8faf8]'
                  }`}
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="flex items-start gap-2.5 min-w-0">
                      <div className="h-9 w-9 rounded-xl bg-white border border-slate-200 text-green-700 flex items-center justify-center shrink-0">
                        <Icon className="h-4 w-4" />
                      </div>
                      <div className="min-w-0">
                        <div className="text-sm font-bold text-slate-900 truncate">{row.name}</div>
                        <div className="text-xs font-semibold text-green-800 mt-0.5">
                          ~{row.estimatedKwh} units / {billingCycleDays} days ({row.sharePct}%)
                        </div>
                      </div>
                    </div>

                    <div className="flex items-center gap-1 shrink-0">
                      <button
                        type="button"
                        onClick={() => setEditingId(isEditing ? null : row.appliance_id)}
                        className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg bg-white border border-slate-200 hover:bg-slate-100 text-[11px] font-semibold text-slate-700 cursor-pointer"
                      >
                        {isEditing ? <Check className="h-3 w-3 text-green-700" /> : <Pencil className="h-3 w-3" />}
                        <span>{isEditing ? 'Done' : 'Edit'}</span>
                      </button>
                      <button
                        type="button"
                        aria-label={`Remove ${row.name}`}
                        onClick={() => handleRemoveAppliance(row.appliance_id)}
                        className="p-1.5 rounded-lg bg-white border border-slate-200 hover:bg-red-50 hover:border-red-200 text-slate-500 hover:text-red-700 cursor-pointer"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  </div>

                  {!isEditing ? (
                    <div className="flex flex-wrap gap-1.5 text-[11px] text-slate-600">
                      <span className="px-2 py-0.5 rounded-full bg-white border border-slate-200">
                        {row.wattage} W (est.)
                      </span>
                      <span className="px-2 py-0.5 rounded-full bg-white border border-slate-200">
                        Qty: {row.quantity}
                      </span>
                      <span className="px-2 py-0.5 rounded-full bg-white border border-slate-200">
                        {row.daily_hours} hrs/day
                      </span>
                      <span className="px-2 py-0.5 rounded-full bg-white border border-slate-200">
                        {row.days_per_month} days/month
                      </span>
                    </div>
                  ) : (
                    <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5 pt-1 text-xs">
                      <div className="col-span-2 sm:col-span-4">
                        <label className="block text-[11px] font-medium text-slate-600 mb-1">Appliance name</label>
                        <input
                          type="text"
                          maxLength={80}
                          value={row.name}
                          onChange={(e) => handleUpdateField(row.appliance_id, { name: e.target.value })}
                          className="w-full rounded-xl border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900"
                        />
                      </div>
                      <div>
                        <label className="block text-[11px] font-medium text-slate-600 mb-1">Wattage (W, est.)</label>
                        <input
                          type="number"
                          min={1}
                          max={25000}
                          step={10}
                          value={row.wattage}
                          onChange={(e) =>
                            handleUpdateField(row.appliance_id, { wattage: Number(e.target.value) })
                          }
                          className="w-full rounded-xl border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900"
                        />
                      </div>
                      <div>
                        <label className="block text-[11px] font-medium text-slate-600 mb-1">Quantity</label>
                        <input
                          type="number"
                          min={1}
                          max={50}
                          step={1}
                          value={row.quantity}
                          onChange={(e) =>
                            handleUpdateField(row.appliance_id, {
                              quantity: Math.round(Number(e.target.value)),
                            })
                          }
                          className="w-full rounded-xl border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900"
                        />
                      </div>
                      <div>
                        <label className="block text-[11px] font-medium text-slate-600 mb-1">Daily hrs (0–24)</label>
                        <input
                          type="number"
                          min={0}
                          max={24}
                          step={0.25}
                          value={row.daily_hours}
                          onChange={(e) =>
                            handleUpdateField(row.appliance_id, { daily_hours: Number(e.target.value) })
                          }
                          className="w-full rounded-xl border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900"
                        />
                      </div>
                      <div>
                        <label className="block text-[11px] font-medium text-slate-600 mb-1">
                          Days (0–{maxAllowedDays})
                        </label>
                        <input
                          type="number"
                          min={0}
                          max={maxAllowedDays}
                          step={1}
                          value={row.days_per_month}
                          onChange={(e) =>
                            handleUpdateField(row.appliance_id, { days_per_month: Number(e.target.value) })
                          }
                          className="w-full rounded-xl border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900"
                        />
                      </div>
                    </div>
                  )}

                  {row.meta?.variable_duty_cycle && (
                    <p className="text-[11px] text-slate-500">
                      Simplified duty-cycle estimate: average wattage and equivalent running hours approximate compressor or
                      thermostat cycling.
                    </p>
                  )}

                  {itemErr && <p className="text-xs font-medium text-red-700">{itemErr}</p>}
                </div>
              )
            })}
          </div>
        )}
      </div>

      {/* Explanatory Recharts Bar Chart (Estimated Appliance Consumption) */}
      {selectedAppliances.length > 0 && (
        <div className="rounded-2xl bg-[#f8faf8] border border-slate-200/80 p-4 sm:p-5 space-y-4">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <h4 className="text-base font-bold text-slate-900">Estimated Appliance Consumption</h4>
              <p className="text-xs text-slate-500 mt-0.5">
                Explanatory breakdown for a {billingCycleDays}-day cycle (separate from actual meter readings — never
                double-counted).
              </p>
            </div>
            <div className="flex flex-wrap gap-3 text-xs">
              <div className="rounded-xl bg-white border border-slate-200 px-3 py-2">
                <div className="text-slate-500 text-[11px]">Total Appliance Estimate</div>
                <div className="font-bold text-slate-900">{totalEstimatedKwh} units</div>
              </div>
              {highestAppliance && (
                <div className="rounded-xl bg-white border border-green-200 px-3 py-2">
                  <div className="text-slate-500 text-[11px]">Highest Configured Load</div>
                  <div className="font-bold text-green-800">
                    {highestAppliance.name} ({highestAppliance.estimatedKwh} u)
                  </div>
                </div>
              )}
            </div>
          </div>

          <div style={{ height: Math.max(180, computedRows.length * 44) }} className="w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart
                data={computedRows}
                layout="vertical"
                margin={{ top: 4, right: 24, left: 10, bottom: 4 }}
              >
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" horizontal={false} />
                <XAxis
                  type="number"
                  stroke="#64748b"
                  fontSize={11}
                  tickLine={false}
                  unit=" u"
                />
                <YAxis
                  type="category"
                  dataKey="name"
                  stroke="#334155"
                  fontSize={11}
                  tickLine={false}
                  width={130}
                />
                <Tooltip
                  formatter={(value) => [`${Number(value ?? 0)} units`, 'Estimated usage']}
                  contentStyle={{
                    borderRadius: '12px',
                    borderColor: '#cbd5e1',
                    fontSize: '12px',
                  }}
                />
                <Bar dataKey="estimatedKwh" name="Estimated kWh" radius={[0, 8, 8, 0]} maxBarSize={26}>
                  {computedRows.map((entry, idx) => (
                    <Cell
                      key={entry.appliance_id}
                      fill={idx === 0 ? '#15803d' : '#4ade80'}
                    />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>

          {meterComparison && (
            <div
              className={`rounded-xl p-3 text-xs border ${
                meterComparison.tone === 'amber'
                  ? 'bg-amber-50 border-amber-200 text-amber-900'
                  : meterComparison.tone === 'blue'
                  ? 'bg-sky-50 border-sky-200 text-sky-900'
                  : 'bg-green-50 border-green-200 text-green-900'
              }`}
            >
              {meterComparison.text}
            </div>
          )}
        </div>
      )}

      {/* Group B: Available Appliances */}
      <div ref={availableSectionRef} className="space-y-3 pt-1 border-t border-slate-100">
        <div className="flex items-center justify-between">
          <h4 className="text-xs font-bold uppercase tracking-wider text-slate-500">
            Available Appliances ({availableCatalog.length})
          </h4>
          {selectedAppliances.length > 0 && (
            <button
              type="button"
              onClick={() => setShowAvailable((v) => !v)}
              className="text-xs font-semibold text-green-700 hover:text-green-900 cursor-pointer"
            >
              {showAvailable ? 'Hide catalog' : 'Show catalog'}
            </button>
          )}
        </div>

        {(showAvailable || selectedAppliances.length === 0) && (
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
            {availableCatalog.map((item) => {
              const Icon = ICON_MAP[item.icon] || Plug
              return (
                <button
                  key={item.appliance_id}
                  type="button"
                  onClick={() => handleAddAppliance(item)}
                  className="text-left rounded-2xl border border-slate-200/90 bg-white hover:border-green-600 hover:bg-green-50/40 p-3.5 transition cursor-pointer flex items-start gap-3 group"
                >
                  <div className="h-9 w-9 rounded-xl bg-green-50 text-green-700 group-hover:bg-green-700 group-hover:text-white flex items-center justify-center shrink-0 transition">
                    <Icon className="h-4 w-4" />
                  </div>
                  <div className="min-w-0 flex-1 space-y-0.5">
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs font-bold text-slate-900 truncate">{item.name}</span>
                      <span className="text-[11px] font-semibold text-green-700 shrink-0">+ Add</span>
                    </div>
                    <div className="text-[11px] font-medium text-slate-500">
                      Typical est. ~{item.default_wattage} W • {item.default_daily_hours}h/day
                    </div>
                    <p className="text-[11px] text-slate-500 line-clamp-2">{item.description}</p>
                  </div>
                </button>
              )
            })}
          </div>
        )}
      </div>
    </section>
  )
}
