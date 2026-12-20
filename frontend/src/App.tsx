import { lazy, Suspense, useEffect, useState } from 'react'
import {
  Activity,
  AlertCircle,
  ArrowRight,
  CheckCircle2,
  Gauge,
  Home,
  Leaf,
  Lightbulb,
  LogOut,
  PiggyBank,
  Receipt,
  Settings,
  Sparkles,
  Upload,
  Zap,
} from 'lucide-react'
import {
  confirmCognitoRegistration,
  loadStoredSession,
  loginWithConfig,
  logoutAuthSession,
  refreshAuthSession,
  registerWithConfig,
  saveStoredSession,
} from './auth'
import type { UploadedBillSummary } from './components/BillUploadCard'
import { OnboardingAuth } from './components/OnboardingAuth'
import type { ChatTurn } from './components/SaveElectricityView'

const BillsView = lazy(() => import('./components/BillsView').then((m) => ({ default: m.BillsView })))
const SaveElectricityView = lazy(() =>
  import('./components/SaveElectricityView').then((m) => ({ default: m.SaveElectricityView }))
)
const SettingsView = lazy(() => import('./components/SettingsView').then((m) => ({ default: m.SettingsView })))
const UsageChart = lazy(() => import('./components/UsageChart').then((m) => ({ default: m.UsageChart })))
const UsageView = lazy(() => import('./components/UsageView').then((m) => ({ default: m.UsageView })))
import type {
  AnalyzeResponse,
  ApplianceCatalogItem,
  AuthConfigResponse,
  AuthSession,
  AwsLogEntry,
  DetectiveResponse,
  HouseholdApplianceConfig,
  HouseholdAppliancesResponse,
  HouseholdSummary,
  MeterHistoryItem,
  MeterHistoryResponse,
  SampleBill,
  TariffConfig,
} from './types'

const API_BASE = (import.meta.env.VITE_API_BASE_URL ?? '').replace(/\/+$/, '')

type NavTab = 'home' | 'usage' | 'save' | 'bills' | 'settings'

export default function App() {
  const [activeTab, setActiveTab] = useState<NavTab>('home')

  // Auth state (Cognito / Local Dev)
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

  // Household & admin diagnostics
  const [userHouseholds, setUserHouseholds] = useState<HouseholdSummary[]>([])
  const [activeDocId, setActiveDocId] = useState<string | null>(null)
  const [awsMode, setAwsMode] = useState<string>('Checking connection...')
  const [awsLogs, setAwsLogs] = useState<AwsLogEntry[]>([])

  // Master data
  const [tariffs, setTariffs] = useState<TariffConfig[]>([])
  const [samples, setSamples] = useState<SampleBill[]>([])
  const [applianceCatalog, setApplianceCatalog] = useState<ApplianceCatalogItem[]>([])
  const [activeSampleId, setActiveSampleId] = useState<string>('')
  const [billPreviewB64, setBillPreviewB64] = useState<string | null>(null)

  // Household Appliaces (persisted to DynamoDB PROFILE, empty until user selects)
  const [selectedAppliances, setSelectedAppliances] = useState<HouseholdApplianceConfig[]>([])
  const [savedAppliances, setSavedAppliances] = useState<HouseholdApplianceConfig[]>([])
  const [appliancesLoading, setAppliancesLoading] = useState<boolean>(false)
  const [appliancesSaving, setAppliancesSaving] = useState<boolean>(false)
  const [appliancesError, setAppliancesError] = useState<string | null>(null)
  const [appliancesSavedBanner, setAppliancesSavedBanner] = useState<boolean>(false)
  const [savedMeterProjectedUnits, setSavedMeterProjectedUnits] = useState<number | null>(null)

  // Household Inputs
  const [householdId, setHouseholdId] = useState<string>('')
  const [householdMode, setHouseholdMode] = useState<string>('OWN_HOME')
  const [tariffId, setTariffId] = useState<string>('DELHI_BSES')
  const [userSelectedTariff, setUserSelectedTariff] = useState<boolean>(false)
  const [sanctionedKw, setSanctionedKw] = useState<number>(3.0)
  const [lastClosingReading, setLastClosingReading] = useState<number>(14380)
  const [lastMonthUnits, setLastMonthUnits] = useState<number>(155)
  const [currentReading, setCurrentReading] = useState<number | ''>('')
  const [readingDate, setReadingDate] = useState<string>(() => new Date().toISOString().slice(0, 10))
  const [daysElapsed, setDaysElapsed] = useState<number>(14)
  const [billingCycleDays, setBillingCycleDays] = useState<number>(30)
  const [awayDays, setAwayDays] = useState<number>(0)
  const [flatRate, setFlatRate] = useState<number>(10.0)
  const [budgetCapUnits, setBudgetCapUnits] = useState<number | undefined>(undefined)
  const [connectionPhase, setConnectionPhase] = useState<number>(1)
  const [facPerUnitInput, setFacPerUnitInput] = useState<string>('')

  // What-If sliders
  const [heaterCutHours, setHeaterCutHours] = useState<number>(1.0)
  const [geyserCutMins, setGeyserCutMins] = useState<number>(10)

  // Appliance answers & Flatmates
  const [heaterHours, setHeaterHours] = useState<number>(2.0)
  const [heaterWatts, setHeaterWatts] = useState<number>(1500)
  const [geyserMins, setGeyserMins] = useState<number>(20)
  const [miscUses, setMiscUses] = useState<number>(2)
  const [acOff, setAcOff] = useState<boolean>(true)
  const [roommates, setRoommates] = useState<Array<{ name: string; heater_hours: number; heater_watts: number }>>([
    { name: 'Aarav', heater_hours: 0, heater_watts: 0 },
    { name: 'Rohan', heater_hours: 6, heater_watts: 2000 },
    { name: 'Kabir', heater_hours: 1, heater_watts: 1000 },
  ])

  // Results & UI Feedback
  const [analysis, setAnalysis] = useState<AnalyzeResponse | null>(null)
  const [detective, setDetective] = useState<DetectiveResponse | null>(null)
  const [chatHistory, setChatHistory] = useState<ChatTurn[]>([])
  const [detectiveQuestion, setDetectiveQuestion] = useState<string>('')
  const [detectiveLoading, setDetectiveLoading] = useState<boolean>(false)
  const [detectiveError, setDetectiveError] = useState<string | null>(null)
  const [alertEmail, setAlertEmail] = useState<string>('')
  const [alertSentMsg, setAlertSentMsg] = useState<string | null>(null)
  const [uploadProgress, setUploadProgress] = useState<boolean>(false)
  const [uploadError, setUploadError] = useState<string | null>(null)
  const [uploadSummary, setUploadSummary] = useState<UploadedBillSummary | null>(null)
  const [readingSavedBanner, setReadingSavedBanner] = useState<boolean>(false)
  const [persistenceWarning, setPersistenceWarning] = useState<string | null>(null)
  const [historyItems, setHistoryItems] = useState<MeterHistoryItem[]>([])
  const [historyNextToken, setHistoryNextToken] = useState<string | null>(null)
  const [historyLoading, setHistoryLoading] = useState<boolean>(false)
  const [historyError, setHistoryError] = useState<string | null>(null)
  const [loading, setLoading] = useState<boolean>(false)
  const [errorMsg, setErrorMsg] = useState<string | null>(null)
  const [showOnboardingBanner, setShowOnboardingBanner] = useState<boolean>(true)

  const isAdmin = Boolean(session?.user?.roles?.includes('admin'))

  const handleSessionExpired = (notice = 'Your session has expired. Please sign in again.') => {
    saveStoredSession(null)
    setSession(null)
    setAuthPassword('')
    setAnalysis(null)
    setDetective(null)
    setChatHistory([])
    setHistoryItems([])
    setHouseholdId('')
    setSelectedAppliances([])
    setSavedAppliances([])
    setSavedMeterProjectedUnits(null)
    setAppliancesError(null)
    setAppliancesSavedBanner(false)
    setUserHouseholds([])
    setAwsLogs([])
    setUploadSummary(null)
    setAuthNotice(notice)
  }

  const authFetch = async (url: string, init: RequestInit = {}): Promise<Response> => {
    let activeSession = session
    if (!activeSession?.accessToken) {
      handleSessionExpired('Please sign in to see your electricity details.')
      throw new Error('Please sign in to continue.')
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
      handleSessionExpired('Your session has expired. Please sign in again.')
      throw new Error('Your session has expired. Please sign in again.')
    }
    return res
  }

  const refreshHouseholds = async (): Promise<HouseholdSummary[]> => {
    try {
      const res = await authFetch(`${API_BASE}/api/households`)
      if (res.ok) {
        const data = await res.json()
        const list = (data.households || []) as HouseholdSummary[]
        setUserHouseholds(list)
        return list
      }
    } catch {
      // ignore initial failure
    }
    return []
  }

  const syncAppliancesToDiagnosticHints = (apps: HouseholdApplianceConfig[]) => {
    const heater = apps.find((a) => a.appliance_id === 'room_heater')
    const geyser = apps.find((a) => a.appliance_id === 'geyser')
    const hasAc = apps.some((a) => a.appliance_id === 'air_conditioner')
    const miscCount = apps.filter((a) => a.appliance_id === 'electric_kettle' || a.appliance_id === 'electric_iron').length
    if (heater) {
      setHeaterWatts(Math.round(heater.wattage))
      setHeaterHours(heater.daily_hours)
    } else if (apps.length > 0) {
      setHeaterHours(0)
    }
    if (geyser) {
      setGeyserMins(Math.round(geyser.daily_hours * 60))
    } else if (apps.length > 0) {
      setGeyserMins(0)
    }
    if (apps.length > 0) {
      setAcOff(!hasAc)
      if (miscCount > 0) setMiscUses(miscCount)
    }
  }

  const fetchHouseholdAppliances = async (hhId: string) => {
    if (!hhId) {
      setSelectedAppliances([])
      setSavedAppliances([])
      setSavedMeterProjectedUnits(null)
      return
    }
    setAppliancesLoading(true)
    setAppliancesError(null)
    try {
      const res = await authFetch(`${API_BASE}/api/households/${encodeURIComponent(hhId)}/appliances`)
      if (!res.ok) {
        const errBody = await res.json().catch(() => ({}))
        throw new Error(typeof errBody.detail === 'string' ? errBody.detail : 'Could not load saved appliances.')
      }
      const data = (await res.json()) as HouseholdAppliancesResponse
      const list = Array.isArray(data.appliances) ? data.appliances : []
      setSelectedAppliances(list)
      setSavedAppliances(list)
      setSavedMeterProjectedUnits(data.appliance_profile?.meter_comparison?.meter_projected_kwh ?? null)
      setAppliancesSavedBanner(false)
      if (list.length > 0) {
        syncAppliancesToDiagnosticHints(list)
      }
    } catch (err) {
      setAppliancesError(err instanceof Error ? err.message : 'Could not load saved appliances.')
    } finally {
      setAppliancesLoading(false)
    }
  }

  const handleSaveAppliances = async () => {
    if (!session) return
    setAppliancesSaving(true)
    setAppliancesError(null)
    setAppliancesSavedBanner(false)
    try {
      let targetHhId = householdId
      if (!targetHhId) {
        const createRes = await authFetch(`${API_BASE}/api/households`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            tariff_id: tariffId || 'DELHI_BSES',
            household_mode: householdMode,
            sanctioned_kw: sanctionedKw,
            last_bill_closing_reading: lastClosingReading,
            last_month_units: lastMonthUnits,
            billing_cycle_days: billingCycleDays,
          }),
        })
        if (!createRes.ok) {
          throw new Error('Could not create household before saving appliances.')
        }
        const created = await createRes.json()
        targetHhId = created.household_id
        setHouseholdId(targetHhId)
        try {
          sessionStorage.setItem(`bijliguard_active_hh_${session.user.sub}`, targetHhId)
        } catch {
          // ignore storage unavailability
        }
      }

      const res = await authFetch(`${API_BASE}/api/households/${encodeURIComponent(targetHhId)}/appliances`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          appliances: selectedAppliances,
          billing_cycle_days: billingCycleDays,
        }),
      })
      if (!res.ok) {
        let msg = 'Could not save appliance configuration.'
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
      const data = (await res.json()) as HouseholdAppliancesResponse
      const savedList = Array.isArray(data.appliances) ? data.appliances : []
      setSelectedAppliances(savedList)
      setSavedAppliances(savedList)
      if (data.appliance_profile?.meter_comparison?.meter_projected_kwh != null) {
        setSavedMeterProjectedUnits(data.appliance_profile.meter_comparison.meter_projected_kwh)
      }
      setAppliancesSavedBanner(true)
      syncAppliancesToDiagnosticHints(savedList)
      await refreshHouseholds()
      await refreshLogs()
    } catch (err) {
      setAppliancesError(err instanceof Error ? err.message : 'Unable to save appliances.')
    } finally {
      setAppliancesSaving(false)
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
      // ignore polling failure
    }
  }

  const fetchHistory = async (hhId: string, token?: string | null, append = false): Promise<MeterHistoryItem[]> => {
    if (!hhId) return []
    setHistoryLoading(true)
    setHistoryError(null)
    try {
      const params = new URLSearchParams({ limit: '10' })
      if (token) params.set('next_token', token)
      const res = await authFetch(`${API_BASE}/api/households/${encodeURIComponent(hhId)}/history?${params.toString()}`)
      if (!res.ok) {
        let msg = 'Could not load your past readings.'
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
      return data.items
    } catch (err) {
      if (!append) {
        setHistoryItems([])
        setHistoryNextToken(null)
      }
      setHistoryError(err instanceof Error ? err.message : 'Could not load past readings.')
      return []
    } finally {
      setHistoryLoading(false)
    }
  }

  const fetchLatestHistoryItem = async (hhId: string): Promise<MeterHistoryItem | null> => {
    if (!hhId) return null
    try {
      const res = await authFetch(
        `${API_BASE}/api/households/${encodeURIComponent(hhId)}/history?limit=1&newest_first=true`
      )
      if (!res.ok) return null
      const data: MeterHistoryResponse = await res.json()
      return data.items[0] ?? null
    } catch {
      return null
    }
  }

  const restoreHouseholdWorkspace = async (hhId: string, summary?: HouseholdSummary) => {
    setActiveSampleId('')
    setHouseholdId(hhId)
    setSavedMeterProjectedUnits(null)
    const [histItems, latest, ,] = await Promise.all([
      fetchHistory(hhId),
      fetchLatestHistoryItem(hhId),
      fetchHouseholdAppliances(hhId),
    ])

    const resolvedLatest = latest ?? (histItems.length > 0 ? histItems[histItems.length - 1] : null)
    const effTariff = resolvedLatest?.tariff_id || summary?.tariff_id || ''
    const effMode = summary?.household_mode || householdMode
    const effSanctioned = summary?.sanctioned_kw ?? sanctionedKw
    const effLastMonth = summary?.last_month_units ?? lastMonthUnits
    const effClose = resolvedLatest?.last_bill_closing_reading ?? summary?.last_bill_closing_reading
    const effCycle = resolvedLatest?.billing_cycle_days ?? summary?.billing_cycle_days ?? 30

    if (effTariff) setTariffId(effTariff)
    if (summary?.household_mode) setHouseholdMode(summary.household_mode)
    if (summary?.sanctioned_kw != null) setSanctionedKw(summary.sanctioned_kw)
    if (summary?.last_month_units != null) setLastMonthUnits(summary.last_month_units)
    if (effClose != null) setLastClosingReading(effClose)
    setBillingCycleDays(effCycle)

    if (resolvedLatest && effTariff) {
      const effDays = resolvedLatest.days_elapsed ?? 14
      const closeForAnalysis = effClose ?? lastClosingReading
      setCurrentReading(resolvedLatest.meter_reading)
      setDaysElapsed(effDays)
      if (resolvedLatest.timestamp) {
        setReadingDate(resolvedLatest.timestamp.slice(0, 10))
      }
      try {
        const aData = await runAnalysis({
          householdId: hhId,
          tariffId: effTariff,
          householdMode: effMode,
          sanctionedKw: effSanctioned,
          lastClosingReading: closeForAnalysis,
          lastMonthUnits: effLastMonth,
          currentReading: resolvedLatest.meter_reading,
          daysElapsed: effDays,
          billingCycleDays: effCycle,
        })
        const dData = await runDetective(aData, {
          householdId: hhId,
          tariffId: effTariff,
          householdMode: effMode,
          sanctionedKw: effSanctioned,
          daysElapsed: effDays,
          billingCycleDays: effCycle,
          hasMeasuredReading: true,
        })
        if (dData) {
          setChatHistory((prev) =>
            prev.length > 0
              ? prev
              : [{ id: `init_${Date.now()}`, role: 'assistant', text: dData.answer || dData.coach_summary, isEstimate: true }]
          )
        }
      } catch {
        // Leave restored form values intact even if analysis/detective refresh fails transiently
      }
    } else {
      setCurrentReading('')
      setAnalysis(null)
      setDetective(null)
      setChatHistory([])
    }
  }

  const estimatePreviousBillAmount = async (
    units: number,
    tid: string | null,
    kw: number,
    cycleDays: number
  ): Promise<number | null> => {
    if (!tid) return null
    try {
      const params = new URLSearchParams({
        units: String(units),
        tariff_id: tid,
        sanctioned_kw: String(kw),
        billing_cycle_days: String(cycleDays),
      })
      const res = await fetch(`${API_BASE}/api/bill-calc?${params.toString()}`)
      if (!res.ok) return null
      const data = await res.json()
      return typeof data.total_inr === 'number' ? data.total_inr : null
    } catch {
      return null
    }
  }

  const loadBootData = async (): Promise<AuthConfigResponse | null> => {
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
      let resolvedAuth: AuthConfigResponse | null = null
      if (aRes.ok) {
        resolvedAuth = (await aRes.json()) as AuthConfigResponse
        setAuthConfig(resolvedAuth)
      }
      if (tRes.ok) {
        const t = await tRes.json()
        setTariffs(t.tariffs || [])
      }
      if (sRes.ok) {
        const s = await sRes.json()
        setSamples(s.samples || [])
      }
      if (resolvedAuth) {
        setErrorMsg(null)
        setAuthError((prev) =>
          prev && prev.includes('checking server authentication settings') ? null : prev
        )
      }
      return resolvedAuth
    } catch {
      return null
    }
  }

  useEffect(() => {
    let cancelled = false
    let timerId: number | undefined
    let attempts = 0

    const initWithRetry = async () => {
      const cfg = await loadBootData()
      if (cancelled || cfg) return
      attempts += 1
      if (attempts < 15) {
        timerId = window.setTimeout(() => {
          void initWithRetry()
        }, 1500)
      } else {
        setErrorMsg('Cannot reach the BijliGuard server right now. Please make sure the backend is running.')
      }
    }
    void initWithRetry()

    return () => {
      cancelled = true
      if (timerId !== undefined) window.clearTimeout(timerId)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  useEffect(() => {
    if (!session) return
    const loadAuthedWorkspace = async () => {
      const [households] = await Promise.all([
        refreshHouseholds(),
        applianceCatalog.length === 0
          ? authFetch(`${API_BASE}/api/appliances/catalog`)
              .then(async (res) => {
                if (res.ok) {
                  const c = await res.json()
                  setApplianceCatalog(c.catalog || [])
                }
              })
              .catch(() => undefined)
          : Promise.resolve(),
      ])
      if (isAdmin) await refreshLogs()
      if (!householdId) {
        let preferredId = ''
        try {
          preferredId = sessionStorage.getItem(`bijliguard_active_hh_${session.user.sub}`) || ''
        } catch {
          preferredId = ''
        }
        const matched = households.find((h) => h.household_id === preferredId) || households[0]
        if (matched) {
          await restoreHouseholdWorkspace(matched.household_id, matched)
        } else {
          await handleLoadSample('delhi_200_cliff')
        }
      }
    }
    void loadAuthedWorkspace()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [session?.user?.sub])

  const runAnalysis = async (
    overrides?: Partial<{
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
      connectionPhase: number
      facPerUnitInput: string
    }>
  ) => {
    const tId = overrides?.tariffId ?? tariffId
    const currVal = overrides?.currentReading !== undefined ? overrides.currentReading : currentReading
    const cycleDays = overrides?.billingCycleDays ?? billingCycleDays
    const phaseVal = overrides?.connectionPhase ?? connectionPhase
    const facRaw = overrides?.facPerUnitInput !== undefined ? overrides.facPerUnitInput : facPerUnitInput

    if (!tId) {
      throw new Error('Please choose your electricity provider before calculating your estimate.')
    }
    if (currVal === '' || Number.isNaN(Number(currVal))) {
      throw new Error("Please enter today's meter reading to see your estimate.")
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
      connection_phase: tId === 'MAHA_MSEDCL' ? phaseVal : null,
      fac_per_unit:
        tId === 'MAHA_MSEDCL' && facRaw.trim() !== '' && !Number.isNaN(Number(facRaw)) ? Number(facRaw) : null,
    }

    const res = await authFetch(`${API_BASE}/api/analyze`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    })
    if (!res.ok) {
      let msg = 'We could not update your estimate right now.'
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
    if (data.household_id && data.household_id !== householdId) {
      setHouseholdId(data.household_id)
      void refreshHouseholds()
    }
    if (data.persistence_status === 'error') {
      setPersistenceWarning(
        data.persistence_warning || 'We calculated your estimate, but could not save this reading right now.'
      )
    } else {
      setPersistenceWarning(null)
    }
    setAnalysis(data)
    setSavedMeterProjectedUnits(data.projection.projected_bill.units)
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
      connectionPhase: number
      facPerUnitInput: string
      hasMeasuredReading: boolean
    }>
  ) => {
    const dElapsed = qaOverrides?.daysElapsed ?? daysElapsed
    const cycleDays = qaOverrides?.billingCycleDays ?? billingCycleDays
    const tId = qaOverrides?.tariffId ?? tariffId
    const phaseVal = qaOverrides?.connectionPhase ?? connectionPhase
    const facRaw = qaOverrides?.facPerUnitInput !== undefined ? qaOverrides.facPerUnitInput : facPerUnitInput
    if (!tId) {
      throw new Error('Please choose your electricity provider first.')
    }
    const trimmedQ = (qaOverrides?.question ?? '').trim()
    const hasReading = qaOverrides?.hasMeasuredReading ?? Boolean(currentAnalysis)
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
          connection_phase: tId === 'MAHA_MSEDCL' ? phaseVal : null,
          fac_per_unit:
            tId === 'MAHA_MSEDCL' && facRaw.trim() !== '' && !Number.isNaN(Number(facRaw)) ? Number(facRaw) : null,
        }),
      })
      if (!res.ok) {
        let msg = 'Could not answer your question right now.'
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
      return dData
    } catch (err) {
      if (err instanceof DOMException && err.name === 'AbortError') {
        throw new Error('That took a little too long. Please try asking again.')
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
      setDetectiveError('Please type a question or pick one of the suggestions.')
      return
    }
    if (promptText === undefined) {
      setDetectiveQuestion('')
    }
    setDetectiveLoading(true)
    setDetectiveError(null)
    setChatHistory((prev) => [...prev, { id: `u_${Date.now()}`, role: 'user', text: q }])
    try {
      const dData = await runDetective(analysis, { question: q })
      const replyText = dData.answer || dData.coach_summary
      setChatHistory((prev) => [
        ...prev,
        { id: `a_${Date.now()}`, role: 'assistant', text: replyText, isEstimate: true },
      ])
    } catch (err) {
      setDetectiveError(err instanceof Error ? err.message : 'Unable to answer right now.')
    } finally {
      setDetectiveLoading(false)
    }
  }

  const handleLoadSample = async (sampleId: string) => {
    setLoading(true)
    setErrorMsg(null)
    setUploadError(null)
    setUploadSummary(null)
    setAlertSentMsg(null)
    setReadingSavedBanner(false)
    setUserSelectedTariff(false)
    try {
      const res = await authFetch(`${API_BASE}/api/sample-bills/${sampleId}/load`, { method: 'POST' })
      if (!res.ok) {
        const errBody = await res.json().catch(() => ({}))
        throw new Error(typeof errBody.detail === 'string' ? errBody.detail : 'Could not load sample home')
      }
      const data = await res.json()
      const s: SampleBill = data.sample

      setActiveSampleId(sampleId)
      setHouseholdId(data.household_id)
      if (session?.user?.sub) {
        try {
          sessionStorage.setItem(`bijliguard_active_hh_${session.user.sub}`, data.household_id)
        } catch {
          // ignore
        }
      }
      setActiveDocId(data.doc_id ?? null)
      setBillPreviewB64(data.bill_preview_base64)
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
            name: rm.name.replace(/\s*\([^)]*\)\s*$/, ''),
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

      const dData = await runDetective(aData, {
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
      setChatHistory(
        dData ? [{ id: `init_${Date.now()}`, role: 'assistant', text: dData.answer || dData.coach_summary, isEstimate: true }] : []
      )
      await Promise.all([
        fetchHistory(data.household_id),
        fetchHouseholdAppliances(data.household_id),
        refreshHouseholds(),
      ])
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Unable to load sample household.')
    } finally {
      setLoading(false)
    }
  }

  const handleBillUpload = async (file: File) => {
    setUploadProgress(true)
    setUploadError(null)
    setErrorMsg(null)
    setAlertSentMsg(null)
    setReadingSavedBanner(false)
    try {
      const form = new FormData()
      form.append('file', file)
      if (userSelectedTariff && tariffId) {
        form.append('tariff_id', tariffId)
        form.append('user_selected_tariff', 'true')
      }
      const res = await authFetch(`${API_BASE}/api/upload-bill`, { method: 'POST', body: form })
      if (!res.ok) {
        let msg = 'Could not read that file. Please try a PDF, image, or text bill.'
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
      if (session?.user?.sub) {
        try {
          sessionStorage.setItem(`bijliguard_active_hh_${session.user.sub}`, data.household_id)
        } catch {
          // ignore
        }
      }
      setActiveDocId(data.doc_id ?? null)
      setBillPreviewB64(data.bill_preview_base64)
      await refreshHouseholds()

      const nextTariff = p.tariff_id ?? ''
      setTariffId(nextTariff)
      if (!userSelectedTariff) setUserSelectedTariff(false)
      setSanctionedKw(p.sanctioned_kw)
      setLastClosingReading(p.last_bill_closing_reading)
      setLastMonthUnits(p.last_month_units)
      setBillingCycleDays(p.billing_cycle_days || 30)
      // Never invent a meter reading after upload
      setCurrentReading('')
      setAnalysis(null)
      setSavedMeterProjectedUnits(null)
      setDetective(null)
      setChatHistory([])
      setPersistenceWarning(null)

      const matchedTariff = tariffs.find((t) => t.id === nextTariff)
      const prevAmt = await estimatePreviousBillAmount(
        p.last_month_units,
        nextTariff || null,
        p.sanctioned_kw,
        p.billing_cycle_days || 30
      )

      setUploadSummary({
        filename: p.filename,
        providerName: matchedTariff?.name ?? (nextTariff || null),
        needsTariffSelection: Boolean(p.needs_tariff_selection),
        previousBillEstimateInr: prevAmt,
        previousUnitsUsed: p.last_month_units,
        previousClosingReading: p.last_bill_closing_reading,
        billingCycleDays: p.billing_cycle_days || 30,
      })

      await Promise.all([
        fetchHistory(data.household_id),
        fetchHouseholdAppliances(data.household_id),
        refreshLogs(),
      ])
    } catch (err) {
      setUploadError(err instanceof Error ? err.message : 'Upload failed.')
    } finally {
      setUploadProgress(false)
    }
  }

  const handleSelectTariff = async (nextId: string) => {
    setTariffId(nextId)
    setUserSelectedTariff(nextId !== '')
    if (uploadSummary) {
      const matched = tariffs.find((t) => t.id === nextId)
      const prevAmt = await estimatePreviousBillAmount(
        uploadSummary.previousUnitsUsed,
        nextId || null,
        sanctionedKw,
        billingCycleDays
      )
      setUploadSummary({
        ...uploadSummary,
        providerName: matched?.name ?? (nextId || null),
        needsTariffSelection: !nextId,
        previousBillEstimateInr: prevAmt,
      })
    }
  }

  const handleRecalculate = async () => {
    if (!tariffId) {
      setErrorMsg('Please choose your electricity provider first.')
      return
    }
    if (currentReading === '' || Number.isNaN(Number(currentReading))) {
      setErrorMsg("Please enter today's meter reading before saving.")
      return
    }
    setLoading(true)
    setErrorMsg(null)
    setReadingSavedBanner(false)
    try {
      const aData = await runAnalysis()
      const dData = await runDetective(aData)
      setReadingSavedBanner(true)
      if (chatHistory.length === 0 && dData) {
        setChatHistory([
          { id: `init_${Date.now()}`, role: 'assistant', text: dData.answer || dData.coach_summary, isEstimate: true },
        ])
      }
      await fetchHistory(aData.household_id)
    } catch (err) {
      setAnalysis(null)
      setDetective(null)
      setErrorMsg(err instanceof Error ? err.message : 'Could not calculate your bill estimate.')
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
        let msg = 'Could not send reminder right now.'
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
      setAlertSentMsg(`Alert notification scheduled: "${data.alert.subject}"${warnSuffix}`)
      await refreshLogs()
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Could not schedule alert.')
    } finally {
      setLoading(false)
    }
  }

  const handleAuthSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    setAuthLoading(true)
    setAuthError(null)
    setAuthNotice(null)
    try {
      const activeCfg = authConfig ?? (await loadBootData())
      if (!activeCfg) {
        setAuthError(
          'Cannot reach the BijliGuard backend server (port 8000). Please make sure both backend and frontend are running and try again.'
        )
        return
      }
      if (authTab === 'login') {
        const nextSession = await loginWithConfig(API_BASE, activeCfg, authEmail, authPassword)
        setAuthPassword('')
        setSession(nextSession)
      } else if (authTab === 'register') {
        const regRes = await registerWithConfig(API_BASE, activeCfg, authEmail, authPassword, authUsername)
        if (regRes.needsConfirmation) {
          setAuthTab('confirm')
          setAuthNotice(regRes.message || 'Check your email for the verification code.')
        } else if (regRes.session) {
          setAuthPassword('')
          setSession(regRes.session)
        }
      } else {
        await confirmCognitoRegistration(activeCfg, authEmail, confirmCode)
        const nextSession = await loginWithConfig(API_BASE, activeCfg, authEmail, authPassword)
        setAuthPassword('')
        setConfirmCode('')
        setSession(nextSession)
      }
    } catch (err) {
      setAuthError(err instanceof Error ? err.message : 'Sign in failed.')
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
    setChatHistory([])
    setHistoryItems([])
    setHouseholdId('')
    setSelectedAppliances([])
    setSavedAppliances([])
    setSavedMeterProjectedUnits(null)
    setAppliancesError(null)
    setAppliancesSavedBanner(false)
    setActiveDocId(null)
    setBillPreviewB64(null)
    setUploadSummary(null)
    setUserHouseholds([])
    setAwsLogs([])
    setActiveTab('home')
    setAuthNotice('You have signed out.')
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
        throw new Error(typeof errBody.detail === 'string' ? errBody.detail : 'Unable to download bill copy.')
      }
      const data = await res.json()
      if (data.download_url) {
        window.open(data.download_url, '_blank', 'noopener,noreferrer')
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Download error')
    }
  }

  // Unauthenticated onboarding + login
  if (!session) {
    return (
      <OnboardingAuth
        authConfig={authConfig}
        authTab={authTab}
        setAuthTab={setAuthTab}
        authEmail={authEmail}
        setAuthEmail={setAuthEmail}
        authPassword={authPassword}
        setAuthPassword={setAuthPassword}
        authUsername={authUsername}
        setAuthUsername={setAuthUsername}
        confirmCode={confirmCode}
        setConfirmCode={setConfirmCode}
        authLoading={authLoading}
        authError={authError}
        setAuthError={setAuthError}
        authNotice={authNotice}
        onSubmit={(e) => void handleAuthSubmit(e)}
      />
    )
  }

  const proj = analysis?.projection
  const hasCalculatedEstimate = Boolean(analysis && proj && currentReading !== '')
  const isOverLimit = proj ? proj.projected_bill.units > proj.cliff_limit_units : false
  const estimatedBillInr = proj ? Math.round(proj.projected_bill.total_inr) : null
  const potentialSavingsInr = proj ? Math.round(proj.potential_savings_inr) : 0

  const navItems: Array<{ id: NavTab; label: string; mobileLabel: string; icon: typeof Home }> = [
    { id: 'home', label: 'Home', mobileLabel: 'Home', icon: Home },
    { id: 'usage', label: 'My Usage', mobileLabel: 'Usage', icon: Activity },
    { id: 'save', label: 'Save Electricity', mobileLabel: 'Save', icon: Lightbulb },
    { id: 'bills', label: 'My Bills', mobileLabel: 'Bills', icon: Receipt },
    { id: 'settings', label: 'Settings', mobileLabel: 'Settings', icon: Settings },
  ]

  // Contextual "Your next step" guidance
  const nextStepInfo = (() => {
    if (!tariffId) {
      return {
        title: 'Choose your electricity provider',
        desc: 'Select your electricity company or upload a recent bill so we can use the right rates.',
        cta: 'Upload electricity bill',
        action: () => setActiveTab('bills'),
      }
    }
    if (currentReading === '') {
      return {
        title: 'Enter your latest meter reading',
        desc: 'Add today’s reading from your meter to calculate your estimated bill and end-of-month usage.',
        cta: 'Enter meter reading',
        action: () => setActiveTab('usage'),
      }
    }
    if (isOverLimit || potentialSavingsInr > 0) {
      return {
        title: 'Explore ways to save',
        desc:
          potentialSavingsInr > 0
            ? `Small adjustments to your heater or geyser could help you save up to ₹${potentialSavingsInr.toLocaleString(
                'en-IN'
              )} this cycle.`
            : 'See simple ways to slow down your electricity usage before your bill arrives.',
        cta: 'See ways to save',
        action: () => setActiveTab('save'),
      }
    }
    return {
      title: 'Check your estimated bill details',
      desc: 'Review your full bill breakdown or upload a newer electricity bill anytime.',
      cta: 'View bill details',
      action: () => setActiveTab('bills'),
    }
  })()

  return (
    <div className="min-h-screen bg-[#f6f8f6] text-slate-900 flex flex-col md:flex-row">
      {/* Desktop Clean Sidebar */}
      <aside className="hidden md:flex md:w-64 md:flex-col md:fixed md:inset-y-0 bg-white border-r border-slate-200/80 z-20">
        <div className="p-6 flex items-center gap-3 border-b border-slate-100">
          <div className="h-10 w-10 rounded-2xl bg-green-700 text-white flex items-center justify-center shadow-xs">
            <Leaf className="h-5 w-5" />
          </div>
          <div>
            <div className="text-base font-bold tracking-tight text-slate-900">BijliGuard</div>
            <div className="text-[11px] text-slate-500">Know your bill early</div>
          </div>
        </div>

        <nav className="flex-1 p-4 space-y-1.5">
          {navItems.map((item) => {
            const Icon = item.icon
            const active = activeTab === item.id
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => setActiveTab(item.id)}
                className={`w-full flex items-center gap-3 px-4 py-3 rounded-2xl text-sm font-semibold transition cursor-pointer ${
                  active
                    ? 'bg-green-50 text-green-800'
                    : 'text-slate-600 hover:bg-slate-50 hover:text-slate-900'
                }`}
              >
                <Icon className={`h-4 w-4 shrink-0 ${active ? 'text-green-700' : 'text-slate-400'}`} />
                <span>{item.label}</span>
              </button>
            )
          })}
        </nav>

        <div className="p-4 border-t border-slate-100 space-y-3">
          <div className="px-2">
            <div className="text-xs font-semibold text-slate-800 truncate">
              {session.user.username || session.user.email}
            </div>
            <div className="text-[11px] text-slate-500 truncate">{session.user.email}</div>
          </div>
          <button
            type="button"
            onClick={() => void handleLogout()}
            className="w-full flex items-center justify-center gap-2 py-2 px-3 rounded-xl text-xs font-semibold text-slate-600 hover:text-red-700 hover:bg-red-50 border border-slate-200 transition cursor-pointer"
          >
            <LogOut className="h-3.5 w-3.5" />
            Sign out
          </button>
        </div>
      </aside>

      {/* Mobile Compact Header */}
      <header className="md:hidden sticky top-0 z-20 bg-white/95 backdrop-blur border-b border-slate-200/80 px-4 py-3 flex items-center justify-between">
        <div className="flex items-center gap-2.5">
          <div className="h-8 w-8 rounded-xl bg-green-700 text-white flex items-center justify-center">
            <Leaf className="h-4 w-4" />
          </div>
          <span className="text-base font-bold text-slate-900">BijliGuard</span>
        </div>
        <button
          type="button"
          onClick={() => setActiveTab('settings')}
          className="text-xs font-medium text-slate-600 px-2.5 py-1.5 rounded-xl bg-slate-100"
        >
          {tariffs.find((t) => t.id === tariffId)?.city || 'Settings'}
        </button>
      </header>

      {/* Main Content Area */}
      <main className="flex-1 md:pl-64 pb-24 md:pb-10">
        <div className="max-w-5xl mx-auto px-4 sm:px-6 lg:px-8 py-6 sm:py-8 space-y-6">
          {errorMsg && (
            <div className="rounded-2xl bg-red-50 border border-red-200 p-4 text-xs sm:text-sm text-red-700 flex items-start gap-2.5">
              <AlertCircle className="h-4 w-4 shrink-0 mt-0.5 text-red-600" />
              <span>{errorMsg}</span>
            </div>
          )}

          {activeTab === 'home' && (
            <div className="space-y-6">
              {/* Calm Top Greeting */}
              <div className="flex flex-wrap items-end justify-between gap-4">
                <div>
                  <h1 className="text-2xl sm:text-3xl font-bold tracking-tight text-slate-900">Good morning!</h1>
                  <p className="text-sm sm:text-base text-slate-600 mt-1">
                    Let&apos;s keep your electricity bill under control.
                  </p>
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    onClick={() => setActiveTab('bills')}
                    className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-white hover:bg-green-50 border border-slate-200 text-xs font-semibold text-slate-800 cursor-pointer transition shadow-xs"
                  >
                    <Upload className="h-3.5 w-3.5 text-green-700" />
                    Upload bill
                  </button>
                  <button
                    type="button"
                    onClick={() => setActiveTab('usage')}
                    className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-green-700 hover:bg-green-800 text-xs font-semibold text-white cursor-pointer transition shadow-xs"
                  >
                    <Gauge className="h-3.5 w-3.5" />
                    Update meter reading
                  </button>
                </div>
              </div>

              {/* Simple Dismissible 3-Step First-Time Guide */}
              {showOnboardingBanner && (
                <div className="rounded-3xl bg-green-50/80 border border-green-200/80 p-4 sm:p-5 flex flex-wrap items-center justify-between gap-3">
                  <div className="space-y-1">
                    <div className="text-xs font-semibold text-green-900 flex items-center gap-1.5">
                      <Sparkles className="h-3.5 w-3.5 text-green-700" />
                      How BijliGuard works in 3 quick steps
                    </div>
                    <div className="text-xs text-green-800">
                      1. Upload your latest bill &nbsp;•&nbsp; 2. Enter your meter reading &nbsp;•&nbsp; 3. View your
                      estimated bill
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => setShowOnboardingBanner(false)}
                    className="text-xs font-medium text-green-800 hover:text-green-950 px-2.5 py-1 rounded-lg hover:bg-green-100 cursor-pointer"
                  >
                    Got it
                  </button>
                </div>
              )}

              {/* 3 Essential Summary Cards */}
              <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                {/* Card 1: Estimated Next Bill */}
                <div
                  className={`rounded-3xl bg-white border p-5 shadow-sm space-y-2 ${
                    hasCalculatedEstimate && isOverLimit ? 'border-amber-300' : 'border-slate-200/80'
                  }`}
                >
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-semibold text-slate-600">Estimated Next Bill</span>
                    <span className="text-[11px] font-medium px-2 py-0.5 rounded-full bg-slate-100 text-slate-700">
                      Estimate
                    </span>
                  </div>
                  <div className="text-3xl font-bold text-slate-900">
                    {estimatedBillInr !== null ? `₹${estimatedBillInr.toLocaleString('en-IN')}` : '—'}
                  </div>
                  <p className="text-xs text-slate-600">
                    {hasCalculatedEstimate
                      ? 'Your estimated bill for this month.'
                      : 'Enter your latest meter reading to calculate your estimate.'}
                  </p>
                  {hasCalculatedEstimate && isOverLimit && (
                    <p className="text-xs font-medium text-amber-700 pt-0.5">
                      Your bill may increase if you use more electricity.
                    </p>
                  )}
                </div>

                {/* Card 2: Electricity Used */}
                <div className="rounded-3xl bg-white border border-slate-200/80 p-5 shadow-sm space-y-2">
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-semibold text-slate-600">Electricity Used</span>
                    <Zap className="h-4 w-4 text-green-700" />
                  </div>
                  <div className="text-3xl font-bold text-slate-900">
                    {hasCalculatedEstimate && analysis ? `${analysis.units_used_so_far} units` : '—'}
                  </div>
                  <p className="text-xs text-slate-600">Electricity used so far.</p>
                  {hasCalculatedEstimate && proj && (
                    <p className="text-xs text-slate-500 pt-0.5">
                      Your expected electricity usage: {proj.projected_bill.units} units by month-end.
                    </p>
                  )}
                </div>

                {/* Card 3: Possible Savings */}
                <div className="rounded-3xl bg-white border border-green-200/80 p-5 shadow-sm space-y-2">
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-semibold text-slate-600">Possible Savings</span>
                    <PiggyBank className="h-4 w-4 text-green-700" />
                  </div>
                  <div className="text-3xl font-bold text-green-800">
                    {hasCalculatedEstimate && potentialSavingsInr > 0
                      ? `Save up to ₹${potentialSavingsInr.toLocaleString('en-IN')}`
                      : hasCalculatedEstimate
                      ? '₹0 extra'
                      : '—'}
                  </div>
                  <p className="text-xs text-slate-600">
                    {hasCalculatedEstimate && potentialSavingsInr > 0
                      ? 'By following your suggested changes.'
                      : 'Adjust your heater or geyser plan in Save Electricity to test savings.'}
                  </p>
                </div>
              </div>

              {/* Simple Usage Graph */}
              <section className="rounded-3xl bg-white border border-slate-200/80 p-5 sm:p-6 shadow-sm space-y-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h2 className="text-lg font-bold text-slate-900">Your electricity usage</h2>
                    <p className="text-xs sm:text-sm text-slate-500 mt-0.5">
                      {hasCalculatedEstimate && analysis?.weather.cold_wave_alert
                        ? 'Cold weather may increase your electricity usage over the next few days.'
                        : 'What you have used so far compared with where your usage may end this month.'}
                    </p>
                  </div>
                  {hasCalculatedEstimate && proj && (
                    <span
                      className={`inline-flex items-center gap-1.5 text-xs font-semibold px-3 py-1 rounded-full ${
                        isOverLimit ? 'bg-amber-50 text-amber-800' : 'bg-green-50 text-green-800'
                      }`}
                    >
                      <CheckCircle2 className="h-3.5 w-3.5" />
                      {isOverLimit && proj.cliff_day_projected
                        ? `Reaches limit around Day ${proj.cliff_day_projected}`
                        : 'On track this month'}
                    </span>
                  )}
                </div>

                {hasCalculatedEstimate && analysis && proj ? (
                  <Suspense fallback={<div className="h-[280px] rounded-2xl bg-slate-50 animate-pulse" />}>
                    <UsageChart
                      projection={proj}
                      unitsUsedSoFar={analysis.units_used_so_far}
                      isOverLimit={isOverLimit}
                      showSavingsLine={potentialSavingsInr > 0}
                    />
                  </Suspense>
                ) : (
                  <div className="rounded-2xl bg-[#f8faf8] border border-slate-200/70 p-8 text-center space-y-3">
                    <p className="text-sm font-medium text-slate-700">
                      Enter your current meter reading to see your usage graph.
                    </p>
                    <p className="text-xs text-slate-500">
                      Last bill closing reading: <strong>{lastClosingReading}</strong> • Last month:{' '}
                      <strong>{lastMonthUnits} units</strong>
                    </p>
                    <button
                      type="button"
                      onClick={() => setActiveTab('usage')}
                      className="px-4 py-2 rounded-xl bg-green-700 hover:bg-green-800 text-white text-xs font-semibold cursor-pointer transition"
                    >
                      Enter meter reading
                    </button>
                  </div>
                )}
              </section>

              {/* Prominent "Your next step" Card */}
              <section className="rounded-3xl bg-white border border-slate-200/80 p-5 sm:p-6 shadow-sm flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                <div className="space-y-1">
                  <span className="text-xs font-semibold uppercase tracking-wide text-green-700">Your next step</span>
                  <h3 className="text-lg font-bold text-slate-900">{nextStepInfo.title}</h3>
                  <p className="text-sm text-slate-600">{nextStepInfo.desc}</p>
                </div>
                <button
                  type="button"
                  onClick={nextStepInfo.action}
                  className="inline-flex items-center justify-center gap-2 px-5 py-3 rounded-2xl bg-green-700 hover:bg-green-800 text-white text-sm font-semibold shrink-0 cursor-pointer transition shadow-xs"
                >
                  <span>{nextStepInfo.cta}</span>
                  <ArrowRight className="h-4 w-4" />
                </button>
              </section>

              {/* Calm Quick Sample Switcher */}
              {samples.length > 0 && (
                <div className="flex flex-wrap items-center gap-2 text-xs text-slate-600 pt-1">
                  <span className="font-medium text-slate-500">Try a sample home:</span>
                  {samples.map((s) => (
                    <button
                      key={s.id}
                      type="button"
                      disabled={loading}
                      onClick={() => void handleLoadSample(s.id)}
                      className={`px-3 py-1.5 rounded-full border text-xs font-medium cursor-pointer transition ${
                        activeSampleId === s.id
                          ? 'bg-green-700 text-white border-green-700'
                          : 'bg-white text-slate-700 border-slate-200 hover:border-green-600'
                      }`}
                    >
                      {s.title.split('—')[0].trim()}
                    </button>
                  ))}
                </div>
              )}
            </div>
          )}

          <Suspense
            fallback={
              <div className="rounded-3xl bg-white border border-slate-200/80 p-8 text-center text-sm text-slate-500">
                Loading section...
              </div>
            }
          >
          {activeTab === 'usage' && (
            <UsageView
              analysis={analysis}
              detective={detective}
              tariffs={tariffs}
              tariffId={tariffId}
              onSelectTariff={(id) => void handleSelectTariff(id)}
              lastClosingReading={lastClosingReading}
              onChangeLastClosingReading={setLastClosingReading}
              currentReading={currentReading}
              onChangeCurrentReading={(val) => {
                setCurrentReading(val)
                setReadingSavedBanner(false)
                if (val === '') {
                  setAnalysis(null)
                  setDetective(null)
                }
              }}
              readingDate={readingDate}
              onChangeReadingDate={setReadingDate}
              daysElapsed={daysElapsed}
              onChangeDaysElapsed={setDaysElapsed}
              billingCycleDays={billingCycleDays}
              awayDays={awayDays}
              onChangeAwayDays={setAwayDays}
              heaterHours={heaterHours}
              onChangeHeaterHours={setHeaterHours}
              heaterWatts={heaterWatts}
              onChangeHeaterWatts={setHeaterWatts}
              geyserMins={geyserMins}
              onChangeGeyserMins={setGeyserMins}
              miscUses={miscUses}
              onChangeMiscUses={setMiscUses}
              acOff={acOff}
              onChangeAcOff={setAcOff}
              loading={loading}
              errorMsg={errorMsg}
              readingSavedBanner={readingSavedBanner}
              onSubmitReading={handleRecalculate}
              historyItems={historyItems}
              historyNextToken={historyNextToken}
              historyLoading={historyLoading}
              historyError={historyError}
              persistenceWarning={persistenceWarning}
              onLoadMoreHistory={() => void fetchHistory(householdId, historyNextToken, true)}
              applianceCatalog={applianceCatalog}
              selectedAppliances={selectedAppliances}
              savedAppliances={savedAppliances}
              savedMeterProjectedUnits={savedMeterProjectedUnits}
              isDemoSample={Boolean(activeSampleId)}
              appliancesLoading={appliancesLoading}
              appliancesSaving={appliancesSaving}
              appliancesError={appliancesError}
              appliancesSavedBanner={appliancesSavedBanner}
              onChangeAppliances={(next) => {
                setSelectedAppliances(next)
                setAppliancesSavedBanner(false)
              }}
              onSaveAppliances={handleSaveAppliances}
            />
          )}

          {activeTab === 'save' && (
            <SaveElectricityView
              analysis={analysis}
              detective={detective}
              selectedAppliances={selectedAppliances}
              householdMode={householdMode}
              heaterHours={heaterHours}
              heaterWatts={heaterWatts}
              geyserMins={geyserMins}
              acOff={acOff}
              heaterCutHours={heaterCutHours}
              geyserCutMins={geyserCutMins}
              onChangeHeaterWatts={(w) => {
                setHeaterWatts(w)
                if (analysis && currentReading !== '') {
                  void runAnalysis({ heaterWatts: w })
                    .then((aData) => runDetective(aData, { heaterWatts: w }))
                    .catch((err) => setErrorMsg(err instanceof Error ? err.message : 'Update failed'))
                }
              }}
              onChangeHeaterCutHours={(hrs) => {
                setHeaterCutHours(hrs)
                if (analysis && currentReading !== '') {
                  void runAnalysis({ heaterCutHours: hrs }).catch((err) =>
                    setErrorMsg(err instanceof Error ? err.message : 'Update failed')
                  )
                }
              }}
              onChangeGeyserCutMins={(mins) => {
                setGeyserCutMins(mins)
                if (analysis && currentReading !== '') {
                  void runAnalysis({ geyserCutMins: mins }).catch((err) =>
                    setErrorMsg(err instanceof Error ? err.message : 'Update failed')
                  )
                }
              }}
              loading={loading}
              alertEmail={alertEmail}
              onChangeAlertEmail={setAlertEmail}
              alertSentMsg={alertSentMsg}
              onSendAlert={handleSendAlert}
              chatHistory={chatHistory}
              questionInput={detectiveQuestion}
              onChangeQuestionInput={setDetectiveQuestion}
              detectiveLoading={detectiveLoading}
              detectiveError={detectiveError}
              onAskQuestion={handleAskDetective}
              onGoToMeter={() => setActiveTab('usage')}
            />
          )}

          {activeTab === 'bills' && (
            <BillsView
              analysis={analysis}
              detective={detective}
              tariffs={tariffs}
              tariffId={tariffId}
              onSelectTariff={(id) => void handleSelectTariff(id)}
              householdMode={householdMode}
              onSwitchToShared={() => setHouseholdMode('SHARED_FLAT')}
              lastMonthUnits={lastMonthUnits}
              lastClosingReading={lastClosingReading}
              billingCycleDays={billingCycleDays}
              connectionPhase={connectionPhase}
              onChangeConnectionPhase={(p) => {
                setConnectionPhase(p)
                if (analysis && currentReading !== '') {
                  void runAnalysis({ connectionPhase: p })
                    .then((aData) => runDetective(aData, { connectionPhase: p }))
                    .catch((err) => setErrorMsg(err instanceof Error ? err.message : 'Update failed'))
                }
              }}
              facPerUnitInput={facPerUnitInput}
              onChangeFacPerUnitInput={setFacPerUnitInput}
              uploadProgress={uploadProgress}
              uploadError={uploadError}
              uploadSummary={uploadSummary}
              onUploadFile={handleBillUpload}
              billPreviewB64={billPreviewB64}
              canDownloadSavedCopy={Boolean(activeDocId && householdId)}
              onDownloadSavedCopy={() => void handleOpenPresignedBill()}
              roommates={roommates}
              onChangeRoommates={setRoommates}
              loading={loading}
              onRecalculate={handleRecalculate}
              onGoToMeter={() => setActiveTab('usage')}
            />
          )}

          {activeTab === 'settings' && (
            <SettingsView
              session={session}
              userHouseholds={userHouseholds}
              householdId={householdId}
              onSelectHousehold={(nextId) => {
                setActiveSampleId('')
                setHouseholdId(nextId)
                setActiveDocId(null)
                if (session?.user?.sub && nextId) {
                  try {
                    sessionStorage.setItem(`bijliguard_active_hh_${session.user.sub}`, nextId)
                  } catch {
                    // ignore
                  }
                }
                if (nextId) {
                  const matchedSummary = userHouseholds.find((h) => h.household_id === nextId)
                  void restoreHouseholdWorkspace(nextId, matchedSummary)
                } else {
                  setSelectedAppliances([])
                  setSavedAppliances([])
                  setSavedMeterProjectedUnits(null)
                  setCurrentReading('')
                  setAnalysis(null)
                  setDetective(null)
                }
              }}
              samples={samples}
              activeSampleId={activeSampleId}
              onLoadSample={async (id) => {
                await handleLoadSample(id)
                setActiveTab('home')
              }}
              householdMode={householdMode}
              onChangeHouseholdMode={(m) => {
                setHouseholdMode(m)
                if (m === 'PG_SUBMETER') {
                  void handleSelectTariff('PG_SUBMETER')
                }
              }}
              tariffs={tariffs}
              tariffId={tariffId}
              onSelectTariff={(id) => void handleSelectTariff(id)}
              billingCycleDays={billingCycleDays}
              onChangeBillingCycleDays={setBillingCycleDays}
              sanctionedKw={sanctionedKw}
              onChangeSanctionedKw={setSanctionedKw}
              flatRate={flatRate}
              onChangeFlatRate={setFlatRate}
              budgetCapUnits={budgetCapUnits}
              onChangeBudgetCapUnits={setBudgetCapUnits}
              connectionPhase={connectionPhase}
              onChangeConnectionPhase={setConnectionPhase}
              facPerUnitInput={facPerUnitInput}
              onChangeFacPerUnitInput={setFacPerUnitInput}
              onSaveProfileSettings={async () => {
                if (currentReading !== '') {
                  await handleRecalculate()
                }
              }}
              loading={loading}
              onLogout={handleLogout}
              isAdmin={isAdmin}
              awsMode={awsMode}
              awsLogs={awsLogs}
              detective={detective}
              activeDocId={activeDocId}
              historyCount={historyItems.length}
              latestReadingKey={historyItems.length > 0 ? historyItems[historyItems.length - 1].record_key : null}
              savedAppliancesCount={savedAppliances.length}
              alertSentMsg={alertSentMsg}
            />
          )}
          </Suspense>
        </div>
      </main>

      {/* Mobile Bottom Navigation */}
      <nav className="md:hidden fixed bottom-0 inset-x-0 bg-white/95 backdrop-blur border-t border-slate-200/80 z-30 px-1 py-1.5">
        <div className="grid grid-cols-5 gap-1">
          {navItems.map((item) => {
            const Icon = item.icon
            const active = activeTab === item.id
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => setActiveTab(item.id)}
                className={`flex flex-col items-center justify-center gap-1 py-1.5 rounded-xl text-[11px] font-medium cursor-pointer transition ${
                  active ? 'text-green-800 bg-green-50' : 'text-slate-500'
                }`}
              >
                <Icon className={`h-4 w-4 ${active ? 'text-green-700' : 'text-slate-400'}`} />
                <span className="truncate max-w-full px-0.5">{item.mobileLabel}</span>
              </button>
            )
          })}
        </div>
      </nav>
    </div>
  )
}
