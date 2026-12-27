import { useCallback, useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { ApiError, call, getToken, setToken, stream, type Cart, type Order, type Preview, type Profile } from './api'
import { Connect } from './Connect'
import { ProfileForm, type ProfileFields } from './ProfileForm'
import { Lines, Ticket } from './Ticket'
import { Trace, type ToolStep } from './Trace'
import { MAX_SECONDS, canListen, speak, useListening } from './voice'
import { Welcome } from './Welcome'

type Item =
  | { kind: 'user'; text: string }
  | { kind: 'genie'; id: number; text: string; steps: ToolStep[]; preview?: Preview; error?: string }
  | { kind: 'status'; text: string }
type GenieItem = Extract<Item, { kind: 'genie' }>

const STATUS_TEXT: Record<Order['status'], string> = {
  PLACED: 'Order placed. Waiting for the restaurant.',
  ACCEPTED: 'The restaurant has accepted your order.',
  PREPARING: 'Your food is being cooked.',
  OUT_FOR_DELIVERY: 'Your food is on the way.',
  DELIVERED: 'Delivered. Enjoy your meal!',
  CANCELLED: 'Your order was cancelled.',
}

export default function App() {
  const [signedIn, setSignedIn] = useState(Boolean(getToken()))
  if (!signedIn) return <Welcome onDone={() => setSignedIn(true)} />
  return <Genie onLeave={() => { setToken(null); setSignedIn(false) }} />
}

function Dialog({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    ref.current?.showModal()
  }, [])
  return (
    <dialog ref={ref} onClose={onClose}>
      <header>
        <h2>{title}</h2>
        <button className="quiet" onClick={() => ref.current?.close()}>Close</button>
      </header>
      {children}
    </dialog>
  )
}

function Genie({ onLeave }: { onLeave: () => void }) {
  const [profile, setProfile] = useState<Profile | null>(null)
  const [cities, setCities] = useState<string[]>([])
  const [ideas, setIdeas] = useState<string[]>([])
  const [items, setItems] = useState<Item[]>([])
  const [cart, setCart] = useState<Cart | null>(null)
  const [order, setOrder] = useState<Order | null>(null)
  const [draft, setDraft] = useState('')
  const [busy, setBusy] = useState(false)
  const [voiceOn, setVoiceOn] = useState(false)
  const [dialog, setDialog] = useState<'profile' | 'connect' | null>(null)
  const [problem, setProblem] = useState('')
  const conversation = useRef<string | null>(null)
  const end = useRef<HTMLDivElement>(null)

  const load = useCallback(async () => {
    try {
      const [me, currentCart, suggestions, history, allCities] = await Promise.all([
        call<Profile>('GET', '/me'),
        call<Cart>('GET', '/cart'),
        call<string[]>('GET', '/suggestions'),
        call<{ orders: Order[] }>('GET', '/orders'),
        call<string[]>('GET', '/cities'),
      ])
      setProfile(me)
      setCart(currentCart)
      setIdeas(suggestions)
      setCities(allCities)
      const latest = history.orders[0]
      if (latest && !['DELIVERED', 'CANCELLED'].includes(latest.status)) setOrder(latest)
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) onLeave()
      else setProblem((e as Error).message)
    }
  }, [onLeave])
  // oxlint-disable-next-line react/set-state-in-effect -- load only sets state after its requests finish
  useEffect(() => void load(), [load])

  // Live tracking: the server pushes each new status, and it shows up in the chat.
  const orderId = order?.order_id
  useEffect(() => {
    if (!orderId) return
    const abort = new AbortController()
    void (async () => {
      let first = true
      try {
        for await (const event of stream('GET', `/orders/${orderId}/events`, undefined, abort.signal)) {
          if (event.type !== 'order_status') continue
          setOrder(event.order)
          if (!first) setItems((all) => [...all, { kind: 'status', text: STATUS_TEXT[event.order.status] }])
          first = false
        }
      } catch {
        // Closed on purpose, or the network dropped. The next page load picks the order up again.
      }
    })()
    return () => abort.abort()
  }, [orderId])

  useEffect(() => {
    // Braces matter: newer browsers return a promise here, and React would treat it as a cleanup function.
    void end.current?.scrollIntoView({ behavior: 'smooth', block: 'end' })
  }, [items])

  async function send(text: string) {
    const message = text.trim()
    if (!message || busy) return
    setBusy(true)
    setDraft('')
    const blank: GenieItem = { kind: 'genie', id: Date.now(), text: '', steps: [] }
    let reply = blank
    setItems((all) => [...all, { kind: 'user', text: message }, blank])
    // Status messages can arrive while Genie is talking, so find this reply by id.
    const patch = (change: Partial<GenieItem>) => {
      const next = { ...reply, ...change }
      reply = next
      setItems((all) => all.map((item) => (item.kind === 'genie' && item.id === next.id ? next : item)))
    }
    try {
      conversation.current ??= (await call<{ conversation_id: string }>('POST', '/conversations')).conversation_id
      const body = { conversation_id: conversation.current, message }
      for await (const event of stream('POST', '/chat', body)) {
        if (event.type === 'text') patch({ text: reply.text + event.text })
        else if (event.type === 'tool') patch({ steps: [...reply.steps, event] })
        else if (event.type === 'tool_result') {
          patch({ steps: reply.steps.map((s) => (s.id === event.id ? { ...s, ...event } : s)) })
        } else if (event.type === 'cart') setCart(event.cart)
        else if (event.type === 'preview') {
          setCart(event.preview.cart)
          patch({ preview: event.preview })
        } else if (event.type === 'order') {
          setOrder(event.order)
          if (event.action === 'place_order') setCart(await call<Cart>('GET', '/cart'))
        } else if (event.type === 'error') patch({ error: event.message })
      }
      if (voiceOn) speak(reply.text)
      if (reply.steps.some((s) => s.name === 'add_dietary_restrictions')) setProfile(await call('GET', '/me'))
    } catch (e) {
      patch({ error: (e as Error).message })
    }
    setBusy(false)
  }

  // A transcript is sent exactly like typed text, so a spoken "yes" follows the same rules as a typed one.
  const { state: listenState, toggle } = useListening((text, final) => {
    setProblem('')
    setDraft(text)
    if (final) {
      setVoiceOn(true)
      void send(text)
    }
  }, setProblem)
  const listening = listenState === 'listening'

  async function attempt(action: () => Promise<void>) {
    setProblem('')
    try {
      await action()
    } catch (e) {
      setProblem((e as Error).message)
    }
  }
  const setQuantity = (dish_id: string, quantity: number) =>
    attempt(async () => setCart(await call<Cart>('PUT', '/cart/items', { dish_id, quantity })))
  const cancel = (id: string) => attempt(async () => setOrder(await call<Order>('POST', `/orders/${id}/cancel`)))
  const saveProfile = (fields: ProfileFields) =>
    attempt(async () => {
      setProfile(await call<Profile>('PUT', '/me', fields))
      setCart(await call<Cart>('GET', '/cart'))
      setDialog(null)
    })

  function submit(event: FormEvent) {
    event.preventDefault()
    void send(draft)
  }

  const lastPreview = items.findLast((i) => i.kind === 'genie' && (i.preview || i.steps.some((s) => s.name === 'place_order')))

  return (
    <div className="app">
      <header className="bar">
        <p className="wordmark">Twiggy</p>
        {profile && (
          <button className="who" onClick={() => { setProblem(''); setDialog('profile') }}>
            {profile.city} · {profile.diet}
            {profile.allergens.length > 0 && ` · no ${profile.allergens.join(', ').replaceAll('_', ' ')}`}
          </button>
        )}
        <span className="spacer" />
        <button className="quiet" aria-pressed={voiceOn}
          onClick={() => { if (voiceOn) window.speechSynthesis?.cancel(); setVoiceOn(!voiceOn) }}>
          Read aloud: {voiceOn ? 'on' : 'off'}
        </button>
        <button className="quiet" onClick={() => setDialog('connect')}>Connect an assistant</button>
        <button className="quiet" onClick={onLeave}>Log out</button>
      </header>

      <main className="chat">
        <div className="messages" aria-live="polite">
          {items.length === 0 && (
            <div className="opening">
              <h1>What are you hungry for?</h1>
              <p>Say it any way you like, in English or Hinglish. Genie checks every dish against your diet and allergens.</p>
              <div className="chips">
                {ideas.map((idea) => (
                  <button key={idea} className="chip" onClick={() => send(idea)}>{idea}</button>
                ))}
              </div>
            </div>
          )}
          {items.map((item, i) => {
            if (item.kind === 'user') return <p key={i} className="user">{item.text}</p>
            if (item.kind === 'status') return <p key={i} className="status">{item.text}</p>
            const waiting = busy && i === items.findLastIndex((x) => x.kind === 'genie')
            return (
              <div key={i} className="genie">
                {item.steps.length > 0 && <Trace steps={item.steps} />}
                {item.text && <p>{item.text.trim()}</p>}
                {waiting && !item.text && <p className="thinking">Genie is on it…</p>}
                {item.preview && (
                  <div className="preview">
                    <h3>{item.preview.cart.restaurant_name}</h3>
                    <Lines cart={item.preview.cart} />
                    <p className="preview-total">
                      <span>₹{item.preview.cart.total}</span>
                      <span>{item.preview.cart.eta_minutes} min to {item.preview.deliver_to}</span>
                    </p>
                    {item.preview.warnings.map((w) => <p key={w} className="note">{w}</p>)}
                    {item === lastPreview && !busy && (
                      <button className="primary" onClick={() => send('yes')}>Yes, place order</button>
                    )}
                  </div>
                )}
                {item.error && <p className="error" role="alert">{item.error}</p>}
              </div>
            )
          })}
          <div ref={end} />
        </div>
        {problem && !dialog && <p className="error" role="alert">{problem}</p>}
        <form className="composer" onSubmit={submit}>
          <input value={draft} maxLength={1000} aria-label="Message Genie"
            placeholder={listening ? `Listening… (up to ${MAX_SECONDS} s, press Stop when done)`
              : listenState === 'transcribing' ? 'Turning your voice into text…' : 'Something spicy under ₹300, no peanuts'}
            onChange={(e) => setDraft(e.target.value)} />
          {canListen && (
            <button type="button" className="quiet" aria-pressed={listening} onClick={toggle}
              disabled={busy || listenState === 'transcribing'}>
              {listening ? 'Stop' : 'Speak'}
            </button>
          )}
          <button className="primary" disabled={busy || !draft.trim()}>Send</button>
        </form>
      </main>

      <Ticket cart={cart} order={order} busy={busy} onSetQuantity={setQuantity} onCancel={cancel} />

      {dialog === 'profile' && profile && (
        <Dialog title="Your profile" onClose={() => setDialog(null)}>
          <ProfileForm cities={cities} initial={profile} submitLabel="Save" error={problem} onSubmit={saveProfile} />
        </Dialog>
      )}
      {dialog === 'connect' && (
        <Dialog title="Connect an assistant" onClose={() => setDialog(null)}>
          <Connect />
        </Dialog>
      )}
    </div>
  )
}
