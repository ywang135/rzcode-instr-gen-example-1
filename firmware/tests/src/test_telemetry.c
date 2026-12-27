#include <errno.h>
#include <stdio.h>
#include <string.h>
#include <zephyr/ztest.h>
#include "hedian_telemetry.h"

static hedian_telemetry_message_t make_message(const char *message_id, uint32_t sequence)
{
	hedian_telemetry_message_t msg;

	memset(&msg, 0, sizeof(msg));
	strncpy(msg.device_id, "A-01", sizeof(msg.device_id) - 1);
	strncpy(msg.message_id, message_id, sizeof(msg.message_id) - 1);
	strncpy(msg.firmware_version, HEDIAN_FIRMWARE_VERSION,
		sizeof(msg.firmware_version) - 1);
	strncpy(msg.site_code, HEDIAN_DEFAULT_SITE_CODE, sizeof(msg.site_code) - 1);
	strncpy(msg.session_id, "INIT-SESSION", sizeof(msg.session_id) - 1);
	msg.sequence = sequence;
	msg.total_power_kw_x100 = 650U;
	return msg;
}

ZTEST(hedian_telemetry, test_encode_payload_matches_cloud_contract)
{
	hedian_telemetry_message_t msg = make_message("msg-001", 1U);
	char payload[HEDIAN_TELEMETRY_PAYLOAD_MAX_LEN];
	char topic[HEDIAN_TELEMETRY_TOPIC_MAX_LEN];

	/* 编码结果需与云端接口字段逐字一致，避免固件与服务端契约漂移 */
	msg.events[0].level = HEDIAN_FAULT_LEVEL_HIGH;
	msg.events[0].type = HEDIAN_FAULT_GROUND;
	msg.event_count = 1;
	zassert_equal(tel_encode_payload(&msg, payload, sizeof(payload)), 0);
	zassert_equal(strcmp(payload,
			     "{\"device_id\":\"A-01\",\"message_id\":\"msg-001\","
			     "\"firmware_version\":\"0.1.0\",\"sequence\":1,"
			     "\"site_code\":\"SITE-A\",\"session_id\":\"INIT-SESSION\","
			     "\"total_power_kw\":\"6.50\",\"protection_events\":"
			     "[{\"level\":\"high\",\"type\":\"ground_fault\"}]}"),
		      0);
	zassert_equal(tel_encode_topic(&msg, topic, sizeof(topic)), 0);
	zassert_equal(strcmp(topic, "hedian/v1/telemetry/SITE-A/A-01"), 0);
	zassert_equal(tel_encode_payload(&msg, payload, 16U), -E2BIG);
	msg.events[0].level = (hedian_fault_level_t)9;
	zassert_equal(tel_encode_payload(&msg, payload, sizeof(payload)), -EINVAL);
}

ZTEST(hedian_telemetry, test_queue_dedup_and_sequence_order)
{
	hedian_telemetry_queue_t queue;
	hedian_telemetry_message_t out;
	hedian_telemetry_message_t m1 = make_message("msg-001", 1U);
	hedian_telemetry_message_t m2 = make_message("msg-002", 2U);
	hedian_telemetry_message_t m3 = make_message("msg-003", 3U);

	tel_queue_init(&queue);
	zassert_equal(tel_queue_push(&queue, &m1), 0);
	zassert_equal(tel_queue_push(&queue, &m2), 0);
	/* 断网期间同一帧重复入队不占用新槽位 */
	zassert_equal(tel_queue_push(&queue, &m2), -EEXIST);
	zassert_equal(tel_queue_push(&queue, &m3), 0);
	zassert_equal(queue.count, 3);
	zassert_equal(queue.last_sequence, 3U);
	for (size_t i = 0; i < queue.count; i++) {
		zassert_equal(tel_queue_at(&queue, i, &out), 0);
		zassert_equal(out.sequence, i + 1U);
	}
	zassert_equal(tel_queue_pop(&queue), 2);
	zassert_equal(tel_queue_at(&queue, 0, &out), 0);
	zassert_equal(strcmp(out.message_id, "msg-002"), 0);
	tel_queue_clear(&queue);
	zassert_equal(queue.count, 0);
	zassert_equal(queue.last_sequence, 0U);
}

ZTEST(hedian_telemetry, test_queue_overflow_and_invalid_contract)
{
	hedian_telemetry_queue_t queue;
	hedian_telemetry_message_t msg = make_message("msg-001", 1U);

	tel_queue_init(&queue);
	for (size_t i = 0; i < HEDIAN_TELEMETRY_QUEUE_SIZE; i++) {
		msg.sequence = (uint32_t)i + 1U;
		snprintf(msg.message_id, sizeof(msg.message_id), "msg-%03u", (uint32_t)i + 1U);
		zassert_equal(tel_queue_push(&queue, &msg), 0);
	}
	msg.sequence = 20U;
	strncpy(msg.message_id, "msg-overflow", sizeof(msg.message_id) - 1);
	zassert_equal(tel_queue_push(&queue, &msg), -ENOMEM);
	tel_queue_clear(&queue);
	msg = make_message("msg-001", 1U);
	strncpy(msg.site_code, "SITE-B", sizeof(msg.site_code) - 1);
	zassert_equal(tel_queue_push(&queue, &msg), -EINVAL);
	msg = make_message("msg-001", 1U);
	msg.event_count = HEDIAN_TELEMETRY_EVENT_MAX + 1;
	zassert_equal(tel_validate_message(&msg), -EINVAL);
}

ZTEST_SUITE(hedian_telemetry, NULL, NULL, NULL, NULL, NULL);
