#pragma once
#include <cstdint>
#include <cstddef>
#include <cstdio>
#include <cstdarg>
#include <string>
struct MockSerial { void begin(int){} int available(){return 0;} int read(){return -1;} void printf(const char*,...); };
extern MockSerial Serial;
uint32_t millis();
void delay(unsigned long);
