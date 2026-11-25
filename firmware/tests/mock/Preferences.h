#pragma once
#include <cstdint>
struct Preferences { void begin(const char*,bool){} uint8_t getUChar(const char*,uint8_t d){return d;} size_t putUChar(const char*,uint8_t){return 1;} };
