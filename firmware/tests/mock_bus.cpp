// Host regression for the firmware protocol. Simplified FIFO/ID priority model,
// NOT a simulation of TWAI silicon, actual bus timing, CRC or error handling.
#include "mock/Arduino.h"
#include "mock/Preferences.h"
#include "mock/driver/twai.h"
#include <cassert>
#include <deque>
#include <iostream>
#include <vector>
#include <cstring>
#include <algorithm>
struct Controller { std::deque<twai_message_t> tx,rx; twai_status_info_t status; std::vector<std::string> output; };
Controller c[2]; int selected=0; uint32_t clockMs=0;
MockSerial Serial;
void MockSerial::printf(const char* fmt,...) { char buf[1024]; va_list ap; va_start(ap,fmt); vsnprintf(buf,sizeof(buf),fmt,ap); va_end(ap); c[selected].output.emplace_back(buf); }
uint32_t millis(){return clockMs;} void delay(unsigned long){}
esp_err_t twai_get_status_info(twai_status_info_t* s){*s=c[selected].status;s->msgs_to_tx=c[selected].tx.size();s->msgs_to_rx=c[selected].rx.size();return ESP_OK;}
esp_err_t twai_transmit(const twai_message_t* f,int){if(c[selected].tx.size()>=32)return -1;c[selected].tx.push_back(*f);return ESP_OK;}
esp_err_t twai_stop(){c[selected].status.state=TWAI_STATE_STOPPED;return ESP_OK;}
esp_err_t twai_driver_uninstall(){c[selected].tx.clear();c[selected].rx.clear();return ESP_OK;}
esp_err_t twai_driver_install(const twai_general_config_t*,const twai_timing_config_t*,const twai_filter_config_t*){c[selected].status={};return ESP_OK;}
esp_err_t twai_start(){c[selected].status.state=TWAI_STATE_RUNNING;return ESP_OK;}
esp_err_t twai_receive(twai_message_t* f,int){if(c[selected].rx.empty())return -1;*f=c[selected].rx.front();c[selected].rx.pop_front();return ESP_OK;}
esp_err_t twai_read_alerts(uint32_t*,int){return -1;} esp_err_t twai_initiate_recovery(){return ESP_OK;}
namespace ecu1 {
#include "../SISK_CAN_Lab_v2/SISK_CAN_Lab_v2.ino"
}
namespace ecu2 {
#include "../SISK_CAN_Lab_v2/SISK_CAN_Lab_v2.ino"
}
void cmd(int i,const char* text){selected=i;char b[128];strcpy(b,text);if(i==0)ecu1::command(b);else ecu2::command(b);}
void busStep(){if(c[0].tx.empty()&&c[1].tx.empty())return;int w=c[0].tx.empty()?1:0;if(!c[0].tx.empty()&&!c[1].tx.empty()){assert(c[0].tx.front().identifier!=c[1].tx.front().identifier);w=c[0].tx.front().identifier<c[1].tx.front().identifier?0:1;++c[1-w].status.arb_lost_count;}c[1-w].rx.push_back(c[w].tx.front());c[w].tx.pop_front();}
void run(int ms){for(int i=0;i<ms;++i){selected=0;ecu1::loop();selected=1;ecu2::loop();busStep();++clockMs;}}
int resultCount(int i){return std::count_if(c[i].output.begin(),c[i].output.end(),[](const std::string& s){return s.find("\"type\":\"race_result\"")!=std::string::npos;});}
void raceCheck(int winner){int before0=resultCount(0),before1=resultCount(1);uint32_t a=c[0].status.arb_lost_count,b=c[1].status.arb_lost_count;cmd(0,"START");run(550);assert(!ecu1::race.active&&!ecu2::race.active);assert(ecu1::race.queued==24&&ecu2::race.queued==24);assert(ecu1::race.peerRx==24&&ecu2::race.peerRx==24);assert(c[0].tx.empty()&&c[1].tx.empty());assert(resultCount(0)==before0+2&&resultCount(1)==before1+2);assert(winner==0?(c[0].status.arb_lost_count==a&&c[1].status.arb_lost_count>b):(c[1].status.arb_lost_count==b&&c[0].status.arb_lost_count>a));}
int main(){selected=0;ecu1::setup();selected=1;ecu2::setup();cmd(0,"NODE 1");cmd(1,"NODE 2");cmd(0,"SEND 123 01 02");run(10);assert(ecu2::appRx==1);cmd(0,"READY ON");cmd(1,"READY ON");run(20);assert(ecu1::readyMask()==3&&ecu2::readyMask()==3);cmd(1,"START");assert(!ecu2::race.active);raceCheck(0);raceCheck(0);cmd(0,"ID 300");run(10);assert(!ecu1::ready);cmd(0,"READY ON");run(20);raceCheck(1);cmd(0,"ID 200");run(10);cmd(0,"READY ON");run(20);cmd(0,"START");assert(!ecu1::race.active);std::cout<<"PASS: manual frame, 2 READY, ECU2 START denied, repeat trials, both priority directions, duplicate ID rejected\n";}
