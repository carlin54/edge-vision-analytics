import { formatNumber } from '@/lib/analytics'

export interface BarItem {
  key: string
  label: string
  value: number
  color: string
  detail?: string
}

/**
 * Horizontal bars with the label and value as text (never colour-only).
 * Bars are 12px thick with a 4px rounded end, anchored at the baseline.
 */
export default function BarList({ items, testId }: { items: BarItem[]; testId?: string }) {
  const max = Math.max(1, ...items.map((i) => i.value))
  if (!items.length) return <p className="text-sm text-gray-600">No detections in this window.</p>
  return (
    <ul className="space-y-3" data-testid={testId}>
      {items.map((item) => (
        <li key={item.key} title={item.detail} data-key={item.key}>
          <div className="flex justify-between text-sm mb-1">
            <span className="text-gray-900">{item.label}</span>
            <span className="font-semibold tabular-nums text-gray-900">{formatNumber(item.value)}</span>
          </div>
          <div className="h-3 bg-gray-100 rounded-r">
            <div
              className="h-3 rounded-r"
              style={{ width: `${(item.value / max) * 100}%`, background: item.color, minWidth: item.value ? 4 : 0 }}
            />
          </div>
          {item.detail && <div className="text-xs text-gray-600 mt-0.5">{item.detail}</div>}
        </li>
      ))}
    </ul>
  )
}
