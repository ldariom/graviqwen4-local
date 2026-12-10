let audioCtx: AudioContext | null = null;

function getAudioContext(): AudioContext | null {
  if (typeof window === 'undefined') return null;
  const Ctor =
    window.AudioContext ||
    (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
  if (!Ctor) return null;
  if (!audioCtx) {
    audioCtx = new Ctor();
  }
  if (audioCtx.state === 'suspended') {
    void audioCtx.resume();
  }
  return audioCtx;
}

export function unlockAudio(): void {
  try {
    getAudioContext();
  } catch {
    // Ignore when the browser blocks AudioContext
  }
}

function playNotes(
  notes: Array<{ freq: number; startOffset: number; duration: number; gain: number }>,
): void {
  try {
    const ctx = getAudioContext();
    if (!ctx) return;
    const now = ctx.currentTime;
    for (const n of notes) {
      const osc = ctx.createOscillator();
      const gainNode = ctx.createGain();
      osc.type = 'sine';
      osc.frequency.setValueAtTime(n.freq, now + n.startOffset);

      gainNode.gain.setValueAtTime(0.0001, now + n.startOffset);
      gainNode.gain.exponentialRampToValueAtTime(n.gain, now + n.startOffset + 0.015);
      gainNode.gain.exponentialRampToValueAtTime(0.0001, now + n.startOffset + n.duration);

      osc.connect(gainNode);
      gainNode.connect(ctx.destination);
      osc.start(now + n.startOffset);
      osc.stop(now + n.startOffset + n.duration + 0.02);
    }
  } catch {
    // Ignore playback errors in environments without audio
  }
}

export function playApprovalChime(): void {
  playNotes([
    { freq: 523.25, startOffset: 0, duration: 0.12, gain: 0.13 },
    { freq: 783.99, startOffset: 0.11, duration: 0.17, gain: 0.14 },
  ]);
}

export function playDoneChime(): void {
  playNotes([
    { freq: 523.25, startOffset: 0, duration: 0.1, gain: 0.09 },
    { freq: 659.25, startOffset: 0.09, duration: 0.1, gain: 0.09 },
    { freq: 783.99, startOffset: 0.18, duration: 0.18, gain: 0.1 },
  ]);
}

export function playErrorTone(): void {
  playNotes([
    { freq: 392.0, startOffset: 0, duration: 0.14, gain: 0.12 },
    { freq: 293.66, startOffset: 0.13, duration: 0.2, gain: 0.12 },
  ]);
}
