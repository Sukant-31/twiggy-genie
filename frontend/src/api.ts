// Types and calls for the Twiggy API. The token is kept in localStorage and sent as a bearer header.

export type Diet = 'veg' | 'jain' | 'eggetarian' | 'nonveg'
export type Status = 'PLACED' | 'ACCEPTED' | 'PREPARING' | 'OUT_FOR_DELIVERY' | 'DELIVERED' | 'CANCELLED'

export interface Profile {
  name: string
  email: string | null
  address: string
  city: string
  diet: Diet
  allergens: string[]
  budget: number
}
export interface CartLine {
  dish_id: string
  name: string
  quantity: number
  unit_price: number
  line_total: number
  diet: 'veg' | 'egg' | 'nonveg'
  spice_level: number
}
export interface Cart {
  restaurant_name: string | null
  items: CartLine[]
  total: number
  eta_minutes: number | null
  budget: number
  over_budget: boolean
}
export interface Preview {
  confirmation_id: string
  cart: Cart
  deliver_to: string
  warnings: string[]
}
export interface Order {
  order_id: string
  restaurant_name: string
  items: { dish_id: string; name: string; quantity: number; unit_price: number }[]
  total: number
  status: Status
  eta_minutes: number
  can_cancel: boolean
}
export type ChatEvent =
  | { type: 'text'; text: string }
  | { type: 'tool'; id: string; name: string; args: Record<string, unknown> }
  | { type: 'tool_result'; id: string; name: string; ok: boolean; result: unknown; ms: number }
  | { type: 'cart'; cart: Cart }
  | { type: 'preview'; preview: Preview }
  | { type: 'order'; order: Order; action: string }
  | { type: 'order_status'; order: Order }
  | { type: 'error'; message: string }
  | { type: 'done'; seconds: number; tool_calls: number; model: string }

let token: string | null = null
try {
  token = localStorage.getItem('twiggy_token')
} catch {
  // Storage can be blocked. The session then lasts until the page is closed.
}

export const getToken = () => token
export function setToken(value: string | null) {
  token = value
  try {
    if (value) localStorage.setItem('twiggy_token', value)
    else localStorage.removeItem('twiggy_token')
  } catch {
    // See above.
  }
}

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

async function request(method: string, path: string, body?: unknown, signal?: AbortSignal): Promise<Response> {
  const response = await fetch(`/api${path}`, {
    method,
    signal,
    headers: {
      ...(body ? { 'Content-Type': 'application/json' } : {}),
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: body ? JSON.stringify(body) : undefined,
  })
  if (!response.ok) {
    const data = await response.json().catch(() => null)
    const detail = Array.isArray(data?.detail)
      ? data.detail.map((d: { loc: string[]; msg: string }) => `${d.loc.at(-1)}: ${d.msg}`).join('. ')
      : data?.detail
    throw new ApiError(response.status, detail ?? 'Twiggy did not answer. Try again.')
  }
  return response
}

/** Speech to text on the server, for browsers without their own. Sends the raw recording; gets back the words. */
export async function transcribe(audio: Blob): Promise<string> {
  const response = await fetch('/api/transcribe', {
    method: 'POST',
    headers: { 'Content-Type': audio.type || 'audio/webm', ...(token ? { Authorization: `Bearer ${token}` } : {}) },
    body: audio,
  })
  const data = await response.json().catch(() => null)
  if (!response.ok) throw new ApiError(response.status, data?.detail ?? 'Voice input did not work. Type your message.')
  return data.text
}

export async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
  return (await request(method, path, body)).json()
}

/** Reads server-sent events with fetch, because EventSource can't send an Authorization header. */
export async function* stream(
  method: string,
  path: string,
  body?: unknown,
  signal?: AbortSignal,
): AsyncGenerator<ChatEvent> {
  const response = await request(method, path, body, signal)
  const reader = response.body!.pipeThrough(new TextDecoderStream()).getReader()
  let buffer = ''
  for (;;) {
    const { value, done } = await reader.read()
    if (done) return
    buffer += value
    const events = buffer.split('\n\n')
    buffer = events.pop()!
    for (const event of events) yield JSON.parse(event.slice('data: '.length))
  }
}
