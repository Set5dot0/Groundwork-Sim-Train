"""Generate the original Quarry No. 17 sound set. Requires NumPy and SciPy."""

import json
from pathlib import Path
import wave

import numpy as np
from scipy import signal

HERE = Path(__file__).resolve().parent
ASSETS = HERE / 'assets'
RATE = 48_000
RNG = np.random.default_rng(1701)


def time(seconds):
    return np.arange(round(RATE * seconds)) / RATE


def normalize(values):
    return values / max(np.sqrt(np.mean(values ** 2)), 1e-12)


def color_noise(t, low, high):
    """e.g. color_noise(t, 600, 1300) is a turbulent air resonance."""
    n = t.size
    freqs = np.fft.rfftfreq(n, 1 / RATE)
    raw = np.fft.rfft(RNG.standard_normal(n))
    # A soft-edged window in the frequency domain preserves natural
    # broad-band noise and constructs an exactly periodic signal.
    f = np.maximum(freqs, 1e-3)
    window = 1 / np.sqrt((1 + (low / f) ** 6) * (1 + (f / high) ** 6))
    raw[0] = 0
    return normalize(np.fft.irfft(raw * window, n=n))


def wobble(t, points=9):
    """Periodic modulation with a subtle pressure/surface variation."""
    knots = RNG.uniform(-1, 1, size=points)
    spline = signal.resample(knots, t.size)
    return spline / max(np.max(np.abs(spline)), 1e-12)


def smooth_increase(t, length):
    return np.sin(np.minimum(np.maximum(t, 0) / length, 1) * np.pi / 2) ** 2


def fade_edges(t, start, end):
    return smooth_increase(t, start) * smooth_increase(t[-1] - t, end)


def peak_gain(values, peak):
    return values * (peak / max(np.max(np.abs(values)), 1e-12))


def resonant_impact(t, onset, partials, damping):
    dt = np.maximum(t - onset, 0)
    tone = sum(weight * np.sin(2 * np.pi * hz * dt)
               for hz, weight in partials)
    return smooth_increase(dt, .002) * tone * np.exp(-dt / damping)


def steam_idle():
    t = time(6)
    # A simmer from the lower firebox, with softer hiss from the pipework.
    low = color_noise(t, 125, 420) * (.20 + .065 * wobble(t, 11))
    steam = color_noise(t, 730, 2940) * (.42 + .12 * wobble(t, 13))
    vents = color_noise(t, 1800, 5700) * (.15 + .055 * wobble(t, 9))
    boiler = .022 * np.sin(2 * np.pi * 76 * t + .2) + .010 * np.sin(2 * np.pi * 125 * t)
    return peak_gain(low + steam + vents + boiler, .30)


def exhaust_chuff():
    t = time(.365)
    # High pressure opening as a quick 'p' burst, followed by the lower,
    # longer rush of the released exhaust. Hollow smokebox resonance.
    pulse = smooth_increase(t, .009) * np.exp(-t / .071)
    rush = smooth_increase(t - .004, .022) * np.exp(-t / .143)
    gush = smooth_increase(t - .006, .012) * np.exp(-t / .067)
    body = color_noise(t, 97, 456) * .39 * pulse
    mid = color_noise(t, 460, 1720) * (.57 * rush + .28 * gush)
    air = color_noise(t, 1700, 4460) * .36 * gush
    thump = resonant_impact(t, .003, [(74, .20), (122, .14), (227, .09)], .053)
    ring = resonant_impact(t, .013, [(535, .055), (787, .035), (993, .02)], .029)
    return peak_gain((body + mid + air + thump + ring) * fade_edges(t, .004, .085), .76)


def rolling_loop():
    t = time(4)
    wheel = color_noise(t, 98, 468) * (.39 + .08 * wobble(t, 14))
    weight = color_noise(t, 37, 152) * (.49 + .1 * wobble(t, 8))
    iron = color_noise(t, 340, 1450) * (.13 + .05 * wobble(t, 10))
    tiny_shake = .025 * np.sin(2 * np.pi * 117.75 * t + .8)
    return peak_gain(wheel + weight + iron + tiny_shake, .42)


def rail_clack():
    t = time(.16)
    strikes = resonant_impact(t, .000, [(248, .37), (513, .30), (811, .18),
                                        (1293, .16), (2773, .14)], .019)
    strikes += .58 * resonant_impact(t, .031, [(228, .36), (547, .32),
                                               (953, .19), (2190, .14)], .022)
    attack_noise = color_noise(t, 1000, 4700)
    attacks = np.exp(-t / .012) + np.exp(-np.maximum(t - .031, 0) / .012) * (t >= .031) * .45
    return peak_gain((strikes + .24 * attack_noise * attacks) * fade_edges(t, .003, .022), .60)


def whistle():
    t = time(3.04)
    end = 2.57
    steam_on = smooth_increase(t - .009, .127) * np.exp(-np.maximum(0, t - end) / .100)
    pressure = smooth_increase(t - .047, .154) * np.exp(-np.maximum(0, t - end) / .153)
    # A hoarse multi-bell steam chime. Slight shared drift as the
    # pressure rises and falls, with little non-shared detunings.
    jitter = (
        .0040 * np.sin(2 * np.pi * 4.73 * t + .7)
        + .0018 * np.sin(2 * np.pi * 11.9 * t + 1.3)
        + .0007 * color_noise(t, 2.2, 8.1)
    )
    drift = 1 - .038 * np.exp(-t / .12) - .052 * smooth_increase(t - 2.51, .24) + jitter
    bell_sound = np.zeros(t.shape)
    for i, (freq, gain, fade) in enumerate([(352, .61, .14), (427, .36, .18), (524, .22, .21)]):
        phase = 2 * np.pi * np.cumsum(drift * freq) / RATE
        case = sum(amplitude * np.sin(phase * harmonic + .45 * (i + harmonic))
                   for harmonic, amplitude in enumerate([.98, .237, .148, .074, .029], start=1))
        resolve = smooth_increase(t - .05 * i, fade) * (1 + .057 * np.sin(2 * np.pi * (3.4 + .47 * i) * t))
        bell_sound += case * gain * resolve
    bright_air = color_noise(t, 1060, 5200) * .13 * steam_on
    low_air = color_noise(t, 500, 1960) * .085 * steam_on
    tails = np.zeros_like(t)
    original = bell_sound * pressure
    for delay, gain in [(0.031, .11), (0.067, .075), (.123, .040)]:
        offset = round(delay * RATE)
        tails[offset:] += original[:-offset] * gain
    return peak_gain((original + tails + bright_air + low_air) * fade_edges(t, .011, .08), .82)


def brake():
    t = time(1.7)
    pressure = smooth_increase(t, .042) * np.exp(-t / .43)
    steam = color_noise(t, 890, 4100) * .40 * pressure
    friction = color_noise(t, 310, 1220) * .16 * smooth_increase(t - .07, .163) * np.exp(-t / .65)
    # Brief wheel/brake shoe rub under the air; no prolonged harsh squeal.
    rub = np.sin(2 * np.pi * (732 * t - 120 * t ** 2) + .022 * np.sin(17 * t))
    friction += .066 * rub * smooth_increase(t - .12, .11) * np.exp(-t / .29)
    latch = resonant_impact(t, .014, [(267, .08), (458, .12), (1429, .041)], .023)
    return peak_gain((steam + friction + latch) * fade_edges(t, .007, .115), .68)


def write_wav(path, values, looping=False):
    encoded = np.round(np.clip(values, -1, 1) * 32767).astype('<i2')
    with wave.open(str(path), 'wb') as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(RATE)
        stream.writeframes(encoded.tobytes())
    seam_change = abs(float(values[0] - values[-1]))
    stats = {
        'seconds': len(encoded) / RATE,
        'peak_dbfs': round(20 * np.log10(np.max(np.abs(values))), 2),
        'rms_dbfs': round(20 * np.log10(np.sqrt(np.mean(values ** 2))), 2),
        'seam_amplitude': round(seam_change, 6),
    }
    if looping:
        adjacent_changes = np.abs(np.diff(values))
        percentile = round(float(np.mean(adjacent_changes < seam_change)) * 100, 2)
        if percentile >= 99:
            raise ValueError(f'{path.name}: atypical sample change at the loop seam')
        stats['seam_neighbor_change_percentile'] = percentile
    elif encoded[0] != 0 or encoded[-1] != 0:
        raise ValueError(f'{path.name}: one-shot audio must start and end at zero')
    return stats


def place_event(timeline, seconds, values, gain, pitch=1.0):
    offset = round(seconds * RATE)
    playable = min(len(timeline) - offset, round(len(values) / pitch))
    if playable <= 0:
        return
    indices = np.arange(playable) * pitch
    sample = np.interp(indices, np.arange(len(values)), values)
    timeline[offset:offset + playable] += sample * gain


def sound_demo(sounds):
    t = time(15)
    s = np.interp(t, [0, 1.7, 2.1, 3.7, 6.7, 10.5, 11.65, 12.05, 15], [0, 0, .21, 1.53, 4.54, 5.5, 1.9, 0, 0])
    beats_per_metre = 4 / (2 * np.pi * .73)
    travelled = np.cumsum(s) / RATE
    demo = np.tile(sounds['steam_idle'], 3)[:len(t)] * (.60 - .23 * np.minimum(1, s / 4))
    demo += np.tile(sounds['rolling_loop'], 4)[:len(t)] * (.66 * np.minimum(1, s / 4))
    chuffs_at = travelled * beats_per_metre
    beats = np.where(np.diff(np.floor(chuffs_at + .7), prepend=0) > 0)[0]
    for i, beat in enumerate(beats):
        speed = s[beat]
        place_event(demo, beat / RATE, sounds['exhaust_chuff'],
                    .78 - .25 * min(1, speed / 6) + [.03, -.08, .06, -.01][i % 4],
                    .94 + .17 * speed / 6 + RNG.uniform(-.045, .045))
    clacks = np.where(np.diff(np.floor(travelled / 3.25), prepend=0) > 0)[0]
    for clack in clacks:
        place_event(demo, clack / RATE, sounds['rail_clack'], .23 + .2 * s[clack] / 6,
                    RNG.uniform(.91, 1.14))
    place_event(demo, 7.1, sounds['whistle'], .68)
    place_event(demo, 10.9, sounds['brake'], .67)
    return peak_gain(demo * fade_edges(t, .24, .8), .88)


def main():
    ASSETS.mkdir(parents=True, exist_ok=True)
    sounds = {function.__name__: function() for function in [
        steam_idle, exhaust_chuff, rolling_loop, rail_clack, whistle, brake
    ]}
    stats = {}
    for key, samples in sounds.items():
        stats[key] = write_wav(ASSETS / f'{key}.wav', samples, key in {'steam_idle', 'rolling_loop'})
    preview = sound_demo(sounds)
    stats['demo'] = write_wav(HERE / 'Quarry_No17_Sound_Demo.wav', preview)
    stats['format'] = {'codec': 'PCM s16le', 'channels': 1, 'sample_rate': RATE}
    (HERE / 'sound_qa.json').write_text(json.dumps(stats, indent=2) + '\n')
    print(json.dumps(stats, indent=2))


if __name__ == '__main__':
    main()
