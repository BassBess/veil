let audio: AudioContext | undefined;
let mouseClick: AudioBuffer | undefined;
const preferenceKey = "veil.completionSound";
let soundEnabled: boolean | undefined;

export function completionSoundEnabled() {
  try {
    return soundEnabled ?? localStorage.getItem(preferenceKey) !== "off";
  } catch {
    return soundEnabled ?? true;
  }
}

export function setCompletionSoundEnabled(enabled: boolean) {
  soundEnabled = enabled;
  try {
    localStorage.setItem(preferenceKey, enabled ? "on" : "off");
  } catch {
    // Keep the preference for this session when storage is unavailable.
  }
}

export function prepareCompletionClick(): () => void {
  if (!completionSoundEnabled()) return () => undefined;
  try {
    // Resume during the user gesture, before waiting on the engine.
    audio ??= new AudioContext({ latencyHint: "interactive" });
    mouseClick ??= createMouseClick(audio);
    if (audio.state === "suspended") void audio.resume().catch(() => undefined);
  } catch {
    // A WebView without audio support can still run the full workflow.
  }
  return playCompletionClick;
}

function createMouseClick(context: AudioContext) {
  const sampleRate = context.sampleRate;
  const click = context.createBuffer(1, Math.round(sampleRate * 0.08), sampleRate);
  const samples = click.getChannelData(0);
  const filter = 1 - Math.exp(-2 * Math.PI * 1050 / sampleRate);
  let filtered = 0;
  for (let index = 0; index < samples.length; index++) {
    const time = index / sampleRate;
    filtered += filter * (2 * Math.random() - 1 - filtered);
    const attack = Math.min(1, time / 0.001);
    const tail = 1 - index / samples.length;
    const transient = 0.16 * filtered * Math.exp(-time * 240);
    const body = 0.08 * Math.sin(2 * Math.PI * 172 * time) * Math.exp(-time * 88);
    samples[index] = attack * tail * (transient + body);
  }
  return click;
}

function playCompletionClick() {
  const context = audio;
  if (!completionSoundEnabled() || context?.state !== "running" || !mouseClick) return;
  try {
    const sound = context.createBufferSource();
    sound.buffer = mouseClick;
    sound.connect(context.destination);
    sound.start();
  } catch {
    // Audio feedback is optional even when the audio device becomes unavailable.
  }
}
