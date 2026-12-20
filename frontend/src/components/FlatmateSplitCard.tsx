import { useState } from 'react'
import { Check, Copy, Plus, Trash2, Users } from 'lucide-react'
import type { DetectiveResponse } from '../types'

interface RoommateInput {
  name: string
  heater_hours: number
  heater_watts: number
}

interface FlatmateSplitCardProps {
  householdMode: string
  onSwitchToShared: () => void
  roommates: RoommateInput[]
  onChangeRoommates: (next: RoommateInput[]) => void
  flatmateSplit: DetectiveResponse['flatmate_split']
  loading: boolean
  onRecalculateSplit: () => Promise<void>
}

export function FlatmateSplitCard({
  householdMode,
  onSwitchToShared,
  roommates,
  onChangeRoommates,
  flatmateSplit,
  loading,
  onRecalculateSplit,
}: FlatmateSplitCardProps) {
  const [copiedSplit, setCopiedSplit] = useState(false)

  const handleCopyWhatsApp = async () => {
    if (!flatmateSplit) return
    const total = Math.round(flatmateSplit.total_projected_bill_inr)
    const lines = [
      `⚡ *BijliGuard Fair Electricity Split* (Total est.: ₹${total.toLocaleString('en-IN')})`,
      '',
      ...flatmateSplit.members.map((m) => {
        const heaterNote = m.heater_hours > 0 ? `${m.heater_hours}h/day ${m.heater_watts ?? 0}W heater` : 'No heater'
        const diff =
          m.difference_inr > 0
            ? `+₹${Math.round(m.difference_inr)} vs equal`
            : `saves ₹${Math.round(Math.abs(m.difference_inr))}`
        return `• *${m.name}*: ₹${Math.round(m.fair_total_inr)} (${heaterNote}, ${diff})`
      }),
    ]
    if (flatmateSplit.allocation_method) {
      lines.push('', `_${flatmateSplit.allocation_method}_`)
    }
    const text = lines.join('\n')
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(text)
      } else {
        const el = document.createElement('textarea')
        el.value = text
        el.setAttribute('readonly', '')
        el.style.position = 'absolute'
        el.style.left = '-9999px'
        document.body.appendChild(el)
        el.select()
        document.execCommand('copy')
        document.body.removeChild(el)
      }
      setCopiedSplit(true)
      window.setTimeout(() => setCopiedSplit(false), 2500)
    } catch {
      // Clipboard blocked in restricted context
    }
  }
  const handleAddFlatmate = () => {
    const nextNum = roommates.length + 1
    onChangeRoommates([...roommates, { name: `Flatmate ${nextNum}`, heater_hours: 1, heater_watts: 1500 }])
  }

  const handleRemoveFlatmate = (idx: number) => {
    if (roommates.length <= 1) return
    onChangeRoommates(roommates.filter((_, i) => i !== idx))
  }

  return (
    <section className="rounded-3xl bg-white border border-slate-200/80 p-5 sm:p-6 shadow-sm space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex items-start gap-3">
          <div className="h-10 w-10 shrink-0 rounded-2xl bg-green-50 text-green-700 flex items-center justify-center">
            <Users className="h-5 w-5" />
          </div>
          <div>
            <h3 className="text-lg font-bold text-slate-900">Split your electricity bill</h3>
            <p className="text-sm text-slate-600 mt-0.5">
              Share the electricity cost fairly with your flatmates.
            </p>
          </div>
        </div>

        {householdMode !== 'SHARED_FLAT' ? (
          <button
            type="button"
            onClick={onSwitchToShared}
            className="px-4 py-2 rounded-xl bg-green-700 hover:bg-green-800 text-white text-xs font-semibold cursor-pointer transition"
          >
            Enable flatmate split
          </button>
        ) : (
          <span className="text-xs font-medium px-3 py-1 rounded-full bg-green-50 text-green-800">
            {roommates.length} {roommates.length === 1 ? 'flatmate' : 'flatmates'}
          </span>
        )}
      </div>

      {householdMode !== 'SHARED_FLAT' ? (
        <div className="rounded-2xl bg-[#f8faf8] border border-slate-200/70 p-4 text-sm text-slate-600">
          Living with roommates? Enable flatmate splitting so anyone running a heavy room heater pays for their extra
          usage instead of splitting the extra bill equally.
        </div>
      ) : (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="text-xs text-slate-600">
              Enter each person&apos;s name and daily room heater use (if any).
            </p>
            <button
              type="button"
              onClick={handleAddFlatmate}
              className="inline-flex items-center gap-1.5 text-xs font-semibold text-green-800 bg-green-50 hover:bg-green-100 px-3 py-1.5 rounded-xl cursor-pointer transition"
            >
              <Plus className="h-3.5 w-3.5" />
              Add flatmate
            </button>
          </div>

          <div className="space-y-2.5">
            {roommates.map((rm, idx) => (
              <div
                key={idx}
                className="grid grid-cols-1 sm:grid-cols-12 gap-2.5 items-center rounded-2xl bg-[#f8faf8] border border-slate-200/80 p-3"
              >
                <div className="sm:col-span-5">
                  <label className="block text-[11px] text-slate-500 mb-1">Flatmate name</label>
                  <input
                    type="text"
                    value={rm.name}
                    onChange={(e) => {
                      const next = [...roommates]
                      next[idx] = { ...next[idx], name: e.target.value }
                      onChangeRoommates(next)
                    }}
                    className="w-full rounded-xl bg-white border border-slate-300 px-3 py-2 text-xs text-slate-900"
                  />
                </div>
                <div className="sm:col-span-3">
                  <label className="block text-[11px] text-slate-500 mb-1">Heater hrs / day</label>
                  <input
                    type="number"
                    step={0.5}
                    min={0}
                    max={14}
                    value={rm.heater_hours}
                    onChange={(e) => {
                      const hrs = Number(e.target.value)
                      const next = [...roommates]
                      next[idx] = {
                        ...next[idx],
                        heater_hours: hrs,
                        heater_watts: hrs > 0 && next[idx].heater_watts === 0 ? 1500 : next[idx].heater_watts,
                      }
                      onChangeRoommates(next)
                    }}
                    className="w-full rounded-xl bg-white border border-slate-300 px-3 py-2 text-xs text-slate-900"
                  />
                </div>
                <div className="sm:col-span-3">
                  <label className="block text-[11px] text-slate-500 mb-1">Heater size</label>
                  <select
                    value={rm.heater_watts}
                    onChange={(e) => {
                      const next = [...roommates]
                      next[idx] = { ...next[idx], heater_watts: Number(e.target.value) }
                      onChangeRoommates(next)
                    }}
                    className="w-full rounded-xl bg-white border border-slate-300 px-2.5 py-2 text-xs text-slate-900"
                  >
                    <option value={0}>No heater (0W)</option>
                    <option value={1000}>Small (1000W)</option>
                    <option value={1500}>Medium (1500W)</option>
                    <option value={2000}>Large (2000W)</option>
                  </select>
                </div>
                <div className="sm:col-span-1 flex justify-end sm:pt-4">
                  <button
                    type="button"
                    aria-label={`Remove ${rm.name}`}
                    disabled={roommates.length <= 1}
                    onClick={() => handleRemoveFlatmate(idx)}
                    className="p-2 rounded-xl text-slate-400 hover:text-red-600 hover:bg-red-50 cursor-pointer disabled:opacity-30"
                  >
                    <Trash2 className="h-4 w-4" />
                  </button>
                </div>
              </div>
            ))}
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            <button
              type="button"
              disabled={loading}
              onClick={() => void onRecalculateSplit()}
              className="px-5 py-2.5 rounded-xl bg-green-700 hover:bg-green-800 text-white text-xs font-semibold cursor-pointer transition disabled:opacity-50"
            >
              {loading ? 'Calculating...' : 'Calculate fair split'}
            </button>
            {flatmateSplit && (
              <button
                type="button"
                onClick={() => void handleCopyWhatsApp()}
                className="inline-flex items-center gap-1.5 px-4 py-2.5 rounded-xl bg-green-50 hover:bg-green-100 text-green-800 border border-green-200 text-xs font-semibold cursor-pointer transition"
              >
                {copiedSplit ? <Check className="h-3.5 w-3.5 text-green-700" /> : <Copy className="h-3.5 w-3.5" />}
                <span>{copiedSplit ? 'Copied for WhatsApp!' : 'Copy WhatsApp summary'}</span>
              </button>
            )}
          </div>

          {flatmateSplit ? (
            <div className="space-y-3 pt-2 border-t border-slate-100">
              <div className="overflow-x-auto">
                <table className="w-full text-xs text-left">
                  <thead>
                    <tr className="text-slate-500 border-b border-slate-200">
                      <th className="py-2 pr-3 font-medium">Person</th>
                      <th className="py-2 pr-3 font-medium">Daily heater use</th>
                      <th className="py-2 pr-3 font-medium">Equal split</th>
                      <th className="py-2 pr-3 font-medium">Fair share</th>
                      <th className="py-2 font-medium">Difference</th>
                    </tr>
                  </thead>
                  <tbody>
                    {flatmateSplit.members.map((m) => (
                      <tr key={m.name} className="border-b border-slate-100">
                        <td className="py-2.5 pr-3 font-semibold text-slate-900">{m.name}</td>
                        <td className="py-2.5 pr-3 text-slate-600">
                          {m.heater_hours > 0 ? `${m.heater_hours}h (${m.heater_watts ?? 0}W)` : 'No heater'}
                        </td>
                        <td className="py-2.5 pr-3 text-slate-500">₹{m.naive_equal_inr.toFixed(0)}</td>
                        <td className="py-2.5 pr-3 font-bold text-slate-900">₹{m.fair_total_inr.toFixed(0)}</td>
                        <td
                          className={`py-2.5 font-medium ${
                            m.difference_inr > 0 ? 'text-amber-700' : 'text-green-700'
                          }`}
                        >
                          {m.difference_inr > 0
                            ? `+₹${m.difference_inr.toFixed(0)} for heater use`
                            : `Saves ₹${Math.abs(m.difference_inr).toFixed(0)}`}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              {flatmateSplit.allocation_method && (
                <div className="rounded-2xl bg-[#f4f8f4] border border-green-100 p-3 text-xs text-slate-600 leading-relaxed">
                  <strong className="text-slate-800">How we split this:</strong> {flatmateSplit.allocation_method}
                </div>
              )}
            </div>
          ) : (
            <p className="text-xs text-slate-500">
              Add your latest meter reading to calculate each flatmate&apos;s fair share.
            </p>
          )}
        </div>
      )}
    </section>
  )
}
