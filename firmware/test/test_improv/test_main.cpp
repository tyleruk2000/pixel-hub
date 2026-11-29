// Improv Wi-Fi serial, device side. The client half of these tests mirrors
// @improv-wifi/serial-sdk 3.0.0 (dist/serial.js: writePacketToStream and
// _handleIncomingPacket), which ESP Web Tools 10.5.2 uses, so the device is
// tested against what the flasher page really sends and accepts.
#include <unity.h>

#include <cstring>
#include <string>
#include <vector>

#include "pixelhub/improv.h"

using namespace pixelhub;

void setUp() {}
void tearDown() {}

using Bytes = std::vector<uint8_t>;

// SDK writePacketToStream(type, data): header, type, len, data, checksum, \n.
static Bytes client_packet(uint8_t type, const Bytes& data, uint8_t version = 1) {
  Bytes p = {'I', 'M', 'P', 'R', 'O', 'V', version, type, static_cast<uint8_t>(data.size())};
  p.insert(p.end(), data.begin(), data.end());
  unsigned sum = 0;
  for (uint8_t b : p) sum += b;
  p.push_back(static_cast<uint8_t>(sum & 0xFF));
  p.push_back(10);
  return p;
}

static Bytes rpc(uint8_t cmd, const Bytes& payload) {
  Bytes d = {cmd, static_cast<uint8_t>(payload.size())};
  d.insert(d.end(), payload.begin(), payload.end());
  return client_packet(0x03, d);
}

static Bytes wifi_payload(const std::string& ssid, const std::string& pw) {
  Bytes p = {static_cast<uint8_t>(ssid.size())};
  p.insert(p.end(), ssid.begin(), ssid.end());
  p.push_back(static_cast<uint8_t>(pw.size()));
  p.insert(p.end(), pw.begin(), pw.end());
  return p;
}

static std::vector<ImprovRequest> feed_all(ImprovParser& p, const Bytes& in) {
  std::vector<ImprovRequest> out;
  ImprovRequest r;
  for (uint8_t b : in)
    if (p.feed(b, r)) out.push_back(r);
  return out;
}

// SDK read side: line handling + _handleIncomingPacket. Returns packets as
// (type, data); empty when the SDK would reject (checksum, version).
struct ClientPacket {
  uint8_t type;
  Bytes data;
};
static std::vector<ClientPacket> client_read(const Bytes& stream) {
  std::vector<ClientPacket> out;
  Bytes line;
  int is_improv = -1;  // -1 undefined, 0 false, 1 true
  size_t improv_len = 0;
  for (uint8_t b : stream) {
    if (is_improv == 0) {
      if (b == 10) is_improv = -1;
      continue;
    }
    if (is_improv == 1) {
      line.push_back(b);
      if (line.size() == improv_len) {
        const uint8_t version = line[6], type = line[7], len = line[8];
        unsigned sum = 0;
        for (size_t i = 0; i + 1 < line.size(); ++i) sum += line[i];
        if (version == 1 && (sum & 0xFF) == line[9 + len])
          out.push_back({type, Bytes(line.begin() + 9, line.begin() + 9 + len)});
        is_improv = -1;
        line.clear();
      }
      continue;
    }
    if (b == 10) {
      line.clear();
      continue;
    }
    line.push_back(b);
    if (line.size() != 9) continue;
    is_improv = std::string(line.begin(), line.begin() + 6) == "IMPROV" ? 1 : 0;
    if (!is_improv) {
      line.clear();
      continue;
    }
    improv_len = 9 + line[8] + 1;
  }
  return out;
}

static std::vector<std::string> result_strings(const Bytes& data) {
  std::vector<std::string> r;
  const size_t total = data[1];
  size_t idx = 2;
  while (idx < 2 + total) {
    r.emplace_back(data.begin() + static_cast<long>(idx) + 1,
                   data.begin() + static_cast<long>(idx) + 1 + data[idx]);
    idx += data[idx] + 1;
  }
  return r;
}

static void test_spec_example_wifi_settings() {
  // improv-wifi.com/serial: 01 1E 0C "MyWirelessAP" 10 "mysecurepassword"
  const Bytes pkt = rpc(0x01, wifi_payload("MyWirelessAP", "mysecurepassword"));
  TEST_ASSERT_EQUAL_HEX8(0x1E, pkt[10]);
  ImprovParser p;
  const auto got = feed_all(p, pkt);
  TEST_ASSERT_EQUAL_size_t(1, got.size());
  TEST_ASSERT_EQUAL(ImprovRequest::Kind::WifiSettings, got[0].kind);
  TEST_ASSERT_EQUAL_STRING("MyWirelessAP", got[0].ssid);
  TEST_ASSERT_EQUAL_STRING("mysecurepassword", got[0].password);
}

static void test_requests_and_noise() {
  ImprovParser p;
  Bytes s;
  const std::string log = "[pixelhub] boot 1 wake power_on\nIMPR garbage IMPROVE\n";
  s.insert(s.end(), log.begin(), log.end());
  for (uint8_t c : {0x02, 0x03, 0x04, 0x07}) {
    const Bytes r = rpc(c, {});
    s.insert(s.end(), r.begin(), r.end());
  }
  const Bytes open = rpc(0x01, wifi_payload("Cafe", ""));  // open network: empty password
  s.insert(s.end(), open.begin(), open.end());
  const auto got = feed_all(p, s);
  TEST_ASSERT_EQUAL_size_t(5, got.size());
  TEST_ASSERT_EQUAL(ImprovRequest::Kind::RequestState, got[0].kind);
  TEST_ASSERT_EQUAL(ImprovRequest::Kind::RequestInfo, got[1].kind);
  TEST_ASSERT_EQUAL(ImprovRequest::Kind::RequestScan, got[2].kind);
  TEST_ASSERT_EQUAL(ImprovRequest::Kind::Unknown, got[3].kind);
  TEST_ASSERT_EQUAL_UINT8(0x07, got[3].command);
  TEST_ASSERT_EQUAL(ImprovRequest::Kind::WifiSettings, got[4].kind);
  TEST_ASSERT_EQUAL_STRING("", got[4].password);
}

static void test_invalid_packets_then_resync() {
  ImprovParser p;
  Bytes bad = rpc(0x02, {});
  bad[bad.size() - 2] ^= 1;  // checksum
  Bytes v2 = client_packet(0x03, {0x02, 0x00}, 2);
  Bytes type = client_packet(0x01, {0x02, 0x00});  // a state packet is not a command
  Bytes layout = client_packet(0x03, {0x01, 0x10, 0x03, 'a', 'b'});  // inner length too big
  Bytes longssid = rpc(0x01, wifi_payload(std::string(33, 'x'), "p"));
  Bytes noslen = rpc(0x01, wifi_payload("", "p"));
  Bytes trailing = rpc(0x01, Bytes{0x01, 'a', 0x01, 'b', 0x00});  // extra byte after password
  Bytes all;
  for (const Bytes* b : {&bad, &v2, &type, &layout, &longssid, &noslen, &trailing})
    all.insert(all.end(), b->begin(), b->end());
  const Bytes good = rpc(0x03, {});
  all.insert(all.end(), good.begin(), good.end());
  const auto got = feed_all(p, all);
  // Wrong version / non-command packets are skipped at the header; the other
  // five are complete but invalid; the parser then resynchronises.
  TEST_ASSERT_EQUAL_size_t(6, got.size());
  for (size_t i = 0; i < 5; ++i) TEST_ASSERT_EQUAL(ImprovRequest::Kind::Invalid, got[i].kind);
  TEST_ASSERT_EQUAL(ImprovRequest::Kind::RequestInfo, got[5].kind);
}

static void test_byte_by_byte_with_max_lengths() {
  ImprovParser p;
  const std::string ssid(32, 'S'), pw(64, 'P');
  const Bytes pkt = rpc(0x01, wifi_payload(ssid, pw));
  ImprovRequest r;
  size_t done = 0;
  for (size_t i = 0; i < pkt.size(); ++i)
    if (p.feed(pkt[i], r)) {
      ++done;
      TEST_ASSERT_EQUAL_size_t(pkt.size() - 2, i);  // completes on the checksum byte
    }
  TEST_ASSERT_EQUAL_size_t(1, done);
  TEST_ASSERT_EQUAL_STRING(ssid.c_str(), r.ssid);
  TEST_ASSERT_EQUAL_STRING(pw.c_str(), r.password);
  // A 65-byte password does not fit the device's buffer: invalid, no overflow.
  const Bytes too = rpc(0x01, wifi_payload("x", std::string(65, 'P')));
  const auto got = feed_all(p, too);
  TEST_ASSERT_EQUAL(ImprovRequest::Kind::Invalid, got.at(0).kind);
  // Fuzz: random bytes never crash and never yield a WifiSettings.
  uint32_t seed = 3;
  ImprovParser f;
  for (int i = 0; i < 200000; ++i) {
    seed = seed * 1103515245u + 12345u;
    ImprovRequest x;
    if (f.feed(static_cast<uint8_t>(seed >> 16), x)) TEST_ASSERT_NOT_EQUAL(ImprovRequest::Kind::WifiSettings, x.kind);
  }
}

static void test_device_packets_read_by_client() {
  uint8_t buf[improv::kMaxPacket];
  Bytes stream;
  auto add = [&](size_t n) {
    TEST_ASSERT_TRUE(n > 0);
    stream.insert(stream.end(), buf, buf + n);
  };
  add(improv_state(improv::kReady, buf, sizeof buf));
  add(improv_error(improv::kUnableToConnect, buf, sizeof buf));
  const char* info[] = {"PixelHub", "0.1.0", "ESP32-S3", "PixelHub-1A2B"};
  add(improv_result(improv::kRequestInfo, info, 4, buf, sizeof buf));
  add(improv_result(improv::kRequestScan, nullptr, 0, buf, sizeof buf));
  const char* redirect[] = {""};
  add(improv_result(improv::kWifiSettings, redirect, 1, buf, sizeof buf));
  const auto pk = client_read(stream);
  TEST_ASSERT_EQUAL_size_t(5, pk.size());
  TEST_ASSERT_EQUAL_UINT8(0x01, pk[0].type);
  TEST_ASSERT_EQUAL_UINT8(0x02, pk[0].data[0]);
  TEST_ASSERT_EQUAL_UINT8(0x02, pk[1].type);
  TEST_ASSERT_EQUAL_UINT8(0x03, pk[1].data[0]);
  TEST_ASSERT_EQUAL_UINT8(0x04, pk[2].type);
  TEST_ASSERT_EQUAL_UINT8(0x03, pk[2].data[0]);
  const auto s = result_strings(pk[2].data);
  TEST_ASSERT_EQUAL_size_t(4, s.size());
  TEST_ASSERT_EQUAL_STRING("ESP32-S3", s[2].c_str());
  TEST_ASSERT_EQUAL_size_t(0, result_strings(pk[3].data).size());  // end of scan
  const auto r = result_strings(pk[4].data);
  TEST_ASSERT_EQUAL_size_t(1, r.size());
  TEST_ASSERT_EQUAL_STRING("", r[0].c_str());
  // Exactly the SDK's own framing for a state packet.
  const size_t n = improv_state(improv::kProvisioned, buf, sizeof buf);
  const Bytes sdk = client_packet(0x01, {0x04});
  TEST_ASSERT_EQUAL_size_t(sdk.size(), n);
  TEST_ASSERT_EQUAL_MEMORY(sdk.data(), buf, n);
  // Results that would exceed 255 data bytes are refused.
  const std::string big(200, 'x');
  const char* two[] = {big.c_str(), big.c_str()};
  TEST_ASSERT_EQUAL_size_t(0, improv_result(improv::kRequestInfo, two, 2, buf, sizeof buf));
  TEST_ASSERT_EQUAL_size_t(0, improv_state(improv::kReady, buf, 5));
}

int main(int, char**) {
  UNITY_BEGIN();
  RUN_TEST(test_spec_example_wifi_settings);
  RUN_TEST(test_requests_and_noise);
  RUN_TEST(test_invalid_packets_then_resync);
  RUN_TEST(test_byte_by_byte_with_max_lengths);
  RUN_TEST(test_device_packets_read_by_client);
  return UNITY_END();
}
