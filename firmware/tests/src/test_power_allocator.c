#include <errno.h>
#include <stdio.h>
#include <string.h>
#include <zephyr/ztest.h>
#include "hedian_power.h"

static void init_snapshot(hedian_capacity_snapshot_t *snap, uint32_t limit_kw_x100)
{
	memset(snap, 0, sizeof(*snap));
	snap->snapshot_version = 1U;
	snap->transformer_limit_kw_x100 = limit_kw_x100;
	snap->charger_count = HEDIAN_MAX_CHARGER_COUNT;
	for (size_t i = 0; i < snap->charger_count; i++) {
		hedian_charger_state_t *c = &snap->chargers[i];

		snprintf(c->charger_id, sizeof(c->charger_id), "A-0%u", (unsigned int)(i + 1));
		c->rated_kw_x100 = 700U;
		c->current_kw_x100 = 0U;
		c->stage = (i % 2U == 1U) ? HEDIAN_STAGE_CV : HEDIAN_STAGE_CC;
		c->available = true;
	}
}

static void init_queue(hedian_queue_item_t *queue)
{
	for (size_t i = 0; i < HEDIAN_MAX_CHARGER_COUNT; i++) {
		memset(&queue[i], 0, sizeof(queue[i]));
		snprintf(queue[i].request_id, sizeof(queue[i].request_id), "R%u",
			 (unsigned int)(i + 1));
		queue[i].created_at_min = (uint32_t)i;
		queue[i].cloud_sequence = (uint32_t)(i + 1);
	}
}

static uint32_t sum_quota(const hedian_quota_result_t *result)
{
	uint32_t total = 0U;
	for (size_t i = 0; i < result->count; i++) {
		total += result->items[i].quota_kw_x100;
	}
	return total;
}

ZTEST(power_allocator, test_same_input_reproducible_and_never_exceed_limit)
{
	hedian_capacity_snapshot_t snap;
	hedian_queue_item_t queue[HEDIAN_MAX_CHARGER_COUNT];
	hedian_quota_result_t first;
	hedian_quota_result_t second;

	init_snapshot(&snap, 3000U);
	init_queue(queue);
	/* 相同输入下配额、得分与理由逐字段一致，确保分派依据可复现 */
	zassert_equal(pa_compute_quota(&snap, queue, HEDIAN_MAX_CHARGER_COUNT, &first), 0);
	zassert_equal(pa_compute_quota(&snap, queue, HEDIAN_MAX_CHARGER_COUNT, &second), 0);
	zassert_equal(first.count, HEDIAN_MAX_CHARGER_COUNT);
	zassert_equal(sum_quota(&first), sum_quota(&second));
	zassert_true(sum_quota(&first) <= snap.transformer_limit_kw_x100);
	for (size_t i = 0; i < first.count; i++) {
		zassert_equal(first.items[i].quota_kw_x100, second.items[i].quota_kw_x100);
		zassert_equal(first.items[i].score_x1000, second.items[i].score_x1000);
		zassert_equal(strcmp(first.items[i].reason, second.items[i].reason), 0);
	}
}

ZTEST(power_allocator, test_capacity_downgrade_records_elimination_reason)
{
	hedian_capacity_snapshot_t snap;
	hedian_queue_item_t queue[HEDIAN_MAX_CHARGER_COUNT];
	hedian_quota_result_t result;
	bool has_elimination = false;

	/* 容量下调到15.00kW时必有桩落选，且落选理由须明确指向预算耗尽 */
	init_snapshot(&snap, 1500U);
	init_queue(queue);
	zassert_equal(pa_compute_quota(&snap, queue, HEDIAN_MAX_CHARGER_COUNT, &result), 0);
	zassert_true(sum_quota(&result) <= 1500U);
	zassert_equal(result.total_quota_kw_x100, 1500U);
	for (size_t i = 0; i < result.count; i++) {
		if (result.items[i].quota_kw_x100 == 0U) {
			zassert_true(strstr(result.items[i].reason, "淘汰:容量预算耗尽") != NULL);
			has_elimination = true;
		}
	}
	zassert_true(has_elimination);
}

ZTEST(power_allocator, test_cv_stage_is_derated)
{
	hedian_capacity_snapshot_t snap;
	hedian_queue_item_t queue[HEDIAN_MAX_CHARGER_COUNT];
	hedian_quota_result_t result;

	init_snapshot(&snap, 3000U);
	init_queue(queue);
	zassert_equal(pa_compute_quota(&snap, queue, HEDIAN_MAX_CHARGER_COUNT, &result), 0);
	/* 恒压桩上限按70%降额，7.00kW桩最多分配4.90kW */
	zassert_equal(result.items[0].quota_kw_x100, 700U);
	zassert_equal(result.items[1].quota_kw_x100, 490U);
	zassert_true(strstr(result.items[1].reason, "恒压70%降额") != NULL);
}

ZTEST(power_allocator, test_invalid_arguments_and_stale_snapshot)
{
	hedian_capacity_snapshot_t snap;
	hedian_queue_item_t queue[HEDIAN_MAX_CHARGER_COUNT];
	hedian_quota_result_t result;

	init_snapshot(&snap, 3000U);
	init_queue(queue);
	zassert_equal(pa_compute_quota(NULL, queue, HEDIAN_MAX_CHARGER_COUNT, &result), -EINVAL);
	zassert_equal(pa_compute_quota(&snap, queue, 0U, &result), -EINVAL);
	snap.snapshot_version = 0U;
	zassert_equal(pa_compute_quota(&snap, queue, HEDIAN_MAX_CHARGER_COUNT, &result), -EAGAIN);
}

ZTEST_SUITE(power_allocator, NULL, NULL, NULL, NULL, NULL);
