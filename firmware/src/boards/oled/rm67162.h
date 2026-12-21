// LilyGO T-Display-S3 AMOLED 1.91" V2.0, QSPI only.
// Panel electrical sequence and wire protocol from LilyGo-AMOLED-Series,
// Copyright (c) 2023 TTGO, MIT. Full reference and notice in THIRD_PARTY.md.
#pragma once

#include <driver/spi_master.h>
#include <esp_heap_caps.h>

#include "panels.h"
#include "pixelhub/messages.h"

namespace board {

class Panel {
 public:
  static constexpr const char* model = "lilygo-t-display-s3-amoled";
  static constexpr auto technology = pixelhub::Technology::Amoled;
  static constexpr auto format = pixelhub::PixelFormat::RGB565;
  static constexpr uint16_t width = 240, height = 536;

  bool begin() {
    image_ = static_cast<uint8_t*>(heap_caps_calloc(1, kBytes, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT));
    if (!image_) return false;
    pinMode(kPower, OUTPUT);
    digitalWrite(kPower, HIGH);
    pinMode(kReset, OUTPUT);
    digitalWrite(kReset, HIGH);
    delay(200);
    digitalWrite(kReset, LOW);
    delay(300);
    digitalWrite(kReset, HIGH);
    delay(200);

    spi_bus_config_t bus{};
    bus.data0_io_num = 18;
    bus.data1_io_num = 7;
    bus.data2_io_num = 48;
    bus.data3_io_num = 5;
    bus.data4_io_num = bus.data5_io_num = bus.data6_io_num = bus.data7_io_num = -1;
    bus.sclk_io_num = 47;
    bus.max_transfer_sz = sizeof dma_;
    bus.flags = SPICOMMON_BUSFLAG_MASTER | SPICOMMON_BUSFLAG_QUAD;
    if (spi_bus_initialize(SPI3_HOST, &bus, SPI_DMA_CH_AUTO) != ESP_OK) return false;
    spi_device_interface_config_t config{};
    config.command_bits = 8;
    config.address_bits = 24;
    config.mode = 0;
    config.clock_speed_hz = 40000000;  // PixelHub ceiling below LilyGO's 75 MHz request.
    config.spics_io_num = 6;
    config.flags = SPI_DEVICE_HALFDUPLEX;
    config.queue_size = 1;
    if (spi_bus_add_device(SPI3_HOST, &config, &spi_) != ESP_OK) return false;

    // LilyGO repeats the panel setup twice. Keep it dark until a known black
    // frame has been written. MADCTL=0 is the 240x536 native scan order.
    for (int pass = 0; pass < 2; ++pass) {
      if (!reg(0xFE, 0) || !command(0x11)) return false;
      delay(120);
      if (!reg(0xFE, 5) || !reg(0x05, 5) || !reg(0xFE, 1) || !reg(0x73, 0x25) || !reg(0xFE, 0) ||
          !reg(0x36, 0) || !reg(0x3A, 0x55) || !brightness(0) || !command(0x29))
        return false;
      delay(120);
    }
    return write(image_, {0, 0, width, height}, width * 2);
  }

  pixelhub::FramebufferView framebuffer() { return {image_, kBytes, width, height, format}; }

  bool write(const uint8_t* src, const pixelhub::Rect& r, size_t stride) {
    return panels::blit(src, r, stride, dma_, sizeof dma_,
                        [this](const pixelhub::Rect& strip, const uint8_t* data, size_t size) {
                          const auto columns = panels::address_range(strip.x, strip.w);
                          const auto rows = panels::address_range(strip.y, strip.h);
                          if (!command(0x2A, columns.data(), columns.size()) ||
                              !command(0x2B, rows.data(), rows.size()) || !command(0x2C))
                            return false;
                          spi_transaction_t tx{};
                          tx.cmd = 0x32;
                          tx.addr = 0x002C00;
                          tx.flags =
                              SPI_TRANS_MODE_QIO;  // command and address on D0, pixels on all four wires
                          tx.length = size * 8;
                          tx.tx_buffer = data;
                          return spi_device_polling_transmit(spi_, &tx) == ESP_OK;
                        });
  }

  bool brightness(uint8_t level) { return reg(0x51, level); }

 private:
  static constexpr uint8_t kPower = 38, kReset = 17;
  static constexpr size_t kBytes = width * height * 2;

  // RM67162 register writes use 0x02 followed by 00, register, 00.
  bool command(uint8_t index, const uint8_t* payload = nullptr, size_t length = 0) {
    spi_transaction_t tx{};
    tx.cmd = 0x02;
    tx.addr = static_cast<uint32_t>(index) << 8;
    if (length) {
      if (!payload || length > sizeof tx.tx_data) return false;
      tx.flags = SPI_TRANS_USE_TXDATA;
      tx.length = length * 8;
      std::memcpy(tx.tx_data, payload, length);
    }
    return spi_device_polling_transmit(spi_, &tx) == ESP_OK;
  }
  bool reg(uint8_t index, uint8_t value) { return command(index, &value, 1); }

  spi_device_handle_t spi_ = nullptr;
  uint8_t* image_ = nullptr;
  alignas(4) uint8_t dma_[width * 2 * 8];  // internal static RAM, under the 4092-byte DMA limit
};

}  // namespace board
