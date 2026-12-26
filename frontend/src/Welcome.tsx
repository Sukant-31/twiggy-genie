import { useEffect, useState, type FormEvent } from 'react'
import { call, setToken } from './api'
import { ProfileForm, type ProfileFields } from './ProfileForm'

type Mode = 'guest' | 'signup' | 'login'
const TABS: [Mode, string][] = [['guest', 'Try as guest'], ['signup', 'Sign up'], ['login', 'Log in']]

export function Welcome({ onDone }: { onDone: () => void }) {
  const [mode, setMode] = useState<Mode>('guest')
  const [cities, setCities] = useState<string[]>([])
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')

  useEffect(() => {
    call<string[]>('GET', '/cities').then(setCities, (e: Error) => setError(e.message))
  }, [])

  async function enter(path: string, body: object) {
    setError('')
    try {
      setToken((await call<{ token: string }>('POST', path, body)).token)
      onDone()
    } catch (e) {
      setError((e as Error).message)
    }
  }
  const submitProfile = (profile: ProfileFields) =>
    mode === 'guest'
      ? enter('/eval/token', profile)
      : enter('/auth/signup', { ...profile, email, password })
  function login(event: FormEvent) {
    event.preventDefault()
    void enter('/auth/login', { email, password })
  }

  const credentials = (
    <div className="row">
      <label>
        Email
        <input type="email" required form="login" autoComplete="email" value={email}
          onChange={(e) => setEmail(e.target.value)} />
      </label>
      <label>
        Password
        <input type="password" required form="login" minLength={mode === 'signup' ? 8 : undefined} value={password}
          autoComplete={mode === 'signup' ? 'new-password' : 'current-password'}
          onChange={(e) => setPassword(e.target.value)} />
      </label>
    </div>
  )

  return (
    <main className="welcome">
      <header>
        <p className="wordmark">Twiggy</p>
        <h1>Say what you feel like eating. Genie gets it to your door.</h1>
        <p>“Something spicy under ₹300, in 30 minutes, no peanuts.” That is a full order here.</p>
      </header>
      <section className="card">
        <div className="tabs" role="tablist">
          {TABS.map(([value, label]) => (
            <button key={value} role="tab" aria-selected={mode === value}
              onClick={() => { setMode(value); setError('') }}>
              {label}
            </button>
          ))}
        </div>
        {mode === 'login' ? (
          <form id="login" onSubmit={login} className="form">
            {credentials}
            {error && <p className="error" role="alert">{error}</p>}
            <button className="primary">Log in</button>
          </form>
        ) : (
          <>
            {mode === 'signup' && <form id="login" className="form" onSubmit={(e) => e.preventDefault()}>{credentials}</form>}
            {cities.length > 0 ? (
              <ProfileForm cities={cities} error={error} onSubmit={submitProfile}
                submitLabel={mode === 'guest' ? 'Start ordering' : 'Create account'} />
            ) : (
              <p className={error ? 'error' : ''}>{error || 'Waking up the kitchen…'}</p>
            )}
          </>
        )}
      </section>
    </main>
  )
}
