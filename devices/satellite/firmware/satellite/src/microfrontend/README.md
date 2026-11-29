TensorFlow Lite audio microfrontend (feature generation for microWakeWord models), copied from
tensorflow/tensorflow master, tensorflow/lite/experimental/microfrontend/lib (Apache-2.0, see LICENSE).
Changes: include paths flattened; fft.cc / fft_util.cc use the int16 KissFFT that the ESP32 Arduino core
already ships in libespressif__esp-tflite-micro (namespace kiss_fft_fixed16).
