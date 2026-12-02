/** Microphone as 16 kHz mono WAV: Whisper rejects WebM/MP4 and the API has no ffmpeg. */

const SAMPLE_RATE = 16_000

/** Pause after which a long enough stretch of speech goes out as a piece. */
const PIECE_PAUSE_S = 0.5
/** Speech a piece needs before a pause cuts it; shorter pieces lose Whisper's context. */
const PIECE_MIN_S = 3
/** Past this a shorter pause cuts too, so the last piece stays short. */
const PIECE_LONG_S = 20
const PIECE_LONG_PAUSE_S = 0.25
/** Quiet after speech that ends the recording when `onEnd` is given. */
const END_PAUSE_S = 1.0
/** Kept around speech when a piece is cut out. */
const MARGIN_S = 0.3
/** Below this RMS nothing is speech, however quiet the room. */
const MIN_LEVEL = 0.01
/** Speech is this many times the room's noise floor. */
const OVER_FLOOR = 3

export interface WavRecorderOptions {
  /** A stretch of speech cut at a pause while recording goes on. */
  onPiece?: (wav: Blob) => void
  /** Speech, then `END_PAUSE_S` of quiet: the speaker is done. Never fires before speech. */
  onEnd?: () => void
}

export interface WavRecorder {
  /**
   * Stops the microphone and returns what was not yet sent as a piece, or null when that is
   * only the quiet after pieces already sent. With no speech detected at all, the whole recording.
   */
  stop: () => Promise<Blob | null>
}

export async function startWavRecording(options: WavRecorderOptions = {}): Promise<WavRecorder> {
  const stream = await navigator.mediaDevices.getUserMedia({
    audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true },
  })
  // A browser that cannot open 16 kHz reports its own rate, used in the header.
  const context = new AudioContext({ sampleRate: SAMPLE_RATE })
  const rate = context.sampleRate
  const source = context.createMediaStreamSource(stream)
  // ScriptProcessor needs no separate worklet module file; 2048 frames ≈ 0.13 s at 16 kHz.
  const processor = context.createScriptProcessor(2048, 1, 1)
  const samples = new Samples()
  let floor: number | null = null
  // Sample positions: where the unsent piece starts, its first and last speech (-1: none yet).
  let pieceStart = 0
  let firstSpeech = -1
  let lastSpeech = -1
  // The last speech in the whole recording, for the end of it.
  let lastHeard = -1
  let piecesSent = 0
  let ended = false

  const cut = (end: number) => {
    const from = Math.max(pieceStart, firstSpeech - MARGIN_S * rate)
    options.onPiece?.(encodeWav(samples.slice(from, end), rate))
    piecesSent += 1
    pieceStart = end
    firstSpeech = -1
    lastSpeech = -1
  }

  processor.onaudioprocess = (event) => {
    const frame = new Float32Array(event.inputBuffer.getChannelData(0))
    const at = samples.length
    samples.push(frame)
    const level = rms(frame)
    floor = floor === null ? level : level < floor ? (floor + level) / 2 : floor
    const speech = level > Math.max(MIN_LEVEL, floor * OVER_FLOOR)
    if (speech) {
      if (firstSpeech < 0) firstSpeech = at
      lastSpeech = samples.length
      lastHeard = samples.length
    } else {
      // The floor follows the room only while nobody speaks.
      floor = floor * 0.98 + level * 0.02
    }
    if (lastSpeech >= 0) {
      const quiet = (samples.length - lastSpeech) / rate
      const spoken = (lastSpeech - firstSpeech) / rate
      if (options.onPiece && ((spoken >= PIECE_MIN_S && quiet >= PIECE_PAUSE_S) ||
          (spoken >= PIECE_LONG_S && quiet >= PIECE_LONG_PAUSE_S))) {
        cut(Math.min(samples.length, lastSpeech + MARGIN_S * rate))
      }
    }
    if (lastHeard >= 0 && !ended && options.onEnd && (samples.length - lastHeard) / rate >= END_PAUSE_S) {
      ended = true
      options.onEnd()
    }
  }
  source.connect(processor)
  processor.connect(context.destination)

  return {
    stop: async () => {
      processor.disconnect()
      source.disconnect()
      stream.getTracks().forEach((track) => track.stop())
      await context.close()
      // Nothing recognised as speech: the detector may be wrong, so all of it goes as before.
      if (lastHeard < 0) return encodeWav(samples.slice(0, samples.length), rate)
      if (lastSpeech < 0) return piecesSent > 0 ? null : encodeWav(samples.slice(pieceStart, samples.length), rate)
      const from = Math.max(pieceStart, firstSpeech - MARGIN_S * rate)
      return encodeWav(samples.slice(from, Math.min(samples.length, lastSpeech + MARGIN_S * rate)), rate)
    },
  }
}

/** The recording so far, as the processor's frames. */
class Samples {
  private chunks: Float32Array[] = []
  length = 0

  push(chunk: Float32Array) {
    this.chunks.push(chunk)
    this.length += chunk.length
  }

  slice(from: number, to: number): Float32Array {
    const start = Math.max(0, Math.floor(from))
    const end = Math.min(this.length, Math.floor(to))
    const out = new Float32Array(Math.max(0, end - start))
    let offset = 0
    for (const chunk of this.chunks) {
      const lo = Math.max(start - offset, 0)
      const hi = Math.min(end - offset, chunk.length)
      if (hi > lo) out.set(chunk.subarray(lo, hi), offset + lo - start)
      offset += chunk.length
      if (offset >= end) break
    }
    return out
  }
}

function rms(frame: Float32Array): number {
  let sum = 0
  for (let i = 0; i < frame.length; i += 1) sum += frame[i] * frame[i]
  return Math.sqrt(sum / frame.length)
}

function encodeWav(samples: Float32Array, sampleRate: number): Blob {
  const length = samples.length
  const buffer = new ArrayBuffer(44 + length * 2)
  const view = new DataView(buffer)
  const write = (offset: number, text: string) => {
    for (let i = 0; i < text.length; i += 1) view.setUint8(offset + i, text.charCodeAt(i))
  }
  write(0, 'RIFF')
  view.setUint32(4, 36 + length * 2, true)
  write(8, 'WAVE')
  write(12, 'fmt ')
  view.setUint32(16, 16, true)
  view.setUint16(20, 1, true) // PCM
  view.setUint16(22, 1, true) // mono
  view.setUint32(24, sampleRate, true)
  view.setUint32(28, sampleRate * 2, true)
  view.setUint16(32, 2, true)
  view.setUint16(34, 16, true)
  write(36, 'data')
  view.setUint32(40, length * 2, true)
  let offset = 44
  for (let i = 0; i < length; i += 1) {
    const sample = Math.max(-1, Math.min(1, samples[i]))
    view.setInt16(offset, sample < 0 ? sample * 0x8000 : sample * 0x7fff, true)
    offset += 2
  }
  return new Blob([buffer], { type: 'audio/wav' })
}
