import { useCallback, useEffect, useRef, useState } from 'react'

// The Web Speech API is not in TypeScript's DOM types yet. This is the part used here.
interface Recognition {
  lang: string
  interimResults: boolean
  onresult: (event: { results: ArrayLike<ArrayLike<{ transcript: string }> & { isFinal: boolean }> }) => void
  onend: () => void
  start(): void
  stop(): void
}
const speechWindow = window as unknown as Record<string, (new () => Recognition) | undefined>
const RecognitionClass = speechWindow.SpeechRecognition ?? speechWindow.webkitSpeechRecognition

export const canListen = Boolean(RecognitionClass)

/** Speech in. `onText` gets the running transcript, and `final` is true when the user has stopped. */
export function useListening(onText: (text: string, final: boolean) => void) {
  const [listening, setListening] = useState(false)
  const recognition = useRef<Recognition | null>(null)
  const callback = useRef(onText)
  useEffect(() => {
    callback.current = onText
  }, [onText])
  useEffect(() => () => recognition.current?.stop(), [])

  const toggle = useCallback(() => {
    if (recognition.current) {
      recognition.current.stop()
      return
    }
    if (!RecognitionClass) return
    window.speechSynthesis?.cancel()
    const r = new RecognitionClass()
    r.lang = 'en-IN' // understands Indian English and most Hinglish
    r.interimResults = true
    r.onresult = ({ results }) => {
      const all = Array.from(results)
      callback.current(all.map((x) => x[0].transcript).join(''), all.every((x) => x.isFinal))
    }
    r.onend = () => {
      recognition.current = null
      setListening(false)
    }
    recognition.current = r
    r.start()
    setListening(true)
  }, [])
  return { listening, toggle }
}

/** Speech out. Picks a Hindi voice when the reply is in Devanagari. */
export function speak(text: string) {
  if (!('speechSynthesis' in window) || !text.trim()) return
  const utterance = new SpeechSynthesisUtterance(text)
  utterance.lang = /[\u0900-\u097f]/.test(text) ? 'hi-IN' : 'en-IN'
  window.speechSynthesis.cancel()
  window.speechSynthesis.speak(utterance)
}
