/* The host of 1Password's library: what its file asks for that isn't in the
 * file itself, which wasm2c has translated to C (core.h).
 *
 * The library was made for a host that gives it a memory of the host's own,
 * for what goes in and out, and sends its requests. This is that host. It asks
 * the program for three things alone: a request sent, random bytes and the
 * time. It opens nothing and keeps nothing on disk.
 *
 * One thread at a time. A function that answers a number other than 0 has
 * stopped the library part way: op_stop, then op_start.
 */
#include <stdlib.h>
#include <string.h>

#include "core.h"
#include "wasm-rt-exceptions.h"
#include "wasm-rt-impl.h"

#define API __attribute__((visibility("default")))

/* The host's memory. An address is an offset into it, never below FIRST, and
 * the 8 bytes before a block hold its length. */
enum { FIRST = 16 };
#define LARGEST_BLOCK (1u << 28)

typedef struct w2c_extism0x3Ahost0x2Fenv {
  u8 *bytes;
  u64 used, size;
  const u8 *in;
  u64 in_length;
  u64 out, out_length, error, headers, body;
  u32 status;
} Host;

typedef void (*http_f)(const u8 *request, u64 length, const u8 *body, u64 body_length); /* answers with op_answer */
typedef void (*random_f)(u8 *at, u32 length);
typedef u64 (*clock_f)(void);

static Host host;
static w2c_opcore core;
static http_f ask;
static random_f fill;
static clock_f clock_ms;

/* Nothing the library held outlives it: a plain memset before a free may be
 * left out by the compiler. */
static void wipe(void *at, size_t length) {
  volatile u8 *p = at;
  while (length--) *p++ = 0;
}

/* A new block, or 0 where there's no room for it. */
static u64 block(const u8 *from, u64 length) {
  if (length > LARGEST_BLOCK) return 0;
  u64 at = ((host.used + 15) & ~(u64)15) + 16, end = at + length;
  if (end > host.size) {
    u8 *bigger = malloc(end * 2);
    if (!bigger) return 0;
    if (host.bytes) {
      memcpy(bigger, host.bytes, host.used);
      wipe(host.bytes, host.used);
      free(host.bytes);
    }
    host.bytes = bigger;
    host.size = end * 2;
  }
  memcpy(host.bytes + at - 8, &length, 8);
  if (from) memcpy(host.bytes + at, from, length);
  else memset(host.bytes + at, 0, length);
  host.used = end;
  return at;
}

static u64 put(const u8 *from, u64 length) {
  u64 at = block(from, length);
  if (!at) wasm_rt_trap(WASM_RT_TRAP_OOB);
  return at;
}

static u8 *held(u64 at, u64 length) {
  if (at < FIRST || length > host.used || at > host.used - length) wasm_rt_trap(WASM_RT_TRAP_OOB);
  return host.bytes + at;
}

static u64 length_of(u64 at) {
  u64 length;
  if (at < FIRST + 16 || at > host.used) return 0;
  memcpy(&length, host.bytes + at - 8, 8);
  return length > host.used - at ? 0 : length;
}

#define ENV(type, name) type w2c_extism0x3Ahost0x2Fenv_##name

ENV(u64, alloc)(Host *_, u64 length) { return put(0, length); }
ENV(void, free)(Host *_, u64 at) {}
ENV(u64, length)(Host *_, u64 at) { return length_of(at); }
ENV(u64, length_unsafe)(Host *_, u64 at) { return length_of(at); }
ENV(u32, load_u8)(Host *_, u64 at) { return *held(at, 1); }
ENV(u64, load_u64)(Host *_, u64 at) { u64 value; memcpy(&value, held(at, 8), 8); return value; }
ENV(void, store_u8)(Host *_, u64 at, u32 value) { *held(at, 1) = (u8)value; }
ENV(void, store_u64)(Host *_, u64 at, u64 value) { memcpy(held(at, 8), &value, 8); }
ENV(u64, input_length)(Host *_) { return host.in_length; }
ENV(u32, input_load_u8)(Host *_, u64 at) {
  if (at >= host.in_length) wasm_rt_trap(WASM_RT_TRAP_OOB);
  return host.in[at];
}
ENV(u64, input_load_u64)(Host *_, u64 at) {
  u64 value;
  if (host.in_length < 8 || at > host.in_length - 8) wasm_rt_trap(WASM_RT_TRAP_OOB);
  memcpy(&value, host.in + at, 8);
  return value;
}
ENV(void, output_set)(Host *_, u64 at, u64 length) {
  if (length) held(at, length);
  host.out = at;
  host.out_length = length;
}
ENV(void, error_set)(Host *_, u64 at) { host.error = at; }
ENV(u32, http_status_code)(Host *_) { return host.status; }
ENV(u64, http_headers)(Host *_) { return host.headers; }
ENV(u64, http_request)(Host *_, u64 request, u64 body) {
  u64 length = length_of(request), body_length = body ? length_of(body) : 0;
  host.status = 0;
  host.headers = host.body = 0;
  ask(held(request, length), length, body_length ? held(body, body_length) : 0, body_length);
  return host.body;
}

u64 w2c_op0x2Dextism0x2Dcore_random_fill_imported(struct w2c_op0x2Dextism0x2Dcore *_, u32 length) {
  u64 at = put(0, length);
  fill(host.bytes + at, length);
  return at;
}
u64 w2c_op0x2Dnow_unix_time_milliseconds_imported(struct w2c_op0x2Dnow *_) { return clock_ms(); }
u64 w2c_zxcvbn_unix_time_milliseconds_imported(struct w2c_zxcvbn *_) { return clock_ms(); }
u64 w2c_op0x2Dtime_utc_offset_seconds(struct w2c_op0x2Dtime *_) { return 0; }

/* The answer to the request being asked. The program's own code is running, so
 * nothing here may stop the library: with no room, there's no answer. */
API void op_answer(u32 status, const u8 *headers, u64 headers_length, const u8 *body, u64 body_length) {
  host.headers = block(headers, headers_length);
  host.body = host.headers ? block(body, body_length) : 0;
  host.status = host.body ? status : 0;
}

API int op_start(http_f http, random_f random, clock_f time) {
  ask = http;
  fill = random;
  clock_ms = time;
  host.used = FIRST;
  if (!wasm_rt_is_initialized()) wasm_rt_init();
  wasm_rt_trap_t stopped = wasm_rt_impl_try();
  if (stopped) return stopped;
  wasm2c_opcore_instantiate(&core, &host, 0, 0, 0, 0);
  return 0;
}

/* Runs one of the library's functions. code is what it answers. */
API int op_call(int which, const u8 *in, u64 length, u32 *code) {
  host.in = in;
  host.in_length = length;
  host.used = FIRST;
  host.out = host.out_length = host.error = 0;
  wasm_rt_trap_t stopped = wasm_rt_impl_try();
  if (stopped) return stopped;
  *code = which == 0   ? w2c_opcore_init_client(&core)
          : which == 1 ? w2c_opcore_invoke(&core)
                       : w2c_opcore_release_client(&core);
  return 0;
}

/* What the last call answered, or with error its error. */
API const u8 *op_out(int error, u64 *length) {
  u64 at = error ? host.error : host.out;
  *length = error ? length_of(at) : host.out_length;
  return at && *length ? host.bytes + at : 0;
}

/* Wipes what went in and out of the last call. */
API void op_clear(void) {
  if (host.bytes) wipe(host.bytes, host.used);
  host.used = FIRST;
  host.out = host.out_length = host.error = host.headers = host.body = 0;
  host.in = 0;
  host.in_length = 0;
}

/* Ends the library's state, and wipes all it held. */
API void op_stop(void) {
  op_clear();
  if (core.w2c_memory.data) wipe(core.w2c_memory.data, core.w2c_memory.size);
  wasm2c_opcore_free(&core);
  memset(&core, 0, sizeof core);
}
