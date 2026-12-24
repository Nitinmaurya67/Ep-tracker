// A soft sound for a new alert, only on devices where somebody switched it on (Settings): no noise near guests.
let speaker;
export function chime() {
  speaker ??= new AudioContext();
  speaker.resume();
  for (const [pitch, after] of [[660, 0], [880, .18]]) {
    const tone = speaker.createOscillator(), loud = speaker.createGain(), t = speaker.currentTime + after;
    tone.frequency.value = pitch;
    loud.gain.setValueAtTime(0, t); loud.gain.linearRampToValueAtTime(.12, t + .02); loud.gain.exponentialRampToValueAtTime(.001, t + .5);
    tone.connect(loud).connect(speaker.destination); tone.start(t); tone.stop(t + .55);
  }
}
