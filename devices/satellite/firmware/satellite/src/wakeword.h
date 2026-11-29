// On-device wake word: microWakeWord streaming models on TFLite Micro, features from the TFLite audio
// microfrontend (the settings the microWakeWord models were trained with). Several models are built in; others
// come from the hub (wakestore). Aurora picks one for every device (ADP config aurora_wake_word).
#pragma once
#include <stdint.h>
#include <stddef.h>

namespace wakeword {

bool begin();                       // false: the model or the interpreter could not be set up
// Feeds 16 kHz mono samples (any count); returns true when the wake word was heard.
bool feed(const int16_t *samples, size_t n);
void reset();                       // after a conversation: clear the feature state and the window
float lastProbability();            // the latest sliding-window average, 0..1
float peakProbability();            // highest average since the last call (for logging)
const char *name();                 // the model in use
bool has(const char *name);         // a model with this name is built in
bool select(const char *name);      // use this model from the next feed(); false when it is not built in
// A model from the hub (wakestore): `data` is the .tflite (heap_caps_aligned_alloc'd, 16-byte aligned; owned
// here from now on), cutoff and window from its _micro.json. Swapped in by the next feed(); if it does not load,
// the old model stays. false: bad values (data is freed).
bool use(const char *name, uint8_t *data, float cutoff, int window);
bool loaded();                      // the model in use came from the hub, not from the firmware
size_t arenaSize();                 // the tensor arena: a model needing more cannot run here
int builtinCount();
const char *builtinName(int i);
void setSensitivity(int s);         // 1..10; 3 is the model authors' cutoff, each step 0.01 lower
float cutoff();

}  // namespace wakeword
