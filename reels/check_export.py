"""Verify the encoded mix and burned-in captions against the reviewed inputs."""
import subprocess

import numpy as np


def decode(path, *args):
    return subprocess.check_output(["ffmpeg", "-v", "error", "-threads", "2", "-i", str(path),
                                    *args, "-"])


def pcm(path):
    data = decode(path, "-vn", "-ar", "16000", "-ac", "1", "-f", "f32le")
    return np.frombuffer(data, dtype="<f4").astype(float)


def match(samples, mix, pad):
    """Allow AAC encoder delay, but reject missing, replaced or displaced speech."""
    if len(mix) != len(samples)+2*pad or not samples.any():
        return 0.
    size = 1 << (len(samples) + len(mix) - 2).bit_length()
    product = np.fft.rfft(mix, size) * np.fft.rfft(samples[::-1], size)
    valid = np.fft.irfft(product, size)[len(samples)-1:len(mix)]
    j = int(valid.argmax())
    segment = mix[j:j+len(samples)]
    scale = np.sqrt(np.sum(segment**2)*np.sum(samples**2))
    return float(valid[j]/scale) if scale > 0 else 0.


def check_mix(movie, speech, timings):
    """Match each spoken line in an encoded MP4 to the supplied dry voice."""
    reference, mix = pcm(speech), pcm(movie)
    for n, (start, stop) in enumerate(timings, 1):
        a, b = round(16000*start), round(16000*stop)
        pad = min(a, 1600)
        score = match(reference[a:b], mix[a-pad:b+pad], pad)
        if not score >= .80:
            raise ValueError(f"Фраза {n}: проверьте микс и синхронизацию с WAV ({score:.2f})")


def check_export(movie, speech, timings, frames, fps, *, studio=False):
    check_mix(movie, speech, timings)
    targets = [round((start+stop)*fps/2) for start, stop in timings]

    # Check decoded pixels at the midpoint of each cue. Compare the entire
    # subtitle region, including dark and light layouts. No OCR or network.
    expr = "+".join(f"eq(n\\,{number})" for number in targets)
    crop = "crop=864:210:76:1336,format=gray" if studio else "crop=864:210:76:1244,format=gray"
    data = decode(movie, "-an", "-vf", "select="+expr+","+crop, "-fps_mode", "vfr", "-f", "rawvideo")
    images = np.frombuffer(data, dtype=np.uint8).reshape((len(targets), -1))
    for n, (frame, observed) in enumerate(zip(targets, images), 1):
        image = decode(frames / f"{frame:04d}.jpg", "-vf", crop, "-f", "rawvideo")
        expected = np.frombuffer(image, dtype=np.uint8).astype(float)
        # Compare high-contrast ink too. An average alone can miss a short word.
        mask = np.abs(expected - np.median(expected)) > 75
        delta = np.abs(expected - observed)
        if (len(expected) != 864*210 or mask.sum() < 500 or expected.std() < 15
                or delta.mean() > 10 or delta[mask].mean() > 25):
            raise ValueError(f"Фраза {n}: субтитры MP4 не совпадают с контрольным кадром")
