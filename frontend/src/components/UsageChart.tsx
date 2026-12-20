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
import type { AnalyzeResponse } from '../types'

interface UsageTooltipProps {
  active?: boolean
  payload?: Array<{
    payload?: AnalyzeResponse['projection']['series'][number]
  }>
  daysElapsed: number
  unitsUsedSoFar: number
}

function SimpleUsageTooltip({ active, payload, daysElapsed, unitsUsedSoFar }: UsageTooltipProps) {
  if (!active || !payload || payload.length === 0) return null
  const pt = payload[0]?.payload
  if (!pt) return null

  const isActualDay = pt.day <= daysElapsed
  return (
    <div className="rounded-xl border border-slate-200 bg-white px-3.5 py-2.5 text-xs shadow-lg space-y-1.5 text-slate-800">
      <div className="font-semibold text-slate-900 flex items-center justify-between gap-4 border-b border-slate-100 pb-1">
        <span>Day {pt.day}</span>
        <span
          className={`text-[10px] font-medium px-2 py-0.5 rounded-full ${
            isActualDay ? 'bg-emerald-50 text-emerald-700' : 'bg-amber-50 text-amber-700'
          }`}
        >
          {pt.day === 0
            ? 'Cycle start'
            : pt.day === daysElapsed
            ? 'Today (latest reading)'
            : isActualDay
            ? 'Measured'
            : 'Expected'}
        </span>
      </div>

      {pt.actual_kwh !== null && (
        <div className="flex justify-between gap-4 text-emerald-800">
          <span>Used so far:</span>
          <span className="font-semibold">
            {pt.day === daysElapsed ? `${unitsUsedSoFar} units` : `${pt.actual_kwh} units`}
          </span>
        </div>
      )}

      {pt.predicted_kwh !== null && (
        <div className="flex justify-between gap-4 text-amber-700">
          <span>Expected total:</span>
          <span className="font-semibold">{pt.predicted_kwh} units</span>
        </div>
      )}

      {pt.optimized_predicted_kwh !== null && (
        <div className="flex justify-between gap-4 text-emerald-600">
          <span>With your savings plan:</span>
          <span className="font-semibold">{pt.optimized_predicted_kwh} units</span>
        </div>
      )}

      <div className="flex justify-between gap-4 text-slate-500 pt-1 border-t border-slate-100">
        <span>Last month&apos;s pace:</span>
        <span>{pt.baseline_kwh} units</span>
      </div>
    </div>
  )
}

interface UsageChartProps {
  projection: AnalyzeResponse['projection']
  unitsUsedSoFar: number
  isOverLimit: boolean
  showSavingsLine?: boolean
}

export function UsageChart({
  projection,
  unitsUsedSoFar,
  isOverLimit,
  showSavingsLine = true,
}: UsageChartProps) {
  const expectedStroke = isOverLimit ? '#dc2626' : '#d97706'

  return (
    <div className="space-y-3">
      <div className="h-64 sm:h-72 w-full">
        <ResponsiveContainer width="100%" height="100%">
          <AreaChart data={projection.series} margin={{ top: 18, right: 14, left: 0, bottom: 2 }}>
            <defs>
              <linearGradient id="bgActualGrad" x1="0" y1="0" x2="0" y2="1">
                <stop offset="5%" stopColor="#15803d" stopOpacity={0.22} />
                <stop offset="95%" stopColor="#15803d" stopOpacity={0.02} />
              </linearGradient>
              <linearGradient id="bgExpectedGrad" x1="0" y1="0" x2="0" y2="1">
                <stop offset="5%" stopColor={expectedStroke} stopOpacity={0.14} />
                <stop offset="95%" stopColor={expectedStroke} stopOpacity={0.0} />
              </linearGradient>
            </defs>
            <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" vertical={false} />
            <XAxis
              dataKey="day"
              stroke="#64748b"
              fontSize={11}
              tickLine={false}
              minTickGap={18}
              tickFormatter={(v) => `Day ${v}`}
            />
            <YAxis
              stroke="#64748b"
              fontSize={11}
              tickLine={false}
              axisLine={false}
              width={48}
              tickFormatter={(v) => `${v}u`}
            />
            <Tooltip
              content={
                <SimpleUsageTooltip
                  daysElapsed={projection.days_elapsed}
                  unitsUsedSoFar={unitsUsedSoFar}
                />
              }
            />
            <ReferenceLine
              y={projection.cliff_limit_units}
              stroke="#dc2626"
              strokeOpacity={0.55}
              strokeDasharray="6 4"
              label={{
                value: `Higher-rate limit (${projection.cliff_limit_units} units)`,
                fill: '#b91c1c',
                fontSize: 11,
                position: 'insideBottomLeft',
              }}
            />
            <ReferenceLine
              x={projection.days_elapsed}
              stroke="#15803d"
              strokeDasharray="4 4"
              strokeWidth={1.5}
              label={{
                value: 'Today',
                fill: '#166534',
                fontSize: 11,
                fontWeight: 600,
                position: projection.days_elapsed > projection.cycle_days - 5 ? 'insideTopLeft' : 'insideTopRight',
              }}
            />
            <Area
              type="monotone"
              dataKey="baseline_kwh"
              name="Last month"
              stroke="#94a3b8"
              strokeWidth={1.5}
              strokeDasharray="3 4"
              fill="transparent"
              dot={false}
            />
            <Area
              type="linear"
              dataKey="actual_kwh"
              name="Used so far"
              stroke="#15803d"
              strokeWidth={3}
              connectNulls
              fill="url(#bgActualGrad)"
              dot={{ r: 4, fill: '#15803d', stroke: '#ffffff', strokeWidth: 2 }}
              activeDot={{ r: 5, fill: '#16a34a', stroke: '#ffffff', strokeWidth: 2 }}
            />
            <Area
              type="monotone"
              dataKey="predicted_kwh"
              name="Expected by month-end"
              stroke={expectedStroke}
              strokeWidth={2.5}
              strokeDasharray="6 4"
              fill="url(#bgExpectedGrad)"
              dot={false}
              activeDot={{ r: 4, fill: expectedStroke }}
            />
            {showSavingsLine && (
              <Area
                type="monotone"
                dataKey="optimized_predicted_kwh"
                name="With suggested savings"
                stroke="#22c55e"
                strokeWidth={2}
                strokeDasharray="4 4"
                fill="transparent"
                dot={false}
                activeDot={{ r: 4, fill: '#22c55e' }}
              />
            )}
          </AreaChart>
        </ResponsiveContainer>
      </div>

      {/* Plain-English Legend */}
      <div className="flex flex-wrap items-center gap-x-5 gap-y-2 text-xs text-slate-600 pt-1">
        <span className="inline-flex items-center gap-2">
          <span className="inline-block w-4 h-0.5 bg-green-700 rounded-full" />
          Electricity used so far (Day 0–{projection.days_elapsed})
        </span>
        <span className="inline-flex items-center gap-2">
          <span
            className={`inline-block w-4 border-t-2 border-dashed ${
              isOverLimit ? 'border-red-600' : 'border-amber-600'
            }`}
          />
          Expected by end of month
        </span>
        {showSavingsLine && (
          <span className="inline-flex items-center gap-2">
            <span className="inline-block w-4 border-t-2 border-dashed border-green-500" />
            With suggested savings
          </span>
        )}
        <span className="inline-flex items-center gap-2 text-green-800 font-medium">
          <span className="inline-block h-3 w-0 border-l-2 border-dashed border-green-700" />
          Today (Day {projection.days_elapsed})
        </span>
        <span className="inline-flex items-center gap-2 text-slate-500">
          <span className="inline-block w-4 border-t border-dotted border-slate-400" />
          Last month
        </span>
      </div>
    </div>
  )
}
