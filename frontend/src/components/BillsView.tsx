import { useState } from 'react'
import { ChevronDown, ChevronUp, FileSpreadsheet, Receipt } from 'lucide-react'
import type { AnalyzeResponse, DetectiveResponse, TariffConfig } from '../types'
import { BillUploadCard, type UploadedBillSummary } from './BillUploadCard'
import { FlatmateSplitCard } from './FlatmateSplitCard'

interface BillsViewProps {
  analysis: AnalyzeResponse | null
  detective: DetectiveResponse | null
  tariffs: TariffConfig[]
  tariffId: string
  onSelectTariff: (id: string) => void
  householdMode: string
  onSwitchToShared: () => void
  lastMonthUnits: number
  lastClosingReading: number
  billingCycleDays: number
  connectionPhase: number
  onChangeConnectionPhase: (phase: number) => void
  facPerUnitInput: string
  onChangeFacPerUnitInput: (val: string) => void
  uploadProgress: boolean
  uploadError: string | null
  uploadSummary: UploadedBillSummary | null
  onUploadFile: (file: File) => Promise<void>
  billPreviewB64: string | null
  canDownloadSavedCopy: boolean
  onDownloadSavedCopy: () => void
  roommates: Array<{ name: string; heater_hours: number; heater_watts: number }>
  onChangeRoommates: (next: Array<{ name: string; heater_hours: number; heater_watts: number }>) => void
  loading: boolean
  onRecalculate: () => Promise<void>
  onGoToMeter: () => void
}

export function BillsView({
  analysis,
  detective,
  tariffs,
  tariffId,
  onSelectTariff,
  householdMode,
  onSwitchToShared,
  lastMonthUnits,
  lastClosingReading,
  billingCycleDays,
  connectionPhase,
  onChangeConnectionPhase,
  facPerUnitInput,
  onChangeFacPerUnitInput,
  uploadProgress,
  uploadError,
  uploadSummary,
  onUploadFile,
  billPreviewB64,
  canDownloadSavedCopy,
  onDownloadSavedCopy,
  roommates,
  onChangeRoommates,
  loading,
  onRecalculate,
  onGoToMeter,
}: BillsViewProps) {
  const [showBreakdown, setShowBreakdown] = useState(false)

  const proj = analysis?.projection
  const bill = proj?.projected_bill
  const prevBill = proj?.baseline_bill
  const isOverLimit = proj ? proj.projected_bill.units > proj.cliff_limit_units : false

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-2xl font-bold text-slate-900">My electricity bills</h2>
        <p className="text-sm text-slate-600 mt-1">
          See your estimated upcoming bill, compare with last month, upload new bills, or split costs with flatmates.
        </p>
      </div>

      {/* Current Estimated Bill Card */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
        <section className="rounded-3xl bg-white border border-slate-200/80 p-5 sm:p-6 shadow-sm space-y-4">
          <div className="flex items-start justify-between gap-3">
            <div className="flex items-center gap-3">
              <div className="h-10 w-10 rounded-2xl bg-green-50 text-green-700 flex items-center justify-center">
                <Receipt className="h-5 w-5" />
              </div>
              <div>
                <h3 className="text-base font-bold text-slate-900">Estimated next bill</h3>
                <p className="text-xs text-slate-500">
                  {bill ? bill.tariff_name : tariffs.find((t) => t.id === tariffId)?.name || 'Select electricity provider'}
                </p>
              </div>
            </div>
            <span className="text-[11px] font-semibold px-2.5 py-1 rounded-full bg-slate-100 text-slate-700">
              Estimate
            </span>
          </div>

          {bill && proj ? (
            <>
              <div className="flex flex-wrap items-baseline justify-between gap-3">
                <div>
                  <div className="text-3xl font-bold text-slate-900">
                    ₹{Math.round(bill.total_inr).toLocaleString('en-IN')}
                  </div>
                  <div className="text-xs text-slate-600 mt-1">
                    For about <strong>{bill.units} units</strong> over {bill.billing_cycle_days ?? billingCycleDays} days
                  </div>
                </div>
                <span
                  className={`text-xs font-semibold px-3 py-1 rounded-full ${
                    isOverLimit ? 'bg-amber-50 text-amber-800' : 'bg-green-50 text-green-800'
                  }`}
                >
                  {isOverLimit
                    ? 'Your bill may increase if you use more electricity'
                    : 'Within lower-rate range'}
                </span>
              </div>

              {bill.tariff_id === 'MAHA_MSEDCL' && (
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 pt-2 border-t border-slate-100">
                  <div>
                    <label className="block text-[11px] font-medium text-slate-600 mb-1">
                      Connection phase (Maharashtra)
                    </label>
                    <select
                      value={connectionPhase}
                      onChange={(e) => onChangeConnectionPhase(Number(e.target.value))}
                      className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs text-slate-900"
                    >
                      <option value={1}>Single phase (₹130 fixed charge)</option>
                      <option value={3}>Three phase (₹435 fixed charge)</option>
                    </select>
                  </div>
                  <div>
                    <label className="block text-[11px] font-medium text-slate-600 mb-1">
                      Fuel adjustment charge (FAC, optional ₹/unit)
                    </label>
                    <input
                      type="number"
                      step={0.05}
                      placeholder="Leave blank if unknown"
                      value={facPerUnitInput}
                      onChange={(e) => onChangeFacPerUnitInput(e.target.value)}
                      className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs text-slate-900"
                    />
                  </div>
                </div>
              )}

              <button
                type="button"
                onClick={() => setShowBreakdown((prev) => !prev)}
                className="w-full flex items-center justify-between px-4 py-2.5 rounded-2xl bg-[#f8faf8] hover:bg-green-50/60 border border-slate-200/70 text-xs font-semibold text-slate-800 cursor-pointer transition"
              >
                <span>{showBreakdown ? 'Hide full bill breakdown' : 'See full bill breakdown'}</span>
                {showBreakdown ? <ChevronUp className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}
              </button>

              {showBreakdown && (
                <div className="rounded-2xl bg-[#f8faf8] border border-slate-200/70 p-4 space-y-2 text-xs">
                  {bill.slab_lines.map((line, i) => (
                    <div key={i} className="flex justify-between text-slate-600">
                      <span>
                        Usage {line.range} units ({line.units} × ₹{line.rate})
                      </span>
                      <span>₹{line.charge_inr.toFixed(2)}</span>
                    </div>
                  ))}

                  <div className="flex justify-between text-slate-800 font-medium pt-2 border-t border-slate-200">
                    <span>Electricity charges</span>
                    <span>₹{bill.energy_charge_inr.toFixed(2)}</span>
                  </div>

                  <div className="flex justify-between text-slate-700">
                    <span>Fixed charges</span>
                    <span>₹{bill.fixed_charge_inr.toFixed(2)}</span>
                  </div>

                  {(bill.wheeling_charge_inr ?? 0) > 0 && (
                    <div className="flex justify-between text-slate-700">
                      <span>Wheeling charges (power grid delivery fee)</span>
                      <span>₹{(bill.wheeling_charge_inr ?? 0).toFixed(2)}</span>
                    </div>
                  )}

                  {bill.fac_status && bill.fac_status !== 'not_applicable' && (
                    <div className="flex justify-between text-slate-700">
                      <span>Fuel adjustment charge (FAC)</span>
                      {bill.fac_status === 'unavailable' ? (
                        <span className="text-amber-700 font-medium">Not available (₹0.00 included)</span>
                      ) : (
                        <span>₹{(bill.fac_charge_inr ?? 0).toFixed(2)}</span>
                      )}
                    </div>
                  )}

                  <div className="flex justify-between text-slate-700">
                    <span>Electricity duty{bill.tariff_id === 'MAHA_MSEDCL' ? ' (16%)' : ' & taxes'}</span>
                    <span>
                      ₹{(bill.electricity_duty_inr ?? bill.duty_and_surcharge_inr).toFixed(2)}
                    </span>
                  </div>

                  {bill.subsidy_saved_inr > 0 && (
                    <div className="flex justify-between text-green-700 font-medium">
                      <span>Government subsidy reduction</span>
                      <span>-₹{bill.subsidy_saved_inr.toFixed(2)}</span>
                    </div>
                  )}

                  <div className="flex justify-between text-sm font-bold text-slate-900 pt-2 border-t border-slate-200">
                    <span>Total estimated bill</span>
                    <span>₹{bill.total_inr.toFixed(2)}</span>
                  </div>

                  {bill.is_estimate && (
                    <p className="text-[11px] text-amber-800 bg-amber-50 border border-amber-200/80 rounded-xl p-2.5 leading-relaxed mt-2">
                      This is an estimate. Monthly variable charges (
                      {(bill.variable_charges_unavailable || ['FAC']).join(', ')}) are excluded unless entered above.
                    </p>
                  )}
                </div>
              )}
            </>
          ) : (
            <div className="rounded-2xl bg-[#f8faf8] border border-slate-200/70 p-4 space-y-2">
              <p className="text-sm text-slate-600">Enter your latest meter reading to calculate your estimated next bill.</p>
              <button
                type="button"
                onClick={onGoToMeter}
                className="px-4 py-2 rounded-xl bg-green-700 hover:bg-green-800 text-white text-xs font-semibold cursor-pointer transition"
              >
                Enter meter reading
              </button>
            </div>
          )}
        </section>

        {/* Previous Bill Card */}
        <section className="rounded-3xl bg-white border border-slate-200/80 p-5 sm:p-6 shadow-sm space-y-4">
          <div className="flex items-start justify-between gap-3">
            <div className="flex items-center gap-3">
              <div className="h-10 w-10 rounded-2xl bg-slate-100 text-slate-700 flex items-center justify-center">
                <FileSpreadsheet className="h-5 w-5" />
              </div>
              <div>
                <h3 className="text-base font-bold text-slate-900">Previous bill</h3>
                <p className="text-xs text-slate-500">Used as your monthly comparison baseline</p>
              </div>
            </div>
            <span className="text-[11px] font-semibold px-2.5 py-1 rounded-full bg-green-50 text-green-800">
              Completed cycle
            </span>
          </div>

          <div className="grid grid-cols-2 gap-3 text-xs pt-1">
            <div className="rounded-2xl bg-[#f8faf8] p-3.5 border border-slate-200/60">
              <div className="text-slate-500">Previous bill amount</div>
              <div className="text-xl font-bold text-slate-900 mt-1">
                {prevBill
                  ? `₹${Math.round(prevBill.total_inr).toLocaleString('en-IN')}`
                  : uploadSummary?.previousBillEstimateInr !== null && uploadSummary?.previousBillEstimateInr !== undefined
                  ? `₹${Math.round(uploadSummary.previousBillEstimateInr).toLocaleString('en-IN')}`
                  : 'Shown on uploaded bill'}
              </div>
            </div>
            <div className="rounded-2xl bg-[#f8faf8] p-3.5 border border-slate-200/60">
              <div className="text-slate-500">Electricity units</div>
              <div className="text-xl font-bold text-slate-900 mt-1">{lastMonthUnits} units</div>
            </div>
            <div className="rounded-2xl bg-[#f8faf8] p-3.5 border border-slate-200/60">
              <div className="text-slate-500">Billing period</div>
              <div className="text-sm font-semibold text-slate-900 mt-1">{billingCycleDays} days</div>
            </div>
            <div className="rounded-2xl bg-[#f8faf8] p-3.5 border border-slate-200/60">
              <div className="text-slate-500">Closing meter reading</div>
              <div className="text-sm font-semibold text-slate-900 mt-1">{lastClosingReading}</div>
            </div>
          </div>
        </section>
      </div>

      {/* Upload Latest Bill */}
      <BillUploadCard
        loading={loading}
        uploadProgress={uploadProgress}
        uploadError={uploadError}
        uploadSummary={uploadSummary}
        tariffs={tariffs}
        selectedTariffId={tariffId}
        onSelectTariff={onSelectTariff}
        onUploadFile={onUploadFile}
        billPreviewB64={billPreviewB64}
        canDownloadSavedCopy={canDownloadSavedCopy}
        onDownloadSavedCopy={onDownloadSavedCopy}
      />

      {/* Split Your Electricity Bill */}
      <FlatmateSplitCard
        householdMode={householdMode}
        onSwitchToShared={onSwitchToShared}
        roommates={roommates}
        onChangeRoommates={onChangeRoommates}
        flatmateSplit={detective?.flatmate_split ?? null}
        loading={loading}
        onRecalculateSplit={onRecalculate}
      />
    </div>
  )
}
