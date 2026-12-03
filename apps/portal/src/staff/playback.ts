// OPS-1 part 2 (decision 0029 §4, item 7): the slowed-down replay of one trace, in the browser only,
// over the steps the gateway recorded. Each step waits as long as it took when it ran (its `t_ms`
// after the one before), divided by the speed; a sample trace has no times, so its steps are evenly
// spaced. Nothing here calls the gateway.
import { useCallback, useEffect, useState } from "react";

export const SPEEDS = [0.1, 0.25, 0.5, 1] as const;
export type Speed = (typeof SPEEDS)[number];

/** Gaps are kept readable: never under MIN_MS (a burst of same-millisecond steps still shows each
 * one) and never over MAX_MS (a slow model call does not stall the replay), both before speed. */
export const MIN_MS = 250;
export const MAX_MS = 3000;
/** A sample trace's even gap, before speed. */
export const SAMPLE_GAP_MS = 600;

export interface Timed {
  node: string;
  t_ms?: number;
}

/** How long to wait before showing step i (i >= 1), at a speed. */
export function gapBefore(steps: readonly Timed[], i: number, speed: Speed): number {
  const now = steps[i]?.t_ms;
  const before = steps[i - 1]?.t_ms;
  const raw = typeof now === "number" && typeof before === "number" ? now - before : SAMPLE_GAP_MS;
  return Math.min(MAX_MS, Math.max(MIN_MS, raw)) / speed;
}

export interface Playback {
  /** The step shown now; -1 before the first; steps.length - 1 is the whole trace. */
  position: number;
  playing: boolean;
  speed: Speed;
  play: () => void;
  pause: () => void;
  forward: () => void;
  back: () => void;
  /** Show step i, stopped (a step dot or card pressed). */
  goTo: (index: number) => void;
  setSpeed: (speed: Speed) => void;
}

/** Selecting a trace shows it whole; Play starts from the first step (or from where it was paused).
 * A new `key` (another trace) starts it over, shown whole and stopped; the speed is kept. */
export function usePlayback(steps: readonly Timed[], key: string | null): Playback {
  const last = steps.length - 1;
  const [position, setPosition] = useState(last);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState<Speed>(0.5);
  const [owner, setOwner] = useState(key);
  if (owner !== key) {
    // React's pattern for state that follows a prop: set during render, no effect.
    setOwner(key);
    setPosition(last);
    setPlaying(false);
  }

  useEffect(() => {
    if (!playing) return;
    const next = position + 1;
    const wait = position < 0 ? 0 : gapBefore(steps, next, speed);
    const timer = setTimeout(() => {
      setPosition(Math.min(last, next));
      if (next >= last) setPlaying(false);
    }, wait);
    return () => clearTimeout(timer);
  }, [playing, position, speed, last, steps]);

  const play = useCallback(() => {
    setPosition((p) => (p >= last ? -1 : p));
    setPlaying(last >= 0);
  }, [last]);
  const pause = useCallback(() => setPlaying(false), []);
  const forward = useCallback(() => {
    setPlaying(false);
    setPosition((p) => Math.min(last, p + 1));
  }, [last]);
  const back = useCallback(() => {
    setPlaying(false);
    setPosition((p) => Math.max(0, p - 1));
  }, []);

  const goTo = useCallback(
    (index: number) => {
      setPlaying(false);
      setPosition(Math.max(0, Math.min(last, index)));
    },
    [last],
  );

  return { position, playing, speed, play, pause, forward, back, goTo, setSpeed };
}
