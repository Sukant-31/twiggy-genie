import type { Cart, Order, Status } from './api'

const STAGES: [Status, string][] = [
  ['PLACED', 'Placed'],
  ['ACCEPTED', 'Accepted'],
  ['PREPARING', 'Cooking'],
  ['OUT_FOR_DELIVERY', 'On the way'],
  ['DELIVERED', 'Delivered'],
]

export function DietMark({ diet }: { diet: 'veg' | 'egg' | 'nonveg' }) {
  const label = { veg: 'Vegetarian', egg: 'Contains egg', nonveg: 'Non-vegetarian' }[diet]
  return <span className={`diet-mark ${diet}`} role="img" aria-label={label} title={label} />
}

export function Lines({ cart }: { cart: Cart }) {
  return (
    <ul className="lines">
      {cart.items.map((line) => (
        <li key={line.dish_id}>
          <span className="qty">{line.quantity}×</span>
          <DietMark diet={line.diet} />
          <span className="dish">{line.name}</span>
          <span className="price">₹{line.line_total}</span>
        </li>
      ))}
    </ul>
  )
}

export function Progress({ order }: { order: Order }) {
  if (order.status === 'CANCELLED') return <p className="cancelled">Order cancelled</p>
  const reached = STAGES.findIndex(([status]) => status === order.status)
  return (
    <ol className="progress">
      {STAGES.map(([status, label], i) => (
        <li key={status} className={i <= reached ? 'reached' : ''} aria-current={i === reached ? 'step' : undefined}>
          {label}
        </li>
      ))}
    </ol>
  )
}

/** The live cart, drawn like a kitchen order ticket. */
export function Ticket(props: {
  cart: Cart | null
  order: Order | null
  busy: boolean
  onSetQuantity: (dishId: string, quantity: number) => void
  onCancel: (orderId: string) => void
}) {
  const { cart, order } = props
  const hasItems = Boolean(cart?.items.length)
  return (
    <aside className="ticket-rail" aria-label="Your order">
      <section className="ticket">
        <h2>{hasItems ? cart!.restaurant_name : 'Your cart'}</h2>
        {hasItems ? (
          <>
            <ul className="lines editable">
              {cart!.items.map((line) => (
                <li key={line.dish_id}>
                  <DietMark diet={line.diet} />
                  <span className="dish">
                    {line.name}
                    {line.spice_level >= 3 && <span className="spice">{line.spice_level >= 4 ? 'very spicy' : 'spicy'}</span>}
                  </span>
                  <span className="price">₹{line.line_total}</span>
                  <span className="stepper">
                    <button disabled={props.busy} aria-label={`One less ${line.name}`}
                      onClick={() => props.onSetQuantity(line.dish_id, line.quantity - 1)}>−</button>
                    <span>{line.quantity}</span>
                    <button disabled={props.busy || line.quantity >= 20} aria-label={`One more ${line.name}`}
                      onClick={() => props.onSetQuantity(line.dish_id, line.quantity + 1)}>+</button>
                  </span>
                </li>
              ))}
            </ul>
            <dl className="totals">
              <div><dt>Arrives in</dt><dd>{cart!.eta_minutes} min</dd></div>
              <div className="total"><dt>Total</dt><dd>₹{cart!.total}</dd></div>
            </dl>
            {cart!.over_budget && <p className="note">Above your ₹{cart!.budget} budget. Genie will ask you twice.</p>}
          </>
        ) : (
          <p className="empty">Nothing here yet. Tell Genie what you feel like and it will fill this in.</p>
        )}
      </section>
      {order && (
        <section className="ticket order">
          <h2>{order.restaurant_name}</h2>
          <p className="order-id">{order.order_id}</p>
          <Progress order={order} />
          {order.can_cancel && (
            <button className="quiet" onClick={() => props.onCancel(order.order_id)}>Cancel order</button>
          )}
        </section>
      )}
    </aside>
  )
}
