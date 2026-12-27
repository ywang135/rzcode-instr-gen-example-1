#include <errno.h>
#include <stdio.h>
#include <string.h>
#include <zephyr/ztest.h>
#include "hedian_mqtt_client.h"

#define CAPTURE_MAX 8

typedef struct {
	char topic[CAPTURE_MAX][HEDIAN_TELEMETRY_TOPIC_MAX_LEN];
	char payload[CAPTURE_MAX][HEDIAN_TELEMETRY_PAYLOAD_MAX_LEN];
	size_t count;
	int fail_on_call;
} capture_t;

static int capture_publish(const char *topic, const char *payload, void *ctx)
{
	capture_t *capture = (capture_t *)ctx;
	int call = (int)capture->count + 1;

	if (capture->fail_on_call == call) {
		return -EIO;
	}
	if (capture->count >= CAPTURE_MAX) {
		return -ENOMEM;
	}
	strncpy(capture->topic[capture->count], topic, sizeof(capture->topic[0]) - 1);
	strncpy(capture->payload[capture->count], payload, sizeof(capture->payload[0]) - 1);
	capture->count++;
	return 0;
}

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

ZTEST(hedian_mqtt, test_offline_replay_clears_queue_in_sequence)
{
	capture_t capture = {0};
	hedian_mqtt_link_t link;
	char payload[HEDIAN_TELEMETRY_PAYLOAD_MAX_LEN];

	hedian_telemetry_message_t m1 = make_message("msg-001", 1U);
	hedian_telemetry_message_t m2 = make_message("msg-002", 2U);
	hedian_telemetry_message_t m3 = make_message("msg-003", 3U);

	mqtt_link_init(&link, capture_publish, &capture);
	zassert_equal(mqtt_link_submit(&link, &m1), 0);
	zassert_equal(mqtt_link_submit(&link, &m2), 0);
	zassert_equal(mqtt_link_submit(&link, &m2), -EEXIST);
	zassert_equal(mqtt_link_submit(&link, &m3), 0);
	zassert_equal(link.pending.count, 3);
	zassert_equal(capture.count, 0);
	/* 重连后按序列号递增发布，成功后本地队列必须清空 */
	zassert_equal(mqtt_link_set_connected(&link, true), 0);
	zassert_equal(mqtt_link_replay(&link), 0);
	zassert_equal(link.pending.count, 0);
	zassert_equal(link.replayed_count, 3U);
	zassert_equal(capture.count, 3);
	zassert_equal(strstr(capture.payload[0], "\"sequence\":1") != NULL, 1);
	zassert_equal(strstr(capture.payload[1], "\"sequence\":2") != NULL, 1);
	zassert_equal(strstr(capture.payload[2], "\"sequence\":3") != NULL, 1);
	zassert_equal(strcmp(capture.topic[0], "hedian/v1/telemetry/SITE-A/A-01"), 0);
	zassert_equal(mqtt_link_last_payload(&link, payload, sizeof(payload)), 0);
	zassert_equal(strcmp(payload, capture.payload[2]), 0);
}

ZTEST(hedian_mqtt, test_publish_failure_keeps_pending_frames)
{
	capture_t capture = {0};
	hedian_mqtt_link_t link;
	hedian_telemetry_message_t msg = make_message("msg-001", 1U);

	capture.fail_on_call = 1;
	mqtt_link_init(&link, capture_publish, &capture);
	zassert_equal(mqtt_link_set_connected(&link, true), 0);
	zassert_equal(mqtt_link_submit(&link, &msg), 0);
	zassert_equal(link.pending.count, 1);
	zassert_equal(mqtt_link_replay(&link), -EIO);
	zassert_equal(link.pending.count, 1);
	capture.fail_on_call = 0;
	zassert_equal(mqtt_link_replay(&link), 0);
	zassert_equal(link.pending.count, 0);
	zassert_equal(capture.count, 1);
}

ZTEST(hedian_mqtt, test_reconnect_limit_and_queue_snapshot)
{
	hedian_mqtt_link_t link;
	hedian_queue_t queue;
	hedian_queue_item_t cloud[3];

	mqtt_link_init(&link, NULL, NULL);
	for (int i = 0; i < HEDIAN_MQTT_RECONNECT_MAX; i++) {
		zassert_equal(mqtt_link_set_connected(&link, true), 0);
		zassert_equal(mqtt_link_set_connected(&link, false), 0);
	}
	zassert_equal(mqtt_link_set_connected(&link, true), 0);
	zassert_equal(mqtt_link_set_connected(&link, false), -ETIMEDOUT);

	memset(cloud, 0, sizeof(cloud));
	zassert_equal(hedian_queue_init(&queue), 0);
	for (size_t i = 0; i < 3; i++) {
		snprintf(cloud[i].request_id, sizeof(cloud[i].request_id), "R%u", (uint32_t)i + 1U);
		cloud[i].created_at_min = (uint32_t)i;
		cloud[i].cloud_sequence = (uint32_t)i + 1U;
	}
	zassert_equal(mqtt_link_rebuild_queue(&queue, cloud, 3, 5U, HEDIAN_QUEUE_TIMEOUT_MINUTES), 3);
	zassert_equal(strcmp(queue.items[0].request_id, "R1"), 0);
	zassert_equal(strcmp(queue.items[2].request_id, "R3"), 0);
}

ZTEST_SUITE(hedian_mqtt, NULL, NULL, NULL, NULL, NULL);
