import { useState, type FormEvent } from 'react'
import type { Diet, Profile } from './api'

const DIETS: [Diet, string][] = [
  ['veg', 'Vegetarian'],
  ['jain', 'Jain'],
  ['eggetarian', 'Veg + egg'],
  ['nonveg', 'Everything'],
]
const ALLERGENS = ['peanut', 'tree_nut', 'dairy', 'gluten', 'egg', 'soy', 'shellfish', 'fish', 'sesame', 'mustard']

export type ProfileFields = Omit<Profile, 'email'>

/** Diet, allergens, city, budget and address. Used at sign-up, for guests and in settings. */
export function ProfileForm(props: {
  cities: string[]
  initial?: ProfileFields
  submitLabel: string
  error: string
  onSubmit: (profile: ProfileFields) => void
}) {
  const [profile, setProfile] = useState<ProfileFields>(
    props.initial ?? { name: '', address: '', city: props.cities[0] ?? '', diet: 'veg', allergens: [], budget: 500 },
  )
  const set = (change: Partial<ProfileFields>) => setProfile((p) => ({ ...p, ...change }))
  const options = [...new Set([...ALLERGENS, ...profile.allergens])]

  function submit(event: FormEvent) {
    event.preventDefault()
    props.onSubmit(profile)
  }

  return (
    <form onSubmit={submit} className="form">
      <fieldset>
        <legend>What do you eat?</legend>
        <div className="chips">
          {DIETS.map(([value, label]) => (
            <label key={value} className="chip">
              <input type="radio" name="diet" checked={profile.diet === value} onChange={() => set({ diet: value })} />
              {label}
            </label>
          ))}
        </div>
      </fieldset>
      <fieldset>
        <legend>Allergic to anything?</legend>
        <div className="chips">
          {options.map((name) => (
            <label key={name} className="chip chip-avoid">
              <input
                type="checkbox"
                checked={profile.allergens.includes(name)}
                onChange={(e) =>
                  set({
                    allergens: e.target.checked
                      ? [...profile.allergens, name]
                      : profile.allergens.filter((a) => a !== name),
                  })
                }
              />
              {name.replace('_', ' ')}
            </label>
          ))}
        </div>
      </fieldset>
      <div className="row">
        <label>
          City
          <select value={profile.city} onChange={(e) => set({ city: e.target.value })}>
            {props.cities.map((city) => (
              <option key={city}>{city}</option>
            ))}
          </select>
        </label>
        <label>
          Budget per order (₹)
          <input
            type="number"
            min={1}
            max={100000}
            required
            value={profile.budget || ''}
            onChange={(e) => set({ budget: Number(e.target.value) })}
          />
        </label>
      </div>
      <label>
        Delivery address
        <input
          value={profile.address}
          maxLength={300}
          placeholder="Flat, street, area"
          onChange={(e) => set({ address: e.target.value })}
        />
      </label>
      {props.error && <p className="error" role="alert">{props.error}</p>}
      <button className="primary">{props.submitLabel}</button>
    </form>
  )
}
