"""microWakeWord features from stage 1's clips: augmented (background noise, room echo, gain), turned into the
40-channel spectrograms microWakeWord trains on, as RaggedMmap folders:

    /data/mww/features/<model>/{positive,adversarial}/{training,validation,testing}/wakeword_mmap

positive = the phrase (clips/<model>/positive_*), adversarial = the near misses (clips/<model>/negative_*).

    python /tools/mww_features.py hey_aurora
"""
import argparse
import pathlib
import shutil
import tempfile

from mmap_ninja.ragged import RaggedMmap
from microwakeword.audio.augmentation import Augmentation
from microwakeword.audio.clips import Clips
from microwakeword.audio.spectrograms import SpectrogramGeneration

DATA = pathlib.Path("/data")


def build(src_dirs, out, repeat_train):
    if (out / "testing" / "wakeword_mmap").exists():
        print(out, "already there", flush=True)
        return
    with tempfile.TemporaryDirectory() as tmp:          # one folder for the train and test clips: Clips splits them
        for d in src_dirs:
            for f in d.glob("*.wav"):
                (pathlib.Path(tmp) / f"{d.name}_{f.name}").symlink_to(f)
        clips = Clips(input_directory=tmp, file_pattern="*.wav", max_clip_duration_s=None, remove_silence=False,
                      random_split_seed=10, split_count=0.1)
        augmenter = Augmentation(
            augmentation_duration_s=3.2,
            augmentation_probabilities={"SevenBandParametricEQ": 0.1, "TanhDistortion": 0.1, "PitchShift": 0.1,
                                        "BandStopFilter": 0.1, "AddColorNoise": 0.1, "AddBackgroundNoise": 0.75,
                                        "Gain": 1.0, "RIR": 0.5},
            impulse_paths=[str(DATA / "rirs")], background_paths=[str(DATA / "background")],
            background_min_snr_db=-5, background_max_snr_db=10, min_jitter_s=0.195, max_jitter_s=0.205)
        for split, name, repeat, slide in (("training", "train", repeat_train, 10), ("validation", "validation", 1, 10),
                                           ("testing", "test", 1, 1)):
            target = out / split / "wakeword_mmap"
            if target.exists():
                shutil.rmtree(target)
            target.parent.mkdir(parents=True, exist_ok=True)
            spectrograms = SpectrogramGeneration(clips=clips, augmenter=augmenter, slide_frames=slide, step_ms=10)
            RaggedMmap.from_generator(out_dir=str(target),
                                      sample_generator=spectrograms.spectrogram_generator(split=name, repeat=repeat),
                                      batch_size=100, verbose=True)
            print(out.name, split, "done", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("model")
    a = ap.parse_args()
    clips = DATA / "clips" / a.model
    out = DATA / "mww" / "features" / a.model
    build([clips / "positive_train", clips / "positive_test"], out / "positive", 2)
    build([clips / "negative_train", clips / "negative_test"], out / "adversarial", 1)


if __name__ == "__main__":
    main()
