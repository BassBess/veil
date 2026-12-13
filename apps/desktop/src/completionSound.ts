let audio: AudioContext | undefined;
let mouseClick: AudioBuffer | undefined;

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

function createMouseClick(context: AudioContext) {
  const sampleRate = context.sampleRate;
  const click = context.createBuffer(1, Math.round(sampleRate * 0.045), sampleRate);
  const samples = click.getChannelData(0);
  for (let index = 0; index < samples.length; index++) {
    const time = index / sampleRate;
    const releaseTime = time - 0.016;
    const press = Math.exp(-time * 420);
    const release = releaseTime < 0 ? 0 : 0.38 * Math.exp(-releaseTime * 560);
    const noise = 2 * Math.random() - 1;
    samples[index] = 0.19 * noise * (press + release);
  }
  return click;
}

function playCompletionClick() {
  const context = audio;
  if (context?.state !== "running") return;
  try {
    const sound = context.createBufferSource();
    sound.buffer = mouseClick ??= createMouseClick(context);
    sound.connect(context.destination);
    sound.start();
  } catch {
    // Audio feedback is optional even when the audio device becomes unavailable.
  }
}
