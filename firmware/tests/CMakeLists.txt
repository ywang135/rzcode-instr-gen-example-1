cmake_minimum_required(VERSION 3.20.0)
find_package(Zephyr REQUIRED HINTS $ENV{ZEPHYR_BASE})
project(hedian_session_tests)

target_include_directories(app PRIVATE ../include)
target_sources(app PRIVATE
  src/test_session_sm.c
  src/test_queue.c
  ../src/session/session_sm.c
  ../src/queue/fair_queue.c
  src/test_power_allocator.c
  src/test_protection.c
  src/test_telemetry.c
  src/test_mqtt_client.c
  src/test_full_chain.c
  ../src/power_allocator/power_allocator.c
  ../src/protection/protection_sm.c
  ../src/telemetry/telemetry.c
  ../src/mqtt_client/mqtt_client.c
)
