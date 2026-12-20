import { useState } from 'react'
import {
  AlertCircle,
  Bell,
  CheckCircle2,
  Flame,
  Lightbulb,
  MessageCircle,
  Power,
  Send,
  Snowflake,
  Thermometer,
  Zap,
} from 'lucide-react'
import type { AnalyzeResponse, DetectiveResponse, HouseholdApplianceConfig } from '../types'

function formatConsumerReply(text: string): string {
  // Hide internal fallback/model technical suffixes from regular household users
  return text
    .replace(/\s*\[Deterministic Fallback[^\]]*\]/gi, '')
    .replace(/\s*\[Bedrock[^\]]*\]/gi, '')
    .replace(/Unexplained Phantom Load/gi, 'unexplained extra electricity use')
    .replace(/phantom load/gi, 'extra unexplained use')
    .replace(/\bcliff\b/gi, 'limit')
    .trim()
}

export interface ChatTurn {
  id: string
  role: 'user' | 'assistant'
  text: string
  isEstimate?: boolean
}

interface SaveElectricityViewProps {
  analysis: AnalyzeResponse | null
  detective: DetectiveResponse | null
  householdMode: string
  heaterHours: number
  heaterWatts: number
  geyserMins: number
  acOff: boolean
  heaterCutHours: number
  geyserCutMins: number
  onChangeHeaterWatts: (watts: number) => void
  onChangeHeaterCutHours: (hrs: number) => void
  onChangeGeyserCutMins: (mins: number) => void
  loading: boolean
  alertEmail: string
  onChangeAlertEmail: (email: string) => void
  alertSentMsg: string | null
  onSendAlert: () => Promise<void>
  chatHistory: ChatTurn[]
  questionInput: string
  onChangeQuestionInput: (val: string) => void
  detectiveLoading: boolean
  detectiveError: string | null
  onAskQuestion: (promptText?: string) => Promise<void>
  onGoToMeter: () => void
  selectedAppliances?: HouseholdApplianceConfig[]
}

export function SaveElectricityView({
  analysis,
  detective,
  householdMode,
  heaterHours,
  heaterWatts,
  geyserMins,
  acOff,
  heaterCutHours,
  geyserCutMins,
  onChangeHeaterWatts,
  onChangeHeaterCutHours,
  onChangeGeyserCutMins,
  loading,
  alertEmail,
  onChangeAlertEmail,
  alertSentMsg,
  onSendAlert,
  chatHistory,
  questionInput,
  onChangeQuestionInput,
  detectiveLoading,
  detectiveError,
  onAskQuestion,
  onGoToMeter,
  selectedAppliances = [],
}: SaveElectricityViewProps) {
  const [alertSavedFriendly, setAlertSavedFriendly] = useState(false)
  const proj = analysis?.projection
  const hasReading = Boolean(analysis && proj)

  const savingsInr = proj ? Math.round(proj.potential_savings_inr) : 0
  const heaterDailySavedKwh = proj?.whatif?.heater_reduction_kwh_day ?? 0
  const geyserDailySavedKwh = proj?.whatif?.geyser_reduction_kwh_day ?? 0
  const totalDailySavedKwh = heaterDailySavedKwh + geyserDailySavedKwh
  const remainingDays = proj ? Math.max(1, proj.cycle_days - proj.days_elapsed) : 15

  const recommendations: Array<{
    title: string
    body: string
    detail: string
    icon: typeof Flame
  }> = []

  if (heaterHours > 0) {
    const mins = Math.round(Math.min(heaterCutHours, heaterHours) * 60)
    recommendations.push({
      title: 'Lower room heater time slightly',
      body: 'Cutting even 30 to 60 minutes of heater time each night noticeably slows down your meter.',
      detail:
        mins > 0 && hasReading
          ? `Calculated from your ${heaterWatts}W heater: reducing by ${mins} mins/day saves ~${heaterDailySavedKwh.toFixed(
              2
            )} units/day over your remaining ${remainingDays} billing days.`
          : `Based on your ${heaterWatts}W room heater running ${heaterHours} hours a night.`,
      icon: Flame,
    })
  }

  if (geyserMins > 0) {
    const cutM = Math.min(geyserCutMins, geyserMins)
    recommendations.push({
      title: 'Use your geyser wisely',
      body: 'Try reducing unnecessary heating time to lower electricity usage.',
      detail:
        cutM > 0 && hasReading
          ? `Calculated from your current setting: trimming ${cutM} mins/day saves ~${geyserDailySavedKwh.toFixed(
              2
            )} units/day across the remaining cycle.`
          : `Based on ${geyserMins} extra minutes of geyser heating entered for your home.`,
      icon: Thermometer,
    })
  }

  const hasSelectedAc = selectedAppliances.some((a) => a.appliance_id === 'air_conditioner')
  if (!acOff && (selectedAppliances.length === 0 || hasSelectedAc)) {
    recommendations.push({
      title: 'Watch your AC usage',
      body: 'Reducing unnecessary AC usage can help control your bill.',
      detail: hasSelectedAc
        ? 'Included because Air Conditioner is selected in your My Appliances profile.'
        : 'Entered in your household profile because your AC or cooler is currently in use.',
      icon: Snowflake,
    })
  }

  if (detective?.reconciliation && detective.reconciliation.unexplained_daily_kwh > 0.6) {
    recommendations.push({
      title: 'Switch off unused appliances',
      body: 'We noticed something unusual in your electricity usage. Some appliances continue using electricity even when they are not actively being used.',
      detail: `Your meter shows about ${detective.reconciliation.unexplained_daily_kwh} extra units per day beyond your main heater, geyser, and kitchen appliances. Checking older geyser thermostats, fridge seals, or standby devices can help.`,
      icon: Power,
    })
  }

  const suggestedQuestions = [
    'Why is my electricity bill increasing?',
    'How can I save electricity this month?',
    ...(householdMode === 'SHARED_FLAT' ? ['How is the flatmate split calculated?'] : []),
  ]

  const rawInitial = detective?.answer || detective?.coach_summary
  const initialSummaryText = rawInitial ? formatConsumerReply(rawInitial) : ''

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-2xl font-bold text-slate-900">Find simple ways to save</h2>
        <p className="text-sm text-slate-600 mt-1">
          Test small daily adjustments below and see your updated bill estimate immediately.
        </p>
      </div>

      {/* Interactive Savings Calculator */}
      {!hasReading || !proj ? (
        <section className="rounded-3xl bg-white border border-slate-200/80 p-6 shadow-sm text-center space-y-3">
          <div className="mx-auto h-12 w-12 rounded-2xl bg-green-50 text-green-700 flex items-center justify-center">
            <Lightbulb className="h-6 w-6" />
          </div>
          <h3 className="text-base font-bold text-slate-900">Enter a meter reading to unlock personalized savings</h3>
          <p className="text-sm text-slate-600 max-w-md mx-auto">
            Once we know how fast your meter is moving this month, we will show how much you can save by adjusting your
            heater or geyser time.
          </p>
          <button
            type="button"
            onClick={onGoToMeter}
            className="px-5 py-2.5 rounded-xl bg-green-700 hover:bg-green-800 text-white text-sm font-semibold cursor-pointer transition"
          >
            Enter meter reading
          </button>
        </section>
      ) : (
        <section className="rounded-3xl bg-white border border-slate-200/80 p-5 sm:p-6 shadow-sm space-y-5">
          <div className="flex flex-wrap items-center justify-between gap-4 pb-4 border-b border-slate-100">
            <div>
              <div className="text-xs font-medium text-slate-500">Estimated bill with your changes</div>
              <div className="flex items-baseline gap-2.5 mt-1">
                <span className="text-3xl font-bold text-green-800">
                  ₹{Math.round(proj.optimized_bill.total_inr).toLocaleString('en-IN')}
                </span>
                {savingsInr > 0 && (
                  <span className="text-xs font-semibold px-2.5 py-1 rounded-full bg-green-100 text-green-800">
                    Save up to ₹{savingsInr.toLocaleString('en-IN')} (estimate)
                  </span>
                )}
              </div>
              <p className="text-xs text-slate-600 mt-1.5">
                {totalDailySavedKwh > 0
                  ? `Calculated from cutting ${totalDailySavedKwh.toFixed(
                      2
                    )} units/day across the next ${remainingDays} days (${proj.projected_bill.units} -> ${proj.optimized_bill.units} estimated units).`
                  : 'Move either slider below to test how reducing daily heater or geyser time changes your bill.'}
              </p>
            </div>

            <div className="w-full sm:w-auto">
              <label className="block text-xs font-medium text-slate-600 mb-1">Your room heater size</label>
              <select
                value={heaterWatts}
                onChange={(e) => onChangeHeaterWatts(Number(e.target.value))}
                className="w-full sm:w-48 rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs text-slate-900"
              >
                <option value={1000}>Small heater (1000W)</option>
                <option value={1500}>Standard heater (1500W)</option>
                <option value={2000}>Large heater (2000W)</option>
              </select>
            </div>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div className="rounded-2xl bg-[#f8faf8] border border-slate-200/80 p-4 space-y-2.5">
              <div className="flex justify-between items-center text-xs">
                <span className="font-semibold text-slate-800 flex items-center gap-1.5">
                  <Flame className="h-4 w-4 text-amber-600" />
                  Reduce room heater time ({heaterWatts}W)
                </span>
                <span className="font-semibold text-green-800">
                  {Math.round(Math.min(heaterCutHours, heaterHours) * 60)} mins/day
                </span>
              </div>
              <input
                type="range"
                min={0}
                max={Math.max(0, heaterHours)}
                step={0.25}
                value={Math.min(heaterCutHours, heaterHours)}
                onChange={(e) => onChangeHeaterCutHours(Number(e.target.value))}
                className="w-full cursor-pointer"
              />
              <div className="flex justify-between text-[11px] text-slate-500">
                <span>0 mins (no change)</span>
                <span>
                  {heaterHours > 0 ? `Up to ${heaterHours} hrs/night` : 'Set heater hours in My Usage'}
                </span>
              </div>
            </div>

            <div className="rounded-2xl bg-[#f8faf8] border border-slate-200/80 p-4 space-y-2.5">
              <div className="flex justify-between items-center text-xs">
                <span className="font-semibold text-slate-800 flex items-center gap-1.5">
                  <Zap className="h-4 w-4 text-green-700" />
                  Reduce geyser heating time
                </span>
                <span className="font-semibold text-green-800">{Math.min(geyserCutMins, geyserMins)} mins/day</span>
              </div>
              <input
                type="range"
                min={0}
                max={Math.max(0, geyserMins)}
                step={5}
                value={Math.min(geyserCutMins, geyserMins)}
                onChange={(e) => onChangeGeyserCutMins(Number(e.target.value))}
                className="w-full cursor-pointer"
              />
              <div className="flex justify-between text-[11px] text-slate-500">
                <span>0 mins (no change)</span>
                <span>{geyserMins > 0 ? `Up to ${geyserMins} mins/day` : 'Set geyser mins in My Usage'}</span>
              </div>
            </div>
          </div>
        </section>
      )}

      {/* Practical Household Recommendations */}
      {recommendations.length > 0 && (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {recommendations.map((rec) => {
            const Icon = rec.icon
            return (
              <div
                key={rec.title}
                className="rounded-3xl bg-white border border-slate-200/80 p-5 shadow-sm flex items-start gap-3.5"
              >
                <div className="h-10 w-10 shrink-0 rounded-2xl bg-green-50 text-green-700 flex items-center justify-center">
                  <Icon className="h-5 w-5" />
                </div>
                <div className="space-y-1">
                  <h3 className="text-sm font-bold text-slate-900">{rec.title}</h3>
                  <p className="text-xs text-slate-700 leading-relaxed">{rec.body}</p>
                  <p className="text-[11px] text-slate-500 leading-relaxed pt-1">{rec.detail}</p>
                </div>
              </div>
            )
          })}
        </div>
      )}

      {/* Ask BijliGuard (Clean Chat Assistant) */}
      <section className="rounded-3xl bg-white border border-slate-200/80 p-5 sm:p-6 shadow-sm space-y-4">
        <div className="flex items-start gap-3">
          <div className="h-10 w-10 shrink-0 rounded-2xl bg-green-50 text-green-700 flex items-center justify-center">
            <MessageCircle className="h-5 w-5" />
          </div>
          <div>
            <h3 className="text-lg font-bold text-slate-900">Ask BijliGuard</h3>
            <p className="text-sm text-slate-600 mt-0.5">Have a question about your electricity bill? Ask us.</p>
          </div>
        </div>

        {/* Chat Bubbles */}
        <div className="rounded-2xl bg-[#f8faf8] border border-slate-200/70 p-4 space-y-3 max-h-80 overflow-y-auto">
          {chatHistory.length === 0 && initialSummaryText ? (
            <div className="flex justify-start">
              <div className="max-w-[90%] sm:max-w-[80%] rounded-2xl rounded-tl-sm bg-white border border-slate-200 px-4 py-3 text-xs sm:text-sm text-slate-800 shadow-xs space-y-1.5">
                <p className="leading-relaxed">{initialSummaryText}</p>
                <p className="text-[11px] text-slate-400">
                  Estimate based on your household readings and local electricity rates.
                </p>
              </div>
            </div>
          ) : chatHistory.length === 0 ? (
            <p className="text-xs text-slate-500 py-2">
              Tap one of the questions below or type your own question about your bill or appliances.
            </p>
          ) : (
            chatHistory.map((turn) => (
              <div key={turn.id} className={`flex ${turn.role === 'user' ? 'justify-end' : 'justify-start'}`}>
                <div
                  className={`max-w-[90%] sm:max-w-[80%] rounded-2xl px-4 py-3 text-xs sm:text-sm leading-relaxed ${
                    turn.role === 'user'
                      ? 'bg-green-700 text-white rounded-tr-sm'
                      : 'bg-white border border-slate-200 text-slate-800 rounded-tl-sm shadow-xs'
                  }`}
                >
                  <p>{turn.role === 'assistant' ? formatConsumerReply(turn.text) : turn.text}</p>
                  {turn.role === 'assistant' && turn.isEstimate && (
                    <p className="text-[11px] text-slate-400 mt-1.5">
                      Estimate calculated from your meter readings and electricity tariff schedule.
                    </p>
                  )}
                </div>
              </div>
            ))
          )}

          {detectiveLoading && (
            <div className="flex justify-start">
              <div className="rounded-2xl bg-white border border-slate-200 px-4 py-2.5 text-xs text-slate-500">
                Checking your usage details...
              </div>
            </div>
          )}
        </div>

        {/* Suggested Questions */}
        <div className="flex flex-wrap gap-2">
          {suggestedQuestions.map((q) => (
            <button
              key={q}
              type="button"
              disabled={detectiveLoading || loading}
              onClick={() => void onAskQuestion(q)}
              className="text-xs px-3 py-1.5 rounded-full bg-green-50 hover:bg-green-100 text-green-800 font-medium cursor-pointer transition disabled:opacity-50"
            >
              {q}
            </button>
          ))}
        </div>

        <form
          onSubmit={(e) => {
            e.preventDefault()
            void onAskQuestion()
          }}
          className="flex gap-2"
        >
          <input
            type="text"
            maxLength={600}
            placeholder="Ask a question about your electricity bill..."
            value={questionInput}
            onChange={(e) => onChangeQuestionInput(e.target.value)}
            disabled={detectiveLoading || loading}
            className="flex-1 rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-green-600/30 focus:border-green-700"
          />
          <button
            type="submit"
            disabled={detectiveLoading || loading || !questionInput.trim()}
            className="px-4 py-2.5 rounded-xl bg-green-700 hover:bg-green-800 text-white font-semibold text-sm inline-flex items-center gap-1.5 cursor-pointer transition disabled:opacity-50"
          >
            <Send className="h-4 w-4" />
            <span className="hidden sm:inline">Ask</span>
          </button>
        </form>

        {detectiveError && (
          <div className="rounded-2xl bg-red-50 border border-red-200 p-3 text-xs text-red-700 flex items-start gap-2">
            <AlertCircle className="h-4 w-4 shrink-0 mt-0.5 text-red-600" />
            <span>{detectiveError}</span>
          </div>
        )}
      </section>

      {/* Bill Alert Reminder */}
      {hasReading && (
        <section className="rounded-3xl bg-white border border-slate-200/80 p-5 sm:p-6 shadow-sm space-y-3">
          <div className="flex items-start gap-3">
            <div className="h-10 w-10 shrink-0 rounded-2xl bg-amber-50 text-amber-700 flex items-center justify-center">
              <Bell className="h-5 w-5" />
            </div>
            <div>
              <h3 className="text-base font-bold text-slate-900">Get alerts before your bill spikes</h3>
              <p className="text-xs sm:text-sm text-slate-600 mt-0.5">
                Receive an early alert if your usage is on track to enter a higher rate limit before the month ends.
              </p>
            </div>
          </div>

          <div className="flex flex-col sm:flex-row gap-2.5">
            <input
              type="email"
              placeholder="Optional email address for reminders"
              value={alertEmail}
              onChange={(e) => onChangeAlertEmail(e.target.value)}
              className="flex-1 rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 placeholder:text-slate-400"
            />
            <button
              type="button"
              disabled={loading}
              onClick={() => {
                setAlertSavedFriendly(false)
                void onSendAlert().then(() => setAlertSavedFriendly(true))
              }}
              className="px-5 py-2.5 rounded-xl bg-amber-600 hover:bg-amber-700 text-white text-sm font-semibold cursor-pointer transition disabled:opacity-50"
            >
              Send alert test
            </button>
          </div>

          {alertSentMsg && (
            <div className="rounded-2xl bg-green-50 border border-green-200 p-3 text-xs text-green-800 flex items-start gap-2">
              <CheckCircle2 className="h-4 w-4 shrink-0 mt-0.5 text-green-700" />
              <span>
                {alertSavedFriendly ? 'Alert sent! ' : ''}
                {alertSentMsg}
              </span>
            </div>
          )}
        </section>
      )}
    </div>
  )
}
