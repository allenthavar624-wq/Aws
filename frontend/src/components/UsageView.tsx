import { AlertTriangle, Flame, History, Snowflake, Zap } from 'lucide-react'
import type {
  AnalyzeResponse,
  ApplianceCatalogItem,
  DetectiveResponse,
  HouseholdApplianceConfig,
  MeterHistoryItem,
  TariffConfig,
} from '../types'
import { MeterReadingCard } from './MeterReadingCard'
import { MyAppliancesSection } from './MyAppliancesSection'
import { UsageChart } from './UsageChart'

interface UsageViewProps {
  analysis: AnalyzeResponse | null
  detective: DetectiveResponse | null
  tariffs: TariffConfig[]
  tariffId: string
  onSelectTariff: (id: string) => void
  lastClosingReading: number
  onChangeLastClosingReading: (val: number) => void
  currentReading: number | ''
  onChangeCurrentReading: (val: number | '') => void
  readingDate: string
  onChangeReadingDate: (val: string) => void
  daysElapsed: number
  onChangeDaysElapsed: (val: number) => void
  billingCycleDays: number
  awayDays: number
  onChangeAwayDays: (val: number) => void
  heaterHours: number
  onChangeHeaterHours: (val: number) => void
  heaterWatts: number
  onChangeHeaterWatts: (val: number) => void
  geyserMins: number
  onChangeGeyserMins: (val: number) => void
  miscUses: number
  onChangeMiscUses: (val: number) => void
  acOff: boolean
  onChangeAcOff: (val: boolean) => void
  loading: boolean
  errorMsg: string | null
  readingSavedBanner: boolean
  onSubmitReading: () => Promise<void>
  historyItems: MeterHistoryItem[]
  historyNextToken: string | null
  historyLoading: boolean
  historyError: string | null
  persistenceWarning: string | null
  onLoadMoreHistory: () => void
  applianceCatalog: ApplianceCatalogItem[]
  selectedAppliances: HouseholdApplianceConfig[]
  savedAppliances: HouseholdApplianceConfig[]
  savedMeterProjectedUnits?: number | null
  isDemoSample: boolean
  appliancesLoading: boolean
  appliancesSaving: boolean
  appliancesError: string | null
  appliancesSavedBanner: boolean
  onChangeAppliances: (next: HouseholdApplianceConfig[]) => void
  onSaveAppliances: () => Promise<void>
}

export function UsageView({
  analysis,
  detective,
  tariffs,
  tariffId,
  onSelectTariff,
  lastClosingReading,
  onChangeLastClosingReading,
  currentReading,
  onChangeCurrentReading,
  readingDate,
  onChangeReadingDate,
  daysElapsed,
  onChangeDaysElapsed,
  billingCycleDays,
  awayDays,
  onChangeAwayDays,
  heaterHours,
  onChangeHeaterHours,
  heaterWatts,
  onChangeHeaterWatts,
  geyserMins,
  onChangeGeyserMins,
  miscUses,
  onChangeMiscUses,
  acOff,
  onChangeAcOff,
  loading,
  errorMsg,
  readingSavedBanner,
  onSubmitReading,
  historyItems,
  historyNextToken,
  historyLoading,
  historyError,
  persistenceWarning,
  onLoadMoreHistory,
  applianceCatalog,
  selectedAppliances,
  savedAppliances,
  savedMeterProjectedUnits = null,
  isDemoSample,
  appliancesLoading,
  appliancesSaving,
  appliancesError,
  appliancesSavedBanner,
  onChangeAppliances,
  onSaveAppliances,
}: UsageViewProps) {
  const proj = analysis?.projection
  const isOverLimit = proj ? proj.projected_bill.units > proj.cliff_limit_units : false
  const hasUnsavedDraft =
    currentReading !== '' &&
    !historyItems.some((h) => h.meter_reading === Number(currentReading) && h.days_elapsed === daysElapsed)

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-2xl font-bold text-slate-900">My usage</h2>
        <p className="text-sm text-slate-600 mt-1">
          See how much electricity you have used, update your meter reading, and spot high-usage appliances.
        </p>
      </div>

      {/* Clear 4-Metric Usage Strip */}
      {analysis && proj && currentReading !== '' && (
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 sm:gap-4">
          <div className="rounded-3xl bg-white border border-slate-200/80 p-4 shadow-xs">
            <div className="text-xs text-slate-500">Used this month</div>
            <div className="text-2xl font-bold text-slate-900 mt-1">{analysis.units_used_so_far} units</div>
            <div className="text-[11px] text-slate-500 mt-1">Over {proj.days_elapsed} days</div>
          </div>

          <div className="rounded-3xl bg-white border border-slate-200/80 p-4 shadow-xs">
            <div className="text-xs text-slate-500">Daily average</div>
            <div className="text-2xl font-bold text-slate-900 mt-1">{proj.actual_daily_kwh} units</div>
            <div className="text-[11px] text-slate-500 mt-1">Per day so far</div>
          </div>

          <div className="rounded-3xl bg-white border border-slate-200/80 p-4 shadow-xs">
            <div className="text-xs text-slate-500">Your expected electricity usage</div>
            <div className="text-2xl font-bold text-slate-900 mt-1">{proj.projected_bill.units} units</div>
            <div className="text-[11px] text-slate-500 mt-1">Estimated by Day {proj.cycle_days}</div>
          </div>

          <div className="rounded-3xl bg-white border border-slate-200/80 p-4 shadow-xs">
            <div className="text-xs text-slate-500">Compared to last month</div>
            <div
              className={`text-2xl font-bold mt-1 ${
                proj.pace_increase_pct > 10 ? 'text-amber-700' : 'text-green-700'
              }`}
            >
              {proj.pace_increase_pct > 0
                ? `+${proj.pace_increase_pct}%`
                : proj.pace_increase_pct < 0
                ? `${proj.pace_increase_pct}%`
                : 'Same pace'}
            </div>
            <div className="text-[11px] text-slate-500 mt-1 flex items-center gap-1">
              {analysis.weather.cold_wave_alert ? (
                <>
                  <Snowflake className="h-3 w-3 text-amber-600 shrink-0" />
                  <span>Cold weather may increase use</span>
                </>
              ) : (
                <span>{proj.pace_increase_pct > 0 ? 'Higher daily pace' : 'Steady daily pace'}</span>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Simple Usage Graph */}
      {analysis && proj && currentReading !== '' && (
        <section className="rounded-3xl bg-white border border-slate-200/80 p-5 sm:p-6 shadow-sm space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-base font-bold text-slate-900">Your electricity usage</h3>
              <p className="text-xs text-slate-500 mt-0.5">
                {analysis.weather.cold_wave_alert
                  ? 'Cold weather may increase your electricity usage over the next few days.'
                  : 'Actual usage up to today and expected total for the rest of the month.'}
              </p>
            </div>
            {isOverLimit && proj.cliff_day_projected && (
              <span className="text-xs font-semibold px-3 py-1 rounded-full bg-amber-50 text-amber-800">
                May cross higher-rate limit around Day {proj.cliff_day_projected}
              </span>
            )}
          </div>
          <UsageChart projection={proj} unitsUsedSoFar={analysis.units_used_so_far} isOverLimit={isOverLimit} />
        </section>
      )}

      {/* Update Meter Reading Form */}
      <MeterReadingCard
        tariffs={tariffs}
        tariffId={tariffId}
        onSelectTariff={onSelectTariff}
        lastClosingReading={lastClosingReading}
        onChangeLastClosingReading={onChangeLastClosingReading}
        currentReading={currentReading}
        onChangeCurrentReading={onChangeCurrentReading}
        readingDate={readingDate}
        onChangeReadingDate={onChangeReadingDate}
        daysElapsed={daysElapsed}
        onChangeDaysElapsed={onChangeDaysElapsed}
        billingCycleDays={billingCycleDays}
        awayDays={awayDays}
        onChangeAwayDays={onChangeAwayDays}
        loading={loading}
        errorMsg={errorMsg}
        savedBanner={readingSavedBanner}
        onSubmitReading={onSubmitReading}
      />

      {/* Batch 5A.1: User-Selectable Appliances & Consumption Profiling */}
      <MyAppliancesSection
        catalog={applianceCatalog}
        selectedAppliances={selectedAppliances}
        savedAppliances={savedAppliances}
        billingCycleDays={billingCycleDays}
        meterProjectedUnits={proj ? proj.projected_bill.units : savedMeterProjectedUnits}
        isDemoSample={isDemoSample}
        loading={appliancesLoading}
        saving={appliancesSaving}
        errorMsg={appliancesError}
        savedBanner={appliancesSavedBanner}
        onChangeAppliances={onChangeAppliances}
        onSaveAppliances={onSaveAppliances}
      />

      {/* What's Using the Most Electricity */}
      <section className="rounded-3xl bg-white border border-slate-200/80 p-5 sm:p-6 shadow-sm space-y-5">
        <div className="flex items-start gap-3">
          <div className="h-10 w-10 shrink-0 rounded-2xl bg-green-50 text-green-700 flex items-center justify-center">
            <Flame className="h-5 w-5" />
          </div>
          <div>
            <h3 className="text-lg font-bold text-slate-900">What&apos;s using the most electricity?</h3>
            <p className="text-sm text-slate-600 mt-0.5">
              {selectedAppliances.length > 0
                ? 'Fine-tune your daily spike diagnosis using the appliances you configured above.'
                : isDemoSample
                ? 'Sample home demo preset controls (separate from your personal My Appliances list).'
                : 'Select appliances in My Appliances above to explain where your meter usage is going.'}
            </p>
          </div>
        </div>

        {(() => {
          const selectedIds = new Set(selectedAppliances.map((a) => a.appliance_id))
          const showAllSample = selectedAppliances.length === 0 && isDemoSample
          const hasHeater = showAllSample || selectedIds.has('room_heater')
          const hasGeyser = showAllSample || selectedIds.has('geyser')
          const hasMisc = showAllSample || selectedIds.has('electric_kettle') || selectedIds.has('electric_iron')
          const hasAc = showAllSample || selectedIds.has('air_conditioner')

          if (!hasHeater && !hasGeyser && !hasMisc && !hasAc && selectedAppliances.length === 0) {
            return (
              <div className="rounded-2xl bg-[#f8faf8] border border-slate-200/70 p-4 flex flex-wrap items-center justify-between gap-3">
                <p className="text-xs text-slate-600">
                  No appliances selected yet. Add appliances in <strong>My Appliances</strong> above so BijliGuard can
                  diagnose only the equipment you actually use.
                </p>
                <button
                  type="button"
                  disabled={loading || currentReading === ''}
                  onClick={() => void onSubmitReading()}
                  className="px-4 py-2 rounded-xl bg-green-700 hover:bg-green-800 text-white text-xs font-semibold cursor-pointer transition disabled:opacity-50"
                >
                  Check meter usage
                </button>
              </div>
            )
          }

          return (
            <>
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 text-xs">
                {hasHeater && (
                  <>
                    <div>
                      <label className="block font-medium text-slate-700 mb-1">Room heater (hrs/night)</label>
                      <input
                        type="number"
                        step={0.5}
                        min={0}
                        max={24}
                        value={heaterHours}
                        onChange={(e) => onChangeHeaterHours(Number(e.target.value))}
                        className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900"
                      />
                    </div>
                    <div>
                      <label className="block font-medium text-slate-700 mb-1">Heater size</label>
                      <select
                        value={heaterWatts}
                        onChange={(e) => onChangeHeaterWatts(Number(e.target.value))}
                        className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900"
                      >
                        <option value={1000}>1000W (Small)</option>
                        <option value={1500}>1500W (Medium)</option>
                        <option value={2000}>2000W (Large)</option>
                      </select>
                    </div>
                  </>
                )}
                {hasGeyser && (
                  <div>
                    <label className="block font-medium text-slate-700 mb-1">Geyser use (mins/day)</label>
                    <input
                      type="number"
                      min={0}
                      max={180}
                      value={geyserMins}
                      onChange={(e) => onChangeGeyserMins(Number(e.target.value))}
                      className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900"
                    />
                  </div>
                )}
                {hasMisc && (
                  <div>
                    <label className="block font-medium text-slate-700 mb-1">Kettle / iron (uses/day)</label>
                    <input
                      type="number"
                      min={0}
                      max={20}
                      value={miscUses}
                      onChange={(e) => onChangeMiscUses(Number(e.target.value))}
                      className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900"
                    />
                  </div>
                )}
              </div>

              <div className="flex flex-wrap items-center justify-between gap-3">
                {hasAc ? (
                  <label className="inline-flex items-center gap-2 text-xs font-medium text-slate-700 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={acOff}
                      onChange={(e) => onChangeAcOff(e.target.checked)}
                      className="rounded border-slate-300 text-green-700"
                    />
                    AC and air cooler have been switched off this month
                  </label>
                ) : (
                  <span className="text-xs text-slate-500">Only checking appliances selected in My Appliances</span>
                )}
                <button
                  type="button"
                  disabled={loading || currentReading === ''}
                  onClick={() => void onSubmitReading()}
                  className="px-4 py-2 rounded-xl bg-green-700 hover:bg-green-800 text-white text-xs font-semibold cursor-pointer transition disabled:opacity-50"
                >
                  Check where your electricity is going
                </button>
              </div>
            </>
          )
        })()}

        {detective?.reconciliation?.phantom_load_warning && (
          <div className="rounded-2xl bg-amber-50 border border-amber-200 p-4 text-xs sm:text-sm text-amber-900 flex items-start gap-2.5">
            <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5 text-amber-600" />
            <div>
              <span className="font-semibold">We noticed something unusual in your electricity usage. </span>
              <span>
                Your meter is rising faster than your main appliances explain. An older geyser thermostat, fridge seal, or
                idle electronics might be using extra electricity.
              </span>
            </div>
          </div>
        )}

        {detective?.reconciliation && detective.reconciliation.culprit_breakdown.length > 0 ? (
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 pt-1">
            {detective.reconciliation.culprit_breakdown.map((item) => (
              <div key={item.appliance} className="rounded-2xl bg-[#f8faf8] border border-slate-200/70 p-3.5 space-y-2">
                <div className="flex justify-between text-xs">
                  <span className="font-semibold text-slate-800 flex items-center gap-1.5">
                    <Zap className="h-3.5 w-3.5 text-green-700" />
                    {item.appliance.replace(/Unexplained Phantom Load/i, 'Other / Always-on appliances')}
                  </span>
                  <span className="text-slate-600 font-medium">
                    {item.kwh_day} units/day ({item.share_pct}%)
                  </span>
                </div>
                <div className="h-2 rounded-full bg-slate-200 overflow-hidden">
                  <div
                    className={`h-full rounded-full ${
                      item.appliance.includes('Phantom') ? 'bg-amber-500' : 'bg-green-700'
                    }`}
                    style={{ width: `${Math.min(100, item.share_pct)}%` }}
                  />
                </div>
              </div>
            ))}
          </div>
        ) : (
          <p className="text-xs text-slate-500">
            Save your current meter reading and tap &quot;Check where your electricity is going&quot; to see each
            appliance&apos;s estimated share.
          </p>
        )}
      </section>

      {/* Your Past Electricity Usage */}
      <section className="rounded-3xl bg-white border border-slate-200/80 p-5 sm:p-6 shadow-sm space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2.5">
            <div className="h-9 w-9 rounded-2xl bg-slate-100 text-slate-700 flex items-center justify-center">
              <History className="h-4 w-4" />
            </div>
            <div>
              <h3 className="text-base font-bold text-slate-900">Your past electricity usage</h3>
              <p className="text-xs text-slate-500">Saved meter readings in chronological order</p>
            </div>
          </div>

          {persistenceWarning ? (
            <span className="text-xs font-medium px-3 py-1 rounded-full bg-red-50 text-red-700">
              Could not save latest reading
            </span>
          ) : hasUnsavedDraft ? (
            <span className="text-xs font-medium px-3 py-1 rounded-full bg-amber-50 text-amber-800">
              Unsaved reading in form: {currentReading}
            </span>
          ) : historyItems.length > 0 ? (
            <span className="text-xs font-medium px-3 py-1 rounded-full bg-green-50 text-green-800">
              {historyItems.length}
              {historyNextToken ? '+' : ''} saved {historyItems.length === 1 ? 'reading' : 'readings'}
            </span>
          ) : null}
        </div>

        {persistenceWarning && (
          <div className="rounded-2xl bg-red-50 border border-red-200 p-3 text-xs text-red-700">
            {persistenceWarning}
          </div>
        )}

        {historyError && (
          <div className="rounded-2xl bg-red-50 border border-red-200 p-3 text-xs text-red-700">{historyError}</div>
        )}

        {historyLoading && historyItems.length === 0 ? (
          <p className="text-xs text-slate-500 py-2">Loading your saved readings...</p>
        ) : !historyError && historyItems.length === 0 ? (
          <div className="rounded-2xl bg-[#f8faf8] border border-slate-200/70 p-4 text-xs text-slate-600">
            No saved readings yet for this household. Enter today&apos;s meter reading above and save it to start
            building your history.
          </div>
        ) : (
          <>
            <div className="overflow-x-auto">
              <table className="w-full text-xs text-left">
                <thead>
                  <tr className="text-slate-500 border-b border-slate-200">
                    <th className="py-2 pr-3 font-medium">Date (UTC)</th>
                    <th className="py-2 pr-3 font-medium">Cycle day</th>
                    <th className="py-2 pr-3 font-medium">Meter reading</th>
                    <th className="py-2 pr-3 font-medium">Units used</th>
                    <th className="py-2 font-medium">Estimated bill</th>
                  </tr>
                </thead>
                <tbody>
                  {historyItems.map((item) => (
                    <tr key={item.record_key} className="border-b border-slate-100">
                      <td className="py-2.5 pr-3 text-slate-600">{item.timestamp.replace('T', ' ').slice(0, 16)}</td>
                      <td className="py-2.5 pr-3 text-slate-500">
                        {item.days_elapsed ? `Day ${item.days_elapsed}` : '—'}
                      </td>
                      <td className="py-2.5 pr-3 font-semibold text-slate-900">{item.meter_reading} kWh</td>
                      <td className="py-2.5 pr-3 text-green-800 font-medium">+{item.units_consumed} units</td>
                      <td className="py-2.5 text-slate-800">
                        {item.projected_bill_inr != null
                          ? `₹${Math.round(item.projected_bill_inr).toLocaleString('en-IN')} (${item.projected_units ?? '—'} u)`
                          : '—'}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {historyNextToken && (
              <button
                type="button"
                onClick={onLoadMoreHistory}
                disabled={historyLoading}
                className="px-4 py-2 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-800 text-xs font-semibold cursor-pointer transition disabled:opacity-50"
              >
                {historyLoading ? 'Loading...' : 'Show older readings'}
              </button>
            )}
          </>
        )}
      </section>
    </div>
  )
}
