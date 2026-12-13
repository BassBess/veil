let audio: AudioContext | undefined;

export function prepareCompletionClick(): () => void {
  try {
    // Resume during the user gesture, before waiting on the engine.
    audio ??= new AudioContext();
    if (audio.state === "suspended") void audio.resume().catch(() => undefined);
  } catch {
    // A WebView without audio support can still run the full workflow.
  }
  return playCompletionClick;
}

function playCompletionClick() {
  const context = audio;
  if (context?.state !== "running") return;
  try {
    const now = context.currentTime;
    const tone = context.createOscillator();
    const gain = context.createGain();
    tone.frequency.setValueAtTime(1040, now);
    tone.frequency.exponentialRampToValueAtTime(490, now + 0.045);
    gain.gain.setValueAtTime(0.001, now);
    gain.gain.exponentialRampToValueAtTime(0.07, now + 0.004);
    gain.gain.exponentialRampToValueAtTime(0.001, now + 0.055);
    tone.connect(gain).connect(context.destination);
    tone.start(now);
    tone.stop(now + 0.06);
  } catch {
    // Audio feedback is optional even when the audio device becomes unavailable.
  }
}
