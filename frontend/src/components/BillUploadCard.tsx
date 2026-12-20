import { useState } from 'react'
import { AlertCircle, CheckCircle2, Download, FileText, Loader2, Upload } from 'lucide-react'
import type { TariffConfig } from '../types'

export interface UploadedBillSummary {
  filename: string
  providerName: string | null
  needsTariffSelection: boolean
  previousBillEstimateInr: number | null
  previousUnitsUsed: number
  previousClosingReading: number
  billingCycleDays: number
}

interface BillUploadCardProps {
  loading: boolean
  uploadProgress: boolean
  uploadError: string | null
  uploadSummary: UploadedBillSummary | null
  tariffs: TariffConfig[]
  selectedTariffId: string
  onSelectTariff: (tariffId: string) => void
  onUploadFile: (file: File) => Promise<void>
  billPreviewB64: string | null
  canDownloadSavedCopy: boolean
  onDownloadSavedCopy: () => void
  onContinueToReading?: () => void
}

export function BillUploadCard({
  loading,
  uploadProgress,
  uploadError,
  uploadSummary,
  tariffs,
  selectedTariffId,
  onSelectTariff,
  onUploadFile,
  billPreviewB64,
  canDownloadSavedCopy,
  onDownloadSavedCopy,
  onContinueToReading,
}: BillUploadCardProps) {
  const [dragging, setDragging] = useState(false)

  const handleFile = (file: File | undefined) => {
    if (!file || loading || uploadProgress) return
    void onUploadFile(file)
  }

  return (
    <section className="rounded-3xl bg-white border border-slate-200/80 p-5 sm:p-6 shadow-sm space-y-5">
      <div>
        <h3 className="text-lg font-bold text-slate-900">Let&apos;s check your electricity bill</h3>
        <p className="text-sm text-slate-600 mt-1">
          Upload your latest electricity bill so we can understand your usage and estimate your next bill.
        </p>
      </div>

      {/* Large Upload Dropzone */}
      <label
        onDragOver={(e) => {
          e.preventDefault()
          setDragging(true)
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => {
          e.preventDefault()
          setDragging(false)
          handleFile(e.dataTransfer.files?.[0])
        }}
        className={`block rounded-2xl border-2 border-dashed p-6 sm:p-8 text-center transition cursor-pointer ${
          dragging
            ? 'border-green-700 bg-green-50/70'
            : 'border-slate-300 bg-[#f8faf8] hover:border-green-600 hover:bg-green-50/40'
        }`}
      >
        <input
          type="file"
          accept=".pdf,.png,.jpg,.jpeg,.webp,.txt,.csv"
          disabled={uploadProgress || loading}
          className="hidden"
          onChange={(e) => {
            handleFile(e.target.files?.[0])
            e.target.value = ''
          }}
        />
        <div className="mx-auto h-12 w-12 rounded-2xl bg-green-100 text-green-700 flex items-center justify-center mb-3">
          {uploadProgress ? <Loader2 className="h-6 w-6 animate-spin" /> : <Upload className="h-6 w-6" />}
        </div>
        <div className="text-sm font-semibold text-slate-900">
          {uploadProgress ? 'Reading your electricity bill...' : 'Drop your bill here or click to upload'}
        </div>
        <p className="text-xs text-slate-500 mt-1">
          Supports PDF, PNG, JPG, JPEG, WEBP, or text bills up to 5 MB
        </p>
        <span className="mt-4 inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-green-700 hover:bg-green-800 text-white font-semibold text-xs transition shadow-sm">
          <FileText className="h-4 w-4" />
          {uploadProgress ? 'Uploading bill...' : 'Upload bill'}
        </span>
      </label>

      {uploadError && (
        <div className="rounded-2xl bg-red-50 border border-red-200 p-3.5 text-xs sm:text-sm text-red-700 flex items-start gap-2.5">
          <AlertCircle className="h-4 w-4 shrink-0 mt-0.5 text-red-600" />
          <span>{uploadError}</span>
        </div>
      )}

      {uploadSummary && (
        <div className="rounded-2xl bg-green-50/70 border border-green-200 p-4 sm:p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-green-900 font-semibold text-sm">
              <CheckCircle2 className="h-5 w-5 text-green-700" />
              Your bill has been added!
            </div>
            {canDownloadSavedCopy && (
              <button
                type="button"
                onClick={onDownloadSavedCopy}
                className="inline-flex items-center gap-1.5 text-xs font-medium text-green-800 hover:text-green-900 bg-white border border-green-200 px-3 py-1.5 rounded-xl cursor-pointer transition"
              >
                <Download className="h-3.5 w-3.5" />
                Download bill copy
              </button>
            )}
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 text-xs">
            <div className="rounded-xl bg-white p-3 border border-green-100">
              <div className="text-slate-500">Electricity provider</div>
              <div className="font-semibold text-slate-900 mt-1">
                {uploadSummary.providerName || 'Not detected yet'}
              </div>
            </div>
            <div className="rounded-xl bg-white p-3 border border-green-100">
              <div className="text-slate-500">Previous bill amount</div>
              <div className="font-semibold text-slate-900 mt-1">
                {uploadSummary.previousBillEstimateInr !== null
                  ? `₹${Math.round(uploadSummary.previousBillEstimateInr).toLocaleString('en-IN')} (est.)`
                  : 'Select provider below'}
              </div>
            </div>
            <div className="rounded-xl bg-white p-3 border border-green-100">
              <div className="text-slate-500">Previous units used</div>
              <div className="font-semibold text-slate-900 mt-1">{uploadSummary.previousUnitsUsed} units</div>
            </div>
            <div className="rounded-xl bg-white p-3 border border-green-100">
              <div className="text-slate-500">Billing period</div>
              <div className="font-semibold text-slate-900 mt-1">
                {uploadSummary.billingCycleDays} days (closed at {uploadSummary.previousClosingReading})
              </div>
            </div>
          </div>

          {uploadSummary.needsTariffSelection && !selectedTariffId && (
            <div className="rounded-xl bg-amber-50 border border-amber-200 p-3.5 space-y-2">
              <div className="text-xs font-semibold text-amber-900">
                We couldn&apos;t identify your electricity provider from this file. Please choose yours:
              </div>
              <select
                value={selectedTariffId}
                onChange={(e) => onSelectTariff(e.target.value)}
                className="w-full rounded-xl bg-white border border-amber-300 px-3 py-2 text-xs text-slate-900 focus:outline-none focus:ring-2 focus:ring-green-600/30"
              >
                <option value="">-- Choose your electricity provider --</option>
                {tariffs.map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.name}
                  </option>
                ))}
              </select>
            </div>
          )}

          {onContinueToReading && (
            <div className="pt-1">
              <button
                type="button"
                onClick={onContinueToReading}
                className="px-4 py-2 rounded-xl bg-green-700 hover:bg-green-800 text-white font-semibold text-xs cursor-pointer transition"
              >
                Next: Enter today&apos;s meter reading
              </button>
            </div>
          )}
        </div>
      )}

      {billPreviewB64 && (
        <div className="pt-2 border-t border-slate-100 space-y-2">
          <div className="flex items-center justify-between text-xs text-slate-500">
            <span>Uploaded bill copy</span>
            {canDownloadSavedCopy && !uploadSummary && (
              <button
                type="button"
                onClick={onDownloadSavedCopy}
                className="inline-flex items-center gap-1 font-medium text-green-700 hover:underline cursor-pointer"
              >
                <Download className="h-3.5 w-3.5" />
                Download copy
              </button>
            )}
          </div>
          <img
            src={`data:image/png;base64,${billPreviewB64}`}
            alt="Uploaded electricity bill preview"
            className="w-full max-h-64 object-contain rounded-2xl border border-slate-200 bg-slate-50"
          />
        </div>
      )}
    </section>
  )
}
