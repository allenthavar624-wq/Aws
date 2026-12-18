import { useEffect, useState } from 'react'
import {
  Activity,
  AlertTriangle,
  Bell,
  Bot,
  Cloud,
  Flame,
  Gauge,
  History,
  Home,
  IndianRupee,
  KeyRound,
  Lock,
  LogOut,
  Plane,
  ShieldCheck,
  Snowflake,
  Sparkles,
  Upload,
  UserPlus,
  Users,
  Zap,
} from 'lucide-react'
import {
  Area,
  AreaChart,
  CartesianGrid,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import {
  confirmCognitoRegistration,
  loadStoredSession,
  loginWithConfig,
  logoutAuthSession,
  refreshAuthSession,
  registerWithConfig,
  saveStoredSession,
} from './auth'
import type {
  AnalyzeResponse,
  AuthConfigResponse,
  AuthSession,
  AwsLogEntry,
  DetectiveResponse,
  HouseholdSummary,
  MeterHistoryItem,
  MeterHistoryResponse,
  SampleBill,
  TariffConfig,
} from './types'

const API_BASE = (import.meta.env.VITE_API_BASE_URL ?? '').trim().replace(/\/+$/, '')

type SeriesPoint = AnalyzeResponse['projection']['series'][number]

function ConsumptionTooltip({
  active,
  payload,
  daysElapsed,
  unitsUsedSoFar,
}: {
  active?: boolean
  payload?: Array<{ payload?: SeriesPoint }>
  daysElapsed: number
  unitsUsedSoFar: number
}) {
  if (!active || !payload || payload.length === 0 || !payload[0]?.payload) {
    return null
  }
  const pt = payload[0].payload

  const badge =
    pt.point_type === 'actual_start'
      ? { text: 'Measured Cycle Start', cls: 'bg-sky-500/20 text-sky-300 border-sky-500/30' }
      : pt.point_type === 'elapsed_unmeasured'
      ? { text: 'Elapsed Day (No Meter Log)', cls: 'bg-slate-700/60 text-slate-300 border-slate-600' }
      : pt.point_type === 'transition'
      ? { text: 'Actual Meter Check • Forecast Start', cls: 'bg-amber-500/20 text-amber-300 border-amber-500/30' }
      : { text: 'Predicted Consumption', cls: 'bg-rose-500/20 text-rose-300 border-rose-500/30' }

  return (
    <div className="rounded-xl border border-slate-700 bg-slate-900/95 p-3 shadow-xl text-xs space-y-1.5 max-w-[260px]">
      <div className="flex items-center justify-between gap-2 border-b border-slate-800 pb-1.5">
        <span className="font-semibold text-white">{pt.label}</span>
        <span className={`text-[10px] px-1.5 py-0.5 rounded border ${badge.cls}`}>{badge.text}</span>
      </div>

      {pt.actual_kwh !== null && (
        <div className="flex justify-between gap-3 text-sky-300 font-semibold">
          <span>Actual Measured:</span>
          <span>{pt.actual_kwh} u</span>
        </div>
      )}

      {pt.point_type === 'elapsed_unmeasured' && (
        <p className="text-[11px] text-slate-400 leading-snug">
          No daily meter check logged on Day {pt.day}. Measured total at Day {daysElapsed}: {unitsUsedSoFar} u.
        </p>
      )}

      {pt.predicted_kwh !== null && (
        <div className="flex justify-between gap-3 text-rose-300">
          <span>{pt.point_type === 'transition' ? 'Forecast Anchor:' : 'Predicted (+Cold Wave):'}</span>
          <span className="font-semibold">{pt.predicted_kwh} u</span>
        </div>
      )}

      {pt.optimized_predicted_kwh !== null && (
        <div className="flex justify-between gap-3 text-emerald-300">
          <span>Predicted (What-If Plan):</span>
          <span className="font-semibold">{pt.optimized_predicted_kwh} u</span>
        </div>
      )}

      <div className="flex justify-between gap-3 text-slate-400 pt-1 border-t border-slate-800/80">
        <span>Last Month Pace:</span>
        <span>{pt.baseline_kwh} u</span>
      </div>
      <div className="flex justify-between gap-3 text-slate-500">
        <span>Tariff Threshold:</span>
        <span>{pt.cliff_kwh} u</span>
      </div>
    </div>
  )
}

export default function App() {
  const [authConfig, setAuthConfig] = useState<AuthConfigResponse | null>(null)
  const [session, setSession] = useState<AuthSession | null>(() => loadStoredSession())
  const [authTab, setAuthTab] = useState<'login' | 'register' | 'confirm'>('login')
  const [authEmail, setAuthEmail] = useState<string>('')
  const [authPassword, setAuthPassword] = useState<string>('')
  const [authUsername, setAuthUsername] = useState<string>('')
  const [confirmCode, setConfirmCode] = useState<string>('')
  const [authLoading, setAuthLoading] = useState<boolean>(false)
  const [authError, setAuthError] = useState<string | null>(null)
  const [authNotice, setAuthNotice] = useState<string | null>(null)
  const [userHouseholds, setUserHouseholds] = useState<HouseholdSummary[]>([])
  const [activeDocId, setActiveDocId] = useState<string | null>(null)

  const [awsMode, setAwsMode] = useState<string>('Checking AWS...')
  const [awsLogs, setAwsLogs] = useState<AwsLogEntry[]>([])
  const [showAwsPanel, setShowAwsPanel] = useState<boolean>(false)

  const [tariffs, setTariffs] = useState<TariffConfig[]>([])
  const [samples, setSamples] = useState<SampleBill[]>([])
  const [activeSampleId, setActiveSampleId] = useState<string>('delhi_200_cliff')
  const [billPreviewB64, setBillPreviewB64] = useState<string | null>(null)
  const [ocrEngine, setOcrEngine] = useState<string>('Ready')

  // Core household inputs
  const [householdId, setHouseholdId] = useState<string>('')
  const [householdMode, setHouseholdMode] = useState<string>('OWN_HOME')
  const [tariffId, setTariffId] = useState<string>('DELHI_BSES')
  const [userSelectedTariff, setUserSelectedTariff] = useState<boolean>(false)
  const [sanctionedKw, setSanctionedKw] = useState<number>(3.0)
  const [lastClosingReading, setLastClosingReading] = useState<number>(14380)
  const [lastMonthUnits, setLastMonthUnits] = useState<number>(155)
  const [currentReading, setCurrentReading] = useState<number | ''>(14502)
  const [daysElapsed, setDaysElapsed] = useState<number>(14)
  const [billingCycleDays, setBillingCycleDays] = useState<number>(30)
  const [awayDays, setAwayDays] = useState<number>(0)
  const [flatRate, setFlatRate] = useState<number>(10.0)
  const [budgetCapUnits, setBudgetCapUnits] = useState<number | undefined>(undefined)
  const [connectionPhase, setConnectionPhase] = useState<number>(1)
  const [facPerUnitInput, setFacPerUnitInput] = useState<string>('')

  // What-If Sliders (hours / minutes trimmed; backend converts using selected wattage)
  const [heaterCutHours, setHeaterCutHours] = useState<number>(1.0)
  const [geyserCutMins, setGeyserCutMins] = useState<number>(10)

  // Detective Q&A
  const [heaterHours, setHeaterHours] = useState<number>(2.0)
  const [heaterWatts, setHeaterWatts] = useState<number>(1500)
  const [geyserMins, setGeyserMins] = useState<number>(20)
  const [miscUses, setMiscUses] = useState<number>(2)
  const [acOff, setAcOff] = useState<boolean>(true)
  const [roommates, setRoommates] = useState<Array<{ name: string; heater_hours: number; heater_watts: number }>>([
    { name: 'Aarav (No Heater)', heater_hours: 0, heater_watts: 0 },
    { name: 'Rohan (2000W Heater)', heater_hours: 6, heater_watts: 2000 },
    { name: 'Kabir (Light Blower)', heater_hours: 1, heater_watts: 1000 },
  ])

  const [analysis, setAnalysis] = useState<AnalyzeResponse | null>(null)
  const [detective, setDetective] = useState<DetectiveResponse | null>(null)
  const [detectiveQuestion, setDetectiveQuestion] = useState<string>('')
  const [detectiveLoading, setDetectiveLoading] = useState<boolean>(false)
  const [detectiveError, setDetectiveError] = useState<string | null>(null)
  const [showToolsTrace, setShowToolsTrace] = useState<boolean>(false)
  const [alertEmail, setAlertEmail] = useState<string>('')
  const [alertSentMsg, setAlertSentMsg] = useState<string | null>(null)
  const [uploadGuideMsg, setUploadGuideMsg] = useState<string | null>(null)
  const [persistenceWarning, setPersistenceWarning] = useState<string | null>(null)
  const [historyItems, setHistoryItems] = useState<MeterHistoryItem[]>([])
  const [historyNextToken, setHistoryNextToken] = useState<string | null>(null)
  const [historyLoading, setHistoryLoading] = useState<boolean>(false)
  const [historyError, setHistoryError] = useState<string | null>(null)
  const [loading, setLoading] = useState<boolean>(false)
  const [errorMsg, setErrorMsg] = useState<string | null>(null)

  const isAdmin = Boolean(session?.user?.roles?.includes('admin'))

  const handleSessionExpired = (notice = 'Your session has expired. Please sign in again.') => {
    saveStoredSession(null)
    setSession(null)
    setAuthPassword('')
    setAnalysis(null)
    setDetective(null)
    setHistoryItems([])
    setHouseholdId('')
    setUserHouseholds([])
    setAwsLogs([])
    setAuthNotice(notice)
  }

  const authFetch = async (url: string, init: RequestInit = {}): Promise<Response> => {
    let activeSession = session
    if (!activeSession?.accessToken) {
      handleSessionExpired('Please sign in to access your household data.')
      throw new Error('Authentication required. Please sign in.')
    }

    const nowSec = Math.floor(Date.now() / 1000)
    if (activeSession.expiresAt - nowSec <= 60 && activeSession.refreshToken) {
      const refreshed = await refreshAuthSession(API_BASE, authConfig, activeSession)
      if (refreshed) {
        activeSession = refreshed
        setSession(refreshed)
      }
    }

    const makeHeaders = (token: string) => {
      const h = new Headers(init.headers)
      h.set('Authorization', `Bearer ${token}`)
      return h
    }

    let res = await fetch(url, { ...init, headers: makeHeaders(activeSession.accessToken) })
    if (res.status === 401 && activeSession.refreshToken) {
      const refreshed = await refreshAuthSession(API_BASE, authConfig, activeSession)
      if (refreshed) {
        setSession(refreshed)
        res = await fetch(url, { ...init, headers: makeHeaders(refreshed.accessToken) })
      }
    }
    if (res.status === 401) {
      handleSessionExpired('Session expired or invalid. Please sign in again.')
      throw new Error('Session expired. Please sign in again.')
    }
    return res
  }

  const refreshHouseholds = async () => {
    try {
      const res = await authFetch(`${API_BASE}/api/households`)
      if (res.ok) {
        const data = await res.json()
        setUserHouseholds(data.households || [])
      }
    } catch {
      // ignore initial list failure if unauthenticated
    }
  }

  const refreshLogs = async () => {
    if (!isAdmin) return
    try {
      const res = await authFetch(`${API_BASE}/api/aws-logs`)
      if (res.ok) {
        const data = await res.json()
        setAwsMode(data.aws_mode)
        setAwsLogs(data.logs || [])
      }
    } catch {
      // ignore background poll error
    }
  }

  const fetchHistory = async (hhId: string, token?: string | null, append = false) => {
    if (!hhId) return
    setHistoryLoading(true)
    setHistoryError(null)
    try {
      const params = new URLSearchParams({ limit: '10' })
      if (token) params.set('next_token', token)
      const res = await authFetch(`${API_BASE}/api/households/${encodeURIComponent(hhId)}/history?${params.toString()}`)
      if (!res.ok) {
        let msg = 'Failed to load reading history'
        try {
          const errBody = await res.json()
          if (typeof errBody.detail === 'string') msg = errBody.detail
        } catch {
          // keep generic message
        }
        throw new Error(msg)
      }
      const data: MeterHistoryResponse = await res.json()
      setHistoryItems((prev) => (append ? [...prev, ...data.items] : data.items))
      setHistoryNextToken(data.next_token)
    } catch (err) {
      if (!append) {
        setHistoryItems([])
        setHistoryNextToken(null)
      }
      setHistoryError(err instanceof Error ? err.message : 'Failed to load history')
    } finally {
      setHistoryLoading(false)
    }
  }

  useEffect(() => {
    const boot = async () => {
      try {
        const [hRes, aRes, tRes, sRes] = await Promise.all([
          fetch(`${API_BASE}/api/health`),
          fetch(`${API_BASE}/api/auth/config`),
          fetch(`${API_BASE}/api/tariffs`),
          fetch(`${API_BASE}/api/sample-bills`),
        ])
        if (hRes.ok) {
          const h = await hRes.json()
          setAwsMode(h.aws_mode)
        }
        if (aRes.ok) {
          const a = (await aRes.json()) as AuthConfigResponse
          setAuthConfig(a)
        }
        if (tRes.ok) {
          const t = await tRes.json()
          setTariffs(t.tariffs || [])
        }
        if (sRes.ok) {
          const s = await sRes.json()
          setSamples(s.samples || [])
        }
      } catch {
        setErrorMsg('Cannot reach BijliGuard backend on port 8000. Start uvicorn first.')
      }
    }
    void boot()
  }, [])

  useEffect(() => {
    if (!session) return
    const loadAuthedWorkspace = async () => {
      await refreshHouseholds()
      if (isAdmin) await refreshLogs()
      if (!householdId) {
        await handleLoadSample('delhi_200_cliff')
      }
    }
    void loadAuthedWorkspace()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [session?.user?.sub])

  const runAnalysis = async (overrides?: Partial<{
    householdId: string
    tariffId: string
    householdMode: string
    sanctionedKw: number
    lastClosingReading: number
    lastMonthUnits: number
    currentReading: number | ''
    daysElapsed: number
    billingCycleDays: number
    awayDays: number
    heaterCutHours: number
    geyserCutMins: number
    heaterWatts: number
    heaterHours: number
    geyserMins: number
    flatRate: number
    budgetCapUnits?: number
  }>) => {
    const tId = overrides?.tariffId ?? tariffId
    const currVal = overrides?.currentReading !== undefined ? overrides.currentReading : currentReading
    const cycleDays = overrides?.billingCycleDays ?? billingCycleDays
    if (!tId) {
      throw new Error('Please select your DISCOM / State Tariff Rule before analyzing.')
    }
    if (currVal === '' || Number.isNaN(Number(currVal))) {
      throw new Error("Please enter today's actual meter reading before analyzing.")
    }

    const payload = {
      household_id: (overrides?.householdId ?? householdId) || null,
      tariff_id: tId,
      household_mode: overrides?.householdMode ?? householdMode,
      sanctioned_kw: overrides?.sanctionedKw ?? sanctionedKw,
      last_bill_closing_reading: overrides?.lastClosingReading ?? lastClosingReading,
      last_month_units: overrides?.lastMonthUnits ?? lastMonthUnits,
      current_meter_reading: Number(currVal),
      days_elapsed: overrides?.daysElapsed ?? daysElapsed,
      billing_cycle_days: cycleDays,
      away_days: overrides?.awayDays ?? awayDays,
      heater_watts: overrides?.heaterWatts ?? heaterWatts,
      heater_hours_per_night: overrides?.heaterHours ?? heaterHours,
      geyser_extra_mins: overrides?.geyserMins ?? geyserMins,
      heater_reduction_hours_day: overrides?.heaterCutHours ?? heaterCutHours,
      geyser_reduction_mins_day: overrides?.geyserCutMins ?? geyserCutMins,
      flat_rate_override: tId === 'PG_SUBMETER' ? (overrides?.flatRate ?? flatRate) : null,
      budget_cap_units: overrides && 'budgetCapUnits' in overrides ? overrides.budgetCapUnits : budgetCapUnits,
      connection_phase: tId === 'MAHA_MSEDCL' ? connectionPhase : null,
      fac_per_unit:
        tId === 'MAHA_MSEDCL' && facPerUnitInput.trim() !== '' && !Number.isNaN(Number(facPerUnitInput))
          ? Number(facPerUnitInput)
          : null,
    }

    const res = await authFetch(`${API_BASE}/api/analyze`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    })
    if (!res.ok) {
      let msg = 'Analysis failed'
      try {
        const errBody = await res.json()
        if (typeof errBody.detail === 'string') {
          msg = errBody.detail
        } else if (Array.isArray(errBody.detail) && errBody.detail[0]?.msg) {
          msg = String(errBody.detail[0].msg).replace(/^Value error,\s*/i, '')
        }
      } catch {
        // keep generic message
      }
      throw new Error(msg)
    }
    const data: AnalyzeResponse = await res.json()
    setHouseholdId(data.household_id)
    setAnalysis(data)
    setPersistenceWarning(data.persistence_status === 'error' ? (data.persistence_warning || 'DynamoDB save failed.') : null)
    await refreshHouseholds()
    await refreshLogs()
    return data
  }

  const runDetective = async (
    currentAnalysis: AnalyzeResponse | null,
    qaOverrides?: Partial<{
      householdId: string
      question: string
      heaterHours: number
      heaterWatts: number
      geyserMins: number
      miscUses: number
      acOff: boolean
      householdMode: string
      tariffId: string
      sanctionedKw: number
      daysElapsed: number
      billingCycleDays: number
      flatRate: number
      roommates: Array<{ name: string; heater_hours: number; heater_watts: number }>
    }>
  ) => {
    const dElapsed = qaOverrides?.daysElapsed ?? daysElapsed
    const cycleDays = qaOverrides?.billingCycleDays ?? billingCycleDays
    const tId = qaOverrides?.tariffId ?? tariffId
    if (!tId) {
      throw new Error('Please select your DISCOM / State Tariff Rule first.')
    }
    const trimmedQ = (qaOverrides?.question ?? '').trim()
    const hasReading = Boolean(currentAnalysis && currentReading !== '')
    const controller = new AbortController()
    const timeoutId = window.setTimeout(() => controller.abort(), 25000)

    try {
      const res = await authFetch(`${API_BASE}/api/detective`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        signal: controller.signal,
        body: JSON.stringify({
          household_id: (qaOverrides?.householdId ?? currentAnalysis?.household_id ?? householdId) || null,
          question: trimmedQ || null,
          has_measured_reading: hasReading,
          extra_daily_kwh: currentAnalysis ? currentAnalysis.projection.extra_winter_daily_kwh : 0,
          projected_units: currentAnalysis ? currentAnalysis.projection.projected_bill.units : null,
          tariff_id: tId,
          sanctioned_kw: qaOverrides?.sanctionedKw ?? sanctionedKw,
          target_limit_units: currentAnalysis ? currentAnalysis.projection.cliff_limit_units : (budgetCapUnits ?? 200),
          remaining_days: Math.max(1, cycleDays - dElapsed),
          billing_cycle_days: cycleDays,
          heater_hours_per_night: qaOverrides?.heaterHours ?? heaterHours,
          heater_watts: qaOverrides?.heaterWatts ?? heaterWatts,
          geyser_extra_mins: qaOverrides?.geyserMins ?? geyserMins,
          kettle_or_iron_uses_per_day: qaOverrides?.miscUses ?? miscUses,
          ac_switched_off: qaOverrides?.acOff ?? acOff,
          household_mode: qaOverrides?.householdMode ?? householdMode,
          flat_rate_override: tId === 'PG_SUBMETER' ? (qaOverrides?.flatRate ?? flatRate) : null,
          roommates: qaOverrides?.roommates ?? roommates,
          units_used_so_far: currentAnalysis ? currentAnalysis.units_used_so_far : null,
          days_elapsed: currentAnalysis ? currentAnalysis.projection.days_elapsed : dElapsed,
          baseline_daily_kwh: currentAnalysis ? currentAnalysis.projection.baseline_daily_kwh : null,
          projected_bill_inr: currentAnalysis ? currentAnalysis.projection.projected_bill.total_inr : null,
          potential_savings_inr: currentAnalysis ? currentAnalysis.projection.potential_savings_inr : null,
          weather_summary: currentAnalysis ? currentAnalysis.weather : null,
          whatif_summary: currentAnalysis?.projection.whatif ?? null,
          connection_phase: tId === 'MAHA_MSEDCL' ? connectionPhase : null,
          fac_per_unit:
            tId === 'MAHA_MSEDCL' && facPerUnitInput.trim() !== '' && !Number.isNaN(Number(facPerUnitInput))
              ? Number(facPerUnitInput)
              : null,
        }),
      })
      if (!res.ok) {
        let msg = 'Detective request failed'
        try {
          const errBody = await res.json()
          if (typeof errBody.detail === 'string') {
            msg = errBody.detail
          } else if (Array.isArray(errBody.detail) && errBody.detail[0]?.msg) {
            msg = String(errBody.detail[0].msg).replace(/^Value error,\s*/i, '')
          }
        } catch {
          // keep generic message
        }
        throw new Error(msg)
      }
      const dData: DetectiveResponse = await res.json()
      setDetectiveError(null)
      setDetective(dData)
      await refreshLogs()
    } catch (err) {
      if (err instanceof DOMException && err.name === 'AbortError') {
        throw new Error('Energy Detective request timed out. Please retry.')
      }
      throw err
    } finally {
      window.clearTimeout(timeoutId)
    }
  }

  const handleAskDetective = async (promptText?: string) => {
    if (detectiveLoading || loading) return
    const q = (promptText !== undefined ? promptText : detectiveQuestion).trim()
    if (!q) {
      setDetectiveError('Please enter or pick a question for Energy Detective.')
      return
    }
    if (promptText !== undefined) {
      setDetectiveQuestion(promptText)
    }
    setDetectiveLoading(true)
    setDetectiveError(null)
    try {
      await runDetective(analysis, { question: q })
    } catch (err) {
      setDetectiveError(err instanceof Error ? err.message : 'Energy Detective request failed.')
    } finally {
      setDetectiveLoading(false)
    }
  }

  const handleLoadSample = async (sampleId: string) => {
    setLoading(true)
    setErrorMsg(null)
    setAlertSentMsg(null)
    setUploadGuideMsg(null)
    setUserSelectedTariff(false)
    try {
      const res = await authFetch(`${API_BASE}/api/sample-bills/${sampleId}/load`, { method: 'POST' })
      if (!res.ok) {
        const errBody = await res.json().catch(() => ({}))
        throw new Error(typeof errBody.detail === 'string' ? errBody.detail : 'Failed to load sample bill')
      }
      const data = await res.json()
      const s: SampleBill = data.sample

      setActiveSampleId(sampleId)
      setHouseholdId(data.household_id)
      setActiveDocId(data.doc_id ?? null)
      setBillPreviewB64(data.bill_preview_base64)
      setOcrEngine(data.ocr_engine)
      setTariffId(s.tariff_id)
      setHouseholdMode(s.household_mode)
      setSanctionedKw(s.sanctioned_kw)
      setLastClosingReading(s.last_bill_closing_reading)
      setLastMonthUnits(s.last_month_units)
      setCurrentReading(s.suggested_current_reading)
      setDaysElapsed(s.suggested_days_elapsed)
      setBillingCycleDays(s.billing_cycle_days || 30)
      setAwayDays(s.away_days)
      setFlatRate(s.flat_rate_override ?? 10.0)
      setBudgetCapUnits(s.budget_cap_units)

      const initCutHours = Math.min(1.0, s.default_answers.heater_hours_per_night)
      const initGeyserCut = Math.min(10, s.default_answers.geyser_extra_mins)
      setHeaterCutHours(initCutHours)
      setGeyserCutMins(initGeyserCut)

      setHeaterHours(s.default_answers.heater_hours_per_night)
      setHeaterWatts(s.default_answers.heater_watts)
      setGeyserMins(s.default_answers.geyser_extra_mins)
      setMiscUses(s.default_answers.kettle_or_iron_uses_per_day)
      setAcOff(s.default_answers.ac_switched_off)
      const nextRoommates = s.roommates
        ? s.roommates.map((rm) => ({
            name: rm.name,
            heater_hours: rm.heater_hours,
            heater_watts: rm.heater_watts ?? (rm.heater_hours > 0 ? 1500 : 0),
          }))
        : roommates
      if (s.roommates) setRoommates(nextRoommates)

      const aData = await runAnalysis({
        householdId: data.household_id,
        tariffId: s.tariff_id,
        householdMode: s.household_mode,
        sanctionedKw: s.sanctioned_kw,
        lastClosingReading: s.last_bill_closing_reading,
        lastMonthUnits: s.last_month_units,
        currentReading: s.suggested_current_reading,
        daysElapsed: s.suggested_days_elapsed,
        billingCycleDays: s.billing_cycle_days || 30,
        awayDays: s.away_days,
        heaterWatts: s.default_answers.heater_watts,
        heaterHours: s.default_answers.heater_hours_per_night,
        geyserMins: s.default_answers.geyser_extra_mins,
        heaterCutHours: initCutHours,
        geyserCutMins: initGeyserCut,
        flatRate: s.flat_rate_override ?? 10.0,
        budgetCapUnits: s.budget_cap_units,
      })

      await runDetective(aData, {
        householdId: data.household_id,
        heaterHours: s.default_answers.heater_hours_per_night,
        heaterWatts: s.default_answers.heater_watts,
        geyserMins: s.default_answers.geyser_extra_mins,
        miscUses: s.default_answers.kettle_or_iron_uses_per_day,
        acOff: s.default_answers.ac_switched_off,
        householdMode: s.household_mode,
        tariffId: s.tariff_id,
        sanctionedKw: s.sanctioned_kw,
        daysElapsed: s.suggested_days_elapsed,
        billingCycleDays: s.billing_cycle_days || 30,
        flatRate: s.flat_rate_override ?? 10.0,
        roommates: nextRoommates,
      })
      await fetchHistory(data.household_id)
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Error loading sample')
    } finally {
      setLoading(false)
    }
  }

  const handleBillUpload = async (file: File) => {
    setLoading(true)
    setErrorMsg(null)
    setAlertSentMsg(null)
    setUploadGuideMsg(null)
    try {
      const form = new FormData()
      form.append('file', file)
      if (userSelectedTariff && tariffId) {
        form.append('tariff_id', tariffId)
        form.append('user_selected_tariff', 'true')
      }
      const res = await authFetch(`${API_BASE}/api/upload-bill`, { method: 'POST', body: form })
      if (!res.ok) {
        let msg = 'Bill upload failed'
        try {
          const errBody = await res.json()
          if (typeof errBody.detail === 'string') msg = errBody.detail
        } catch {
          // keep generic message
        }
        throw new Error(msg)
      }
      const data = await res.json()
      const p = data.parsed
      setActiveSampleId('')
      setHouseholdId(data.household_id)
      setActiveDocId(data.doc_id ?? null)
      setBillPreviewB64(data.bill_preview_base64)
      setOcrEngine(p.ocr_engine)
      await refreshHouseholds()
      setTariffId(p.tariff_id ?? '')
      if (!userSelectedTariff) {
        setUserSelectedTariff(false)
      }
      setSanctionedKw(p.sanctioned_kw)
      setLastClosingReading(p.last_bill_closing_reading)
      setLastMonthUnits(p.last_month_units)
      setBillingCycleDays(p.billing_cycle_days || 30)
      setCurrentReading('')
      setAnalysis(null)
      setDetective(null)
      setPersistenceWarning(null)
      await fetchHistory(data.household_id)

      if (p.needs_tariff_selection) {
        setUploadGuideMsg(
          `Bill uploaded (extracted closing reading: ${p.last_bill_closing_reading} kWh). Could not identify your DISCOM automatically — please select your DISCOM / State Tariff Rule, enter today's actual meter reading, and click "Update Projection & Detective".`
        )
      } else {
        setUploadGuideMsg(
          `Bill parsed! Extracted closing reading: ${p.last_bill_closing_reading} kWh (${p.last_month_units} units last month). Please enter today's actual meter reading and days into cycle, then click "Update Projection & Detective".`
        )
      }
      await refreshLogs()
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Upload failed')
    } finally {
      setLoading(false)
    }
  }

  const handleRecalculate = async () => {
    if (!tariffId) {
      setErrorMsg('Please select your DISCOM / State Tariff Rule before analyzing.')
      return
    }
    if (currentReading === '' || Number.isNaN(Number(currentReading))) {
      setErrorMsg("Please enter today's actual meter reading before analyzing.")
      return
    }
    setLoading(true)
    setErrorMsg(null)
    try {
      const aData = await runAnalysis()
      await runDetective(aData)
      setUploadGuideMsg(null)
      await fetchHistory(aData.household_id)
    } catch (err) {
      setAnalysis(null)
      setDetective(null)
      setErrorMsg(err instanceof Error ? err.message : 'Recalculation error')
    } finally {
      setLoading(false)
    }
  }

  const handleSendAlert = async () => {
    if (!analysis) return
    setLoading(true)
    setErrorMsg(null)
    setAlertSentMsg(null)
    try {
      const res = await authFetch(`${API_BASE}/api/alerts/trigger`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          household_id: householdId,
          contact_email: alertEmail || null,
          tariff_name: analysis.projection.projected_bill.tariff_name,
          projected_units: analysis.projection.projected_bill.units,
          cliff_limit_units: analysis.projection.cliff_limit_units,
          cliff_day: analysis.projection.cliff_day_projected,
          projected_bill_inr: analysis.projection.projected_bill.total_inr,
          potential_savings_inr: analysis.projection.potential_savings_inr,
        }),
      })
      if (!res.ok) {
        let msg = 'Failed to publish SNS alert'
        try {
          const errBody = await res.json()
          if (typeof errBody.detail === 'string') msg = errBody.detail
        } catch {
          // keep generic message
        }
        throw new Error(msg)
      }
      const data = await res.json()
      const warnSuffix = data.alert.subscription_warning ? ` (${data.alert.subscription_warning})` : ''
      setAlertSentMsg(
        `SNS Alert Published (ID: ${data.alert.message_id.slice(0, 12)}...) — "${data.alert.subject}"${warnSuffix}`
      )
      await refreshLogs()
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Alert failed')
    } finally {
      setLoading(false)
    }
  }

  const handleAuthSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!authConfig) {
      setAuthError('Authentication config is still loading from backend.')
      return
    }
    setAuthLoading(true)
    setAuthError(null)
    setAuthNotice(null)
    try {
      if (authTab === 'login') {
        const nextSession = await loginWithConfig(API_BASE, authConfig, authEmail, authPassword)
        setAuthPassword('')
        setSession(nextSession)
      } else if (authTab === 'register') {
        const regRes = await registerWithConfig(API_BASE, authConfig, authEmail, authPassword, authUsername)
        if (regRes.needsConfirmation) {
          setAuthTab('confirm')
          setAuthNotice(regRes.message || 'Check your email for the verification code.')
        } else if (regRes.session) {
          setAuthPassword('')
          setSession(regRes.session)
        }
      } else {
        await confirmCognitoRegistration(authConfig, authEmail, confirmCode)
        const nextSession = await loginWithConfig(API_BASE, authConfig, authEmail, authPassword)
        setAuthPassword('')
        setConfirmCode('')
        setSession(nextSession)
      }
    } catch (err) {
      setAuthError(err instanceof Error ? err.message : 'Authentication failed.')
    } finally {
      setAuthLoading(false)
    }
  }

  const handleLogout = async () => {
    await logoutAuthSession(API_BASE, session)
    setSession(null)
    setAuthPassword('')
    setAnalysis(null)
    setDetective(null)
    setHistoryItems([])
    setHouseholdId('')
    setActiveDocId(null)
    setBillPreviewB64(null)
    setUserHouseholds([])
    setAwsLogs([])
    setShowAwsPanel(false)
    setAuthNotice('Signed out cleanly.')
  }

  const handleOpenPresignedBill = async () => {
    if (!householdId || !activeDocId) return
    setErrorMsg(null)
    try {
      const res = await authFetch(
        `${API_BASE}/api/households/${encodeURIComponent(householdId)}/bills/${encodeURIComponent(activeDocId)}/url`
      )
      if (!res.ok) {
        const errBody = await res.json().catch(() => ({}))
        throw new Error(typeof errBody.detail === 'string' ? errBody.detail : 'Unable to generate bill download URL.')
      }
      const data = await res.json()
      if (data.download_url) {
        window.open(data.download_url, '_blank', 'noopener,noreferrer')
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Bill download error')
    }
  }

  const proj = analysis?.projection
  const isOverCliff = proj ? proj.projected_bill.units > proj.cliff_limit_units : false

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100">
      {/* Top Navbar */}
      <header className="border-b border-slate-800 bg-slate-900/80 backdrop-blur sticky top-0 z-30">
        <div className="max-w-7xl mx-auto px-4 py-3 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <div className="h-10 w-10 rounded-xl bg-gradient-to-br from-amber-400 to-orange-600 flex items-center justify-center shadow-lg shadow-orange-500/20">
              <Zap className="h-5 w-5 text-slate-950" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h1 className="text-lg font-bold tracking-tight text-white">BijliGuard</h1>
                <span className="text-[11px] font-medium px-2 py-0.5 rounded-full bg-amber-500/15 text-amber-300 border border-amber-500/30">
                  Winter Hacks 2026
                </span>
              </div>
              <p className="text-xs text-slate-400">
                Winter Heater &amp; Geyser Slab-Jump Predictor • S3 + Textract + Strands Agents + DynamoDB + SNS
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <span className="inline-flex items-center gap-1.5 text-xs px-3 py-1.5 rounded-lg bg-emerald-500/10 text-emerald-300 border border-emerald-500/25">
              <Cloud className="h-3.5 w-3.5" />
              {awsMode}
            </span>
            {session && (
              <>
                <span
                  className={`inline-flex items-center gap-1.5 text-xs px-3 py-1.5 rounded-lg border ${
                    session.provider === 'cognito'
                      ? 'bg-sky-500/10 text-sky-300 border-sky-500/25'
                      : 'bg-amber-500/10 text-amber-300 border-amber-500/25'
                  }`}
                >
                  <ShieldCheck className="h-3.5 w-3.5" />
                  {session.user.email || session.user.username} ({session.provider === 'cognito' ? 'Cognito' : 'Local Dev Auth'})
                </span>
                {isAdmin && (
                  <button
                    onClick={() => setShowAwsPanel(!showAwsPanel)}
                    className="inline-flex items-center gap-1.5 text-xs px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700 cursor-pointer"
                  >
                    <Activity className="h-3.5 w-3.5 text-sky-400" />
                    AWS Telemetry ({awsLogs.length})
                  </button>
                )}
                <button
                  onClick={() => void handleLogout()}
                  className="inline-flex items-center gap-1.5 text-xs px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-rose-500/20 text-slate-200 hover:text-rose-200 border border-slate-700 hover:border-rose-500/40 cursor-pointer transition"
                >
                  <LogOut className="h-3.5 w-3.5" />
                  Sign Out
                </button>
              </>
            )}
          </div>
        </div>

        {showAwsPanel && (
          <div className="border-t border-slate-800 bg-slate-950/95 px-4 py-3">
            <div className="max-w-7xl mx-auto">
              <div className="text-xs font-semibold text-sky-300 mb-2">
                Live AWS SDK Activity Stream (S3 • Textract • Strands Agents • DynamoDB • EventBridge • SNS)
              </div>
              <div className="max-h-44 overflow-y-auto space-y-1.5 font-mono text-[11px]">
                {awsLogs.map((log, i) => (
                  <div
                    key={i}
                    className="flex flex-wrap items-center gap-2 bg-slate-900/90 border border-slate-800 rounded px-2.5 py-1"
                  >
                    <span className="text-slate-500">{log.timestamp}</span>
                    <span className="px-1.5 py-0.5 rounded bg-sky-500/15 text-sky-300 font-semibold">
                      {log.service}
                    </span>
                    <span className="text-amber-300">{log.operation}</span>
                    <span className="text-slate-300">{log.detail}</span>
                  </div>
                ))}
              </div>
            </div>
          </div>
        )}
      </header>

      <main className="max-w-7xl mx-auto px-4 py-6 space-y-6">
        {errorMsg && (
          <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 p-3 text-sm text-rose-200 flex items-center gap-2">
            <AlertTriangle className="h-4 w-4 shrink-0" />
            {errorMsg}
          </div>
        )}

        {!session ? (
          <section className="max-w-md mx-auto mt-8 rounded-2xl border border-slate-800 bg-slate-900/80 p-6 space-y-5 shadow-2xl">
            <div className="space-y-1.5">
              <div className="flex items-center justify-between gap-2">
                <h2 className="text-base font-bold text-white flex items-center gap-2">
                  <Lock className="h-4 w-4 text-amber-400" />
                  Sign In to BijliGuard
                </h2>
                <span
                  className={`text-[10px] px-2.5 py-0.5 rounded-full border font-medium ${
                    authConfig?.provider === 'cognito'
                      ? 'bg-sky-500/15 text-sky-300 border-sky-500/30'
                      : 'bg-amber-500/15 text-amber-300 border-amber-500/30'
                  }`}
                >
                  {authConfig?.provider === 'cognito'
                    ? 'Amazon Cognito'
                    : authConfig?.provider === 'local_dev'
                    ? 'Local Dev Auth Only'
                    : 'Checking Auth...'}
                </span>
              </div>
              <p className="text-xs text-slate-400">
                Every household bill, meter history, S3 upload, and flatmate split is strictly isolated per authenticated owner.
              </p>
            </div>

            {authConfig?.provider === 'local_dev' && (
              <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 p-2.5 text-[11px] text-amber-200">
                Local Development Authentication (Moto Mode Only) — Disabled automatically in live AWS / Lambda production.
              </div>
            )}

            {authConfig?.provider === 'unconfigured' && (
              <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 p-2.5 text-[11px] text-rose-200">
                Authentication is not configured on this server. Set Cognito User Pool variables (or opt-in local dev auth).
              </div>
            )}

            <div className="grid grid-cols-2 gap-2 p-1 rounded-xl bg-slate-950 border border-slate-800">
              <button
                type="button"
                onClick={() => {
                  setAuthTab('login')
                  setAuthError(null)
                }}
                className={`py-2 rounded-lg text-xs font-semibold flex items-center justify-center gap-1.5 cursor-pointer transition ${
                  authTab === 'login' ? 'bg-amber-500 text-slate-950' : 'text-slate-400 hover:text-slate-200'
                }`}
              >
                <KeyRound className="h-3.5 w-3.5" />
                Sign In
              </button>
              <button
                type="button"
                onClick={() => {
                  setAuthTab('register')
                  setAuthError(null)
                }}
                className={`py-2 rounded-lg text-xs font-semibold flex items-center justify-center gap-1.5 cursor-pointer transition ${
                  authTab === 'register' || authTab === 'confirm'
                    ? 'bg-amber-500 text-slate-950'
                    : 'text-slate-400 hover:text-slate-200'
                }`}
              >
                <UserPlus className="h-3.5 w-3.5" />
                Create Account
              </button>
            </div>

            {authNotice && (
              <div className="rounded-xl border border-sky-500/40 bg-sky-500/10 p-2.5 text-xs text-sky-200">
                {authNotice}
              </div>
            )}
            {authError && (
              <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 p-2.5 text-xs text-rose-200 flex items-center gap-2">
                <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
                {authError}
              </div>
            )}

            <form onSubmit={(e) => void handleAuthSubmit(e)} className="space-y-3">
              {authTab === 'register' && authConfig?.provider === 'local_dev' && (
                <div>
                  <label className="block text-[11px] text-slate-400 mb-1">Display Name (optional)</label>
                  <input
                    type="text"
                    value={authUsername}
                    onChange={(e) => setAuthUsername(e.target.value)}
                    placeholder="e.g. Rohan Sharma"
                    className="w-full rounded-xl bg-slate-950 border border-slate-700 px-3 py-2 text-xs text-white"
                  />
                </div>
              )}

              <div>
                <label className="block text-[11px] text-slate-400 mb-1">Email Address</label>
                <input
                  type="email"
                  required
                  autoComplete="email"
                  value={authEmail}
                  onChange={(e) => setAuthEmail(e.target.value)}
                  placeholder="you@example.com"
                  className="w-full rounded-xl bg-slate-950 border border-slate-700 px-3 py-2 text-xs text-white"
                />
              </div>

              {authTab !== 'confirm' ? (
                <div>
                  <label className="block text-[11px] text-slate-400 mb-1">Password</label>
                  <input
                    type="password"
                    required
                    minLength={8}
                    autoComplete={authTab === 'register' ? 'new-password' : 'current-password'}
                    value={authPassword}
                    onChange={(e) => setAuthPassword(e.target.value)}
                    placeholder="Minimum 8 characters"
                    className="w-full rounded-xl bg-slate-950 border border-slate-700 px-3 py-2 text-xs text-white"
                  />
                </div>
              ) : (
                <div>
                  <label className="block text-[11px] text-slate-400 mb-1">Cognito Verification Code</label>
                  <input
                    type="text"
                    required
                    value={confirmCode}
                    onChange={(e) => setConfirmCode(e.target.value)}
                    placeholder="6-digit code from email"
                    className="w-full rounded-xl bg-slate-950 border border-slate-700 px-3 py-2 text-xs text-white"
                  />
                </div>
              )}

              <button
                type="submit"
                disabled={authLoading || authConfig?.provider === 'unconfigured'}
                className="w-full py-2.5 rounded-xl bg-amber-500 hover:bg-amber-400 text-slate-950 font-semibold text-xs transition cursor-pointer disabled:opacity-60"
              >
                {authLoading
                  ? 'Authenticating...'
                  : authTab === 'login'
                  ? 'Sign In to Dashboard'
                  : authTab === 'register'
                  ? 'Register & Sign In'
                  : 'Verify Email & Sign In'}
              </button>
            </form>
          </section>
        ) : (
          <>
            {userHouseholds.length > 0 && (
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-800 bg-slate-900/50 px-3.5 py-2 text-xs">
                <span className="text-slate-400">
                  Authorized Households ({userHouseholds.length}):{' '}
                  <span className="font-mono text-slate-200">{householdId || 'New household'}</span>
                </span>
                <div className="flex items-center gap-2">
                  <select
                    value={householdId}
                    onChange={(e) => {
                      const nextId = e.target.value
                      setHouseholdId(nextId)
                      setActiveDocId(null)
                      if (nextId) void fetchHistory(nextId)
                    }}
                    className="rounded-lg bg-slate-950 border border-slate-700 px-2.5 py-1 text-xs text-slate-200"
                  >
                    <option value="">-- Switch Household --</option>
                    {userHouseholds.map((hh) => (
                      <option key={hh.household_id} value={hh.household_id}>
                        {hh.household_id} ({hh.tariff_id || 'custom'} • {hh.role})
                      </option>
                    ))}
                  </select>
                </div>
              </div>
            )}

        {/* Step 1: Quick Indian Scenarios + Bill Upload */}
        <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4 sm:p-5">
          <div className="flex flex-wrap items-center justify-between gap-3 mb-4">
            <div>
              <h2 className="text-sm font-semibold text-white flex items-center gap-2">
                <Sparkles className="h-4 w-4 text-amber-400" />
                Step 1: Load a Sample Indian Winter Bill or Upload Your Own (Amazon S3 + Textract)
              </h2>
              <p className="text-xs text-slate-400 mt-0.5">
                Test Delhi&apos;s 200-unit subsidy cliff, Noida 3BHK flatmate heater split, or PG sub-meter flat rate in 1 click.
              </p>
            </div>
            <label className="inline-flex items-center gap-2 px-3.5 py-2 rounded-xl bg-amber-500 hover:bg-amber-400 text-slate-950 font-semibold text-xs cursor-pointer transition">
              <Upload className="h-4 w-4" />
              Upload Real Bill (PNG / TXT)
              <input
                type="file"
                accept=".png,.jpg,.jpeg,.webp,.txt,.csv"
                className="hidden"
                onChange={(e) => {
                  const file = e.target.files?.[0]
                  if (file) void handleBillUpload(file)
                }}
              />
            </label>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
            {samples.map((s) => {
              const selected = activeSampleId === s.id
              return (
                <button
                  key={s.id}
                  onClick={() => void handleLoadSample(s.id)}
                  className={`text-left rounded-xl p-3.5 border transition cursor-pointer ${
                    selected
                      ? 'border-amber-400/70 bg-amber-500/10 shadow-md shadow-amber-500/10'
                      : 'border-slate-800 bg-slate-950/60 hover:border-slate-700'
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-semibold text-white">{s.title}</span>
                    <span className="text-[10px] px-2 py-0.5 rounded-full bg-slate-800 text-slate-300">
                      {s.tariff_id}
                    </span>
                  </div>
                  <p className="text-[11px] text-slate-400 mt-1.5 leading-relaxed">{s.subtitle}</p>
                </button>
              )
            })}
          </div>
        </section>

        {/* Main Grid: Controls on Left + Analytics on Right */}
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
          {/* Left Column: Meter & Household Controls */}
          <div className="lg:col-span-4 space-y-5">
            <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4 space-y-4">
              <div className="flex items-center justify-between">
                <h3 className="text-sm font-semibold text-white flex items-center gap-2">
                  <Gauge className="h-4 w-4 text-sky-400" />
                  Step 2: Mid-Month Meter Check
                </h3>
                <span className="text-[10px] px-2 py-0.5 rounded bg-sky-500/15 text-sky-300">
                  {ocrEngine}
                </span>
              </div>

              {/* Household Mode */}
              <div>
                <label className="block text-[11px] text-slate-400 mb-1.5">Household Type</label>
                <div className="grid grid-cols-3 gap-1.5">
                  {[
                    { id: 'OWN_HOME', label: 'Own Home', icon: Home },
                    { id: 'SHARED_FLAT', label: 'Flatmates', icon: Users },
                    { id: 'PG_SUBMETER', label: 'PG Sub-Meter', icon: Zap },
                  ].map((m) => {
                    const Icon = m.icon
                    const active = householdMode === m.id
                    return (
                      <button
                        key={m.id}
                        onClick={() => {
                          setHouseholdMode(m.id)
                          if (m.id === 'PG_SUBMETER') {
                            setTariffId('PG_SUBMETER')
                            setUserSelectedTariff(true)
                          }
                        }}
                        className={`flex flex-col items-center gap-1 py-2 px-1 rounded-lg border text-[11px] cursor-pointer ${
                          active
                            ? 'bg-sky-500/15 border-sky-400/60 text-sky-200 font-semibold'
                            : 'bg-slate-950/60 border-slate-800 text-slate-400 hover:border-slate-700'
                        }`}
                      >
                        <Icon className="h-3.5 w-3.5" />
                        {m.label}
                      </button>
                    )
                  })}
                </div>
              </div>

              {/* DISCOM Selector */}
              <div>
                <label className="block text-[11px] text-slate-400 mb-1">DISCOM / State Tariff Rule</label>
                <select
                  value={tariffId}
                  onChange={(e) => {
                    setTariffId(e.target.value)
                    setUserSelectedTariff(e.target.value !== '')
                  }}
                  className={`w-full rounded-lg bg-slate-950 border px-3 py-2 text-xs text-slate-100 ${
                    !tariffId ? 'border-amber-400' : 'border-slate-700'
                  }`}
                >
                  <option value="">-- Select your DISCOM / State Tariff Rule --</option>
                  {tariffs.map((t) => (
                    <option key={t.id} value={t.id}>
                      {t.name}
                    </option>
                  ))}
                </select>
              </div>

              {/* Readings */}
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-[11px] text-slate-400 mb-1">Last Bill Closing (kWh)</label>
                  <input
                    type="number"
                    value={lastClosingReading}
                    onChange={(e) => setLastClosingReading(Number(e.target.value))}
                    className="w-full rounded-lg bg-slate-950 border border-slate-700 px-2.5 py-1.5 text-xs"
                  />
                </div>
                <div>
                  <label className="block text-[11px] text-slate-400 mb-1">Today&apos;s Meter (kWh)</label>
                  <input
                    type="number"
                    placeholder="Enter today's reading"
                    value={currentReading}
                    onChange={(e) => {
                      if (e.target.value === '') {
                        setCurrentReading('')
                        setAnalysis(null)
                        setDetective(null)
                        setUploadGuideMsg(
                          `Extracted closing reading: ${lastClosingReading} kWh (${lastMonthUnits} units last month). Please enter today's actual meter reading and click "Update Projection & Detective".`
                        )
                      } else {
                        setCurrentReading(Number(e.target.value))
                      }
                    }}
                    className="w-full rounded-lg bg-slate-950 border border-amber-500/60 px-2.5 py-1.5 text-xs font-semibold text-amber-300"
                  />
                </div>
                <div>
                  <label className="block text-[11px] text-slate-400 mb-1">Last Month Units</label>
                  <input
                    type="number"
                    value={lastMonthUnits}
                    onChange={(e) => setLastMonthUnits(Number(e.target.value))}
                    className="w-full rounded-lg bg-slate-950 border border-slate-700 px-2.5 py-1.5 text-xs"
                  />
                </div>
                <div>
                  <label className="block text-[11px] text-slate-400 mb-1">Days Into Cycle</label>
                  <input
                    type="number"
                    min={1}
                    max={billingCycleDays}
                    value={daysElapsed}
                    onChange={(e) => setDaysElapsed(Number(e.target.value))}
                    className="w-full rounded-lg bg-slate-950 border border-slate-700 px-2.5 py-1.5 text-xs"
                  />
                </div>
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-[11px] text-slate-400 mb-1 flex items-center gap-1">
                    <Plane className="h-3 w-3 text-slate-400" />
                    Away / Travel Days
                  </label>
                  <input
                    type="number"
                    min={0}
                    max={20}
                    value={awayDays}
                    onChange={(e) => setAwayDays(Number(e.target.value))}
                    className="w-full rounded-lg bg-slate-950 border border-slate-700 px-2.5 py-1.5 text-xs"
                  />
                </div>
                {tariffId === 'PG_SUBMETER' ? (
                  <div>
                    <label className="block text-[11px] text-slate-400 mb-1">PG Rate (₹/unit)</label>
                    <input
                      type="number"
                      step={0.5}
                      value={flatRate}
                      onChange={(e) => setFlatRate(Number(e.target.value))}
                      className="w-full rounded-lg bg-slate-950 border border-slate-700 px-2.5 py-1.5 text-xs"
                    />
                  </div>
                ) : (
                  <div>
                    <label className="block text-[11px] text-slate-400 mb-1">Sanctioned Load (kW)</label>
                    <input
                      type="number"
                      step={0.5}
                      value={sanctionedKw}
                      onChange={(e) => setSanctionedKw(Number(e.target.value))}
                      className="w-full rounded-lg bg-slate-950 border border-slate-700 px-2.5 py-1.5 text-xs"
                    />
                  </div>
                )}
              </div>

              {tariffId === 'MAHA_MSEDCL' && (
                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label className="block text-[11px] text-slate-400 mb-1">Supply Phase (MSEDCL)</label>
                    <select
                      value={connectionPhase}
                      onChange={(e) => setConnectionPhase(Number(e.target.value))}
                      className="w-full rounded-lg bg-slate-950 border border-slate-700 px-2.5 py-1.5 text-xs text-slate-100"
                    >
                      <option value={1}>1-Phase (₹130/mth)</option>
                      <option value={3}>3-Phase (₹435/mth)</option>
                    </select>
                  </div>
                  <div>
                    <label className="block text-[11px] text-slate-400 mb-1">Monthly FAC (₹/kWh, opt.)</label>
                    <input
                      type="number"
                      step={0.05}
                      placeholder="Unavailable (₹0)"
                      value={facPerUnitInput}
                      onChange={(e) => setFacPerUnitInput(e.target.value)}
                      className="w-full rounded-lg bg-slate-950 border border-slate-700 px-2.5 py-1.5 text-xs"
                    />
                  </div>
                </div>
              )}

              <button
                onClick={() => void handleRecalculate()}
                disabled={loading}
                className="w-full py-2.5 rounded-xl bg-sky-500 hover:bg-sky-400 text-slate-950 font-semibold text-xs transition cursor-pointer disabled:opacity-60"
              >
                {loading ? 'Analyzing with AWS & Open-Meteo...' : 'Update Projection & Detective'}
              </button>

              {billPreviewB64 && (
                <div className="pt-2 border-t border-slate-800 space-y-2">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-[11px] text-slate-400">Stored Bill Snapshot (Private S3):</span>
                    {activeDocId && householdId && (
                      <button
                        type="button"
                        onClick={() => void handleOpenPresignedBill()}
                        className="text-[11px] text-sky-300 hover:text-sky-200 underline cursor-pointer"
                      >
                        Presigned Download (5m)
                      </button>
                    )}
                  </div>
                  <img
                    src={`data:image/png;base64,${billPreviewB64}`}
                    alt="Uploaded electricity bill preview"
                    className="w-full rounded-lg border border-slate-800"
                  />
                </div>
              )}
            </section>

            {/* Step 3: 20-Second Strands Energy Detective Q&A */}
            <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4 space-y-3">
              <h3 className="text-sm font-semibold text-white flex items-center gap-2">
                <Bot className="h-4 w-4 text-violet-400" />
                Step 3: 20-Sec Energy Detective (Strands Agents)
              </h3>
              <p className="text-[11px] text-slate-400">
                No smart plugs needed: answer 4 quick questions so Strands reconciles your kWh spike or catches phantom loads.
              </p>

              <div className="space-y-2.5 text-xs">
                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <label className="block text-[11px] text-slate-400 mb-1">Heater hrs / night</label>
                    <input
                      type="number"
                      step={0.5}
                      min={0}
                      max={16}
                      value={heaterHours}
                      onChange={(e) => setHeaterHours(Number(e.target.value))}
                      className="w-full rounded-lg bg-slate-950 border border-slate-700 px-2.5 py-1.5"
                    />
                  </div>
                  <div>
                    <label className="block text-[11px] text-slate-400 mb-1">Heater Watts</label>
                    <select
                      value={heaterWatts}
                      onChange={(e) => {
                        const w = Number(e.target.value)
                        setHeaterWatts(w)
                        if (analysis) {
                          void runAnalysis({ heaterWatts: w })
                            .then((aData) => runDetective(aData, { heaterWatts: w }))
                            .catch((err) => setErrorMsg(err instanceof Error ? err.message : 'Update failed'))
                        }
                      }}
                      className="w-full rounded-lg bg-slate-950 border border-slate-700 px-2.5 py-1.5"
                    >
                      <option value={1000}>1000W (Small)</option>
                      <option value={1500}>1500W (Blower)</option>
                      <option value={2000}>2000W (Oil/Coil)</option>
                    </select>
                  </div>
                </div>

                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <label className="block text-[11px] text-slate-400 mb-1">Extra Geyser mins/day</label>
                    <input
                      type="number"
                      min={0}
                      max={180}
                      value={geyserMins}
                      onChange={(e) => setGeyserMins(Number(e.target.value))}
                      className="w-full rounded-lg bg-slate-950 border border-slate-700 px-2.5 py-1.5"
                    />
                  </div>
                  <div>
                    <label className="block text-[11px] text-slate-400 mb-1">Kettle / Iron uses/day</label>
                    <input
                      type="number"
                      min={0}
                      max={20}
                      value={miscUses}
                      onChange={(e) => setMiscUses(Number(e.target.value))}
                      className="w-full rounded-lg bg-slate-950 border border-slate-700 px-2.5 py-1.5"
                    />
                  </div>
                </div>

                <label className="flex items-center gap-2 text-xs text-slate-300 cursor-pointer pt-1">
                  <input
                    type="checkbox"
                    checked={acOff}
                    onChange={(e) => setAcOff(e.target.checked)}
                    className="rounded border-slate-600"
                  />
                  AC / Cooler switched completely off since last bill
                </label>

                {householdMode === 'SHARED_FLAT' && (
                  <div className="pt-2 border-t border-slate-800 space-y-2">
                    <div className="text-[11px] font-semibold text-amber-300">Roommate Heater Usage &amp; Wattage:</div>
                    {roommates.map((rm, idx) => (
                      <div key={idx} className="flex items-center justify-between gap-2">
                        <span className="text-[11px] text-slate-300 truncate flex-1">{rm.name}</span>
                        <input
                          type="number"
                          step={0.5}
                          min={0}
                          max={14}
                          value={rm.heater_hours}
                          onChange={(e) => {
                            const next = [...roommates]
                            const hrs = Number(e.target.value)
                            next[idx] = {
                              ...next[idx],
                              heater_hours: hrs,
                              heater_watts: hrs > 0 && next[idx].heater_watts === 0 ? 1500 : next[idx].heater_watts,
                            }
                            setRoommates(next)
                          }}
                          className="w-16 rounded bg-slate-950 border border-slate-700 px-2 py-1 text-xs"
                          title="Heater hours per night"
                        />
                        <select
                          value={rm.heater_watts}
                          onChange={(e) => {
                            const next = [...roommates]
                            next[idx] = { ...next[idx], heater_watts: Number(e.target.value) }
                            setRoommates(next)
                          }}
                          className="w-20 rounded bg-slate-950 border border-slate-700 px-1.5 py-1 text-[11px]"
                        >
                          <option value={0}>0W</option>
                          <option value={1000}>1000W</option>
                          <option value={1500}>1500W</option>
                          <option value={2000}>2000W</option>
                        </select>
                      </div>
                    ))}
                  </div>
                )}

                <button
                  onClick={() => void handleRecalculate()}
                  disabled={loading || detectiveLoading}
                  className="w-full py-2 rounded-xl bg-violet-500 hover:bg-violet-400 text-slate-950 font-semibold text-xs transition cursor-pointer disabled:opacity-60"
                >
                  {loading ? 'Running Strands & Projections...' : 'Run Strands Agent Reconciliation'}
                </button>

                <div className="pt-2 border-t border-slate-800 space-y-2">
                  <div className="text-[11px] font-medium text-slate-300 flex items-center gap-1.5">
                    <Sparkles className="h-3.5 w-3.5 text-violet-400" />
                    Ask Energy Detective (Natural Language)
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    {[
                      'Why did my bill jump?',
                      'How much heater time to cut?',
                      'Check weather impact',
                      ...(householdMode === 'SHARED_FLAT' ? ['Explain flatmate split'] : []),
                    ].map((suggestion) => (
                      <button
                        key={suggestion}
                        type="button"
                        disabled={detectiveLoading || loading}
                        onClick={() => void handleAskDetective(suggestion)}
                        className="text-[10px] px-2 py-1 rounded-full bg-slate-950 hover:bg-slate-800 text-slate-300 border border-slate-700 transition cursor-pointer disabled:opacity-50"
                      >
                        {suggestion}
                      </button>
                    ))}
                  </div>
                  <form
                    onSubmit={(e) => {
                      e.preventDefault()
                      void handleAskDetective()
                    }}
                    className="flex gap-1.5"
                  >
                    <input
                      type="text"
                      maxLength={600}
                      placeholder="Ask about slabs, savings, weather..."
                      value={detectiveQuestion}
                      onChange={(e) => setDetectiveQuestion(e.target.value)}
                      disabled={detectiveLoading || loading}
                      className="flex-1 rounded-lg bg-slate-950 border border-slate-700 px-2.5 py-1.5 text-xs text-white placeholder:text-slate-500"
                    />
                    <button
                      type="submit"
                      disabled={detectiveLoading || loading || !detectiveQuestion.trim()}
                      className="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-violet-200 border border-violet-500/40 font-semibold text-xs transition cursor-pointer disabled:opacity-50"
                    >
                      {detectiveLoading ? 'Thinking...' : 'Ask'}
                    </button>
                  </form>
                  {detectiveError && (
                    <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-2.5 py-1.5 text-[11px] text-rose-200">
                      {detectiveError}
                    </div>
                  )}
                </div>
              </div>
            </section>
          </div>

          {/* Right Column: KPIs, Chart, Sliders, Detective Output, SNS */}
          <div className="lg:col-span-8 space-y-5">
            {!analysis && !loading && (uploadGuideMsg || !errorMsg) && (
              <div className="rounded-2xl border border-amber-500/40 bg-amber-500/10 p-4 text-xs sm:text-sm text-amber-100 space-y-1.5">
                <div className="font-semibold text-amber-300 flex items-center gap-2">
                  <Gauge className="h-4 w-4" />
                  Enter Your Actual Meter Reading to Continue
                </div>
                <p>
                  {uploadGuideMsg ??
                    `Enter today's actual meter reading and days into cycle, then click "Update Projection & Detective" to plot your actual vs predicted curve.`}
                </p>
                <div className="text-[11px] text-amber-200/80 pt-1">
                  Extracted Closing Reading: <span className="font-semibold">{lastClosingReading} kWh</span> • Last Month:{' '}
                  <span className="font-semibold">{lastMonthUnits} units</span> • DISCOM:{' '}
                  <span className="font-semibold">{tariffId || 'Please select from dropdown'}</span>
                </div>
              </div>
            )}

            {!analysis && detective && (
              <section className="rounded-2xl border border-violet-500/30 bg-slate-900/70 p-4 sm:p-5 space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h3 className="text-sm font-semibold text-white flex items-center gap-2">
                    <Bot className="h-4 w-4 text-violet-400" />
                    Energy Detective Response
                  </h3>
                  {detective.mode === 'bedrock_agent' && !detective.fallback_used ? (
                    <span className="text-[11px] px-2.5 py-0.5 rounded-full bg-emerald-500/15 text-emerald-300 border border-emerald-500/30">
                      Amazon Bedrock • Strands Agent{detective.model_id ? ` (${detective.model_id})` : ''}
                    </span>
                  ) : (
                    <span className="text-[11px] px-2.5 py-0.5 rounded-full bg-amber-500/15 text-amber-300 border border-amber-500/30">
                      Deterministic Fallback Mode
                    </span>
                  )}
                </div>
                {detective.fallback_used && (
                  <p className="text-[11px] text-amber-200/90">
                    Powered locally by verified BijliGuard rules (Amazon Bedrock offline/unavailable
                    {detective.fallback_reason ? `: ${detective.fallback_reason}` : ''}).
                  </p>
                )}
                <p className="text-xs sm:text-sm text-slate-200 bg-slate-950/70 border border-slate-800 rounded-xl p-3 leading-relaxed">
                  {detective.answer || detective.coach_summary}
                </p>
                {detective.tools_used && detective.tools_used.length > 0 && (
                  <div className="text-[11px] text-slate-400">
                    <button
                      type="button"
                      onClick={() => setShowToolsTrace((prev) => !prev)}
                      className="text-violet-300 hover:underline cursor-pointer"
                    >
                      {showToolsTrace ? 'Hide' : 'Show'} tools invoked ({detective.tools_used.length})
                    </button>
                    {showToolsTrace && (
                      <div className="flex flex-wrap gap-1.5 mt-2">
                        {detective.tools_used.map((toolName) => (
                          <span key={toolName} className="font-mono text-[10px] px-2 py-0.5 rounded bg-slate-950 border border-slate-800 text-slate-300">
                            {toolName}
                          </span>
                        ))}
                      </div>
                    )}
                  </div>
                )}
              </section>
            )}

            {analysis && proj && currentReading !== '' && (
              <>
                {/* Top KPI Strip */}
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                  <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-3.5">
                    <div className="text-[11px] text-slate-400">Mid-Month Pace</div>
                    <div className="text-xl font-bold text-white mt-1">
                      {proj.actual_daily_kwh} <span className="text-xs font-normal text-slate-400">kWh/day</span>
                    </div>
                    <div
                      className={`text-[11px] mt-1 font-medium ${
                        proj.pace_increase_pct > 10 ? 'text-rose-400' : 'text-emerald-400'
                      }`}
                    >
                      {proj.pace_increase_pct >= 0 ? `+${proj.pace_increase_pct}%` : `${proj.pace_increase_pct}%`} vs last month
                    </div>
                  </div>

                  <div
                    className={`rounded-2xl border p-3.5 ${
                      isOverCliff ? 'border-rose-500/40 bg-rose-500/10' : 'border-emerald-500/30 bg-emerald-500/10'
                    }`}
                  >
                    <div className="text-[11px] text-slate-300">Projected Month Bill</div>
                    <div className="text-xl font-bold text-white mt-1 flex items-center">
                      <IndianRupee className="h-4 w-4" />
                      {Math.round(proj.projected_bill.total_inr).toLocaleString('en-IN')}
                    </div>
                    <div className="text-[11px] text-slate-300 mt-1">
                      {proj.projected_bill.units} units •{' '}
                      {proj.cliff_day_projected ? `Crosses cliff Day ${proj.cliff_day_projected}` : 'Safe below cliff'}
                    </div>
                  </div>

                  <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-3.5">
                    <div className="text-[11px] text-slate-400 flex items-center gap-1">
                      <Snowflake className="h-3.5 w-3.5 text-sky-400" />
                      {analysis.weather.city} Nights
                    </div>
                    <div className="text-xl font-bold text-sky-300 mt-1">
                      {analysis.weather.avg_night_min_c !== null ? `${analysis.weather.avg_night_min_c}°C` : 'N/A'}
                    </div>
                    <div className="text-[11px] text-slate-400 mt-1 truncate">
                      {analysis.weather.cold_wave_alert ? 'Colder Wave Ahead' : 'Normal Winter Load'}
                    </div>
                  </div>

                  <div className="rounded-2xl border border-emerald-500/30 bg-emerald-500/10 p-3.5">
                    <div className="text-[11px] text-emerald-200">With Your Plan</div>
                    <div className="text-xl font-bold text-emerald-300 mt-1 flex items-center">
                      <IndianRupee className="h-4 w-4" />
                      {Math.round(proj.optimized_bill.total_inr).toLocaleString('en-IN')}
                    </div>
                    <div className="text-[11px] text-emerald-200 mt-1 font-semibold">
                      Save ₹{Math.round(proj.potential_savings_inr).toLocaleString('en-IN')}
                    </div>
                  </div>
                </div>

                {/* Slab-Jump Curve + What-If Sliders */}
                <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4 sm:p-5 space-y-4">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <h3 className="text-sm font-semibold text-white">
                        Actual vs Predicted Usage vs. {proj.projected_bill.cliff_label} ({proj.cliff_limit_units} Units)
                      </h3>
                      <p className="text-xs text-slate-400">
                        Measured Days 0–{proj.days_elapsed} ({analysis.units_used_so_far} u) • Forecast Days{' '}
                        {proj.days_elapsed}–{proj.cycle_days} ({analysis.weather.source})
                      </p>
                    </div>
                    {isOverCliff ? (
                      <span className="inline-flex items-center gap-1.5 text-xs px-2.5 py-1 rounded-full bg-rose-500/15 text-rose-300 border border-rose-500/30">
                        <AlertTriangle className="h-3.5 w-3.5" />
                        Cliff Hit on Day {proj.cliff_day_projected}
                      </span>
                    ) : (
                      <span className="inline-flex items-center gap-1.5 text-xs px-2.5 py-1 rounded-full bg-emerald-500/15 text-emerald-300 border border-emerald-500/30">
                        <ShieldCheck className="h-3.5 w-3.5" />
                        Safely Under Threshold
                      </span>
                    )}
                  </div>

                  <div className="h-64 w-full">
                    <ResponsiveContainer width="100%" height="100%">
                      <AreaChart data={proj.series} margin={{ top: 22, right: 16, left: 0, bottom: 0 }}>
                        <defs>
                          <linearGradient id="actualGrad" x1="0" y1="0" x2="0" y2="1">
                            <stop offset="5%" stopColor="#38bdf8" stopOpacity={0.35} />
                            <stop offset="95%" stopColor="#38bdf8" stopOpacity={0.02} />
                          </linearGradient>
                          <linearGradient id="projGrad" x1="0" y1="0" x2="0" y2="1">
                            <stop offset="5%" stopColor="#f43f5e" stopOpacity={0.28} />
                            <stop offset="95%" stopColor="#f43f5e" stopOpacity={0} />
                          </linearGradient>
                          <linearGradient id="optGrad" x1="0" y1="0" x2="0" y2="1">
                            <stop offset="5%" stopColor="#10b981" stopOpacity={0.24} />
                            <stop offset="95%" stopColor="#10b981" stopOpacity={0} />
                          </linearGradient>
                        </defs>
                        <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                        <XAxis
                          dataKey="day"
                          stroke="#64748b"
                          fontSize={11}
                          minTickGap={16}
                          tickFormatter={(v) => `D${v}`}
                        />
                        <YAxis stroke="#64748b" fontSize={11} unit="u" width={46} />
                        <Tooltip
                          content={
                            <ConsumptionTooltip
                              daysElapsed={proj.days_elapsed}
                              unitsUsedSoFar={analysis.units_used_so_far}
                            />
                          }
                        />
                        <ReferenceLine
                          y={proj.cliff_limit_units}
                          stroke="#ef4444"
                          strokeDasharray="6 4"
                          label={{
                            value: `Cliff: ${proj.cliff_limit_units}u`,
                            fill: '#fca5a5',
                            fontSize: 11,
                            position: 'insideTopLeft',
                          }}
                        />
                        <ReferenceLine
                          x={proj.days_elapsed}
                          stroke="#fbbf24"
                          strokeDasharray="4 4"
                          strokeWidth={1.5}
                          label={{
                            value: `Today (D${proj.days_elapsed})`,
                            fill: '#fcd34d',
                            fontSize: 11,
                            position: proj.days_elapsed > proj.cycle_days - 5 ? 'insideTopLeft' : 'insideTopRight',
                          }}
                        />
                        <Area
                          type="monotone"
                          dataKey="baseline_kwh"
                          name="Last Month Pace"
                          stroke="#64748b"
                          strokeDasharray="3 4"
                          fill="transparent"
                          dot={false}
                        />
                        <Area
                          type="linear"
                          dataKey="actual_kwh"
                          name="Actual Measured"
                          stroke="#38bdf8"
                          strokeWidth={3}
                          connectNulls
                          fill="url(#actualGrad)"
                          dot={{ r: 4, fill: '#38bdf8', stroke: '#0f172a', strokeWidth: 2 }}
                          activeDot={{ r: 5, fill: '#7dd3fc', stroke: '#0f172a', strokeWidth: 2 }}
                        />
                        <Area
                          type="monotone"
                          dataKey="predicted_kwh"
                          name="Predicted (+Cold Wave)"
                          stroke="#f43f5e"
                          strokeWidth={2.5}
                          strokeDasharray="6 4"
                          fill="url(#projGrad)"
                          dot={false}
                          activeDot={{ r: 4, fill: '#fb7185' }}
                        />
                        <Area
                          type="monotone"
                          dataKey="optimized_predicted_kwh"
                          name="Predicted (What-If Plan)"
                          stroke="#10b981"
                          strokeWidth={2.5}
                          strokeDasharray="5 4"
                          fill="url(#optGrad)"
                          dot={false}
                          activeDot={{ r: 4, fill: '#34d399' }}
                        />
                      </AreaChart>
                    </ResponsiveContainer>
                  </div>

                  {/* Compact Chart Legend */}
                  <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 text-[11px] text-slate-300 pt-1">
                    <span className="inline-flex items-center gap-1.5">
                      <span className="inline-block w-4 h-0.5 bg-sky-400 rounded-full" />
                      Actual Measured (D0–D{proj.days_elapsed})
                    </span>
                    <span className="inline-flex items-center gap-1.5">
                      <span className="inline-block w-4 border-t-2 border-dashed border-rose-400" />
                      Predicted Pace (D{proj.days_elapsed}–D{proj.cycle_days})
                    </span>
                    <span className="inline-flex items-center gap-1.5">
                      <span className="inline-block w-4 border-t-2 border-dashed border-emerald-400" />
                      Predicted (What-If Plan)
                    </span>
                    <span className="inline-flex items-center gap-1.5 text-amber-300">
                      <span className="inline-block h-3 w-0 border-l-2 border-dashed border-amber-400" />
                      Current Billing Day (D{proj.days_elapsed})
                    </span>
                    <span className="inline-flex items-center gap-1.5 text-slate-400">
                      <span className="inline-block w-4 border-t border-dotted border-slate-400" />
                      Last Month Pace
                    </span>
                  </div>

                  {/* Interactive What-If Sliders */}
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 pt-3 border-t border-slate-800">
                    <div className="rounded-xl bg-slate-950/70 border border-slate-800 p-3">
                      <div className="flex justify-between text-xs mb-1.5">
                        <span className="text-slate-300 flex items-center gap-1.5">
                          <Flame className="h-3.5 w-3.5 text-orange-400" />
                          Trim Heater ({proj.whatif?.heater_watts ?? heaterWatts}W)
                        </span>
                        <span className="font-semibold text-emerald-300">
                          -{(proj.whatif?.heater_reduction_kwh_day ?? 0).toFixed(2)} kWh/day (
                          {Math.round((proj.whatif?.heater_reduction_hours_day ?? heaterCutHours) * 60)} mins)
                        </span>
                      </div>
                      <input
                        type="range"
                        min={0}
                        max={Math.max(0, heaterHours)}
                        step={0.25}
                        value={Math.min(heaterCutHours, heaterHours)}
                        onChange={(e) => {
                          const v = Number(e.target.value)
                          setHeaterCutHours(v)
                          void runAnalysis({ heaterCutHours: v }).catch((err) =>
                            setErrorMsg(err instanceof Error ? err.message : 'Analysis failed')
                          )
                        }}
                        className="w-full accent-emerald-400 cursor-pointer"
                      />
                    </div>

                    <div className="rounded-xl bg-slate-950/70 border border-slate-800 p-3">
                      <div className="flex justify-between text-xs mb-1.5">
                        <span className="text-slate-300 flex items-center gap-1.5">
                          <Zap className="h-3.5 w-3.5 text-sky-400" />
                          Lower Geyser / Shorten Baths
                        </span>
                        <span className="font-semibold text-emerald-300">
                          -{(proj.whatif?.geyser_reduction_kwh_day ?? 0).toFixed(2)} kWh/day ({Math.min(geyserCutMins, geyserMins)} mins)
                        </span>
                      </div>
                      <input
                        type="range"
                        min={0}
                        max={Math.max(0, geyserMins)}
                        step={5}
                        value={Math.min(geyserCutMins, geyserMins)}
                        onChange={(e) => {
                          const v = Number(e.target.value)
                          setGeyserCutMins(v)
                          void runAnalysis({ geyserCutMins: v }).catch((err) =>
                            setErrorMsg(err instanceof Error ? err.message : 'Analysis failed')
                          )
                        }}
                        className="w-full accent-emerald-400 cursor-pointer"
                      />
                    </div>
                  </div>
                </section>

                {/* Strands Detective Output + Flatmate Split */}
                {detective && (
                  <section className="rounded-2xl border border-violet-500/30 bg-slate-900/70 p-4 sm:p-5 space-y-4">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <h3 className="text-sm font-semibold text-white flex items-center gap-2">
                        <Bot className="h-4 w-4 text-violet-400" />
                        Energy Detective Report
                      </h3>
                      {detective.mode === 'bedrock_agent' && !detective.fallback_used ? (
                        <span className="text-[11px] px-2.5 py-0.5 rounded-full bg-emerald-500/15 text-emerald-300 border border-emerald-500/30">
                          Amazon Bedrock • Strands Agent{detective.model_id ? ` (${detective.model_id})` : ''}
                        </span>
                      ) : (
                        <span className="text-[11px] px-2.5 py-0.5 rounded-full bg-amber-500/15 text-amber-300 border border-amber-500/30">
                          Deterministic Fallback Mode
                        </span>
                      )}
                    </div>

                    {detective.fallback_used && (
                      <div className="text-[11px] text-amber-200/90 bg-amber-500/10 border border-amber-500/30 rounded-lg px-3 py-1.5">
                        Running in verified offline fallback mode (Bedrock inactive
                        {detective.fallback_reason ? `: ${detective.fallback_reason}` : ''}). Financial and unit calculations remain deterministic.
                      </div>
                    )}

                    <p className="text-xs sm:text-sm text-slate-200 bg-slate-950/70 border border-slate-800 rounded-xl p-3 leading-relaxed">
                      {detective.answer || detective.coach_summary}
                    </p>

                    {detective.tools_used && detective.tools_used.length > 0 && (
                      <div className="text-[11px] text-slate-400">
                        <button
                          type="button"
                          onClick={() => setShowToolsTrace((prev) => !prev)}
                          className="text-violet-300 hover:underline cursor-pointer"
                        >
                          {showToolsTrace ? 'Hide' : 'Show'} Strands tool execution trace ({detective.tools_used.length})
                        </button>
                        {showToolsTrace && (
                          <div className="flex flex-wrap gap-1.5 mt-2">
                            {detective.tools_used.map((toolName) => (
                              <span key={toolName} className="font-mono text-[10px] px-2 py-0.5 rounded bg-slate-950 border border-slate-800 text-slate-300">
                                {toolName}
                              </span>
                            ))}
                          </div>
                        )}
                      </div>
                    )}

                    {detective.reconciliation?.phantom_load_warning && (
                      <div className="rounded-xl border border-amber-500/40 bg-amber-500/10 p-3 text-xs text-amber-200 flex items-start gap-2">
                        <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5 text-amber-400" />
                        <div>
                          <span className="font-semibold">Unexplained Phantom Load Detected: </span>
                          {detective.reconciliation.phantom_load_warning}
                        </div>
                      </div>
                    )}

                    {detective.reconciliation && (
                      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                        {detective.reconciliation.culprit_breakdown.map((item) => (
                          <div key={item.appliance} className="rounded-xl bg-slate-950/60 border border-slate-800 p-3">
                            <div className="flex justify-between text-xs mb-1.5">
                              <span className="text-slate-200 font-medium">{item.appliance}</span>
                              <span className="text-slate-400">
                                +{item.kwh_day} kWh/day ({item.share_pct}%)
                              </span>
                            </div>
                            <div className="h-2 rounded-full bg-slate-800 overflow-hidden">
                              <div
                                className={`h-full rounded-full ${
                                  item.appliance.includes('Phantom') ? 'bg-amber-400' : 'bg-violet-400'
                                }`}
                                style={{ width: `${Math.min(100, item.share_pct)}%` }}
                              />
                            </div>
                          </div>
                        ))}
                      </div>
                    )}

                    {detective.flatmate_split && (
                      <div className="pt-3 border-t border-slate-800">
                        <h4 className="text-xs font-semibold text-amber-300 mb-2 flex items-center gap-1.5">
                          <Users className="h-3.5 w-3.5" />
                          Shared Flatmate Fair-Split (Separates Base Bill from Winter Heater Spike)
                        </h4>
                        <div className="overflow-x-auto">
                          <table className="w-full text-xs text-left">
                            <thead>
                              <tr className="text-slate-400 border-b border-slate-800">
                                <th className="py-1.5 pr-3">Roommate</th>
                                <th className="py-1.5 pr-3">Heater</th>
                                <th className="py-1.5 pr-3">Equal Split (Unfair)</th>
                                <th className="py-1.5 pr-3">Fair Split</th>
                                <th className="py-1.5">Impact</th>
                              </tr>
                            </thead>
                            <tbody>
                              {detective.flatmate_split.members.map((m) => (
                                <tr key={m.name} className="border-b border-slate-800/60">
                                  <td className="py-2 pr-3 font-medium text-slate-200">{m.name}</td>
                                  <td className="py-2 pr-3 text-slate-400">
                                    {m.heater_hours}h × {m.heater_watts ?? 0}W
                                  </td>
                                  <td className="py-2 pr-3 text-slate-400">₹{m.naive_equal_inr.toFixed(0)}</td>
                                  <td className="py-2 pr-3 font-semibold text-white">₹{m.fair_total_inr.toFixed(0)}</td>
                                  <td
                                    className={`py-2 font-medium ${
                                      m.difference_inr > 0 ? 'text-rose-400' : 'text-emerald-400'
                                    }`}
                                  >
                                    {m.difference_inr > 0
                                      ? `+₹${m.difference_inr.toFixed(0)} heater share`
                                      : `Saves ₹${Math.abs(m.difference_inr).toFixed(0)}`}
                                  </td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                        {detective.flatmate_split.allocation_method && (
                          <p className="text-[11px] text-slate-400 mt-2 leading-relaxed">
                            {detective.flatmate_split.allocation_method}
                          </p>
                        )}
                      </div>
                    )}
                  </section>
                )}

                {/* Slab Breakdown + EventBridge / SNS Alert Trigger */}
                <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
                  <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4 space-y-2.5">
                    <h3 className="text-sm font-semibold text-white">
                      Verified Tariff Breakdown ({proj.projected_bill.tariff_name})
                    </h3>
                    <div className="space-y-1.5 text-xs">
                      {proj.projected_bill.slab_lines.map((line, i) => (
                        <div key={i} className="flex justify-between text-slate-300">
                          <span>
                            Slab {line.range} units ({line.units}u × ₹{line.rate})
                          </span>
                          <span>₹{line.charge_inr.toFixed(2)}</span>
                        </div>
                      ))}

                      {proj.projected_bill.tariff_id === 'MAHA_MSEDCL' ? (
                        <>
                          <div className="flex justify-between text-slate-300 pt-1 border-t border-slate-800">
                            <span>Energy Charges Subtotal</span>
                            <span>₹{proj.projected_bill.energy_charge_inr.toFixed(2)}</span>
                          </div>
                          <div className="flex justify-between text-slate-300">
                            <span>Wheeling Charges ({proj.projected_bill.units}u × ₹1.60)</span>
                            <span>₹{(proj.projected_bill.wheeling_charge_inr ?? 0).toFixed(2)}</span>
                          </div>
                          <div className="flex justify-between text-slate-300">
                            <span>
                              Fixed Charges (
                              {proj.projected_bill.connection_phase === 3 ? '3-Phase' : '1-Phase'}
                              {proj.projected_bill.billing_cycle_days && proj.projected_bill.billing_cycle_days !== 30
                                ? `, ${proj.projected_bill.billing_cycle_days}d prorated`
                                : ''}
                              )
                            </span>
                            <span>₹{proj.projected_bill.fixed_charge_inr.toFixed(2)}</span>
                          </div>
                          <div className="flex justify-between text-slate-300">
                            <span>
                              Fuel Adjustment Charge (FAC)
                              {proj.projected_bill.fac_status === 'applied' && proj.projected_bill.fac_per_unit != null
                                ? ` (₹${proj.projected_bill.fac_per_unit}/u)`
                                : ''}
                            </span>
                            {proj.projected_bill.fac_status === 'unavailable' ? (
                              <span className="text-amber-300">Unavailable (₹0.00)</span>
                            ) : (
                              <span>₹{(proj.projected_bill.fac_charge_inr ?? 0).toFixed(2)}</span>
                            )}
                          </div>
                          <div className="flex justify-between text-slate-400">
                            <span>Electricity Duty (16% on Fixed+Energy+Wheeling+FAC)</span>
                            <span>
                              ₹
                              {(
                                proj.projected_bill.electricity_duty_inr ?? proj.projected_bill.duty_and_surcharge_inr
                              ).toFixed(2)}
                            </span>
                          </div>
                          <div className="flex justify-between text-slate-500">
                            <span>Tax on Sale of Electricity (ToSE — Residential)</span>
                            <span>₹{(proj.projected_bill.tose_inr ?? 0).toFixed(2)} (Nil)</span>
                          </div>
                        </>
                      ) : (
                        <div className="flex justify-between text-slate-400 pt-1 border-t border-slate-800">
                          <span>Fixed + Duty + Surcharge</span>
                          <span>
                            ₹{(proj.projected_bill.fixed_charge_inr + proj.projected_bill.duty_and_surcharge_inr).toFixed(2)}
                          </span>
                        </div>
                      )}

                      {proj.projected_bill.subsidy_saved_inr > 0 && (
                        <div className="flex justify-between text-emerald-400">
                          <span>Govt Subsidy Applied</span>
                          <span>-₹{proj.projected_bill.subsidy_saved_inr.toFixed(2)}</span>
                        </div>
                      )}
                      <div className="flex justify-between text-sm font-bold text-white pt-1 border-t border-slate-800">
                        <span>{proj.projected_bill.is_estimate ? 'Total Estimated Bill' : 'Projected Total'}</span>
                        <span>₹{proj.projected_bill.total_inr.toFixed(2)}</span>
                      </div>

                      {proj.projected_bill.is_estimate && (
                        <div className="mt-2 rounded-lg border border-amber-500/30 bg-amber-500/10 p-2 text-[11px] text-amber-200 leading-relaxed">
                          Estimate notice: {(proj.projected_bill.variable_charges_unavailable || []).join(', ') || 'Variable charges'} unavailable without the latest notified circular rate (excluded from total; enter monthly FAC if known).
                        </div>
                      )}
                      {proj.projected_bill.tariff_order_ref && (
                        <p className="text-[10px] text-slate-500 pt-0.5">
                          Schedule: {proj.projected_bill.tariff_order_ref}
                        </p>
                      )}
                    </div>
                  </section>

                  <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4 space-y-3">
                    <h3 className="text-sm font-semibold text-white flex items-center gap-2">
                      <Bell className="h-4 w-4 text-amber-400" />
                      Step 4: Proactive Watchdog (EventBridge + Amazon SNS)
                    </h3>
                    <p className="text-xs text-slate-400">
                      Daily EventBridge cold-wave watchdog automatically notifies you 3 days before a tariff slab cliff.
                    </p>
                    <input
                      type="email"
                      placeholder="Optional email for SNS subscription"
                      value={alertEmail}
                      onChange={(e) => setAlertEmail(e.target.value)}
                      className="w-full rounded-lg bg-slate-950 border border-slate-700 px-3 py-2 text-xs"
                    />
                    <button
                      onClick={() => void handleSendAlert()}
                      disabled={loading}
                      className="w-full py-2.5 rounded-xl bg-amber-500 hover:bg-amber-400 text-slate-950 font-semibold text-xs transition cursor-pointer"
                    >
                      Trigger Proactive SNS Slab Alert Now
                    </button>
                    {alertSentMsg && (
                      <div className="text-[11px] rounded-lg bg-emerald-500/15 border border-emerald-500/30 text-emerald-300 p-2.5">
                        {alertSentMsg}
                      </div>
                    )}
                  </section>
                </div>
              </>
            )}

            {/* Saved Historical Meter Readings (DynamoDB) */}
            <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4 sm:p-5 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h3 className="text-sm font-semibold text-white flex items-center gap-2">
                    <History className="h-4 w-4 text-sky-400" />
                    Saved Meter Reading History (Amazon DynamoDB)
                  </h3>
                  <p className="text-[11px] text-slate-400 mt-0.5">
                    Household: <span className="font-mono text-slate-300">{householdId}</span> • Preserved chronologically
                  </p>
                </div>

                {persistenceWarning ? (
                  <span className="text-[11px] px-2.5 py-1 rounded-full bg-rose-500/15 text-rose-300 border border-rose-500/30">
                    Save Failed (Unsaved)
                  </span>
                ) : currentReading !== '' &&
                  !historyItems.some(
                    (h) => h.meter_reading === Number(currentReading) && h.days_elapsed === daysElapsed
                  ) ? (
                  <span className="text-[11px] px-2.5 py-1 rounded-full bg-amber-500/15 text-amber-300 border border-amber-500/30">
                    Draft in Form: {currentReading} kWh (Unsaved)
                  </span>
                ) : historyItems.length > 0 ? (
                  <span className="text-[11px] px-2.5 py-1 rounded-full bg-emerald-500/15 text-emerald-300 border border-emerald-500/30">
                    Saved in DynamoDB ({historyItems.length}
                    {historyNextToken ? '+' : ''})
                  </span>
                ) : null}
              </div>

              {persistenceWarning && (
                <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-200 flex items-start gap-2">
                  <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5 text-rose-400" />
                  <div>
                    <span className="font-semibold">DynamoDB Persistence Error: </span>
                    {persistenceWarning}
                  </div>
                </div>
              )}

              {historyError && (
                <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-200 flex items-center gap-2">
                  <AlertTriangle className="h-4 w-4 shrink-0 text-rose-400" />
                  {historyError}
                </div>
              )}

              {historyLoading && historyItems.length === 0 ? (
                <p className="text-xs text-slate-400 py-2">Loading saved meter readings from DynamoDB...</p>
              ) : !historyError && historyItems.length === 0 ? (
                <p className="text-xs text-slate-400 bg-slate-950/60 border border-slate-800 rounded-xl p-3">
                  No saved meter readings yet for this household. Enter today&apos;s meter reading and click &quot;Update
                  Projection &amp; Detective&quot; to store your first historical snapshot.
                </p>
              ) : historyItems.length > 0 ? (
                <>
                  <div className="overflow-x-auto">
                    <table className="w-full text-xs text-left">
                      <thead>
                        <tr className="text-slate-400 border-b border-slate-800">
                          <th className="py-1.5 pr-3">Saved At (UTC)</th>
                          <th className="py-1.5 pr-3">Cycle Day</th>
                          <th className="py-1.5 pr-3">Meter Reading</th>
                          <th className="py-1.5 pr-3">Units Consumed</th>
                          <th className="py-1.5">Projected Bill</th>
                        </tr>
                      </thead>
                      <tbody>
                        {historyItems.map((item) => (
                          <tr key={item.record_key} className="border-b border-slate-800/60">
                            <td className="py-2 pr-3 text-slate-300 font-mono text-[11px]">
                              {item.timestamp.replace('T', ' ').slice(0, 19)}Z
                            </td>
                            <td className="py-2 pr-3 text-slate-400">
                              {item.days_elapsed ? `Day ${item.days_elapsed}` : '—'}
                            </td>
                            <td className="py-2 pr-3 font-semibold text-white">{item.meter_reading} kWh</td>
                            <td className="py-2 pr-3 text-sky-300">
                              +{item.units_consumed} u
                              {item.units_since_closing != null && item.units_since_closing !== item.units_consumed
                                ? ` (${item.units_since_closing}u cycle)`
                                : ''}
                            </td>
                            <td className="py-2 text-slate-200">
                              {item.projected_bill_inr != null
                                ? `₹${Math.round(item.projected_bill_inr).toLocaleString('en-IN')} (${item.projected_units ?? '—'}u)`
                                : '—'}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                  {historyNextToken && (
                    <button
                      onClick={() => void fetchHistory(householdId, historyNextToken, true)}
                      disabled={historyLoading}
                      className="text-xs px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700 cursor-pointer disabled:opacity-60"
                    >
                      {historyLoading ? 'Loading...' : 'Load More Saved Readings'}
                    </button>
                  )}
                </>
              ) : null}
            </section>
          </div>
        </div>
          </>
        )}
      </main>
    </div>
  )
}
