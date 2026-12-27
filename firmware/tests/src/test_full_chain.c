#include <errno.h>
#include <stdio.h>
#include <string.h>
#include <zephyr/ztest.h>
#include "hedian_config.h"
#include "hedian_mqtt_client.h"
#include "hedian_power.h"
#include "hedian_protection.h"
#include "hedian_queue.h"
#include "hedian_session.h"
#include "hedian_telemetry.h"

static int chain_publish(const char *topic, const char *payload, void *ctx)
{
	size_t *count = (size_t *)ctx;

	(void)topic;
	(void)payload;
	(*count)++;
	return 0;
}

static void init_snapshot(hedian_capacity_snapshot_t *snap)
{
	memset(snap, 0, sizeof(*snap));
	snap->snapshot_version = 1U;
	snap->transformer_limit_kw_x100 = 6000U;
	snap->charger_count = HEDIAN_MAX_CHARGER_COUNT;
	for (size_t i = 0; i < snap->charger_count; i++) {
		snprintf(snap->chargers[i].charger_id, sizeof(snap->chargers[i].charger_id),
			 "A-0%u", (unsigned int)(i + 1));
		snap->chargers[i].rated_kw_x100 = 700U;
		snap->chargers[i].stage = HEDIAN_STAGE_CC;
		snap->chargers[i].available = true;
	}
}

ZTEST(hedian_full_chain, test_flags_on_and_complete_session_chain)
{
	/* 交付态三项能力必须同时开启，任一回退都会让完整链路缺少环节 */
	zassert_equal(HEDIAN_FEATURE_AUTO_DISPATCH, 1);
	zassert_equal(HEDIAN_FEATURE_PROTECTION, 1);
	zassert_equal(HEDIAN_FEATURE_CLOUD_SYNC, 1);

	hedian_capacity_snapshot_t snap;
	hedian_queue_t queue;
	hedian_queue_item_t items[HEDIAN_MAX_CHARGER_COUNT];
	hedian_quota_result_t quotas;
	hedian_session_t session;
	hedian_sample_t sample;
	hedian_protect_event_t event;
	hedian_telemetry_message_t message;
	hedian_mqtt_link_t link;
	char payload[HEDIAN_TELEMETRY_PAYLOAD_MAX_LEN];
	size_t published = 0;

	init_snapshot(&snap);
	zassert_equal(hedian_queue_init(&queue), 0);
	memset(items, 0, sizeof(items));
	for (size_t i = 0; i < HEDIAN_MAX_CHARGER_COUNT; i++) {
		snprintf(items[i].request_id, sizeof(items[i].request_id), "R%u", (unsigned int)(i + 1));
		items[i].created_at_min = (uint32_t)i;
		items[i].cloud_sequence = (uint32_t)i + 1U;
		zassert_equal(hedian_queue_add(&queue, &items[i]), 0);
	}
	zassert_equal(hedian_queue_rebuild(&queue, 5U, HEDIAN_QUEUE_TIMEOUT_MINUTES), 0);
	zassert_equal(pa_compute_quota(&snap, queue.items, queue.count, &quotas), 0);
	zassert_true(quotas.total_quota_kw_x100 <= snap.transformer_limit_kw_x100);

	zassert_equal(hedian_session_init(&session, "INIT-SESSION"), 0);
	zassert_equal(hedian_session_transition_reason(&session, HEDIAN_SESSION_QUEUED,
						       "进入排队", 1U), 0);
	zassert_equal(hedian_session_transition_reason(&session, HEDIAN_SESSION_CHARGING,
						       "配额生效", 2U), 0);
	zassert_equal(session.event_count, 2U);

	memset(&sample, 0, sizeof(sample));
	sample.current_ma = 10000U;
	sample.current_limit_ma = 16000U;
	sample.temp_x10 = 300U;
	sample.temp_limit_x10 = 600U;
	zassert_equal(prot_evaluate(&sample, &event), 0);
	zassert_equal(event.type, HEDIAN_FAULT_NONE);

	memset(&message, 0, sizeof(message));
	strncpy(message.device_id, "A-01", sizeof(message.device_id) - 1);
	strncpy(message.message_id, "msg-chain-001", sizeof(message.message_id) - 1);
	strncpy(message.firmware_version, HEDIAN_FIRMWARE_VERSION,
		sizeof(message.firmware_version) - 1);
	strncpy(message.site_code, HEDIAN_DEFAULT_SITE_CODE, sizeof(message.site_code) - 1);
	message.sequence = 1U;
	message.total_power_kw_x100 = quotas.total_quota_kw_x100;
	zassert_equal(tel_encode_payload(&message, payload, sizeof(payload)), 0);
	mqtt_link_init(&link, chain_publish, &published);
	zassert_equal(mqtt_link_set_connected(&link, true), 0);
	zassert_equal(mqtt_link_submit(&link, &message), 0);
	zassert_equal(mqtt_link_replay(&link), 0);
	zassert_equal(published, 1U);
	zassert_equal(link.pending.count, 0);
}

ZTEST_SUITE(hedian_full_chain, NULL, NULL, NULL, NULL, NULL);
