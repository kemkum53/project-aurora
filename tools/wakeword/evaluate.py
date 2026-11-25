"""How a trained wake word model does: recall on the held-out positive clips, false wakes on the held-out near
misses, and false wakes per hour on openWakeWord's ~11 h validation set (ordinary speech, music, noise).

    python /work/evaluate.py hey_aurora [--threshold 0.5]       (in the training container, data in /data)
"""
import argparse
import pathlib

import numpy as np
import onnxruntime as ort

DATA = pathlib.Path("/data")


def scores(sess, feats):
    """Score every 16-frame window of the embedding features (N, 96) -> (N-15,)."""
    name = sess.get_inputs()[0].name
    win = np.lib.stride_tricks.sliding_window_view(feats, (16, 96))[:, 0].astype(np.float32)
    return np.array([sess.run(None, {name: w[None]})[0].item() for w in win])     # the model takes one window


def wakes(s, threshold, refractory=25):
    """Count separate wakes: a score over the threshold, then quiet for ~2 s (25 frames of 80 ms)."""
    n, last = 0, -10 ** 9
    for i in np.flatnonzero(s >= threshold):
        if i - last > refractory:
            n += 1
        last = i
    return n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("model")
    ap.add_argument("--threshold", type=float, default=0.5)
    a = ap.parse_args()
    sess = ort.InferenceSession(str(DATA / "clips" / f"{a.model}.onnx"))
    d = DATA / "clips" / a.model
    for name in ("positive_features_test", "negative_features_test"):
        if not (d / f"{name}.npy").exists():
            continue                                         # a model trained elsewhere: only the validation set
        f = np.load(d / f"{name}.npy")                       # (clips, frames, 96), augmented clips
        p = np.array([scores(sess, c).max() for c in f])     # the best window of each clip
        print(f"{name}: {np.mean(p >= a.threshold) * 100:.1f}% over {a.threshold} ({len(p)} clips)")
    val = np.load(DATA / "validation_set_features.npy")
    hours = len(val) * 0.08 / 3600
    s = scores(sess, val)
    for t in sorted({0.3, 0.5, 0.7, a.threshold}):
        print(f"validation, threshold {t}: {wakes(s, t)} false wakes in {hours:.1f} h = {wakes(s, t) / hours:.2f}/h")


if __name__ == "__main__":
    main()
