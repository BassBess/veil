let audio: AudioContext | undefined;
let completionClick: AudioBuffer | undefined;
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
    const context = audio;
    completionClick ??= createCompletionClick(context);
    if (context.state === "suspended") void context.resume().catch(() => undefined);
    const sound = context.createBufferSource();
    sound.buffer = completionClick;
    sound.onended = () => sound.disconnect();
    return () => {
      if (!completionSoundEnabled() || context.state !== "running") return;
      try {
        sound.connect(context.destination);
        sound.start();
      } catch {
        sound.disconnect();
      }
    };
  } catch {
    // A WebView without audio support can still run the full workflow.
  }
  return () => undefined;
}

function createCompletionClick(context: AudioContext) {
  const sampleRate = context.sampleRate;
  const click = context.createBuffer(1, Math.round(sampleRate * 0.05), sampleRate);
  const samples = click.getChannelData(0);
  const filter = 1 - Math.exp(-2 * Math.PI * 1800 / sampleRate);
  let filtered = 0;
  let seed = 19;
  for (let index = 0; index < samples.length; index++) {
    const time = index / sampleRate;
    seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
    const noise = seed / 2147483648 - 1;
    filtered += filter * (noise - filtered);
    const attack = 1 - Math.exp(-time * 4300);
    const tail = 1 - index / (samples.length - 1);
    const contact = 0.13 * filtered * Math.exp(-time * 410);
    const body = 0.065 * Math.sin(2 * Math.PI * 245 * time) * Math.exp(-time * 145);
    samples[index] = attack * tail * (contact + body);
  }
  return click;
}
