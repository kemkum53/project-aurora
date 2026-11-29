#include "wakeword.h"

#include <Arduino.h>
#include <esp_heap_caps.h>
#include <freertos/FreeRTOS.h>
#include <freertos/semphr.h>

#include "microfrontend/frontend.h"
#include "microfrontend/frontend_util.h"
#include "model/alexa_model.h"
#include "model/hey_aurora_model.h"
#include "model/hey_jarvis_model.h"
#include "model/hey_mycroft_model.h"
#include "tensorflow/lite/micro/micro_allocator.h"
#include "tensorflow/lite/micro/micro_interpreter.h"
#include "tensorflow/lite/micro/micro_mutable_op_resolver.h"
#include "tensorflow/lite/micro/micro_resource_variable.h"
#include "tensorflow/lite/schema/schema_generated.h"

namespace wakeword {

// The models built in (model/*.json): name, data, the authors' probability cutoff, the sliding window. A model
// from the hub (use()) fills one of two loaded slots: the one in use and the one being swapped in.
struct Model { const char *name; const unsigned char *data; float cutoff; int window; bool loaded; };
static const Model MODELS[] = {
  {"hey_jarvis", hey_jarvis_model, 0.97f, 5, false},
  {"hey_aurora", hey_aurora_model, 0.97f, 5, false},       // Aurora's own (project-aurora packages/wakewords)
  {"alexa", alexa_model, 0.90f, 5, false},
  {"hey_mycroft", hey_mycroft_model, 0.95f, 5, false},
};
static const int NBUILTIN = sizeof(MODELS) / sizeof(MODELS[0]);
static Model slots[2];
static char slotNames[2][33];
static const Model *current = &MODELS[0];
static const Model *volatile wanted = nullptr;   // select()/use() from another task; applied by feed() between steps
static int sens = 3;                       // 1..10; 3 is the authors' cutoff
static float CUTOFF = 0.97f;
static const int MAX_WINDOW = 20;
static int WINDOW = 5;
static const size_t ARENA = 30 * 1024;      // the largest model says 23628
static const size_t VAR_ARENA = 1024;
static const int FEATURES = 40;
static const int STEP = 160;                // 10 ms at 16 kHz
static const int WARMUP = 100;              // inferences ignored after start/reset (~1-3 s)

static FrontendState fe;
static tflite::MicroInterpreter *interp = nullptr;
static TfLiteTensor *input = nullptr, *output = nullptr;
static int stride = 1, filled = 0, warm = 0;
static uint8_t probs[MAX_WINDOW];
static int probPos = 0;
static float last = 0, peak = 0;
static int16_t pending[STEP];
static size_t pendingN = 0;

const char *name() { return current->name; }

static void applyCutoff() {
  float p = current->cutoff + 0.02f - (sens - 1) * 0.01f;
  CUTOFF = p < 0.5f ? 0.5f : p > 0.995f ? 0.995f : p;
}
void setSensitivity(int s) {
  sens = s < 1 ? 1 : s > 10 ? 10 : s;
  applyCutoff();
}
float cutoff() { return CUTOFF; }

bool has(const char *n) {
  for (const Model &m : MODELS)
    if (!strcmp(m.name, n)) return true;
  return false;
}

int builtinCount() { return NBUILTIN; }
const char *builtinName(int i) { return i >= 0 && i < NBUILTIN ? MODELS[i].name : ""; }
bool loaded() { return current->loaded; }
size_t arenaSize() { return ARENA; }

// select()/use() run in other tasks, the swap in feed(): `swap` guards wanted, current and the slots.
static SemaphoreHandle_t swap = nullptr;
static void guard() {
  if (!swap) swap = xSemaphoreCreateMutex();
}

static void freeSlot(Model *m) {
  if (m && m->loaded && m->data) heap_caps_free((void *)m->data);
  if (m && m->loaded) m->data = nullptr;
}

static void want(const Model *m) {      // with `swap` held
  if (wanted && wanted->loaded && wanted != current) freeSlot((Model *)wanted);
  wanted = m == current ? nullptr : m;
}

bool select(const char *n) {
  for (const Model &m : MODELS)
    if (!strcmp(m.name, n)) {
      guard();
      xSemaphoreTake(swap, portMAX_DELAY);
      want(&m);
      xSemaphoreGive(swap);
      return true;
    }
  return false;
}

bool use(const char *n, uint8_t *data, float cutoff, int window) {
  if (window < 1 || window > MAX_WINDOW || cutoff <= 0 || cutoff >= 1) {
    heap_caps_free(data);
    return false;
  }
  guard();
  xSemaphoreTake(swap, portMAX_DELAY);
  want(nullptr);                         // a model waiting to be swapped in is replaced by this one
  Model *s = &slots[0] == current ? &slots[1] : &slots[0];
  int k = s - slots;
  freeSlot(s);
  strlcpy(slotNames[k], n, sizeof(slotNames[k]));
  *s = {slotNames[k], data, cutoff, window, true};
  wanted = s;
  xSemaphoreGive(swap);
  return true;
}
float lastProbability() { return last; }
float peakProbability() {
  float p = peak;
  peak = 0;
  return p;
}

static bool setupFrontend() {
  FrontendConfig c;
  c.window.size_ms = 30;
  c.window.step_size_ms = 10;
  c.filterbank.num_channels = FEATURES;
  c.filterbank.lower_band_limit = 125.0f;
  c.filterbank.upper_band_limit = 7500.0f;
  c.noise_reduction.smoothing_bits = 10;
  c.noise_reduction.even_smoothing = 0.025f;
  c.noise_reduction.odd_smoothing = 0.06f;
  c.noise_reduction.min_signal_remaining = 0.05f;
  c.pcan_gain_control.enable_pcan = 1;
  c.pcan_gain_control.strength = 0.95f;
  c.pcan_gain_control.offset = 80.0f;
  c.pcan_gain_control.gain_bits = 21;
  c.log_scale.enable_log = 1;
  c.log_scale.scale_shift = 6;
  return FrontendPopulateState(&c, &fe, 16000);
}

static uint8_t *arena = nullptr, *varArena = nullptr;

static bool load(const Model *m) {
  if (interp) {
    delete interp;
    interp = nullptr;
  }
  const tflite::Model *model = tflite::GetModel(m->data);
  if (model->version() != TFLITE_SCHEMA_VERSION) {
    Serial.println("wakeword: model schema mismatch");
    return false;
  }
  static tflite::MicroMutableOpResolver<20> ops;
  static bool opsReady = false;
  if (!opsReady) {                         // registered once; models are swapped later
    ops.AddCallOnce();
    ops.AddVarHandle();
    ops.AddReshape();
    ops.AddReadVariable();
    ops.AddStridedSlice();
    ops.AddConcatenation();
    ops.AddAssignVariable();
    ops.AddConv2D();
    ops.AddMul();
    ops.AddAdd();
    ops.AddMean();
    ops.AddFullyConnected();
    ops.AddLogistic();
    ops.AddQuantize();
    ops.AddDepthwiseConv2D();
    ops.AddAveragePool2D();
    ops.AddMaxPool2D();
    ops.AddPad();
    ops.AddPack();
    ops.AddSplitV();
    opsReady = true;
  }
  tflite::MicroAllocator *va = tflite::MicroAllocator::Create(varArena, VAR_ARENA);
  tflite::MicroResourceVariables *vars = tflite::MicroResourceVariables::Create(va, 20);
  interp = new tflite::MicroInterpreter(model, ops, arena, ARENA, vars);
  if (interp->AllocateTensors() != kTfLiteOk) {
    Serial.println("wakeword: AllocateTensors failed");
    return false;
  }
  input = interp->input(0);
  output = interp->output(0);
  if (input->dims->size != 3 || input->dims->data[2] != FEATURES || input->type != kTfLiteInt8 ||
      output->type != kTfLiteUInt8) {
    Serial.printf("wakeword: unexpected tensors (dims %d, type %d/%d)\n", input->dims->size, input->type, output->type);
    return false;
  }
  stride = input->dims->data[1];
  current = m;
  WINDOW = m->window;
  applyCutoff();
  Serial.printf("wakeword: %s ready, stride %d, arena used %u of %u bytes, cutoff %.2f\n", name(), stride,
                (unsigned)interp->arena_used_bytes(), (unsigned)ARENA, CUTOFF);
  reset();
  return true;
}

bool begin() {
  if (!setupFrontend()) {
    Serial.println("wakeword: frontend setup failed");
    return false;
  }
  arena = (uint8_t *)heap_caps_aligned_alloc(16, ARENA, MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT);
  varArena = (uint8_t *)heap_caps_aligned_alloc(16, VAR_ARENA, MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT);
  if (!arena || !varArena) {
    Serial.println("wakeword: no memory for the arena");
    return false;
  }
  guard();
  xSemaphoreTake(swap, portMAX_DELAY);
  bool ok = false;
  if (wanted) {                            // a word chosen before start (saved from Aurora)
    const Model *m = wanted;
    wanted = nullptr;
    ok = load(m);
    if (!ok && m->loaded) freeSlot((Model *)m);
  }
  if (!ok) ok = load(&MODELS[0]);
  xSemaphoreGive(swap);
  return ok;
}

void reset() {
  FrontendReset(&fe);
  memset(probs, 0, sizeof(probs));
  probPos = filled = warm = 0;
  pendingN = 0;
  last = 0;
}

// One 10 ms step: features -> int8 input row; every `stride` rows: inference.
static bool step(const int16_t *s) {
  size_t used = 0;
  FrontendOutput out = FrontendProcessSamples(&fe, s, STEP, &used);
  if (out.size != FEATURES) return false;
  int8_t *row = input->data.int8 + filled * FEATURES;
  for (int i = 0; i < FEATURES; i++) {
    // The micro_speech scaling the models were trained with: value * 256 / 666 - 128.
    int32_t v = ((int32_t)out.values[i] * 256 + 333) / 666 - 128;
    row[i] = v < -128 ? -128 : v > 127 ? 127 : v;
  }
  if (++filled < stride) return false;
  filled = 0;
  if (interp->Invoke() != kTfLiteOk) return false;
  probs[probPos] = output->data.uint8[0];
  probPos = (probPos + 1) % WINDOW;
  uint32_t sum = 0;
  for (int i = 0; i < WINDOW; i++) sum += probs[i];
  last = sum / (255.0f * WINDOW);
  if (last > peak) peak = last;
  if (warm < WARMUP) {
    warm++;
    return false;
  }
  if (last > CUTOFF) {
    memset(probs, 0, sizeof(probs));   // one detection per utterance
    return true;
  }
  return false;
}

bool feed(const int16_t *samples, size_t n) {
  if (wanted && swap && xSemaphoreTake(swap, 0) == pdTRUE) {   // a new wake word from Aurora: swap between steps
    if (wanted) {
      const Model *m = wanted, *was = current;
      wanted = nullptr;
      if (load(m)) {
        if (was->loaded && was != m) freeSlot((Model *)was);
      } else {
        Serial.printf("wakeword: %s did not load; keeping %s\n", m->name, was->name);
        if (m->loaded) freeSlot((Model *)m);
        load(was);
      }
    }
    xSemaphoreGive(swap);
  }
  if (!interp) return false;
  bool hit = false;
  while (n) {
    size_t take = min(n, (size_t)(STEP - pendingN));
    memcpy(pending + pendingN, samples, take * 2);
    pendingN += take;
    samples += take;
    n -= take;
    if (pendingN == STEP) {
      hit |= step(pending);
      pendingN = 0;
    }
  }
  return hit;
}

}  // namespace wakeword
