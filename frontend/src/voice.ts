import { useCallback, useEffect, useRef, useState } from 'react'

import { transcribe } from './api'

// The Web Speech API is not in TypeScript's DOM types yet. This is the part used here.
interface Recognition {
  lang: string
  interimResults: boolean
  onresult: (event: { results: ArrayLike<ArrayLike<{ transcript: string }> & { isFinal: boolean }> }) => void
  onerror: (event: { error: string }) => void
  onend: () => void
  start(): void
  stop(): void
}
const speechWindow = window as unknown as Record<string, (new () => Recognition) | undefined>
const RecognitionClass = speechWindow.SpeechRecognition ?? speechWindow.webkitSpeechRecognition

// Firefox and Zen have no speech recognition: there the browser records a clip and the server turns it into text.
const canRecord = typeof MediaRecorder !== 'undefined' && Boolean(navigator.mediaDevices?.getUserMedia)
export const canListen = Boolean(RecognitionClass) || canRecord

export const MAX_SECONDS = 30
export const MIC_BLOCKED = 'The microphone is blocked. Allow it for this site in your browser, then press Speak again.'
export const NOTHING_HEARD = "I didn't hear anything. Try again, a little closer to the mic."
const NO_MIC = 'No microphone was found.'
// Whisper turns silence into words, so a clip whose loudest moment stays below this level is not sent at all.
const QUIET = 0.01

function recordingType(): string {
  for (const type of ['audio/webm;codecs=opus', 'audio/ogg;codecs=opus', 'audio/webm', 'audio/mp4']) {
    if (MediaRecorder.isTypeSupported(type)) return type
  }
  return ''
}

export type ListenState = 'idle' | 'listening' | 'transcribing'

/**
 * Speech in. `onText` gets the running transcript, and `final` is true when the user has stopped.
 * `onProblem` gets a message for the user: mic blocked, nothing heard, or voice busy.
 */
export function useListening(onText: (text: string, final: boolean) => void, onProblem: (message: string) => void) {
  const [state, setState] = useState<ListenState>('idle')
  const stop = useRef<(() => void) | null>(null)
  const callbacks = useRef({ onText, onProblem })
  useEffect(() => {
    callbacks.current = { onText, onProblem }
  }, [onText, onProblem])
  useEffect(() => () => stop.current?.(), [])

  const startRecognition = useCallback(() => {
    const r = new RecognitionClass!()
    r.lang = 'en-IN' // understands Indian English and most Hinglish
    r.interimResults = true
    let heard = false
    r.onresult = ({ results }) => {
      heard = true
      const all = Array.from(results)
      callbacks.current.onText(all.map((x) => x[0].transcript).join(''), all.every((x) => x.isFinal))
    }
    r.onerror = ({ error }) => {
      if (error === 'not-allowed' || error === 'service-not-allowed') callbacks.current.onProblem(MIC_BLOCKED)
      else if (error === 'audio-capture') callbacks.current.onProblem(NO_MIC)
      heard = true // one message is enough
    }
    r.onend = () => {
      stop.current = null
      setState('idle')
      if (!heard) callbacks.current.onProblem(NOTHING_HEARD)
    }
    stop.current = () => r.stop()
    r.start()
    setState('listening')
  }, [])

  const startRecording = useCallback(async () => {
    let stream: MediaStream
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true })
    } catch (e) {
      const name = (e as DOMException).name
      callbacks.current.onProblem(name === 'NotFoundError' ? NO_MIC : MIC_BLOCKED)
      return
    }
    const type = recordingType()
    const recorder = new MediaRecorder(stream, { ...(type ? { mimeType: type } : {}), audioBitsPerSecond: 32000 })
    const chunks: Blob[] = []
    recorder.ondataavailable = (event) => chunks.push(event.data)
    // Track the loudest moment while recording.
    const meter = new AudioContext()
    const analyser = meter.createAnalyser()
    meter.createMediaStreamSource(stream).connect(analyser)
    const samples = new Float32Array(analyser.fftSize)
    let loudest = 0
    const listen = window.setInterval(() => {
      analyser.getFloatTimeDomainData(samples)
      loudest = Math.max(loudest, Math.sqrt(samples.reduce((sum, x) => sum + x * x, 0) / samples.length))
    }, 50)
    const limit = window.setTimeout(() => recorder.stop(), MAX_SECONDS * 1000)
    recorder.onstop = async () => {
      window.clearTimeout(limit)
      window.clearInterval(listen)
      void meter.close()
      stream.getTracks().forEach((track) => track.stop()) // turns the mic light off
      stop.current = null
      const audio = new Blob(chunks, { type: recorder.mimeType || type || 'audio/webm' })
      if (audio.size < 1000 || loudest < QUIET) {
        setState('idle')
        callbacks.current.onProblem(NOTHING_HEARD)
        return
      }
      setState('transcribing')
      try {
        const text = await transcribe(audio)
        callbacks.current.onText(text, true)
      } catch (e) {
        callbacks.current.onProblem((e as Error).message)
      }
      setState('idle')
    }
    stop.current = () => recorder.stop()
    recorder.start()
    setState('listening')
  }, [])

  const toggle = useCallback(() => {
    if (stop.current) {
      stop.current()
      return
    }
    window.speechSynthesis?.cancel()
    if (RecognitionClass) startRecognition()
    else if (canRecord) void startRecording()
  }, [startRecognition, startRecording])
  return { state, toggle }
}

/** Speech out. Picks a Hindi voice when the reply is in Devanagari. */
export function speak(text: string) {
  if (!('speechSynthesis' in window) || !text.trim()) return
  const utterance = new SpeechSynthesisUtterance(text)
  utterance.lang = /[\u0900-\u097f]/.test(text) ? 'hi-IN' : 'en-IN'
  window.speechSynthesis.cancel()
  window.speechSynthesis.speak(utterance)
}
