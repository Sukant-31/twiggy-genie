export interface ToolStep {
  id: string
  name: string
  args: Record<string, unknown>
  ok?: boolean
  result?: unknown
  ms?: number
}

const NAMES: Record<string, string> = {
  search_restaurants: 'Searched dishes',
  get_menu: 'Read the menu',
  add_to_cart: 'Added to cart',
  update_cart_item: 'Changed the cart',
  view_cart: 'Checked the cart',
  preview_order: 'Prepared a preview',
  place_order: 'Placed the order',
  track_order: 'Checked the order',
  cancel_order: 'Cancelled the order',
  get_order_history: 'Looked at past orders',
  add_dietary_restrictions: 'Saved to your profile',
}

/** One readable line about what came back. */
function outcome(step: ToolStep): string {
  if (step.ok === undefined) return 'working…'
  if (!step.ok) return `refused: ${String(step.result).split(':')[0].toLowerCase().replaceAll('_', ' ')}`
  const r = step.result as Record<string, never>
  switch (step.name) {
    case 'search_restaurants':
      return `${r.total_matching_dishes} matches` + (r.hidden_for_safety ? `, ${r.hidden_for_safety} hidden for safety` : '')
    case 'get_menu':
      return `${(r.dishes as unknown[]).length} dishes you can have`
    case 'add_to_cart':
    case 'update_cart_item':
    case 'view_cart':
      return `total ₹${r.total}`
    case 'place_order':
    case 'track_order':
    case 'cancel_order':
      return String(r.status).toLowerCase().replaceAll('_', ' ')
    default:
      return 'done'
  }
}

export function Trace({ steps }: { steps: ToolStep[] }) {
  return (
    <ul className="trace">
      {steps.map((step) => (
        <li key={step.id} className={step.ok === false ? 'refused' : ''}>
          <details>
            <summary>
              <span>{NAMES[step.name] ?? step.name}</span>
              <span className="outcome">{outcome(step)}</span>
              {step.ms !== undefined && <span className="ms">{step.ms} ms</span>}
            </summary>
            <pre>{`${step.name}(${JSON.stringify(step.args)})\n\n${
              typeof step.result === 'string' ? step.result : JSON.stringify(step.result, null, 2)
            }`}</pre>
          </details>
        </li>
      ))}
    </ul>
  )
}
