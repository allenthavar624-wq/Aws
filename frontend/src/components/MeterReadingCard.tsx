import { AlertCircle, CheckCircle2, Gauge } from 'lucide-react'
import type { TariffConfig } from '../types'

interface MeterReadingCardProps {
  tariffs: TariffConfig[]
  tariffId: string
  onSelectTariff: (id: string) => void
  lastClosingReading: number
  onChangeLastClosingReading: (val: number) => void
  currentReading: number | ''
  onChangeCurrentReading: (val: number | '') => void
  readingDate: string
  onChangeReadingDate: (dateStr: string) => void
  daysElapsed: number
  onChangeDaysElapsed: (val: number) => void
  billingCycleDays: number
  awayDays: number
  onChangeAwayDays: (val: number) => void
  loading: boolean
  errorMsg: string | null
  savedBanner: boolean
  onSubmitReading: () => Promise<void>
}

export function MeterReadingCard({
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
  loading,
  errorMsg,
  savedBanner,
  onSubmitReading,
}: MeterReadingCardProps) {
  const isLowerThanPrevious =
    currentReading !== '' && !Number.isNaN(Number(currentReading)) && Number(currentReading) < lastClosingReading
  const isDaysInvalid = daysElapsed < 1 || daysElapsed > billingCycleDays

  return (
    <section className="rounded-3xl bg-white border border-slate-200/80 p-5 sm:p-6 shadow-sm space-y-5">
      <div className="flex items-start gap-3">
        <div className="h-10 w-10 shrink-0 rounded-2xl bg-green-50 text-green-700 flex items-center justify-center">
          <Gauge className="h-5 w-5" />
        </div>
        <div>
          <h3 className="text-lg font-bold text-slate-900">Update your meter reading</h3>
          <p className="text-sm text-slate-600 mt-0.5">
            Enter the latest number shown on your electricity meter. This helps us estimate your next bill more
            accurately.
          </p>
        </div>
      </div>

      <div className="rounded-2xl bg-[#f4f8f4] border border-green-200/70 px-4 py-3 text-xs text-slate-700 leading-relaxed">
        Please enter the <strong>cumulative meter reading</strong> shown on your meter screen (the running lifetime
        total, not just this month&apos;s units). Your current reading should be at least{' '}
        <strong>{lastClosingReading}</strong>.
      </div>

      {savedBanner && !errorMsg && (
        <div className="rounded-2xl bg-green-50 border border-green-200 p-3.5 text-xs sm:text-sm text-green-900 flex items-start gap-2.5">
          <CheckCircle2 className="h-4 w-4 shrink-0 mt-0.5 text-green-700" />
          <div>
            <span className="font-semibold">Reading saved!</span> Your bill estimate has been updated.
          </div>
        </div>
      )}

      {errorMsg && (
        <div className="rounded-2xl bg-red-50 border border-red-200 p-3.5 text-xs sm:text-sm text-red-700 flex items-start gap-2.5">
          <AlertCircle className="h-4 w-4 shrink-0 mt-0.5 text-red-600" />
          <span>{errorMsg}</span>
        </div>
      )}

      <form
        onSubmit={(e) => {
          e.preventDefault()
          void onSubmitReading()
        }}
        className="space-y-4"
      >
        <div>
          <label className="block text-xs font-medium text-slate-700 mb-1.5">Electricity provider</label>
          <select
            value={tariffId}
            onChange={(e) => onSelectTariff(e.target.value)}
            className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 focus:outline-none focus:ring-2 focus:ring-green-600/30 focus:border-green-700"
          >
            <option value="">-- Choose your electricity provider --</option>
            {tariffs.map((t) => (
              <option key={t.id} value={t.id}>
                {t.name}
              </option>
            ))}
          </select>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          <div>
            <label className="block text-xs font-medium text-slate-700 mb-1.5">
              Previous meter reading (from last bill)
            </label>
            <input
              type="number"
              min={0}
              value={lastClosingReading}
              onChange={(e) => onChangeLastClosingReading(Number(e.target.value))}
              className="w-full rounded-xl border border-slate-300 bg-slate-50 px-3.5 py-2.5 text-sm text-slate-900 focus:outline-none focus:ring-2 focus:ring-green-600/30 focus:border-green-700"
            />
          </div>

          <div>
            <label className="block text-xs font-medium text-slate-700 mb-1.5">
              Current meter reading (today)
            </label>
            <input
              type="number"
              required
              min={0}
              placeholder={`Enter ${lastClosingReading} or higher`}
              value={currentReading}
              onChange={(e) => {
                if (e.target.value === '') {
                  onChangeCurrentReading('')
                } else {
                  onChangeCurrentReading(Number(e.target.value))
                }
              }}
              className={`w-full rounded-xl border px-3.5 py-2.5 text-sm font-semibold text-slate-900 focus:outline-none focus:ring-2 ${
                isLowerThanPrevious
                  ? 'border-red-400 bg-red-50/40 focus:ring-red-200'
                  : 'border-green-600 bg-white focus:ring-green-600/25'
              }`}
            />
            {isLowerThanPrevious && (
              <p className="text-[11px] text-red-600 mt-1">
                This reading is lower than your last bill ({lastClosingReading}). Enter your full meter number.
              </p>
            )}
          </div>

          <div>
            <label className="block text-xs font-medium text-slate-700 mb-1.5">Date of reading</label>
            <input
              type="date"
              value={readingDate}
              onChange={(e) => onChangeReadingDate(e.target.value)}
              className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 focus:outline-none focus:ring-2 focus:ring-green-600/30"
            />
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-xs font-medium text-slate-700 mb-1.5">Days into bill cycle</label>
              <input
                type="number"
                min={1}
                max={billingCycleDays}
                value={daysElapsed}
                onChange={(e) => onChangeDaysElapsed(Number(e.target.value))}
                className={`w-full rounded-xl border px-3 py-2.5 text-sm text-slate-900 focus:outline-none focus:ring-2 ${
                  isDaysInvalid ? 'border-red-400 bg-red-50/40' : 'border-slate-300 bg-white'
                }`}
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-700 mb-1.5">Days away (planned)</label>
              <input
                type="number"
                min={0}
                max={billingCycleDays}
                value={awayDays}
                onChange={(e) => onChangeAwayDays(Number(e.target.value))}
                className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-sm text-slate-900 focus:outline-none focus:ring-2 focus:ring-green-600/30"
              />
            </div>
          </div>
        </div>

        <button
          type="submit"
          disabled={loading}
          className="w-full sm:w-auto px-6 py-3 rounded-xl bg-green-700 hover:bg-green-800 text-white font-semibold text-sm transition cursor-pointer disabled:opacity-50 shadow-sm"
        >
          {loading ? 'Updating estimate...' : 'Save meter reading'}
        </button>
      </form>
    </section>
  )
}
