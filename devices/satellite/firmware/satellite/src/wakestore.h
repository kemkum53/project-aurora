// Wake word models from the hub (project-aurora docs/adp-v1.md §7.4.1): the hub says which word Aurora listens
// for and, in aurora_wake_model, its files in this device's format ("micro": _micro.tflite + _micro.json). This
// keeps them in the FAT partition (/ww), fetches them with the `wake_model` request when they are missing or
// their SHA-256 differs, and hands them to wakeword::use(). The model in use stays until the new one has loaded.
#pragma once
#include <Arduino.h>

namespace wakestore {

// Mounts the FAT partition (formats it on first use). `used` runs when a word is put in use (to save it).
void begin(void (*used)(const char *word));
// At boot: the word saved last, from /ww. false when it is not there (the built-in default stays).
bool loadStored(const String &word);
// Aurora's word and its model (adp::Status wakeWord / wakeModel). Called in the ADP task: the download runs in
// its own task. Returns at once.
void want(const String &word, const String &modelJson);
String state();                                 // "", "fetching <word>", or the last error (for the page/serial)

}  // namespace wakestore
