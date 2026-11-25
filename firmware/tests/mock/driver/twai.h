#pragma once
#include <cstdint>
using gpio_num_t=int; constexpr int GPIO_NUM_6=6, GPIO_NUM_7=7;
using esp_err_t=int; constexpr int ESP_OK=0;
enum twai_mode_t { TWAI_MODE_NORMAL,TWAI_MODE_LISTEN_ONLY };
enum twai_state_t {TWAI_STATE_STOPPED,TWAI_STATE_RUNNING,TWAI_STATE_BUS_OFF,TWAI_STATE_RECOVERING};
struct twai_message_t { uint32_t identifier=0; uint8_t data_length_code=0; uint8_t data[8]={}; bool extd=false,rtr=false; };
struct twai_status_info_t { twai_state_t state=TWAI_STATE_STOPPED; uint32_t arb_lost_count=0,tx_error_counter=0,rx_error_counter=0,bus_error_count=0,tx_failed_count=0,rx_missed_count=0,msgs_to_tx=0,msgs_to_rx=0; };
struct twai_general_config_t { int tx_queue_len=0,rx_queue_len=0; uint32_t alerts_enabled=0; };
struct twai_timing_config_t { int rate; };
struct twai_filter_config_t {};
#define TWAI_GENERAL_CONFIG_DEFAULT(a,b,c) twai_general_config_t{}
#define TWAI_FILTER_CONFIG_ACCEPT_ALL() twai_filter_config_t{}
#define TWAI_TIMING_CONFIG_125KBITS() twai_timing_config_t{125}
#define TWAI_TIMING_CONFIG_250KBITS() twai_timing_config_t{250}
#define TWAI_TIMING_CONFIG_500KBITS() twai_timing_config_t{500}
constexpr uint32_t TWAI_ALERT_BUS_OFF=1,TWAI_ALERT_BUS_ERROR=2,TWAI_ALERT_ARB_LOST=4,TWAI_ALERT_TX_FAILED=8,TWAI_ALERT_BUS_RECOVERED=16;
esp_err_t twai_get_status_info(twai_status_info_t*);
esp_err_t twai_transmit(const twai_message_t*,int);
esp_err_t twai_stop(); esp_err_t twai_driver_uninstall(); esp_err_t twai_driver_install(const twai_general_config_t*,const twai_timing_config_t*,const twai_filter_config_t*); esp_err_t twai_start(); esp_err_t twai_receive(twai_message_t*,int); esp_err_t twai_read_alerts(uint32_t*,int); esp_err_t twai_initiate_recovery();
