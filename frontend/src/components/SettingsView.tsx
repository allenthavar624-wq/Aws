import { useState } from 'react'
import { Activity, Bell, ChevronDown, ChevronUp, Cloud, Database, FileText, Home, LogOut, ShieldCheck, Sliders, Sparkles, Users, Zap } from 'lucide-react'
import type {
  AuthSession,
  AwsLogEntry,
  DetectiveResponse,
  HouseholdSummary,
  SampleBill,
  TariffConfig,
} from '../types'

interface SettingsViewProps {
  session: AuthSession
  userHouseholds: HouseholdSummary[]
  householdId: string
  onSelectHousehold: (id: string) => void
  samples: SampleBill[]
  activeSampleId: string
  onLoadSample: (id: string) => Promise<void>
  householdMode: string
  onChangeHouseholdMode: (mode: string) => void
  tariffs: TariffConfig[]
  tariffId: string
  onSelectTariff: (id: string) => void
  billingCycleDays: number
  onChangeBillingCycleDays: (days: number) => void
  sanctionedKw: number
  onChangeSanctionedKw: (kw: number) => void
  flatRate: number
  onChangeFlatRate: (rate: number) => void
  budgetCapUnits: number | undefined
  onChangeBudgetCapUnits: (units: number | undefined) => void
  connectionPhase: number
  onChangeConnectionPhase: (phase: number) => void
  facPerUnitInput: string
  onChangeFacPerUnitInput: (val: string) => void
  onSaveProfileSettings: () => Promise<void>
  loading: boolean
  onLogout: () => Promise<void>
  isAdmin: boolean
  awsMode: string
  awsLogs: AwsLogEntry[]
  detective: DetectiveResponse | null
  activeDocId?: string | null
  historyCount?: number
  latestReadingKey?: string | null
  savedAppliancesCount?: number
  alertSentMsg?: string | null
}

export function SettingsView({
  session,
  userHouseholds,
  householdId,
  onSelectHousehold,
  samples,
  activeSampleId,
  onLoadSample,
  householdMode,
  onChangeHouseholdMode,
  tariffs,
  tariffId,
  onSelectTariff,
  billingCycleDays,
  onChangeBillingCycleDays,
  sanctionedKw,
  onChangeSanctionedKw,
  flatRate,
  onChangeFlatRate,
  budgetCapUnits,
  onChangeBudgetCapUnits,
  connectionPhase,
  onChangeConnectionPhase,
  facPerUnitInput,
  onChangeFacPerUnitInput,
  onSaveProfileSettings,
  loading,
  onLogout,
  isAdmin,
  awsMode,
  awsLogs,
  detective,
  activeDocId = null,
  historyCount = 0,
  latestReadingKey = null,
  savedAppliancesCount = 0,
  alertSentMsg = null,
}: SettingsViewProps) {
  const [showAdminDiag, setShowAdminDiag] = useState(false)
  const [showCloudProof, setShowCloudProof] = useState(false)

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-2xl font-bold text-slate-900">Settings</h2>
        <p className="text-sm text-slate-600 mt-1">
          Manage your home electricity details, try sample households, or sign out.
        </p>
      </div>

      {/* Household Profile & Tariff Settings */}
      <section className="rounded-3xl bg-white border border-slate-200/80 p-5 sm:p-6 shadow-sm space-y-5">
        <div className="flex items-center gap-2.5">
          <div className="h-9 w-9 rounded-2xl bg-green-50 text-green-700 flex items-center justify-center">
            <Sliders className="h-4 w-4" />
          </div>
          <div>
            <h3 className="text-base font-bold text-slate-900">Home &amp; electricity provider</h3>
            <p className="text-xs text-slate-500">Keep these aligned with details printed on your electricity bill</p>
          </div>
        </div>

        {userHouseholds.length > 0 && (
          <div>
            <label className="block text-xs font-medium text-slate-700 mb-1.5">Saved homes on your account</label>
            <select
              value={householdId}
              onChange={(e) => onSelectHousehold(e.target.value)}
              className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900"
            >
              <option value="">-- Switch saved home --</option>
              {userHouseholds.map((hh) => (
                <option key={hh.household_id} value={hh.household_id}>
                  {tariffs.find((t) => t.id === hh.tariff_id)?.name || hh.tariff_id || 'Custom home'} (
                  {hh.latest_reading ? `${hh.latest_reading} kWh` : hh.role})
                </option>
              ))}
            </select>
          </div>
        )}

        <div>
          <label className="block text-xs font-medium text-slate-700 mb-2">Living arrangement</label>
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
            {[
              { id: 'OWN_HOME', label: 'Family / Own Home', icon: Home },
              { id: 'SHARED_FLAT', label: 'Shared with Flatmates', icon: Users },
              { id: 'PG_SUBMETER', label: 'PG / Rented Room', icon: Zap },
            ].map((m) => {
              const Icon = m.icon
              const active = householdMode === m.id
              return (
                <button
                  key={m.id}
                  type="button"
                  onClick={() => onChangeHouseholdMode(m.id)}
                  className={`flex items-center gap-2.5 p-3 rounded-2xl border text-xs font-semibold cursor-pointer transition ${
                    active
                      ? 'bg-green-50 border-green-700 text-green-900'
                      : 'bg-white border-slate-200 text-slate-600 hover:border-slate-300'
                  }`}
                >
                  <Icon className="h-4 w-4 shrink-0" />
                  <span>{m.label}</span>
                </button>
              )
            })}
          </div>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 text-xs">
          <div>
            <label className="block font-medium text-slate-700 mb-1.5">Electricity provider</label>
            <select
              value={tariffId}
              onChange={(e) => onSelectTariff(e.target.value)}
              className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900"
            >
              <option value="">-- Choose your electricity provider --</option>
              {tariffs.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.name}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="block font-medium text-slate-700 mb-1.5">Billing cycle days</label>
            <input
              type="number"
              min={1}
              max={65}
              value={billingCycleDays}
              onChange={(e) => onChangeBillingCycleDays(Number(e.target.value))}
              className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900"
            />
          </div>

          {tariffId === 'PG_SUBMETER' ? (
            <>
              <div>
                <label className="block font-medium text-slate-700 mb-1.5">Unit rate agreed with landlord (₹/unit)</label>
                <input
                  type="number"
                  step={0.5}
                  min={1}
                  value={flatRate}
                  onChange={(e) => onChangeFlatRate(Number(e.target.value))}
                  className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900"
                />
              </div>
              <div>
                <label className="block font-medium text-slate-700 mb-1.5">Monthly unit budget limit (optional)</label>
                <input
                  type="number"
                  min={10}
                  value={budgetCapUnits ?? ''}
                  placeholder="250"
                  onChange={(e) => onChangeBudgetCapUnits(e.target.value ? Number(e.target.value) : undefined)}
                  className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900"
                />
              </div>
            </>
          ) : (
            <div>
              <label className="block font-medium text-slate-700 mb-1.5">Sanctioned load on bill (kW)</label>
              <input
                type="number"
                step={0.5}
                min={0.5}
                value={sanctionedKw}
                onChange={(e) => onChangeSanctionedKw(Number(e.target.value))}
                className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900"
              />
            </div>
          )}

          {tariffId === 'MAHA_MSEDCL' && (
            <>
              <div>
                <label className="block font-medium text-slate-700 mb-1.5">Supply phase (Maharashtra)</label>
                <select
                  value={connectionPhase}
                  onChange={(e) => onChangeConnectionPhase(Number(e.target.value))}
                  className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900"
                >
                  <option value={1}>Single phase</option>
                  <option value={3}>Three phase</option>
                </select>
              </div>
              <div>
                <label className="block font-medium text-slate-700 mb-1.5">
                  Fuel adjustment charge (FAC ₹/unit, optional)
                </label>
                <input
                  type="number"
                  step={0.05}
                  placeholder="Leave blank if unavailable"
                  value={facPerUnitInput}
                  onChange={(e) => onChangeFacPerUnitInput(e.target.value)}
                  className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900"
                />
              </div>
            </>
          )}
        </div>

        <button
          type="button"
          disabled={loading}
          onClick={() => void onSaveProfileSettings()}
          className="px-5 py-2.5 rounded-xl bg-green-700 hover:bg-green-800 text-white text-sm font-semibold cursor-pointer transition disabled:opacity-50"
        >
          {loading ? 'Updating...' : 'Apply changes'}
        </button>
      </section>

      {/* Try a Sample Indian Home */}
      <section className="rounded-3xl bg-white border border-slate-200/80 p-5 sm:p-6 shadow-sm space-y-4">
        <div>
          <h3 className="text-base font-bold text-slate-900">Try a sample household</h3>
          <p className="text-xs text-slate-600 mt-0.5">
            Explore BijliGuard with ready-made Indian household examples.
          </p>
        </div>
        <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
          {samples.map((s) => {
            const active = activeSampleId === s.id
            return (
              <button
                key={s.id}
                type="button"
                onClick={() => void onLoadSample(s.id)}
                className={`text-left rounded-2xl p-4 border transition cursor-pointer ${
                  active ? 'bg-green-50/80 border-green-700' : 'bg-[#f8faf8] border-slate-200 hover:border-slate-300'
                }`}
              >
                <div className="text-xs font-bold text-slate-900">{s.title}</div>
                <p className="text-[11px] text-slate-600 mt-1.5 leading-relaxed">{s.subtitle}</p>
              </button>
            )
          })}
        </div>
      </section>

      {/* Account */}
      <section className="rounded-3xl bg-white border border-slate-200/80 p-5 sm:p-6 shadow-sm flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <div className="h-10 w-10 rounded-2xl bg-green-50 text-green-700 flex items-center justify-center">
            <ShieldCheck className="h-5 w-5" />
          </div>
          <div>
            <div className="text-sm font-bold text-slate-900">{session.user.email || session.user.username}</div>
            <div className="text-xs text-slate-500">
              {session.provider === 'cognito' ? 'Signed in with Cognito' : 'Local test mode'}
            </div>
          </div>
        </div>
        <button
          type="button"
          onClick={() => void onLogout()}
          className="inline-flex items-center gap-2 px-4 py-2 rounded-xl border border-red-200 bg-red-50 hover:bg-red-100 text-red-700 text-xs font-semibold cursor-pointer transition"
        >
          <LogOut className="h-4 w-4" />
          Sign out
        </button>
      </section>

      {/* Collapsed-by-default Household AWS Pipeline Proof (Current Household State Only) */}
      <section className="rounded-3xl bg-white border border-slate-200/80 p-5 sm:p-6 shadow-sm space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <div className="h-10 w-10 rounded-2xl bg-slate-100 text-slate-700 flex items-center justify-center shrink-0">
              <Cloud className="h-5 w-5" />
            </div>
            <div>
              <h3 className="text-base font-bold text-slate-900">Cloud &amp; AWS Pipeline (This Household)</h3>
              <p className="text-xs text-slate-500">
                Technical proof of how AWS SDKs, Strands Agents, and storage power your current session
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={() => setShowCloudProof((prev) => !prev)}
            className="inline-flex items-center gap-1.5 text-xs font-semibold px-3.5 py-2 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-800 cursor-pointer transition"
          >
            <span>{showCloudProof ? 'Hide details' : 'Show AWS details'}</span>
            {showCloudProof ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
          </button>
        </div>

        {showCloudProof && (
          <div className="space-y-3 pt-2 border-t border-slate-100 text-xs">
            <div className="rounded-2xl bg-slate-900 text-slate-100 p-3.5 flex flex-wrap items-center justify-between gap-2">
              <div>
                <span className="text-slate-400">Runtime engine: </span>
                <span className="font-mono font-semibold text-green-400">{awsMode}</span>
              </div>
              <span className="font-mono text-[11px] px-2.5 py-0.5 rounded-full bg-slate-800 text-sky-300">
                {session.provider === 'cognito' ? 'Auth: Amazon Cognito RS256' : 'Auth: Local Dev JWT (Cognito in SAM)'}
              </span>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              {/* S3 + Textract */}
              <div className="rounded-2xl bg-[#f8faf8] border border-slate-200/80 p-3.5 space-y-1.5">
                <div className="flex items-center gap-2 font-bold text-slate-900">
                  <FileText className="h-4 w-4 text-green-700" />
                  <span>Amazon S3 + Amazon Textract</span>
                </div>
                <p className="text-slate-600">
                  Bill store: <code className="font-mono text-[11px] bg-white px-1.5 py-0.5 rounded border border-slate-200">
                    {activeDocId ? `BillsBucket / doc=${activeDocId}` : 'No uploaded bill document attached'}
                  </code>
                </p>
                <p className="text-[11px] text-slate-500">
                  Private SSE-AES256 bucket (<code>s3.put_object</code>, 300s presigned URLs) +{' '}
                  <code>DetectDocumentText</code> field extraction.
                </p>
              </div>

              {/* DynamoDB */}
              <div className="rounded-2xl bg-[#f8faf8] border border-slate-200/80 p-3.5 space-y-1.5">
                <div className="flex items-center gap-2 font-bold text-slate-900">
                  <Database className="h-4 w-4 text-green-700" />
                  <span>Amazon DynamoDB (Single-Table)</span>
                </div>
                <p className="text-slate-600 break-all">
                  PK:{' '}
                  <code className="font-mono text-[11px] bg-white px-1.5 py-0.5 rounded border border-slate-200">
                    {householdId ? `HOUSEHOLD#${householdId}` : 'No active household'}
                  </code>
                </p>
                <p className="text-[11px] text-slate-500">
                  {historyCount} chronological reading(s) ({latestReadingKey || 'READING#none'}) • <code>PROFILE</code>{' '}
                  holds {savedAppliancesCount} saved appliance(s).
                </p>
              </div>

              {/* Strands + Bedrock */}
              <div className="rounded-2xl bg-[#f8faf8] border border-slate-200/80 p-3.5 space-y-1.5">
                <div className="flex items-center gap-2 font-bold text-slate-900">
                  <Sparkles className="h-4 w-4 text-green-700" />
                  <span>Strands Agents SDK + Amazon Bedrock</span>
                </div>
                <p className="text-slate-600">
                  Agent mode:{' '}
                  <code className="font-mono text-[11px] bg-white px-1.5 py-0.5 rounded border border-slate-200">
                    {detective?.mode || 'ready'}
                  </code>
                  {detective?.model_id && (
                    <span className="ml-1.5 font-mono text-[11px] text-slate-700">({detective.model_id})</span>
                  )}
                </p>
                {detective?.tools_used && detective.tools_used.length > 0 ? (
                  <div className="flex flex-wrap gap-1 pt-0.5">
                    {detective.tools_used.map((toolName) => (
                      <span
                        key={toolName}
                        className="font-mono text-[10px] px-2 py-0.5 rounded bg-green-50 border border-green-200 text-green-800"
                      >
                        {toolName}
                      </span>
                    ))}
                  </div>
                ) : (
                  <p className="text-[11px] text-slate-500">
                    Runs verified tariff/appliance tools; uses <code>BedrockModel</code> when deployed with Bedrock access.
                  </p>
                )}
              </div>

              {/* EventBridge + SNS */}
              <div className="rounded-2xl bg-[#f8faf8] border border-slate-200/80 p-3.5 space-y-1.5">
                <div className="flex items-center gap-2 font-bold text-slate-900">
                  <Bell className="h-4 w-4 text-green-700" />
                  <span>EventBridge Watchdog + Amazon SNS</span>
                </div>
                <p className="text-slate-600">
                  {alertSentMsg ? (
                    <span className="text-green-800 font-medium">{alertSentMsg}</span>
                  ) : (
                    'No manual alert triggered in this session yet.'
                  )}
                </p>
                <p className="text-[11px] text-slate-500">
                  <code>DailyColdWaveWatchdog</code> (<code>rate(1 day)</code>) deduplicates slab-cliff alerts in{' '}
                  <code>ALERT#&lt;fingerprint&gt;</code>.
                </p>
              </div>
            </div>
          </div>
        )}
      </section>

      {/* Developer / Admin Diagnostics ONLY */}
      {isAdmin && (
        <section className="rounded-3xl bg-slate-900 text-slate-100 p-5 sm:p-6 shadow-sm space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Activity className="h-4 w-4 text-green-400" />
              <h3 className="text-sm font-semibold">Administrator &amp; Developer Diagnostics</h3>
            </div>
            <button
              type="button"
              onClick={() => setShowAdminDiag((prev) => !prev)}
              className="text-xs px-3 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 cursor-pointer"
            >
              {showAdminDiag ? 'Hide' : 'Show'} ({awsLogs.length})
            </button>
          </div>
          {showAdminDiag && (
            <div className="space-y-3 text-xs">
              <div className="text-slate-400">
                Runtime: <span className="text-green-300 font-mono">{awsMode}</span>
                {detective?.mode && (
                  <>
                    {' '}
                    • Assistant mode: <span className="text-sky-300 font-mono">{detective.mode}</span>
                  </>
                )}
                {detective?.model_id && (
                  <>
                    {' '}
                    • Model: <span className="font-mono">{detective.model_id}</span>
                  </>
                )}
              </div>
              {detective?.tools_used && detective.tools_used.length > 0 && (
                <div className="flex flex-wrap gap-1.5">
                  {detective.tools_used.map((t) => (
                    <span key={t} className="font-mono text-[11px] px-2 py-0.5 rounded bg-slate-800 text-slate-300">
                      {t}
                    </span>
                  ))}
                </div>
              )}
              <div className="max-h-48 overflow-y-auto space-y-1.5 font-mono text-[11px]">
                {awsLogs.map((log, i) => (
                  <div key={i} className="rounded bg-slate-950 px-2.5 py-1.5 border border-slate-800">
                    <span className="text-slate-500">{log.timestamp} </span>
                    <span className="text-sky-300">[{log.service}] </span>
                    <span className="text-amber-300">{log.operation}: </span>
                    <span className="text-slate-300">{log.detail}</span>
                  </div>
                ))}
              </div>
            </div>
          )}
        </section>
      )}
    </div>
  )
}
